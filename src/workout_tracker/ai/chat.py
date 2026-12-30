import json
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from workout_tracker.ai.guard import (
    OFF_TOPIC_REPLY,
    TopicGuardError,
    check_sports_fitness_topic,
)
from workout_tracker.analytics import (
    build_exercise_history,
    build_training_summary,
    effective_session_date,
)
from workout_tracker.aws import get_boto3_client
from workout_tracker.config import Settings, get_settings
from workout_tracker.schemas import ChatMessage, WorkoutAnalytics, WorkoutRecord

MAX_TOOL_ROUNDS = 3

CHAT_TOOL_CONFIG: dict[str, Any] = {
    "tools": [
        {
            "toolSpec": {
                "name": "get_exercise_history",
                "description": (
                    "Fetch chronological session history, sets, top weight, volume, and "
                    "estimated 1RM for a specific exercise."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "exercise_name": {
                                "type": "string",
                                "description": "Exercise name to inspect, e.g. 'Bench Press'.",
                            },
                            "limit": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 50,
                                "default": 10,
                            },
                        },
                        "required": ["exercise_name"],
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "list_recent_sessions",
                "description": "List recent workout sessions with dates, exercises, and volume.",
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "limit": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 30,
                                "default": 10,
                            }
                        },
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "get_training_summary",
                "description": (
                    "Summarize training frequency, total volume, and best lifts over a recent "
                    "number of days."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "days": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 365,
                                "default": 30,
                            }
                        },
                    }
                },
            }
        },
    ]
}


class ChatError(RuntimeError):
    """Raised when the AI chat provider fails or returns an invalid response."""


def _build_system_prompt(workout: WorkoutRecord, analytics: WorkoutAnalytics) -> str:
    workout_json = json.dumps(workout.model_dump(mode="json"), indent=2)
    analytics_json = json.dumps(analytics.model_dump(mode="json"), indent=2)
    return (
        "You are 100KG Coach, a concise, evidence-based strength-training assistant.\n"
        "You are discussing a workout session that was just parsed and saved.\n\n"
        "Rules:\n"
        "1. Only cite numbers present in the parsed workout, computed analytics, or tool outputs. "
        "Never invent weights, reps, dates, or PRs.\n"
        "2. If unreadable_regions is non-empty, note which parts of the screenshot were unclear "
        "and avoid assuming missing data.\n"
        "3. Use the read-only history tools when the user asks about longer-term trends, past PRs, "
        "or exercises not fully shown in the single-session comparison.\n"
        "4. Give practical, specific next-session load/rep recommendations (e.g., +2.5 kg or "
        "+1 rep) grounded in the user's progression trajectory.\n\n"
        f"Parsed Workout:\n{workout_json}\n\n"
        f"Computed Progression Analytics:\n{analytics_json}"
    )


def _format_bedrock_messages(
    history: list[ChatMessage],
    user_message: str,
    max_history: int,
) -> list[dict[str, Any]]:
    trimmed = history[-max_history:] if max_history > 0 else []
    raw_turns: list[tuple[str, str]] = [(m.role, m.content) for m in trimmed]
    raw_turns.append(("user", user_message))

    # Bedrock Converse requires starting with 'user' and alternating roles.
    formatted: list[dict[str, Any]] = []
    for role, text in raw_turns:
        if not formatted and role != "user":
            formatted.append(
                {"role": "user", "content": [{"text": "Summarize my workout and progression."}]}
            )
        if formatted and formatted[-1]["role"] == role:
            formatted[-1]["content"][0]["text"] += f"\n\n{text}"
        else:
            formatted.append({"role": role, "content": [{"text": text}]})
    return formatted


