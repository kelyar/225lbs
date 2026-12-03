from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, status

from workout_tracker.aws import get_boto3_client
from workout_tracker.config import Settings, get_settings
from workout_tracker.schemas import UploadUrlRequest, UploadUrlResponse

router = APIRouter(prefix="/uploads", tags=["uploads"])


class UploadConfigurationError(RuntimeError):
    """Raised when S3 upload settings are incomplete."""


CONTENT_TYPE_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
}


def create_upload_url(
    user_id: str,
    content_type: str = "image/jpeg",
    app_settings: Settings | None = None,
) -> dict[str, str]:
    """Generate a pre-signed S3 PUT URL for direct PNG or JPEG screenshot uploads."""
    active_settings = app_settings or get_settings()
    if not active_settings.s3_bucket:
        raise UploadConfigurationError("S3_BUCKET is not configured.")

    ext = CONTENT_TYPE_EXTENSIONS.get(content_type, "jpg")
    s3 = get_boto3_client("s3", active_settings)
    key = f"screenshots/{user_id}/{uuid4()}.{ext}"
    url = s3.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": active_settings.s3_bucket,
            "Key": key,
            "ContentType": content_type,
        },
        ExpiresIn=300,
    )
    return {"upload_url": url, "key": key}


@router.post("/presigned-url", response_model=UploadUrlResponse)
def request_presigned_upload_url(
    payload: UploadUrlRequest,
    app_settings: Settings = Depends(get_settings),
) -> UploadUrlResponse:
    """Issue a short-lived S3 pre-signed URL for a PNG or JPEG upload."""
    try:
        result = create_upload_url(
            payload.user_id,
            content_type=payload.content_type,
            app_settings=app_settings,
        )
    except UploadConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to generate S3 pre-signed URL: {exc}",
        ) from exc
    return UploadUrlResponse(**result)
