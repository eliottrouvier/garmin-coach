"""Deterministic sports analytics and formatting utilities."""

from __future__ import annotations

from typing import Any

SOFT_SPORTS = frozenset({"yoga", "walk", "stretching", "mobility", "meditation"})
CYCLING_SPORTS = frozenset(
    {"ride", "virtualride", "ebikeride", "gravelride", "mountainbikeride", "handcycle"}
)
SWIM_SPORTS = frozenset({"swim"})

SOFT_MINOR_THRESHOLD_S = 20 * 60
GENERAL_MINOR_THRESHOLD_S = 10 * 60
MIN_MAJOR_DISTANCE_M = 800.0
MIN_MAJOR_HR_BPM = 145.0


def is_minor_activity(
    sport_type: str | None,
    moving_time_s: int | float | None,
    distance_m: float | None,
    average_heartrate: float | None,
) -> bool:
    """Classify low-impact micro-activities without dropping short max efforts.

    Soft recovery sports under 20 min are marked minor. Other activities under
    10 min are marked minor only when both distance (< 800m) and average HR
    (< 145 bpm or absent) indicate a light effort, preserving short intense
    sessions such as 1000m or 1500m track efforts.
    """
    sport = (sport_type or "").strip().lower()
    duration = float(moving_time_s or 0)
    distance = float(distance_m or 0)

    if sport in SOFT_SPORTS:
        return duration < SOFT_MINOR_THRESHOLD_S

    if duration < GENERAL_MINOR_THRESHOLD_S:
        high_distance = distance >= MIN_MAJOR_DISTANCE_M
        high_hr = average_heartrate is not None and average_heartrate >= MIN_MAJOR_HR_BPM
        return not (high_distance or high_hr)

    return False


def format_duration(seconds: int | float | None) -> str:
    if not seconds or seconds <= 0:
        return "0m"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    return f"{minutes}m {secs:02d}s"


def format_pace(speed_mps: float | None, sport_type: str | None = None) -> str | None:
    if not speed_mps or speed_mps <= 0:
        return None
    sport = (sport_type or "").strip().lower()
    if sport in CYCLING_SPORTS:
        return f"{speed_mps * 3.6:.1f} km/h"
    if sport in SWIM_SPORTS:
        sec_per_100m = 100.0 / speed_mps
        mins, secs = divmod(int(round(sec_per_100m)), 60)
        return f"{mins}:{secs:02d} /100m"
    sec_per_km = 1000.0 / speed_mps
    mins, secs = divmod(int(round(sec_per_km)), 60)
    return f"{mins}:{secs:02d} /km"


def aerobic_efficiency(
    speed_mps: float | None, average_heartrate: float | None
) -> float | None:
    """Return meters covered per heartbeat (higher means faster at equal HR)."""
    if not speed_mps or speed_mps <= 0 or not average_heartrate or average_heartrate <= 0:
        return None
    return round((speed_mps * 60.0) / average_heartrate, 4)


def pct_delta(current: float | None, baseline: float | None) -> float | None:
    if current is None or baseline is None or baseline == 0:
        return None
    return round(((current - baseline) / abs(baseline)) * 100.0, 2)


def analyze_laps(laps: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute first-half vs second-half pacing split, cardiac drift, and decoupling."""
    valid = [lap for lap in laps if (lap.get("moving_time_s") or 0) > 0]
    if len(valid) < 2:
        return {
            "split_type": None,
            "pace_change_pct": None,
            "first_half_speed_mps": None,
            "second_half_speed_mps": None,
            "first_half_hr": None,
            "second_half_hr": None,
            "cardiac_drift_pct": None,
            "aerobic_decoupling_pct": None,
        }

    mid = len(valid) // 2
    first = valid[:mid]
    second = valid[mid:]

    def _half_stats(segment: list[dict[str, Any]]) -> tuple[float | None, float | None]:
        total_dist = sum(float(x.get("distance_m") or 0) for x in segment)
        total_time = sum(float(x.get("moving_time_s") or 0) for x in segment)
        speed = (total_dist / total_time) if total_time > 0 and total_dist > 0 else None

        hr_time = 0.0
        hr_weighted = 0.0
        for item in segment:
            hr = item.get("average_heartrate")
            t = float(item.get("moving_time_s") or 0)
            if hr is not None and hr > 0 and t > 0:
                hr_weighted += float(hr) * t
                hr_time += t
        avg_hr = (hr_weighted / hr_time) if hr_time > 0 else None
        return speed, avg_hr

    s1, hr1 = _half_stats(first)
    s2, hr2 = _half_stats(second)

    speed_change_pct = pct_delta(s2, s1)
    split_type: str | None = None
    if speed_change_pct is not None:
        if speed_change_pct >= 1.5:
            split_type = "negative_split"
        elif speed_change_pct <= -1.5:
            split_type = "positive_split"
        else:
            split_type = "even_split"

    drift_pct = pct_delta(hr2, hr1)

    eff1 = aerobic_efficiency(s1, hr1)
    eff2 = aerobic_efficiency(s2, hr2)
    decoupling_pct: float | None = None
    if eff1 is not None and eff2 is not None and eff1 > 0:
        decoupling_pct = round(((eff1 - eff2) / eff1) * 100.0, 2)

    return {
        "split_type": split_type,
        "pace_change_pct": speed_change_pct,
        "first_half_speed_mps": round(s1, 4) if s1 else None,
        "second_half_speed_mps": round(s2, 4) if s2 else None,
        "first_half_hr": round(hr1, 1) if hr1 else None,
        "second_half_hr": round(hr2, 1) if hr2 else None,
        "cardiac_drift_pct": drift_pct,
        "aerobic_decoupling_pct": decoupling_pct,
    }