def _execute_tool(
    name: str,
    tool_input: dict[str, Any],
    all_workouts: list[WorkoutRecord],
    reference_workout: WorkoutRecord,
) -> dict[str, Any]:
    if name == "get_exercise_history":
        exercise_name = str(tool_input.get("exercise_name", "")).strip()
        if not exercise_name:
            return {"error": "exercise_name is required"}
        limit = int(tool_input.get("limit", 10))
        return build_exercise_history(exercise_name, all_workouts, limit=limit)

    if name == "list_recent_sessions":
        limit = max(1, min(int(tool_input.get("limit", 10)), 30))
        ordered = sorted(
            all_workouts,
            key=lambda w: (effective_session_date(w), w.created_at),
            reverse=True,
        )[:limit]
        return {
            "sessions": [
                {
                    "workout_id": w.id,
                    "date": effective_session_date(w).isoformat(),
                    "exercises": list(dict.fromkeys(s.exercise for s in w.sets)),
                    "sets_count": len(w.sets),
                    "total_volume_kg": round(sum(s.weight_kg * s.reps for s in w.sets), 2),
                }
                for w in ordered
            ]
        }

    if name == "get_training_summary":
        days = int(tool_input.get("days", 30))
        return build_training_summary(
            all_workouts,
            days=days,
            reference_date=effective_session_date(reference_workout),
        )

    return {"error": f"Unknown tool: {name}"}


def _extract_text(blocks: list[dict[str, Any]]) -> str:
    parts = [b["text"].strip() for b in blocks if isinstance(b.get("text"), str) and b["text"].strip()]
    return "\n\n".join(parts)


AUTO_SUMMARY_PROMPT = (
    "Give a concise, encouraging post-workout summary right after parsing. "
    "Start with a short motivating opening line (for example celebrating PRs or solid progress). "
    "Highlight total volume, any PRs or progression deltas vs. previous sessions, key e1RM or "
    "exercise trends, and 1-2 specific targets for the next session."
)


def _mock_coach_opening(analytics: WorkoutAnalytics) -> str:
    if analytics.pr_count > 0:
        pr_word = "a new PR" if analytics.pr_count == 1 else f"{analytics.pr_count} new PRs"
        return f"Good job! You hit {pr_word} today."
    if any(ex.trend == "progressing" for ex in analytics.exercises):
        return "Good job! Solid load progression today."
    if any(ex.trend == "deload_or_drop" for ex in analytics.exercises):
        return "Session logged — looks like a lighter day compared to your last workout."
    return "Good job logging today's session!"


def _mock_coach_reply(
    workout: WorkoutRecord,
    analytics: WorkoutAnalytics,
    user_message: str,
    *,
    is_auto_summary: bool = False,
) -> str:
    lines: list[str] = []
    if is_auto_summary:
        lines.append(_mock_coach_opening(analytics))

    date_label = workout.workout_date.isoformat() if workout.workout_date else "this session"
    lines.append(
        f"Session snapshot ({date_label}): {analytics.total_sets} sets, "
        f"{analytics.total_reps} total reps, and {analytics.total_volume_kg:g} kg total volume."
    )

    if analytics.volume_vs_trailing_avg_pct is not None:
        sign = "+" if analytics.volume_vs_trailing_avg_pct >= 0 else ""
        lines.append(
            f"Volume is {sign}{analytics.volume_vs_trailing_avg_pct:.1f}% vs. your trailing average "
            f"({analytics.trailing_avg_volume_kg:g} kg)."
        )

    if analytics.pr_count > 0:
        pr_names = [
            ex.exercise
            for ex in analytics.exercises
            if ex.is_weight_pr or ex.is_e1rm_pr or ex.is_volume_pr
        ]
        lines.append(f"New PR(s) detected on: {', '.join(pr_names)}.")

    for ex in analytics.exercises:
        e1rm_note = f" · est. 1RM {ex.estimated_1rm_kg:g} kg" if ex.estimated_1rm_kg else ""
        if ex.trend == "first_session":
            lines.append(
                f"- {ex.exercise}: baseline logged ({ex.top_weight_kg:g} kg top load{e1rm_note})."
            )
            continue

        delta_bits: list[str] = []
        if ex.top_weight_delta_kg is not None:
            sign = "+" if ex.top_weight_delta_kg >= 0 else ""
            delta_bits.append(f"{sign}{ex.top_weight_delta_kg:g} kg top load")
        if ex.volume_delta_pct is not None:
            sign = "+" if ex.volume_delta_pct >= 0 else ""
            delta_bits.append(f"{sign}{ex.volume_delta_pct:.1f}% volume")
        delta_text = ", ".join(delta_bits) if delta_bits else "steady vs. last session"
        lines.append(f"- {ex.exercise} [{ex.trend}]: {delta_text}{e1rm_note}.")

    lower_q = user_message.lower()
    if "target" in lower_q or "next" in lower_q or "weight" in lower_q:
        if analytics.exercises:
            ex = analytics.exercises[0]
            if ex.top_weight_kg > 0:
                next_kg = round(ex.top_weight_kg + 2.5, 1)
                lines.append(
                    f"Next-session suggestion for {ex.exercise}: keep current reps at "
                    f"{ex.top_weight_kg:g} kg if RPE was high, or step up to {next_kg:g} kg."
                )
    elif workout.unreadable_regions:
        lines.append(
            "Note: some screenshot regions were unreadable "
            f"({'; '.join(workout.unreadable_regions)}), so verify any missing sets before pushing load."
        )

    return "\n".join(lines)


