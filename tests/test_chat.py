import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from botocore.exceptions import BotoCoreError
from fastapi.testclient import TestClient
from pydantic_ai.models.test import TestModel

from workout_tracker.ai.guard import (
    OFF_TOPIC_REPLY,
    TopicGuardResult,
    check_sports_fitness_topic,
)
from workout_tracker.config import Settings
from workout_tracker.main import create_app

FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"


class WorkoutChatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self.tmpdir.name) / "chat_test.db"
        self.test_settings = Settings(
            _env_file=None,
            aws_region="us-east-1",
            database_url=f"sqlite:///{db_path}",
            mock_bedrock=True,
            extraction_provider="mock",
            s3_bucket="",
        )
        self.app = create_app(app_settings=self.test_settings)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmpdir.cleanup()

    def _create_workout(self) -> str:
        resp = self.client.post(
            "/workouts/extract",
            files={"file": ("workout.jpg", FAKE_JPEG, "image/jpeg")},
        )
        self.assertEqual(resp.status_code, 201)
        return resp.json()["id"]

    def _get_csrf_headers(self) -> dict[str, str]:
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        token = self.client.cookies.get("csrftoken")
        self.assertTrue(token, "Expected starlette-csrf to set csrftoken cookie")
        return {"X-CSRFToken": token}

    def test_analytics_and_mock_chat_lifecycle(self) -> None:
        workout_id = self._create_workout()
        csrf_headers = self._get_csrf_headers()

        analytics_resp = self.client.get(f"/workouts/{workout_id}/analytics")
        self.assertEqual(analytics_resp.status_code, 200)
        analytics = analytics_resp.json()
        self.assertEqual(analytics["workout_id"], workout_id)
        self.assertEqual(analytics["total_sets"], 3)
        self.assertEqual(analytics["exercises"][0]["exercise"], "Bench Press")

        initial_chat = self.client.get(f"/workouts/{workout_id}/chat")
        self.assertEqual(initial_chat.status_code, 200)
        chat_body = initial_chat.json()
        self.assertEqual(chat_body["messages"], [])
        self.assertGreater(len(chat_body["suggested_prompts"]), 0)

        send_resp = self.client.post(
            f"/workouts/{workout_id}/chat",
            json={"message": "What weight should I target next?"},
            headers=csrf_headers,
        )
        self.assertEqual(send_resp.status_code, 200)
        sent = send_resp.json()
        self.assertEqual(sent["user_message"]["role"], "user")
        self.assertEqual(sent["assistant_message"]["role"], "assistant")
        self.assertIn("Bench Press", sent["assistant_message"]["content"])

        persisted = self.client.get(f"/workouts/{workout_id}/chat").json()
        self.assertEqual(len(persisted["messages"]), 2)

        clear_resp = self.client.delete(
            f"/workouts/{workout_id}/chat",
            headers=csrf_headers,
        )
        self.assertEqual(clear_resp.status_code, 204)
        after_clear = self.client.get(f"/workouts/{workout_id}/chat").json()
        self.assertEqual(after_clear["messages"], [])

    def test_auto_summary_is_idempotent_and_preserved_for_followups(self) -> None:
        workout_id = self._create_workout()
        csrf_headers = self._get_csrf_headers()

        summary_resp = self.client.post(
            f"/workouts/{workout_id}/chat/summary",
            headers=csrf_headers,
        )
        self.assertEqual(summary_resp.status_code, 200)
        summary_msg = summary_resp.json()
        self.assertEqual(summary_msg["role"], "assistant")
        self.assertIn("Good job", summary_msg["content"])
        self.assertIn("Bench Press", summary_msg["content"])

        # Calling summary again returns the same persisted message without duplicating.
        second_resp = self.client.post(
            f"/workouts/{workout_id}/chat/summary",
            headers=csrf_headers,
        )
        self.assertEqual(second_resp.status_code, 200)
        self.assertEqual(second_resp.json()["id"], summary_msg["id"])

        history = self.client.get(f"/workouts/{workout_id}/chat").json()["messages"]
        self.assertEqual(len(history), 1)

        # Follow-up question works seamlessly after an opening assistant summary.
        followup = self.client.post(
            f"/workouts/{workout_id}/chat",
            json={"message": "What weight next?"},
            headers=csrf_headers,
        )
        self.assertEqual(followup.status_code, 200)
        history_after = self.client.get(f"/workouts/{workout_id}/chat").json()["messages"]
        self.assertEqual(len(history_after), 3)

    def test_bedrock_chat_tool_use_and_errors(self) -> None:
        workout_id = self._create_workout()
        csrf_headers = self._get_csrf_headers()

        bedrock_settings = self.test_settings.model_copy(
            update={
                "mock_bedrock": False,
                "extraction_provider": "ocr",
                "chat_model_id": "amazon.nova-lite-v1:0",
            }
        )
        from workout_tracker.config import get_settings

        self.app.dependency_overrides[get_settings] = lambda: bedrock_settings

        mock_bedrock = MagicMock()
        mock_bedrock.converse.side_effect = [
            {
                "stopReason": "tool_use",
                "output": {
                    "message": {
                        "content": [
                            {
                                "toolUse": {
                                    "toolUseId": "call-1",
                                    "name": "get_exercise_history",
                                    "input": {"exercise_name": "Bench Press", "limit": 5},
                                }
                            }
                        ]
                    }
                },
            },
            {
                "stopReason": "end_turn",
                "output": {
                    "message": {
                        "content": [
                            {"text": "Your Bench Press e1RM is 101.3 kg. Aim for 82.5 kg next."}
                        ]
                    }
                },
            },
        ]

        with (
            patch(
                "workout_tracker.ai.chat.check_sports_fitness_topic",
                return_value=TopicGuardResult(
                    is_sports_or_fitness=True,
                    reason="Asking about Bench Press progression.",
                ),
            ),
            patch("workout_tracker.ai.chat.get_boto3_client", return_value=mock_bedrock),
        ):
            resp = self.client.post(
                f"/workouts/{workout_id}/chat",
                json={"message": "Analyze my Bench Press dynamics"},
                headers=csrf_headers,
            )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("82.5 kg", resp.json()["assistant_message"]["content"])
        self.assertEqual(mock_bedrock.converse.call_count, 2)

        # Transient Bedrock errors return 502 and do not persist an orphaned user message.
        failing_bedrock = MagicMock()
        failing_bedrock.converse.side_effect = BotoCoreError()
        with (
            patch(
                "workout_tracker.ai.chat.check_sports_fitness_topic",
                return_value=TopicGuardResult(
                    is_sports_or_fitness=True,
                    reason="Follow-up fitness question.",
                ),
            ),
            patch("workout_tracker.ai.chat.get_boto3_client", return_value=failing_bedrock),
        ):
            err_resp = self.client.post(
                f"/workouts/{workout_id}/chat",
                json={"message": "Retry check"},
                headers=csrf_headers,
            )
        self.assertEqual(err_resp.status_code, 502)
        messages = self.client.get(f"/workouts/{workout_id}/chat").json()["messages"]
        self.assertEqual(len(messages), 2)

    def test_topic_guard_skips_non_sports_messages_without_calling_coach_ai(self) -> None:
        workout_id = self._create_workout()
        csrf_headers = self._get_csrf_headers()

        # Mock mode rejects clearly off-topic messages.
        off_topic_resp = self.client.post(
            f"/workouts/{workout_id}/chat",
            json={"message": "Write a Python script to parse CSV files"},
            headers=csrf_headers,
        )
        self.assertEqual(off_topic_resp.status_code, 200)
        self.assertEqual(
            off_topic_resp.json()["assistant_message"]["content"],
            OFF_TOPIC_REPLY,
        )

        # Bedrock mode skips the main coach Bedrock call when the guard flags off-topic.
        bedrock_settings = self.test_settings.model_copy(
            update={
                "mock_bedrock": False,
                "extraction_provider": "ocr",
                "chat_model_id": "amazon.nova-lite-v1:0",
            }
        )
        from workout_tracker.config import get_settings

        self.app.dependency_overrides[get_settings] = lambda: bedrock_settings

        mock_bedrock = MagicMock()
        with (
            patch(
                "workout_tracker.ai.chat.check_sports_fitness_topic",
                return_value=TopicGuardResult(
                    is_sports_or_fitness=False,
                    reason="General geography trivia.",
                ),
            ),
            patch("workout_tracker.ai.chat.get_boto3_client", return_value=mock_bedrock),
        ):
            skipped = self.client.post(
                f"/workouts/{workout_id}/chat",
                json={"message": "What is the capital of France?"},
                headers=csrf_headers,
            )
        self.assertEqual(skipped.status_code, 200)
        self.assertEqual(skipped.json()["assistant_message"]["content"], OFF_TOPIC_REPLY)
        self.assertEqual(mock_bedrock.converse.call_count, 0)

        # Guard Bedrock failure surfaces as 502 without invoking the coach or persisting.
        failing_guard_client = MagicMock()
        failing_guard_client.converse.side_effect = BotoCoreError()
        with patch("workout_tracker.ai.guard.get_boto3_client", return_value=failing_guard_client):
            guard_err = self.client.post(
                f"/workouts/{workout_id}/chat",
                json={"message": "How is my squat volume?"},
                headers=csrf_headers,
            )
        self.assertEqual(guard_err.status_code, 502)

    def test_chat_csrf_protection(self) -> None:
        workout_id = self._create_workout()

        # Missing CSRF header is rejected on all mutating chat endpoints.
        no_csrf_send = self.client.post(
            f"/workouts/{workout_id}/chat",
            json={"message": "What weight next?"},
        )
        self.assertEqual(no_csrf_send.status_code, 403)
        self.assertEqual(
            self.client.post(f"/workouts/{workout_id}/chat/summary").status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f"/workouts/{workout_id}/chat").status_code,
            403,
        )

        # Loading the web page sets the signed csrftoken cookie.
        csrf_headers = self._get_csrf_headers()

        # Mismatched header token is rejected.
        bad_header = self.client.post(
            f"/workouts/{workout_id}/chat",
            json={"message": "What weight next?"},
            headers={"X-CSRFToken": "forged.token"},
        )
        self.assertEqual(bad_header.status_code, 403)

        # Matching signed cookie + header succeeds.
        ok_resp = self.client.post(
            f"/workouts/{workout_id}/chat",
            json={"message": "What weight next?"},
            headers=csrf_headers,
        )
        self.assertEqual(ok_resp.status_code, 200)

    def test_pydantic_ai_guard_structured_output(self) -> None:
        allow_model = TestModel(
            custom_output_args={
                "is_sports_or_fitness": True,
                "reason": "Question about bench press progression.",
            }
        )
        allowed = check_sports_fitness_topic(
            "Should I add 2.5 kg to my bench press?",
            exercise_names=["Bench Press"],
            model=allow_model,
        )
        self.assertTrue(allowed.is_sports_or_fitness)

        block_model = TestModel(
            custom_output_args={
                "is_sports_or_fitness": False,
                "reason": "Unrelated tax question.",
            }
        )
        blocked = check_sports_fitness_topic(
            "How do I file my taxes?",
            exercise_names=["Bench Press"],
            model=block_model,
        )
        self.assertFalse(blocked.is_sports_or_fitness)

    def test_chat_validation_and_cascade_delete(self) -> None:
        missing = self.client.get("/workouts/missing-id/chat")
        self.assertEqual(missing.status_code, 404)

        workout_id = self._create_workout()
        csrf_headers = self._get_csrf_headers()
        blank = self.client.post(
            f"/workouts/{workout_id}/chat",
            json={"message": "   "},
            headers=csrf_headers,
        )
        self.assertEqual(blank.status_code, 400)

        self.client.post(
            f"/workouts/{workout_id}/chat",
            json={"message": "Summarize"},
            headers=csrf_headers,
        )
        del_resp = self.client.delete(f"/workouts/{workout_id}")
        self.assertEqual(del_resp.status_code, 204)
        self.assertEqual(self.client.get(f"/workouts/{workout_id}/chat").status_code, 404)

    def test_web_ui_includes_coach_panel(self) -> None:
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("03 / AI Progression Coach", page.text)
        self.assertIn('id="coach-form"', page.text)


if __name__ == "__main__":
    unittest.main()
