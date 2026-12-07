import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from botocore.exceptions import BotoCoreError
from fastapi.testclient import TestClient

from workout_tracker.config import Settings, get_settings
from workout_tracker.main import create_app

FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
FAKE_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"


class WorkoutTrackerApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(self.tmpdir.name) / "test.db"
        self.test_settings = Settings(
            _env_file=None,
            aws_region="us-east-1",
            database_url=f"sqlite:///{db_path}",
            mock_bedrock=True,
            s3_bucket="",
            max_upload_bytes=1024,
        )
        self.app = create_app(app_settings=self.test_settings)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmpdir.cleanup()

    def test_health_and_ready(self) -> None:
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.json(),
            {
                "status": "ok",
                "extraction_provider": "mock",
                "mock_bedrock": True,
                "database_backend": "sqlite",
            },
        )

        ready_resp = self.client.get("/ready")
        self.assertEqual(ready_resp.status_code, 200)
        self.assertEqual(ready_resp.json()["status"], "ready")

        with patch("workout_tracker.db.WorkoutRepository.ping", side_effect=RuntimeError("db down")):
            unready_resp = self.client.get("/ready")
        self.assertEqual(unready_resp.status_code, 503)

    def test_extract_and_workout_crud(self) -> None:
        create_resp = self.client.post(
            "/workouts/extract",
            files={"file": ("workout.jpg", FAKE_JPEG, "image/jpeg")},
        )
        self.assertEqual(create_resp.status_code, 201)
        created = create_resp.json()
        workout_id = created["id"]
        self.assertGreater(len(created["sets"]), 0)
        self.assertEqual(created["sets"][0]["exercise"], "Bench Press")

        list_resp = self.client.get("/workouts")
        self.assertEqual(list_resp.status_code, 200)
        listed = list_resp.json()
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["items"][0]["id"], workout_id)

        get_resp = self.client.get(f"/workouts/{workout_id}")
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.json()["id"], workout_id)

        del_resp = self.client.delete(f"/workouts/{workout_id}")
        self.assertEqual(del_resp.status_code, 204)

        missing_resp = self.client.get(f"/workouts/{workout_id}")
        self.assertEqual(missing_resp.status_code, 404)

    def test_extract_accepts_png_screenshot(self) -> None:
        create_resp = self.client.post(
            "/workouts/extract",
            files={"file": ("screenshot.png", FAKE_PNG, "image/png")},
        )
        self.assertEqual(create_resp.status_code, 201)
        created = create_resp.json()
        self.assertGreater(len(created["sets"]), 0)

    def test_extract_with_local_ocr_provider(self) -> None:
        ocr_settings = self.test_settings.model_copy(
            update={"extraction_provider": "ocr", "mock_bedrock": False}
        )
        self.app.dependency_overrides[get_settings] = lambda: ocr_settings

        health_resp = self.client.get("/health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.json()["extraction_provider"], "ocr")

        with patch(
            "workout_tracker.ai.ocr.run_tesseract_ocr",
            return_value="2026-12-04\nBarbell Squat\n1 100 kg 5 reps\n",
        ):
            resp = self.client.post(
                "/workouts/extract",
                files={"file": ("squat.png", FAKE_PNG, "image/png")},
            )
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertEqual(body["workout_date"], "2026-12-04")
        self.assertEqual(body["sets"][0]["exercise"], "Barbell Squat")
        self.assertEqual(body["sets"][0]["weight_kg"], 100.0)
        self.assertEqual(body["sets"][0]["reps"], 5)

    def test_extract_validation_errors(self) -> None:
        bad_mime = self.client.post(
            "/workouts/extract",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        self.assertEqual(bad_mime.status_code, 400)

        bad_magic = self.client.post(
            "/workouts/extract",
            files={"file": ("fake.jpg", b"not-a-jpeg", "image/jpeg")},
        )
        self.assertEqual(bad_magic.status_code, 400)

        too_large = self.client.post(
            "/workouts/extract",
            files={"file": ("big.jpg", FAKE_JPEG + (b"\x00" * 2048), "image/jpeg")},
        )
        self.assertEqual(too_large.status_code, 413)

    def test_presigned_upload_url(self) -> None:
        unconfigured = self.client.post("/uploads/presigned-url", json={"user_id": "user_1"})
        self.assertEqual(unconfigured.status_code, 503)

        configured_settings = self.test_settings.model_copy(update={"s3_bucket": "my-bucket"})
        self.app.dependency_overrides[get_settings] = lambda: configured_settings

        mock_s3 = MagicMock()
        mock_s3.generate_presigned_url.return_value = "https://s3.example.com/presigned"
        with patch("workout_tracker.api.uploads.get_boto3_client", return_value=mock_s3):
            resp = self.client.post("/uploads/presigned-url", json={"user_id": "user_1"})

        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["upload_url"], "https://s3.example.com/presigned")
        self.assertTrue(body["key"].startswith("screenshots/user_1/"))
        self.assertTrue(body["key"].endswith(".jpg"))

        with patch("workout_tracker.api.uploads.get_boto3_client", return_value=mock_s3):
            png_resp = self.client.post(
                "/uploads/presigned-url",
                json={"user_id": "user_1", "content_type": "image/png"},
            )
        self.assertEqual(png_resp.status_code, 200)
        self.assertTrue(png_resp.json()["key"].endswith(".png"))

        invalid_user = self.client.post("/uploads/presigned-url", json={"user_id": "../bad"})
        self.assertEqual(invalid_user.status_code, 422)

        failing_s3 = MagicMock()
        failing_s3.generate_presigned_url.side_effect = BotoCoreError()
        with patch("workout_tracker.api.uploads.get_boto3_client", return_value=failing_s3):
            failed_resp = self.client.post("/uploads/presigned-url", json={"user_id": "user_1"})
        self.assertEqual(failed_resp.status_code, 502)

    def test_cors_headers_when_configured(self) -> None:
        cors_settings = self.test_settings.model_copy(
            update={"cors_origins": ["https://app.example.com"]}
        )
        cors_app = create_app(app_settings=cors_settings)
        with TestClient(cors_app) as cors_client:
            resp = cors_client.options(
                "/health",
                headers={
                    "Origin": "https://app.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("access-control-allow-origin"), "https://app.example.com")

    def test_web_ui_and_static_assets(self) -> None:
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("text/html", page.headers.get("content-type", ""))
        self.assertIn("Log a session from screenshot", page.text)
        self.assertIn("/static/styles.css?v=", page.text)
        self.assertIn("/static/app.js?v=", page.text)
        self.assertIn("/static/favicon.svg?v=", page.text)
        self.assertIn("/favicon.ico?v=", page.text)
        self.assertIn("/static/apple-touch-icon.png?v=", page.text)
        self.assertEqual(page.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(page.headers.get("x-frame-options"), "DENY")
        self.assertEqual(page.headers.get("cross-origin-resource-policy"), "same-origin")
        csp = page.headers.get("content-security-policy", "")
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("require-trusted-types-for 'script'", csp)

        css = self.client.get("/static/styles.css")
        self.assertEqual(css.status_code, 200)
        self.assertIn("text/css", css.headers.get("content-type", ""))
        self.assertEqual(css.headers.get("x-content-type-options"), "nosniff")

        js = self.client.get("/static/app.js")
        self.assertEqual(js.status_code, 200)
        self.assertIn("javascript", js.headers.get("content-type", ""))
        self.assertEqual(js.headers.get("x-content-type-options"), "nosniff")

        svg_icon = self.client.get("/static/favicon.svg")
        self.assertEqual(svg_icon.status_code, 200)
        self.assertIn("image/svg+xml", svg_icon.headers.get("content-type", ""))
        self.assertEqual(svg_icon.headers.get("x-content-type-options"), "nosniff")

        ico_icon = self.client.get("/favicon.ico")
        self.assertEqual(ico_icon.status_code, 200)
        self.assertIn("image/x-icon", ico_icon.headers.get("content-type", ""))
        self.assertEqual(ico_icon.headers.get("x-content-type-options"), "nosniff")

        apple_icon = self.client.get("/static/apple-touch-icon.png")
        self.assertEqual(apple_icon.status_code, 200)
        self.assertIn("image/png", apple_icon.headers.get("content-type", ""))
        self.assertEqual(apple_icon.headers.get("x-content-type-options"), "nosniff")


if __name__ == "__main__":
    unittest.main()
