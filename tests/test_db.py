"""Unit tests for SQLite persistence and analytical queries."""

from garmin_coach.db import GarminDB, parse_iso_to_epoch


def _sample_activities() -> list[dict]:
    return [
        {
            "id": 101,
            "name": "Morning 10k",
            "sport_type": "Run",
            "start_date": "2026-10-10T07:00:00Z",
            "distance": 10000.0,
            "moving_time": 2800,
            "elapsed_time": 2820,
            "total_elevation_gain": 80.0,
            "average_speed": 10000.0 / 2800,
            "max_speed": 4.2,
            "average_heartrate": 152.0,
            "max_heartrate": 176.0,
        },
        {
            "id": 102,
            "name": "5 min Yoga",
            "sport_type": "Yoga",
            "start_date": "2026-10-11T08:00:00Z",
            "distance": 0.0,
            "moving_time": 300,
            "elapsed_time": 300,
            "total_elevation_gain": 0.0,
            "average_speed": 0.0,
            "average_heartrate": 95.0,
            "max_heartrate": 110.0,
        },
        {
            "id": 103,
            "name": "1500m Track Test",
            "sport_type": "Run",
            "start_date": "2026-10-12T17:00:00Z",
            "distance": 1500.0,
            "moving_time": 285,
            "elapsed_time": 285,
            "total_elevation_gain": 0.0,
            "average_speed": 1500.0 / 285,
            "average_heartrate": 180.0,
            "max_heartrate": 193.0,
        },
        {
            "id": 104,
            "name": "Last Year 10k",
            "sport_type": "Run",
            "start_date": "2025-10-10T07:00:00Z",
            "distance": 10000.0,
            "moving_time": 3000,
            "elapsed_time": 3010,
            "total_elevation_gain": 75.0,
            "average_speed": 10000.0 / 3000,
            "average_heartrate": 158.0,
            "max_heartrate": 245.0,
        },
    ]


def test_upsert_filtering_and_lazy_laps() -> None:
    with GarminDB(":memory:") as db:
        count = db.upsert_activities(_sample_activities())
        assert count == 4

        major = db.get_recent_activities(limit=10, include_minor=False)
        assert [a["id"] for a in major] == [103, 101, 104]

        all_acts = db.get_recent_activities(limit=10, include_minor=True)
        assert len(all_acts) == 4
        assert any(a["id"] == 102 and a["is_minor"] is True for a in all_acts)

        db.save_activity_details(
            101,
            description="Felt strong",
            laps=[
                {"name": "Km 1", "distance": 1000, "moving_time": 285, "average_speed": 3.51, "average_heartrate": 146},
                {"name": "Km 2", "distance": 1000, "moving_time": 275, "average_speed": 3.64, "average_heartrate": 156},
            ],
        )
        # Re-upserting summary must preserve details_fetched = 1 and description
        db.upsert_activities([_sample_activities()[0]])
        act = db.get_activity_by_id(101)
        assert act is not None
        assert act["details_fetched"] == 1
        assert act["description"] == "Felt strong"
        assert len(db.get_activity_laps(101)) == 2


def test_training_summary_compare_and_observed_max_hr() -> None:
    with GarminDB(":memory:") as db:
        db.upsert_activities(_sample_activities())

        summary = db.get_training_summary("2026-10-01", "2026-10-31")
        assert summary["sessions"] == 2
        assert summary["minor_sessions_in_period"] == 1
        assert summary["total_distance_km"] == 11.5

        cmp = db.compare_periods(
            "2026-10-01", "2026-10-31",
            "2025-10-01", "2025-10-31",
            sport_type="Run",
        )
        assert cmp["deltas_a_vs_b"]["speed_pct"] is not None
        assert cmp["deltas_a_vs_b"]["speed_pct"] > 0
        assert cmp["deltas_a_vs_b"]["aerobic_efficiency_pct"] > 0

        # 245 bpm glitch on activity 104 must be filtered out; 193 bpm on 103 kept
        max_all = db.get_observed_max_hr()
        assert max_all is not None
        assert max_all["max_hr"] == 193.0
        assert max_all["date"] == "2026-10-12"

        since_2026 = parse_iso_to_epoch("2026-01-01T00:00:00Z")
        max_2026 = db.get_observed_max_hr(since_epoch=since_2026)
        assert max_2026 is not None and max_2026["max_hr"] == 193.0
