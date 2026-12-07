from fastapi import APIRouter, Depends, HTTPException, Response, status

from workout_tracker.ai.chat import ChatError, generate_coach_reply
from workout_tracker.analytics import build_suggested_prompts, compute_workout_analytics
from workout_tracker.config import Settings, get_settings
from workout_tracker.db import WorkoutRepository, get_repository
from workout_tracker.schemas import (
    ChatHistoryResponse,
    ChatSendRequest,
    ChatSendResponse,
    WorkoutAnalytics,
    WorkoutRecord,
)

router = APIRouter(prefix="/workouts", tags=["chat"])


def _repo_dep(app_settings: Settings = Depends(get_settings)) -> WorkoutRepository:
    return get_repository(app_settings)


def _require_workout_and_history(
    workout_id: str,
    repo: WorkoutRepository,
) -> tuple[WorkoutRecord, list[WorkoutRecord]]:
    workout = repo.get_workout(workout_id)
    if workout is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workout not found.")
    all_workouts, _ = repo.list_workouts(limit=200, offset=0)
    return workout, all_workouts


@router.get("/{workout_id}/analytics", response_model=WorkoutAnalytics)
def get_workout_analytics(
    workout_id: str,
    repo: WorkoutRepository = Depends(_repo_dep),
) -> WorkoutAnalytics:
    """Compute exercise dynamics and load progression for a saved workout."""
    workout, all_workouts = _require_workout_and_history(workout_id, repo)
    return compute_workout_analytics(workout, all_workouts)


@router.get("/{workout_id}/chat", response_model=ChatHistoryResponse)
def get_workout_chat(
    workout_id: str,
    repo: WorkoutRepository = Depends(_repo_dep),
) -> ChatHistoryResponse:
    """Return analytics, suggested prompts, and persisted chat messages for a workout."""
    workout, all_workouts = _require_workout_and_history(workout_id, repo)
    analytics = compute_workout_analytics(workout, all_workouts)
    suggested_prompts = build_suggested_prompts(analytics, workout.unreadable_regions)
    messages = repo.list_chat_messages(workout_id)
    return ChatHistoryResponse(
        workout_id=workout_id,
        analytics=analytics,
        suggested_prompts=suggested_prompts,
        messages=messages,
    )


@router.post("/{workout_id}/chat", response_model=ChatSendResponse)
def send_workout_chat_message(
    workout_id: str,
    payload: ChatSendRequest,
    app_settings: Settings = Depends(get_settings),
    repo: WorkoutRepository = Depends(_repo_dep),
) -> ChatSendResponse:
    """Send a question to the AI progression coach about a parsed workout."""
    cleaned = payload.message.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message cannot be empty.",
        )

    workout, all_workouts = _require_workout_and_history(workout_id, repo)
    analytics = compute_workout_analytics(workout, all_workouts)
    history = repo.list_chat_messages(workout_id)

    try:
        reply_text = generate_coach_reply(
            workout=workout,
            analytics=analytics,
            history=history,
            user_message=cleaned,
            all_workouts=all_workouts,
            app_settings=app_settings,
        )
    except ChatError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    user_msg = repo.add_chat_message(workout_id, "user", cleaned)
    assistant_msg = repo.add_chat_message(workout_id, "assistant", reply_text)
    return ChatSendResponse(user_message=user_msg, assistant_message=assistant_msg)


@router.delete("/{workout_id}/chat", status_code=status.HTTP_204_NO_CONTENT)
def clear_workout_chat(
    workout_id: str,
    repo: WorkoutRepository = Depends(_repo_dep),
) -> Response:
    """Clear all saved chat messages for a workout."""
    if repo.get_workout(workout_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workout not found.")
    repo.clear_chat_messages(workout_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
