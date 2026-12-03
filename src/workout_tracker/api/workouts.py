from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status

from workout_tracker.ai.extraction import ExtractionError, InvalidImageError, extract_workout
from workout_tracker.config import Settings, get_settings
from workout_tracker.db import WorkoutRepository, get_repository
from workout_tracker.schemas import WorkoutListResponse, WorkoutRecord

router = APIRouter(prefix="/workouts", tags=["workouts"])

ALLOWED_CONTENT_TYPES = {"image/png", "image/jpeg", "image/jpg", "application/octet-stream"}


def _repo_dep(app_settings: Settings = Depends(get_settings)) -> WorkoutRepository:
    return get_repository(app_settings)


@router.post("/extract", response_model=WorkoutRecord, status_code=status.HTTP_201_CREATED)
async def extract_and_save_workout(
    file: UploadFile = File(...),
    app_settings: Settings = Depends(get_settings),
    repo: WorkoutRepository = Depends(_repo_dep),
) -> WorkoutRecord:
    """Extract strength-training sets from an uploaded PNG or JPEG screenshot and save them."""
    if file.content_type and file.content_type.lower() not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported content type '{file.content_type}'. Upload a PNG or JPEG image.",
        )

    image_bytes = await file.read(app_settings.max_upload_bytes + 1)
    if len(image_bytes) > app_settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Uploaded file exceeds maximum size of {app_settings.max_upload_bytes} bytes.",
        )

    try:
        extraction = extract_workout(image_bytes, app_settings=app_settings)
    except InvalidImageError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ExtractionError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    return repo.create_workout(extraction)


@router.get("", response_model=WorkoutListResponse)
def list_saved_workouts(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    repo: WorkoutRepository = Depends(_repo_dep),
) -> WorkoutListResponse:
    """List saved workouts ordered from newest to oldest."""
    items, total = repo.list_workouts(limit=limit, offset=offset)
    return WorkoutListResponse(items=items, total=total)


@router.get("/{workout_id}", response_model=WorkoutRecord)
def get_saved_workout(
    workout_id: str,
    repo: WorkoutRepository = Depends(_repo_dep),
) -> WorkoutRecord:
    """Retrieve a single saved workout by ID."""
    record = repo.get_workout(workout_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workout not found.")
    return record


@router.delete("/{workout_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved_workout(
    workout_id: str,
    repo: WorkoutRepository = Depends(_repo_dep),
) -> Response:
    """Delete a saved workout by ID."""
    if not repo.delete_workout(workout_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workout not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
