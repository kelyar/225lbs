from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class SetEntry(BaseModel):
    """A single extracted strength-training set (weight_kg=0 for bodyweight)."""

    exercise: str
    weight_kg: float = Field(ge=0)
    reps: int = Field(gt=0, le=100)
    set_number: int | None = None


class WorkoutExtraction(BaseModel):
    """Structured workout data extracted from a screenshot."""

    workout_date: date | None = None
    sets: list[SetEntry]
    unreadable_regions: list[str] = Field(default_factory=list)


class WorkoutRecord(WorkoutExtraction):
    """Persisted workout record returned by the API."""

    id: str
    created_at: datetime


class WorkoutListResponse(BaseModel):
    """Paginated list of saved workouts."""

    items: list[WorkoutRecord]
    total: int


class UploadUrlRequest(BaseModel):
    """Request payload for creating an S3 pre-signed PNG or JPEG upload URL."""

    user_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    content_type: Literal["image/jpeg", "image/png"] = "image/jpeg"


class UploadUrlResponse(BaseModel):
    """Pre-signed S3 upload URL and destination object key."""

    upload_url: str
    key: str


class HealthResponse(BaseModel):
    """Service health and runtime mode status."""

    status: str
    extraction_provider: str
    mock_bedrock: bool
    database_backend: str
