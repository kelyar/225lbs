from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from workout_tracker.schemas import (
    ExerciseAnalytics,
    ExerciseTrend,
    SetEntry,
    WorkoutAnalytics,
    WorkoutRecord,
)


def normalize_exercise_name(name: str) -> str:
    """Normalize exercise names for consistent cross-session matching."""
    return " ".join(name.strip().lower().split())


def estimate_1rm(weight_kg: float, reps: int) -> float | None:
    """Estimate 1-rep max via the Epley formula for weighted sets."""
    if weight_kg <= 0:
        return None
    if reps <= 1:
        return round(weight_kg, 2)
    return round(weight_kg * (1.0 + reps / 30.0), 2)


def effective_session_date(record: WorkoutRecord) -> date:
    """Return workout_date when present, otherwise the creation date."""
    return record.workout_date or record.created_at.date()


def _session_sort_key(record: WorkoutRecord) -> tuple[date, str, str]:
    return (effective_session_date(record), record.created_at.isoformat(), record.id)


def _summarize_sets(sets: list[SetEntry]) -> dict[str, Any]:
    total_reps = sum(s.reps for s in sets)
    volume_kg = round(sum(s.weight_kg * s.reps for s in sets), 2)
    top_weight_kg = round(max((s.weight_kg for s in sets), default=0.0), 2)
    e1rms = [val for s in sets if (val := estimate_1rm(s.weight_kg, s.reps)) is not None]
    best_e1rm = round(max(e1rms), 2) if e1rms else None
    reps_at_top = sum(s.reps for s in sets if round(s.weight_kg, 2) == top_weight_kg)
    return {
        "sets_count": len(sets),
        "total_reps": total_reps,
        "volume_kg": volume_kg,
        "top_weight_kg": top_weight_kg,
        "estimated_1rm_kg": best_e1rm,
        "reps_at_top": reps_at_top,
    }


def _classify_trend(history_metrics: list[dict[str, Any]]) -> ExerciseTrend:
    """Classify trajectory from chronological per-session exercise summaries (oldest -> newest)."""
    if len(history_metrics) <= 1:
        return "first_session"

    # Use estimated 1RM for weighted lifts, or total reps for bodyweight exercises.
    series = [
        m["estimated_1rm_kg"] if m["estimated_1rm_kg"] is not None else float(m["total_reps"])
        for m in history_metrics[-4:]
    ]
    prev = series[-2]
    curr = series[-1]

    if prev > 0:
        step_change = (curr - prev) / prev
        if step_change >= 0.015:
            return "progressing"
        if step_change <= -0.05:
            return "deload_or_drop"

    if len(series) >= 3:
        first = series[0]
        span = max(series) - min(series)
        baseline = max(series)
        if baseline > 0 and (span / baseline) <= 0.025:
            return "plateau"
        if first > 0 and ((curr - first) / first) >= 0.02:
            return "progressing"

    return "maintaining"


