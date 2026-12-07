from datetime import date
import subprocess
import unittest
from unittest.mock import MagicMock, patch

from workout_tracker.ai.extraction import ExtractionError, InvalidImageError, extract_workout
from workout_tracker.ai.ocr import parse_workout_text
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
        settings = Settings(_env_file=None, extraction_provider="bedrock", mock_bedrock=False)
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
            extraction_provider="bedrock",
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
        settings = Settings(_env_file=None, extraction_provider="bedrock", mock_bedrock=False)
        mock_bedrock = MagicMock()
        mock_bedrock.converse.return_value = {
            "output": {"message": {"content": [{"text": "Could not parse"}]}}
        }

        with patch("workout_tracker.ai.extraction.get_boto3_client", return_value=mock_bedrock):
            with self.assertRaises(ExtractionError):
                extract_workout(FAKE_JPEG, app_settings=settings)

    def test_parse_workout_text_strong_hevy_table_and_lbs_conversion(self) -> None:
        sample_ocr = """
        9:41
        Dec 3, 2026
        Bench Press (Barbell)
        SET PREVIOUS KG REPS
        1  75 kg x 8  80  8 ✓
        2  75 kg x 8  82.5  6 ✓
        Incline Dumbbell Press
        SET PREVIOUS LBS REPS
        1  -  50  10
        2  50 lb x 10  55  8
        """
        result = parse_workout_text(sample_ocr, today=date(2026, 12, 4))
        self.assertEqual(result.workout_date, date(2026, 12, 3))
        self.assertEqual(len(result.sets), 4)
        self.assertEqual(result.sets[0].exercise, "Bench Press (Barbell)")
        self.assertEqual(result.sets[0].weight_kg, 80.0)
        self.assertEqual(result.sets[0].reps, 8)
        self.assertEqual(result.sets[1].weight_kg, 82.5)
        self.assertEqual(result.sets[1].reps, 6)
        self.assertEqual(result.sets[2].exercise, "Incline Dumbbell Press")
        self.assertEqual(result.sets[2].weight_kg, 22.7)
        self.assertEqual(result.sets[2].reps, 10)
        self.assertEqual(result.sets[3].weight_kg, 24.9)
        self.assertEqual(result.sets[3].reps, 8)
        self.assertEqual(result.unreadable_regions, [])

    def test_parse_workout_text_inline_shorthand_and_unreadable(self) -> None:
        sample_ocr = """
        2026-12-04
        Barbell Squat
        1  100.0 kg  5 reps
        3  [glare / cropped bottom row]
        Deadlift
        2 x 5 @ 140 kg
        Overhead Press: 50kg x 8
        """
        result = parse_workout_text(sample_ocr)
        self.assertEqual(result.workout_date, date(2026, 12, 4))
        self.assertEqual(len(result.sets), 4)
        self.assertEqual(result.sets[0].exercise, "Barbell Squat")
        self.assertEqual(result.sets[0].weight_kg, 100.0)
        self.assertEqual(result.sets[1].exercise, "Deadlift")
        self.assertEqual(result.sets[1].weight_kg, 140.0)
        self.assertEqual(result.sets[2].exercise, "Deadlift")
        self.assertEqual(result.sets[2].set_number, 2)
        self.assertEqual(result.sets[3].exercise, "Overhead Press")
        self.assertEqual(result.sets[3].weight_kg, 50.0)
        self.assertEqual(len(result.unreadable_regions), 1)
        self.assertIn("Barbell Squat", result.unreadable_regions[0])

    def test_extract_workout_ocr_provider_runs_tesseract(self) -> None:
        settings = Settings(_env_file=None, extraction_provider="ocr", mock_bedrock=False)
        completed = subprocess.CompletedProcess(
            args=["tesseract"],
            returncode=0,
            stdout=b"2026-12-04\nBench Press\n1  80 kg  8 reps\n",
            stderr=b"",
        )
        with patch("workout_tracker.ai.ocr.subprocess.run", return_value=completed) as mock_run:
            result = extract_workout(FAKE_PNG, app_settings=settings)

        mock_run.assert_called_once()
        self.assertEqual(result.workout_date, date(2026, 12, 4))
        self.assertEqual(len(result.sets), 1)
        self.assertEqual(result.sets[0].exercise, "Bench Press")
        self.assertEqual(result.sets[0].weight_kg, 80.0)
        self.assertEqual(result.sets[0].reps, 8)

    def test_extract_workout_ocr_missing_binary_raises_extraction_error(self) -> None:
        settings = Settings(_env_file=None, extraction_provider="ocr", mock_bedrock=False)
        with patch("workout_tracker.ai.ocr.subprocess.run", side_effect=FileNotFoundError()):
            with self.assertRaises(ExtractionError):
                extract_workout(FAKE_PNG, app_settings=settings)

    def test_parse_workout_text_garmin_wide_table_layout(self) -> None:
        garmin_ocr = """
        Set  Exercise Name  Time  Rest  Reps  Weight  Volume
        ①  Wide-Grip Lat Pulldown  0:37.0  1:11.0  10  59 kg  590 kg
        (2)  Wide-Grip Lat Pulldown  0:32.7  1:16.5  10  59 kg  590 kg
        O  Dumbbell Bent-Over Row  0:35.9  1:24.5  8  26 kg  208 kg
        ©  Seated Cable Row  0:24  1:46.9  10  59 kg  590 kg
        10  Pec Deck "Butterfly"  0:23.0  1:30.1  10  45 kg  450 kg
        13  Incline Barbell Bench Press  0:29.9  2:36.1  10  135 lbs  1,350 lbs
        (16)  Back Extension  0:43.1  1:30.8  25  --  --
        17  Back Extension  0:41.9  25  --  --
        """
        result = parse_workout_text(garmin_ocr)
        self.assertEqual(len(result.sets), 8)
        self.assertEqual(result.unreadable_regions, [])

        self.assertEqual(result.sets[0].exercise, "Wide-Grip Lat Pulldown")
        self.assertEqual(result.sets[0].weight_kg, 59.0)
        self.assertEqual(result.sets[0].reps, 10)
        self.assertEqual(result.sets[0].set_number, 1)

        self.assertEqual(result.sets[1].exercise, "Wide-Grip Lat Pulldown")
        self.assertEqual(result.sets[1].set_number, 2)

        self.assertEqual(result.sets[2].exercise, "Dumbbell Bent-Over Row")
        self.assertEqual(result.sets[2].weight_kg, 26.0)
        self.assertEqual(result.sets[2].reps, 8)

        self.assertEqual(result.sets[3].exercise, "Seated Cable Row")
        self.assertEqual(result.sets[3].weight_kg, 59.0)
        self.assertEqual(result.sets[3].reps, 10)

        self.assertEqual(result.sets[4].exercise, 'Pec Deck "Butterfly"')
        self.assertEqual(result.sets[4].weight_kg, 45.0)

        self.assertEqual(result.sets[5].exercise, "Incline Barbell Bench Press")
        self.assertEqual(result.sets[5].weight_kg, 61.2)
        self.assertEqual(result.sets[5].reps, 10)

        self.assertEqual(result.sets[6].exercise, "Back Extension")
        self.assertEqual(result.sets[6].weight_kg, 0.0)
        self.assertEqual(result.sets[6].reps, 25)
        self.assertEqual(result.sets[6].set_number, 1)

        self.assertEqual(result.sets[7].exercise, "Back Extension")
        self.assertEqual(result.sets[7].weight_kg, 0.0)
        self.assertEqual(result.sets[7].reps, 25)
        self.assertEqual(result.sets[7].set_number, 2)

    def test_parse_workout_text_real_tesseract_garmin_quirks(self) -> None:
        noisy_ocr = """
        | ses | Exercises Primary Muscles
        Set Exercise Name Time Rest Reps Weight Volume
        G3) Wide-grip Lat Pull-down 0:36.0 0:33.5 10 59 kg 590 kg
        (s) Bent-over Row with Dumbbell 0:35.8 1:28.2 8 26 kg 208 kg
        (6) Bent-over Row with Dumbbell 0:36.4 131.1 8 30 kg 240 kg
        @) Seated Cable Row 0:28.3 1:31.8 12 59 kg 708 kg
        (10) Butterfly Stretch 0:23:0 1:30.1 10 45 kg 450 kg
        (93) incline Barbell Bench Press 0:29.9 2:36.1 10 50 kg 500 kg
        (17) Hyperextension 0:41.9 0:48.5 25 - “=
        Customize Charts
        """
        result = parse_workout_text(noisy_ocr)
        self.assertEqual(len(result.sets), 7)
        self.assertEqual(result.unreadable_regions, [])
        self.assertEqual(result.sets[0].exercise, "Wide-grip Lat Pull-down")
        self.assertEqual(result.sets[0].weight_kg, 59.0)
        self.assertEqual(result.sets[1].exercise, "Bent-over Row with Dumbbell")
        self.assertEqual(result.sets[1].weight_kg, 26.0)
        self.assertEqual(result.sets[2].exercise, "Bent-over Row with Dumbbell")
        self.assertEqual(result.sets[2].weight_kg, 30.0)
        self.assertEqual(result.sets[2].reps, 8)
        self.assertEqual(result.sets[3].exercise, "Seated Cable Row")
        self.assertEqual(result.sets[3].weight_kg, 59.0)
        self.assertEqual(result.sets[3].reps, 12)
        self.assertEqual(result.sets[4].exercise, "Butterfly Stretch")
        self.assertEqual(result.sets[4].weight_kg, 45.0)
        self.assertEqual(result.sets[5].exercise, "Incline Barbell Bench Press")
        self.assertEqual(result.sets[5].weight_kg, 50.0)
        self.assertEqual(result.sets[6].exercise, "Hyperextension")
        self.assertEqual(result.sets[6].weight_kg, 0.0)
        self.assertEqual(result.sets[6].reps, 25)

    def test_parse_workout_text_full_page_garmin_bodyweight_gear_and_footer(self) -> None:
        full_page_ocr = """
        Primary Muscles  Secondary Muscles  Untargeted Muscles
        Sets  Exercises  Primary Muscles
        Set  Exercise Name  Time  Rest  Reps  Weight  Volume
        (1)  Barbell Bench Press  0:22.9  1:09.8  10  20 kg  200 kg
        (4)  Barbell Bench Press  0:28.9  4:46.8  4  80 kg  320 kg
        (12)  Cable Hammer Curl  0:38.4  1:32.2  12  10 kg  120 kg  Gear
        (14)  Military Press  0:25.9  1:33.8  10  30 kg  300 kg
        (17)  Crunch  0:38.9  1:18.3  15  Bodyweight  Bodyweight
        (18)  Crunch  0:35.9  0:18.9  15  Bodyweight  Bodyweight
        Customize Charts
        Heart Rate
        125 100 87 bpm Avg HR
        Temperature
        27.0 C Avg Temp
        Timing
        41:48 Total Time
        Calories
        64 Resting Calories
        96 Active Calories
        160 Calories
        Workout Details
        180 Total Reps
        18 Total Sets
        5990 kg Volume
        """
        result = parse_workout_text(full_page_ocr)
        self.assertEqual(len(result.sets), 6)
        self.assertEqual(result.unreadable_regions, [])
        self.assertEqual(result.sets[2].exercise, "Cable Hammer Curl")
        self.assertEqual(result.sets[2].weight_kg, 10.0)
        self.assertEqual(result.sets[2].reps, 12)
        self.assertEqual(result.sets[4].exercise, "Crunch")
        self.assertEqual(result.sets[4].weight_kg, 0.0)
        self.assertEqual(result.sets[4].reps, 15)
        self.assertEqual(result.sets[5].exercise, "Crunch")
        self.assertEqual(result.sets[5].weight_kg, 0.0)
        self.assertEqual(result.sets[5].set_number, 2)

    def test_parse_workout_text_strips_circled_set_icon_ocr_artifacts(self) -> None:
        noisy_icons_ocr = """
        Set  Exercise Name  Time  Rest  Reps  Weight  Volume
        ()  Barbell Bench Press  0:22.9  1:09.8  10  20 kg  200 kg
        Q  Barbell Bench Press  0:24.5  2:13.4  10  50 kg  500 kg
        @®  Cable Hammer Curl  0:28.7  1:16.2  12  10 kg  120 kg
        ©®  Suspension Tricep Press  0:25.3  1:38.5  10  59 kg  590 kg
        (@)  Military Press  0:25.9  1:33.8  10  30 kg  300 kg
        (1)  3/4 Squat  0:30.0  1:20.0  8  80 kg  640 kg
        (2)  T-Bar Row  0:28.0  1:15.0  10  45 kg  450 kg
        """
        result = parse_workout_text(noisy_icons_ocr)
        self.assertEqual(len(result.sets), 7)
        self.assertEqual(result.unreadable_regions, [])
        self.assertEqual(
            [s.exercise for s in result.sets],
            [
                "Barbell Bench Press",
                "Barbell Bench Press",
                "Cable Hammer Curl",
                "Suspension Tricep Press",
                "Military Press",
                "3/4 Squat",
                "T-Bar Row",
            ],
        )
        self.assertEqual(result.sets[0].set_number, 1)
        self.assertEqual(result.sets[1].set_number, 2)


if __name__ == "__main__":
    unittest.main()