def generate_coach_reply(
    workout: WorkoutRecord,
    analytics: WorkoutAnalytics,
    history: list[ChatMessage],
    user_message: str,
    all_workouts: list[WorkoutRecord],
    app_settings: Settings | None = None,
    *,
    is_auto_summary: bool = False,
) -> str:
    """Generate a grounded coaching reply using Bedrock Converse or mock mode."""
    active_settings = app_settings or get_settings()

    if not is_auto_summary and active_settings.chat_topic_guard_enabled:
        try:
            guard_result = check_sports_fitness_topic(
                user_message,
                exercise_names=[s.exercise for s in workout.sets],
                recent_history=history,
                app_settings=active_settings,
            )
        except TopicGuardError as exc:
            raise ChatError(str(exc)) from exc

        if not guard_result.is_sports_or_fitness:
            return OFF_TOPIC_REPLY

    if active_settings.mock_bedrock or active_settings.extraction_provider == "mock":
        return _mock_coach_reply(
            workout,
            analytics,
            user_message,
            is_auto_summary=is_auto_summary,
        )

    model_id = active_settings.chat_model_id or active_settings.vision_model_id
    bedrock = get_boto3_client("bedrock-runtime", active_settings)
    system_prompt = _build_system_prompt(workout, analytics)
    messages = _format_bedrock_messages(
        history,
        user_message,
        active_settings.chat_max_history_messages,
    )

    for _ in range(MAX_TOOL_ROUNDS + 1):
        try:
            resp = bedrock.converse(
                modelId=model_id,
                system=[{"text": system_prompt}],
                messages=messages,
                toolConfig=CHAT_TOOL_CONFIG,
                inferenceConfig={"maxTokens": 1200, "temperature": 0.2},
            )
        except (BotoCoreError, ClientError) as exc:
            raise ChatError(f"Bedrock chat invocation failed: {exc}") from exc

        output_msg = resp.get("output", {}).get("message", {})
        blocks = output_msg.get("content", [])
        tool_uses = [b["toolUse"] for b in blocks if "toolUse" in b]

        if not tool_uses or resp.get("stopReason") != "tool_use":
            reply_text = _extract_text(blocks)
            if not reply_text:
                raise ChatError("Bedrock chat response did not include any text content.")
            return reply_text

        messages.append({"role": "assistant", "content": blocks})
        tool_results: list[dict[str, Any]] = []
        for call in tool_uses:
            result = _execute_tool(
                call.get("name", ""),
                call.get("input", {}) or {},
                all_workouts=all_workouts,
                reference_workout=workout,
            )
            tool_results.append(
                {
                    "toolResult": {
                        "toolUseId": call["toolUseId"],
                        "content": [{"json": result}],
                    }
                }
            )
        messages.append({"role": "user", "content": tool_results})

    raise ChatError("Bedrock chat exceeded maximum tool-use rounds without a final response.")


def generate_coach_summary(
    workout: WorkoutRecord,
    analytics: WorkoutAnalytics,
    all_workouts: list[WorkoutRecord],
    app_settings: Settings | None = None,
) -> str:
    """Generate an automatic encouraging post-workout summary right after parsing."""
    return generate_coach_reply(
        workout=workout,
        analytics=analytics,
        history=[],
        user_message=AUTO_SUMMARY_PROMPT,
        all_workouts=all_workouts,
        app_settings=app_settings,
        is_auto_summary=True,
    )