def compute_workout_analytics(
    target: WorkoutRecord,
    all_workouts: list[WorkoutRecord],
) -> WorkoutAnalytics:
    """Compute session totals and cross-session exercise dynamics for a workout."""
    ordered = sorted(all_workouts, key=_session_sort_key)
    target_key = _session_sort_key(target)

    # Only compare against sessions strictly before the target in chronological order.
    prior_workouts = [w for w in ordered if w.id != target.id and _session_sort_key(w) <= target_key]

    target_summary = _summarize_sets(target.sets)
    target_date = effective_session_date(target)

    previous_session_date: date | None = None
    days_since_previous: int | None = None
    trailing_avg_volume: float | None = None
    volume_vs_trailing_pct: float | None = None

    if prior_workouts:
        prev_session = prior_workouts[-1]
        previous_session_date = effective_session_date(prev_session)
        days_since_previous = (target_date - previous_session_date).days

        trailing = prior_workouts[-4:]
        trailing_volumes = [_summarize_sets(w.sets)["volume_kg"] for w in trailing]
        avg_vol = sum(trailing_volumes) / len(trailing_volumes)
        trailing_avg_volume = round(avg_vol, 2)
        if avg_vol > 0:
            volume_vs_trailing_pct = round(
                ((target_summary["volume_kg"] - avg_vol) / avg_vol) * 100.0, 1
            )

    # Group sets in target workout by normalized exercise name, preserving display order.
    target_groups: dict[str, list[SetEntry]] = {}
    display_names: dict[str, str] = {}
    for entry in target.sets:
        norm = normalize_exercise_name(entry.exercise)
        display_names.setdefault(norm, entry.exercise.strip())
        target_groups.setdefault(norm, []).append(entry)

    # Index prior exercise sessions chronologically.
    prior_by_exercise: dict[str, list[tuple[date, dict[str, Any]]]] = defaultdict(list)
    for w in prior_workouts:
        w_date = effective_session_date(w)
        grouped_prior: dict[str, list[SetEntry]] = defaultdict(list)
        for s in w.sets:
            grouped_prior[normalize_exercise_name(s.exercise)].append(s)
        for norm, sets in grouped_prior.items():
            prior_by_exercise[norm].append((w_date, _summarize_sets(sets)))

    exercise_items: list[ExerciseAnalytics] = []
    pr_count = 0

    for norm, sets in target_groups.items():
        curr = _summarize_sets(sets)
        prior_list = prior_by_exercise.get(norm, [])
        history_metrics = [m for _, m in prior_list] + [curr]
        trend = _classify_trend(history_metrics)

        prev_date: date | None = None
        prev_top_weight: float | None = None
        prev_volume: float | None = None
        prev_e1rm: float | None = None
        top_weight_delta: float | None = None
        volume_delta: float | None = None
        volume_delta_pct: float | None = None
        e1rm_delta: float | None = None
        reps_at_same_load_delta: int | None = None
        is_weight_pr = False
        is_e1rm_pr = False
        is_volume_pr = False

        if prior_list:
            prev_date, prev = prior_list[-1]
            prev_top_weight = prev["top_weight_kg"]
            prev_volume = prev["volume_kg"]
            prev_e1rm = prev["estimated_1rm_kg"]

            top_weight_delta = round(curr["top_weight_kg"] - prev_top_weight, 2)
            volume_delta = round(curr["volume_kg"] - prev_volume, 2)
            if prev_volume > 0:
                volume_delta_pct = round((volume_delta / prev_volume) * 100.0, 1)

            if curr["estimated_1rm_kg"] is not None and prev_e1rm is not None:
                e1rm_delta = round(curr["estimated_1rm_kg"] - prev_e1rm, 2)

            if curr["top_weight_kg"] > 0 and curr["top_weight_kg"] == prev_top_weight:
                reps_at_same_load_delta = curr["reps_at_top"] - prev["reps_at_top"]

            best_prev_weight = max(m["top_weight_kg"] for _, m in prior_list)
            best_prev_volume = max(m["volume_kg"] for _, m in prior_list)
            prev_e1rms = [
                m["estimated_1rm_kg"] for _, m in prior_list if m["estimated_1rm_kg"] is not None
            ]

            is_weight_pr = curr["top_weight_kg"] > 0 and curr["top_weight_kg"] > best_prev_weight
            is_volume_pr = curr["volume_kg"] > 0 and curr["volume_kg"] > best_prev_volume
            if curr["estimated_1rm_kg"] is not None and prev_e1rms:
                is_e1rm_pr = curr["estimated_1rm_kg"] > max(prev_e1rms)

            if is_weight_pr or is_e1rm_pr or is_volume_pr:
                pr_count += 1

        exercise_items.append(
            ExerciseAnalytics(
                exercise=display_names[norm],
                normalized_name=norm,
                sets_count=curr["sets_count"],
                total_reps=curr["total_reps"],
                volume_kg=curr["volume_kg"],
                top_weight_kg=curr["top_weight_kg"],
                estimated_1rm_kg=curr["estimated_1rm_kg"],
                previous_session_date=prev_date,
                previous_top_weight_kg=prev_top_weight,
                previous_volume_kg=prev_volume,
                previous_estimated_1rm_kg=prev_e1rm,
                top_weight_delta_kg=top_weight_delta,
                volume_delta_kg=volume_delta,
                volume_delta_pct=volume_delta_pct,
                e1rm_delta_kg=e1rm_delta,
                reps_at_same_load_delta=reps_at_same_load_delta,
                is_weight_pr=is_weight_pr,
                is_e1rm_pr=is_e1rm_pr,
                is_volume_pr=is_volume_pr,
                sessions_logged=len(prior_list) + 1,
                trend=trend,
            )
        )

    return WorkoutAnalytics(
        workout_id=target.id,
        workout_date=target.workout_date,
        total_volume_kg=target_summary["volume_kg"],
        total_sets=target_summary["sets_count"],
        total_reps=target_summary["total_reps"],
        top_weight_kg=target_summary["top_weight_kg"],
        previous_session_date=previous_session_date,
        days_since_previous_session=days_since_previous,
        trailing_avg_volume_kg=trailing_avg_volume,
        volume_vs_trailing_avg_pct=volume_vs_trailing_pct,
        pr_count=pr_count,
        exercises=exercise_items,
    )


