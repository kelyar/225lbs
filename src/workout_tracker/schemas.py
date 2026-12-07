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


ExerciseTrend = Literal[
    "progressing",
    "maintaining",
    "plateau",
    "deload_or_drop",
    "first_session",
]


class ExerciseAnalytics(BaseModel):
    """Progression metrics for a single exercise within a workout."""

    exercise: str
    normalized_name: str
    sets_count: int
    total_reps: int
    volume_kg: float
    top_weight_kg: float
    estimated_1rm_kg: float | None = None
    previous_session_date: date | None = None
    previous_top_weight_kg: float | None = None
    previous_volume_kg: float | None = None
    previous_estimated_1rm_kg: float | None = None
    top_weight_delta_kg: float | None = None
    volume_delta_kg: float | None = None
    volume_delta_pct: float | None = None
    e1rm_delta_kg: float | None = None
    reps_at_same_load_delta: int | None = None
    is_weight_pr: bool = False
    is_e1rm_pr: bool = False
    is_volume_pr: bool = False
    sessions_logged: int = 1
    trend: ExerciseTrend = "first_session"


class WorkoutAnalytics(BaseModel):
    """Session-level and per-exercise dynamics comparing a workout to prior history."""

    workout_id: str
    workout_date: date | None = None
    total_volume_kg: float
    total_sets: int
    total_reps: int
    top_weight_kg: float
    previous_session_date: date | None = None
    days_since_previous_session: int | None = None
    trailing_avg_volume_kg: float | None = None
    volume_vs_trailing_avg_pct: float | None = None
    pr_count: int = 0
    exercises: list[ExerciseAnalytics] = Field(default_factory=list)


ChatRole = Literal["user", "assistant"]


class ChatMessage(BaseModel):
    """A single persisted chat message linked to a workout."""

    id: str
    workout_id: str
    role: ChatRole
    content: str
    created_at: datetime


class ChatHistoryResponse(BaseModel):
    """Workout chat thread along with analytics and suggested starter prompts."""

    workout_id: str
    analytics: WorkoutAnalytics
    suggested_prompts: list[str]
    messages: list[ChatMessage]


class ChatSendRequest(BaseModel):
    """Incoming user message for the post-workout AI progression coach."""

    message: str = Field(min_length=1, max_length=2000)


class ChatSendResponse(BaseModel):
    """Persisted user and assistant messages returned after a chat turn."""

    user_message: ChatMessage
    assistant_message: ChatMessage
