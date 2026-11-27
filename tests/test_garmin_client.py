"""Unit tests for Garmin Connect activity and HR zone normalization."""

from garmin_coach.garmin_client import (
    normalize_activity,
    normalize_hr_zones,
    normalize_sport_type,
)


def test_normalize_sport_type() -> None:
    assert normalize_sport_type({"typeKey": "running"}) == "Run"
    assert normalize_sport_type({"typeKey": "trail_running"}) == "TrailRun"
    assert normalize_sport_type({"typeKey": "lap_swimming"}) == "Swim"
    assert normalize_sport_type({"typeKey": "yoga"}) == "Yoga"
    assert normalize_sport_type({"typeKey": "indoor_rowing"}) == "IndoorRowing"


def test_normalize_activity() -> None:
    raw = {
        "activityId": 987654321,
        "activityName": "Morning Run",
        "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-11-25 02:03:05",
        "distance": 7212.86,
        "movingDuration": 2466.8,
        "elapsedDuration": 2470.4,
        "elevationGain": 55.0,
        "averageSpeed": 2.92,
        "maxSpeed": 3.55,
        "averageHR": 138.0,
        "maxHR": 159.0,
        "averageRunningCadenceInStepsPerMinute": 164.8,
        "avgPower": 318.0,
        "activityTrainingLoad": 62.5,
    }
    norm = normalize_activity(raw)
    assert norm["id"] == 987654321
    assert norm["sport_type"] == "Run"
    assert norm["start_date"] == "2026-11-25T02:03:05Z"
    assert norm["moving_time"] == 2467
    assert norm["average_heartrate"] == 138.0
    assert norm["average_cadence"] == 164.8
    assert norm["suffer_score"] == 62.5


def test_normalize_hr_zones() -> None:
    raw = [
        {"zoneNumber": 1, "zoneLowBoundary": 100},
        {"zoneNumber": 2, "zoneLowBoundary": 119},
        {"zoneNumber": 3, "zoneLowBoundary": 139},
        {"zoneNumber": 4, "zoneLowBoundary": 159},
        {"zoneNumber": 5, "zoneLowBoundary": 179},
    ]
    res = normalize_hr_zones(raw)
    assert res == {
        "heart_rate": {
            "zones": [
                {"min": 100, "max": 119},
                {"min": 119, "max": 139},
                {"min": 139, "max": 159},
                {"min": 159, "max": 179},
                {"min": 179, "max": -1},
            ]
        }
    }
