import unittest
from unittest.mock import MagicMock, patch

from workout_tracker.ai.extraction import ExtractionError, InvalidImageError, extract_workout
from workout_tracker.config import Settings

FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF"
FAKE_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"


class ExtractionTests(unittest.TestCase):
    def test_rejects_empty_and_unsupported_images(self) -> None:
        settings = Settings(_env_file=None, mock_bedrock=True)
        with self.assertRaises(InvalidImageError):
            extract_workout(b"", app_settings=settings)
        with self.assertRaises(InvalidImageError):
            extract_workout(b"GIF89a", app_settings=settings)

    def test_accepts_png_and_passes_png_format_to_bedrock(self) -> None:
        settings = Settings(_env_file=None, mock_bedrock=False)
        mock_bedrock = MagicMock()
        mock_bedrock.converse.return_value = {
            "output": {
                "message": {
                    "content": [
                        {
                            "toolUse": {
                                "name": "record_workout",
                                "input": {
                                    "workout_date": "2026-12-03",
                                    "sets": [
                                        {
                                            "exercise": "Overhead Press",
                                            "weight_kg": 50.0,
                                            "reps": 8,
                                            "set_number": 1,
                                        }
                                    ],
                                    "unreadable_regions": [],
                                },
                            }
                        }
                    ]
                }
            }
        }

        with patch("workout_tracker.ai.extraction.get_boto3_client", return_value=mock_bedrock):
            result = extract_workout(FAKE_PNG, app_settings=settings)

        self.assertEqual(result.sets[0].exercise, "Overhead Press")
        call_kwargs = mock_bedrock.converse.call_args.kwargs
        image_block = call_kwargs["messages"][0]["content"][0]["image"]
        self.assertEqual(image_block["format"], "png")

    def test_bedrock_converse_parses_tool_use(self) -> None:
        settings = Settings(
            _env_file=None,
            aws_region="us-east-1",
            vision_model_id="amazon.nova-lite-v1:0",
            mock_bedrock=False,
        )
        mock_bedrock = MagicMock()
        mock_bedrock.converse.return_value = {
            "output": {
                "message": {
                    "content": [
                        {
                            "toolUse": {
                                "name": "record_workout",
                                "input": {
                                    "workout_date": "2026-11-27",
                                    "sets": [
                                        {
                                            "exercise": "Deadlift",
                                            "weight_kg": 140.0,
                                            "reps": 5,
                                            "set_number": 1,
                                        }
                                    ],
                                    "unreadable_regions": [],
                                },
                            }
                        }
                    ]
                }
            }
        }

        with patch("workout_tracker.ai.extraction.get_boto3_client", return_value=mock_bedrock):
            result = extract_workout(FAKE_JPEG, app_settings=settings)

        self.assertEqual(str(result.workout_date), "2026-11-27")
        self.assertEqual(len(result.sets), 1)
        self.assertEqual(result.sets[0].exercise, "Deadlift")
        self.assertEqual(result.sets[0].weight_kg, 140.0)
        mock_bedrock.converse.assert_called_once()

    def test_missing_tool_use_raises_extraction_error(self) -> None:
        settings = Settings(_env_file=None, mock_bedrock=False)
        mock_bedrock = MagicMock()
        mock_bedrock.converse.return_value = {
            "output": {"message": {"content": [{"text": "Could not parse"}]}}
        }

        with patch("workout_tracker.ai.extraction.get_boto3_client", return_value=mock_bedrock):
            with self.assertRaises(ExtractionError):
                extract_workout(FAKE_JPEG, app_settings=settings)


if __name__ == "__main__":
    unittest.main()
