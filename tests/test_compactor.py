"""Unit tests for athlete_profile.md generation and coach_notes.md."""

from pathlib import Path

from garmin_coach.compactor import (
    append_coach_note,
    read_coach_notes,
    render_athlete_profile,
    write_athlete_profile,
)
from garmin_coach.db import GarminDB


def test_profile_rendering_includes_hr_zones_and_dated_max_hr(tmp_path: Path) -> None:
    with GarminDB(":memory:") as db:
        db.upsert_activities(
            [
                {
                    "id": 1,
                    "name": "Threshold 10k",
                    "sport_type": "Run",
                    "start_date": "2026-10-15T07:00:00Z",
                    "distance": 10000.0,
                    "moving_time": 2600,
                    "elapsed_time": 2600,
                    "total_elevation_gain": 60.0,
                    "average_speed": 10000.0 / 2600,
                    "average_heartrate": 168.0,
                    "max_heartrate": 189.0,
                },
                {
                    "id": 2,
                    "name": "Quick Yoga",
                    "sport_type": "Yoga",
                    "start_date": "2026-10-16T07:00:00Z",
                    "distance": 0.0,
                    "moving_time": 300,
                    "elapsed_time": 300,
                    "total_elevation_gain": 0.0,
                },
            ]
        )
        db.save_athlete_zones(
            {"heart_rate": {"zones": [{"min": 0, "max": 125}, {"min": 125, "max": 150}]}},
            fetched_at_utc="2026-10-16T09:00:00Z",
        )
        db.update_sync_state(synced_at_utc="2026-10-16T09:00:00Z")

        md = render_athlete_profile(db)
        assert "1 major, 1 minor" in md
        assert "189.0 bpm (recorded 2026-10-15" in md
        assert "HR zones (fetched 2026-10-16)" in md
        assert "Z1: 0 to 125 bpm" in md
        assert "Threshold 10k" in md

        out = write_athlete_profile(db, tmp_path / "athlete_profile.md")
        assert out.exists()


def test_coach_notes_append_and_read(tmp_path: Path) -> None:
    notes_file = tmp_path / "coach_notes.md"
    initial = read_coach_notes(notes_file)
    assert "## Current Goals" in initial

    append_coach_note(notes_file, "injury", "Mild right knee tightness after hill repeats")
    append_coach_note(notes_file, "goal", "Sub-40 min 10k next spring")

    updated = read_coach_notes(notes_file)
    assert "Mild right knee tightness" in updated
    assert "Sub-40 min 10k next spring" in updated
