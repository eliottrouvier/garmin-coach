"""MCP stdio server exposing deterministic Garmin Connect analytics tools."""

from __future__ import annotations

import logging
import sys
from typing import Any, Literal

from mcp.server import MCPServer

from garmin_coach.analytics import analyze_laps, format_duration, format_pace
from garmin_coach.compactor import (
    append_coach_note,
    read_coach_notes,
    write_athlete_profile,
)
from garmin_coach.db import GarminDB
from garmin_coach.garmin_client import GarminClient
from garmin_coach.paths import data_dir, db_path, notes_path, profile_path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("garmin_coach.server")

mcp = MCPServer("Garmin Coach")


def _open_db() -> GarminDB:
    data_dir(create=True)
    return GarminDB(db_path())


@mcp.tool()
def sync_activities(full_refresh: bool = False) -> dict[str, Any]:
    """Incrementally sync activities and HR zones from Garmin Connect into SQLite and rebuild athlete_profile.md."""
    with _open_db() as db, GarminClient() as client:
        sync_state = db.get_sync_state()
        last_epoch = int(sync_state.get("last_activity_epoch") or 0)
        # Re-fetch a 1-hour overlap window on incremental sync to catch recent edits.
        after_epoch = 0 if full_refresh else max(0, last_epoch - 3600)

        activities = client.fetch_activities(after_epoch=after_epoch)
        processed = db.upsert_activities(activities)

        hr_sample_id = next(
            (a["id"] for a in activities if a.get("average_heartrate")),
            None,
        )
        zones = client.fetch_athlete_zones(sample_activity_id=hr_sample_id)
        if zones:
            db.save_athlete_zones(zones)

        new_state = db.update_sync_state()
        profile_file = write_athlete_profile(db, profile_path())

    return {
        "fetched_from_garmin": len(activities),
        "upserted_in_db": processed,
        "full_refresh": full_refresh,
        "total_activities": new_state["total_activities"],
        "last_sync_utc": new_state["last_sync_utc"],
        "profile_path": str(profile_file),
    }


@mcp.tool()
def get_athlete_profile() -> dict[str, Any]:
    """Read the compacted athlete_profile.md summary and sync freshness metadata."""
    with _open_db() as db:
        sync_state = db.get_sync_state()
        p_path = profile_path()
        if not p_path.exists():
            write_athlete_profile(db, p_path)
        markdown = p_path.read_text(encoding="utf-8")

    return {
        "last_sync_utc": sync_state.get("last_sync_utc"),
        "total_activities": sync_state.get("total_activities", 0),
        "profile_markdown": markdown,
    }


@mcp.tool()
def get_recent_activities(
    limit: int = 10,
    days: int | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    sport_type: str | None = None,
    include_minor: bool = False,
) -> dict[str, Any]:
    """List recent activities from local SQLite filtered by count, rolling days, date range, or sport."""
    with _open_db() as db:
        items = db.get_recent_activities(
            limit=limit,
            days=days,
            start_date=start_date,
            end_date=end_date,
            sport_type=sport_type,
            include_minor=include_minor,
        )
    return {"count": len(items), "activities": items}


@mcp.tool()
def get_activity_details(activity_id: int) -> dict[str, Any]:
    """Return full workout metrics, per-km splits/laps (lazy-loaded and cached), pacing split, and cardiac drift."""
    with _open_db() as db:
        activity = db.get_activity_by_id(activity_id)
        if not activity:
            return {"error": f"Activity {activity_id} not found in local SQLite. Run sync_activities first."}

        if not activity["details_fetched"]:
            with GarminClient() as client:
                detail = client.fetch_activity_detail(activity_id)
            db.save_activity_details(
                activity_id=activity_id,
                description=detail.get("description"),
                laps=detail.get("laps") or [],
            )
            activity = db.get_activity_by_id(activity_id)

        raw_laps = db.get_activity_laps(activity_id)

    sport = activity["sport_type"]
    lap_analysis = analyze_laps(raw_laps)

    formatted_laps = [
        {
            "index": lap["lap_index"],
            "name": lap["name"],
            "distance_km": round(lap["distance_m"] / 1000.0, 2),
            "duration": format_duration(lap["moving_time_s"]),
            "pace": format_pace(lap["average_speed_mps"], sport),
            "avg_hr": round(lap["average_heartrate"], 1) if lap["average_heartrate"] else None,
            "elevation_gain_m": round(lap["total_elevation_gain_m"], 1),
        }
        for lap in raw_laps
    ]

    return {
        "id": activity["id"],
        "date": activity["start_date_utc"][:10],
        "name": activity["name"],
        "sport_type": sport,
        "description": activity["description"],
        "distance_km": round(activity["distance_m"] / 1000.0, 2),
        "duration": format_duration(activity["moving_time_s"]),
        "elevation_gain_m": round(activity["total_elevation_gain_m"], 1),
        "avg_pace": format_pace(activity["average_speed_mps"], sport),
        "avg_hr": round(activity["average_heartrate"], 1) if activity["average_heartrate"] else None,
        "max_hr": round(activity["max_heartrate"], 1) if activity["max_heartrate"] else None,
        "avg_cadence": activity["average_cadence"],
        "avg_watts": activity["average_watts"],
        "is_minor": bool(activity["is_minor"]),
        "lap_analysis": {
            **lap_analysis,
            "first_half_pace": format_pace(lap_analysis["first_half_speed_mps"], sport),
            "second_half_pace": format_pace(lap_analysis["second_half_speed_mps"], sport),
        },
        "splits": formatted_laps,
    }


@mcp.tool()
def get_training_summary(
    start_date: str,
    end_date: str,
    sport_type: str | None = None,
    include_minor: bool = False,
) -> dict[str, Any]:
    """Compute exact SQL training aggregates (volume, time, elevation, avg pace, avg HR, efficiency) for a date window."""
    with _open_db() as db:
        return db.get_training_summary(
            start_date=start_date,
            end_date=end_date,
            sport_type=sport_type,
            include_minor=include_minor,
        )


@mcp.tool()
def compare_periods(
    period_a_start: str,
    period_a_end: str,
    period_b_start: str,
    period_b_end: str,
    sport_type: str | None = None,
) -> dict[str, Any]:
    """Compare period A (recent/target) vs period B (baseline) on volume, speed, HR, and aerobic efficiency."""
    with _open_db() as db:
        return db.compare_periods(
            period_a_start=period_a_start,
            period_a_end=period_a_end,
            period_b_start=period_b_start,
            period_b_end=period_b_end,
            sport_type=sport_type,
        )


@mcp.tool()
def manage_coach_notes(
    action: Literal["read", "append"],
    category: str = "feedback",
    note: str | None = None,
) -> dict[str, Any]:
    """Read coach_notes.md or append a dated note (categories: goal, injury, fatigue, feedback)."""
    target = notes_path()
    if action == "read":
        return {"path": str(target), "content": read_coach_notes(target)}

    if not note or not note.strip():
        return {"error": "Parameter 'note' is required when action='append'."}
    entry = append_coach_note(target, category=category, note=note)
    return {"path": str(target), "appended": entry}


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
