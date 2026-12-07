from datetime import date, datetime, timezone
import unittest

from workout_tracker.analytics import (
    build_exercise_history,
    build_suggested_prompts,
    build_training_summary,
    compute_workout_analytics,
    estimate_1rm,
    normalize_exercise_name,
)
from workout_tracker.schemas import SetEntry, WorkoutRecord


def _record(
    workout_id: str,
    workout_date: date | None,
    sets: list[tuple[str, float, int, int | None]],
    created_hour: int = 12,
) -> WorkoutRecord:
    return WorkoutRecord(
        id=workout_id,
        workout_date=workout_date,
        sets=[
            SetEntry(exercise=ex, weight_kg=w, reps=r, set_number=sn)
            for ex, w, r, sn in sets
        ],
        unreadable_regions=[],
        created_at=datetime(2026, 12, 1, created_hour, 0, tzinfo=timezone.utc),
    )


class AnalyticsTests(unittest.TestCase):
    def test_normalization_and_epley_1rm(self) -> None:
        self.assertEqual(normalize_exercise_name("  Bench   Press "), "bench press")
        self.assertIsNone(estimate_1rm(0.0, 12))
        self.assertEqual(estimate_1rm(100.0, 1), 100.0)
        self.assertEqual(estimate_1rm(80.0, 8), 101.33)

    def test_progression_deltas_and_prs(self) -> None:
        s1 = _record(
            "w1",
            date(2026, 11, 20),
            [("Bench Press", 80.0, 8, 1), ("Bench Press", 80.0, 8, 2), ("Pull Up", 0.0, 8, 1)],
        )
        s2 = _record(
            "w2",
            date(2026, 11, 24),
            [("  bench press ", 85.0, 8, 1), ("Bench Press", 85.0, 8, 2), ("Pull Up", 0.0, 10, 1)],
        )

        analytics = compute_workout_analytics(s2, [s1, s2])
        self.assertEqual(analytics.days_since_previous_session, 4)
        self.assertEqual(analytics.trailing_avg_volume_kg, 1280.0)
        self.assertEqual(analytics.volume_vs_trailing_avg_pct, 6.2)
        self.assertEqual(analytics.pr_count, 1)

        bench = analytics.exercises[0]
        self.assertEqual(bench.exercise, "bench press")
        self.assertEqual(bench.top_weight_delta_kg, 5.0)
        self.assertEqual(bench.volume_delta_kg, 80.0)
        self.assertEqual(bench.volume_delta_pct, 6.2)
        self.assertTrue(bench.is_weight_pr)
        self.assertTrue(bench.is_e1rm_pr)
        self.assertTrue(bench.is_volume_pr)
        self.assertEqual(bench.trend, "progressing")

        pullup = analytics.exercises[1]
        self.assertIsNone(pullup.estimated_1rm_kg)
        self.assertFalse(pullup.is_weight_pr)
        self.assertEqual(pullup.trend, "progressing")

    def test_plateau_detection_and_history_tools(self) -> None:
        s1 = _record("w1", date(2026, 11, 1), [("Squat", 100.0, 5, 1)])
        s2 = _record("w2", date(2026, 11, 8), [("Squat", 100.0, 5, 1)])
        s3 = _record("w3", date(2026, 11, 15), [("Squat", 100.0, 5, 1)])
        s4 = _record("w4", date(2026, 11, 22), [("Squat", 80.0, 5, 1)])

        plateau_analytics = compute_workout_analytics(s3, [s1, s2, s3, s4])
        self.assertEqual(plateau_analytics.exercises[0].trend, "plateau")
        self.assertEqual(plateau_analytics.exercises[0].sessions_logged, 3)

        drop_analytics = compute_workout_analytics(s4, [s1, s2, s3, s4])
        self.assertEqual(drop_analytics.exercises[0].trend, "deload_or_drop")

        prompts = build_suggested_prompts(plateau_analytics, ["blurry set 3"])
        self.assertTrue(any("plateau" in p.lower() for p in prompts))
        self.assertTrue(any("unreadable" in p.lower() for p in prompts))

        history = build_exercise_history("squat", [s1, s2, s3, s4], limit=2)
        self.assertEqual(history["sessions_found"], 4)
        self.assertEqual(len(history["sessions"]), 2)
        self.assertEqual(history["sessions"][-1]["top_weight_kg"], 80.0)

        summary = build_training_summary([s1, s2, s3, s4], days=15, reference_date=date(2026, 11, 22))
        self.assertEqual(summary["sessions_count"], 3)
        self.assertEqual(summary["exercises"][0]["max_weight_kg"], 100.0)


if __name__ == "__main__":
    unittest.main()
