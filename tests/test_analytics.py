"""Unit tests for deterministic sports analytics."""

from garmin_coach.analytics import (
    aerobic_efficiency,
    analyze_laps,
    format_duration,
    format_pace,
    is_minor_activity,
    pct_delta,
)


def test_is_minor_marks_short_soft_activities() -> None:
    assert is_minor_activity("Yoga", 5 * 60, 0, 95) is True
    assert is_minor_activity("Walk", 15 * 60, 1200, 102) is True
    assert is_minor_activity("Stretching", 10 * 60, 0, None) is True
    assert is_minor_activity("Yoga", 30 * 60, 0, 100) is False


def test_is_minor_preserves_short_all_out_track_efforts() -> None:
    # 1500m in 4m30s at high HR must stay major
    assert is_minor_activity("Run", 270, 1500, 184) is False
    # 1000m in 3m10s even without HR monitor must stay major (>= 800m)
    assert is_minor_activity("Run", 190, 1000, None) is False
    # Short intense HIIT with high HR (>= 145 bpm) must stay major
    assert is_minor_activity("Workout", 420, 0, 162) is False
    # Short light warm-up / stroll with low distance and low HR is minor
    assert is_minor_activity("Run", 300, 450, 118) is True
    assert is_minor_activity("Workout", 360, 0, None) is True


def test_formatting_and_efficiency() -> None:
    assert format_pace(3.333333, "Run") == "5:00 /km"
    assert format_pace(8.333333, "Ride") == "30.0 km/h"
    assert format_pace(1.0, "Swim") == "1:40 /100m"
    assert format_pace(0, "Run") is None

    assert format_duration(3665) == "1h 01m 05s"
    assert format_duration(275) == "4m 35s"

    assert aerobic_efficiency(3.5, 140) == 1.5
    assert pct_delta(110, 100) == 10.0
    assert pct_delta(10, 0) is None


def test_analyze_laps_negative_split_and_cardiac_drift() -> None:
    laps = [
        {"distance_m": 1000, "moving_time_s": 300, "average_heartrate": 145},
        {"distance_m": 1000, "moving_time_s": 300, "average_heartrate": 147},
        {"distance_m": 1000, "moving_time_s": 280, "average_heartrate": 158},
        {"distance_m": 1000, "moving_time_s": 280, "average_heartrate": 162},
    ]
    res = analyze_laps(laps)
    assert res["split_type"] == "negative_split"
    assert res["pace_change_pct"] is not None and res["pace_change_pct"] > 5.0
    assert res["first_half_hr"] == 146.0
    assert res["second_half_hr"] == 160.0
    assert res["cardiac_drift_pct"] is not None and res["cardiac_drift_pct"] > 9.0
    assert res["aerobic_decoupling_pct"] is not None


def test_analyze_laps_positive_split() -> None:
    laps = [
        {"distance_m": 1000, "moving_time_s": 260, "average_heartrate": 160},
        {"distance_m": 1000, "moving_time_s": 300, "average_heartrate": 168},
    ]
    res = analyze_laps(laps)
    assert res["split_type"] == "positive_split"
    assert res["pace_change_pct"] is not None and res["pace_change_pct"] < -10.0