def build_exercise_history(
    exercise_name: str,
    all_workouts: list[WorkoutRecord],
    limit: int = 10,
) -> dict[str, Any]:
    """Return chronological session history for an exercise (for AI tool use)."""
    norm_query = normalize_exercise_name(exercise_name)
    ordered = sorted(all_workouts, key=_session_sort_key)

    sessions: list[dict[str, Any]] = []
    for w in ordered:
        matched = [s for s in w.sets if normalize_exercise_name(s.exercise) == norm_query]
        if not matched:
            continue
        summary = _summarize_sets(matched)
        sessions.append(
            {
                "workout_id": w.id,
                "date": effective_session_date(w).isoformat(),
                "sets": [
                    {"weight_kg": s.weight_kg, "reps": s.reps, "set_number": s.set_number}
                    for s in matched
                ],
                "top_weight_kg": summary["top_weight_kg"],
                "volume_kg": summary["volume_kg"],
                "estimated_1rm_kg": summary["estimated_1rm_kg"],
            }
        )

    recent = sessions[-max(1, min(limit, 50)) :]
    return {
        "exercise": exercise_name,
        "sessions_found": len(sessions),
        "sessions": recent,
    }


def build_training_summary(
    all_workouts: list[WorkoutRecord],
    days: int = 30,
    reference_date: date | None = None,
) -> dict[str, Any]:
    """Summarize overall training frequency, volume, and top lifts over a date window."""
    ref = reference_date or date.today()
    cutoff = ref - timedelta(days=max(1, days))
    ordered = sorted(all_workouts, key=_session_sort_key)
    windowed = [w for w in ordered if effective_session_date(w) >= cutoff]

    exercise_best: dict[str, dict[str, Any]] = {}
    total_volume = 0.0
    total_sets = 0

    for w in windowed:
        for s in w.sets:
            total_volume += s.weight_kg * s.reps
            total_sets += 1
            norm = normalize_exercise_name(s.exercise)
            e1rm = estimate_1rm(s.weight_kg, s.reps)
            rec = exercise_best.setdefault(
                norm,
                {
                    "exercise": s.exercise.strip(),
                    "max_weight_kg": 0.0,
                    "best_e1rm_kg": None,
                    "sets": 0,
                },
            )
            rec["sets"] += 1
            if s.weight_kg > rec["max_weight_kg"]:
                rec["max_weight_kg"] = round(s.weight_kg, 2)
            if e1rm is not None and (rec["best_e1rm_kg"] is None or e1rm > rec["best_e1rm_kg"]):
                rec["best_e1rm_kg"] = e1rm

    return {
        "window_days": days,
        "sessions_count": len(windowed),
        "total_sets": total_sets,
        "total_volume_kg": round(total_volume, 2),
        "exercises": list(exercise_best.values()),
    }


def build_suggested_prompts(
    analytics: WorkoutAnalytics,
    unreadable_regions: list[str] | None = None,
) -> list[str]:
    """Generate context-aware starter questions tailored to the parsed workout."""
    prompts: list[str] = ["Analyze today's progression and overall load."]

    if analytics.exercises:
        primary = analytics.exercises[0]
        prompts.append(f"What weights and reps should I target next for {primary.exercise}?")

    plateau_or_drop = next(
        (ex for ex in analytics.exercises if ex.trend in {"plateau", "deload_or_drop"}),
        None,
    )
    if plateau_or_drop:
        if plateau_or_drop.trend == "plateau":
            prompts.append(f"How can I break my plateau on {plateau_or_drop.exercise}?")
        else:
            prompts.append(
                f"Why did {plateau_or_drop.exercise} dip compared to my last session, and how should I adjust?"
            )
    elif analytics.pr_count > 0:
        prompts.append("How should I manage fatigue after hitting today's PRs?")
    else:
        prompts.append("Compare this session's volume to my recent workouts.")

    if unreadable_regions:
        prompts.append("How do the unreadable screenshot regions affect this analysis?")

    return prompts[:4]
