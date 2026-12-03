from datetime import date

from botocore.exceptions import BotoCoreError, ClientError

from workout_tracker.aws import get_boto3_client
from workout_tracker.config import Settings, get_settings
from workout_tracker.schemas import SetEntry, WorkoutExtraction

JPEG_MAGIC = b"\xff\xd8\xff"


class InvalidImageError(ValueError):
    """Raised when uploaded image bytes are empty or not a valid JPEG."""


class ExtractionError(RuntimeError):
    """Raised when Bedrock fails or returns an invalid extraction payload."""


def validate_jpeg_bytes(image_bytes: bytes) -> None:
    """Ensure the payload is non-empty and starts with a JPEG header."""
    if not image_bytes:
        raise InvalidImageError("Uploaded image is empty.")
    if not image_bytes.startswith(JPEG_MAGIC):
        raise InvalidImageError("Uploaded file must be a valid JPEG image.")


def _mock_extract_workout() -> WorkoutExtraction:
    return WorkoutExtraction(
        workout_date=date.today(),
        sets=[
            SetEntry(exercise="Bench Press", weight_kg=80.0, reps=8, set_number=1),
            SetEntry(exercise="Bench Press", weight_kg=80.0, reps=8, set_number=2),
            SetEntry(exercise="Barbell Squat", weight_kg=100.0, reps=5, set_number=1),
        ],
        unreadable_regions=[],
    )


def extract_workout(
    image_bytes: bytes,
    app_settings: Settings | None = None,
) -> WorkoutExtraction:
    """Extract structured workout sets from a JPEG screenshot via Bedrock or mock mode."""
    validate_jpeg_bytes(image_bytes)
    active_settings = app_settings or get_settings()

    if active_settings.mock_bedrock:
        return _mock_extract_workout()

    bedrock = get_boto3_client("bedrock-runtime", active_settings)
    try:
        resp = bedrock.converse(
            modelId=active_settings.vision_model_id,
            system=[
                {
                    "text": (
                        "Extract strength-training sets from workout app screenshots. "
                        "Never guess unreadable values; list them in unreadable_regions."
                    )
                }
            ],
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"image": {"format": "jpeg", "source": {"bytes": image_bytes}}},
                        {"text": "Extract every set you can read."},
                    ],
                }
            ],
            toolConfig={
                "tools": [
                    {
                        "toolSpec": {
                            "name": "record_workout",
                            "description": "Record the sets found in the screenshot.",
                            "inputSchema": {"json": WorkoutExtraction.model_json_schema()},
                        }
                    }
                ],
                "toolChoice": {"tool": {"name": "record_workout"}},
            },
            inferenceConfig={"maxTokens": 1500, "temperature": 0},
        )
    except (BotoCoreError, ClientError) as exc:
        raise ExtractionError(f"Bedrock invocation failed: {exc}") from exc

    blocks = resp.get("output", {}).get("message", {}).get("content", [])
    tool_input = next((b["toolUse"]["input"] for b in blocks if "toolUse" in b), None)
    if tool_input is None:
        raise ExtractionError("Bedrock response did not include a record_workout toolUse block.")

    return WorkoutExtraction.model_validate(tool_input)
