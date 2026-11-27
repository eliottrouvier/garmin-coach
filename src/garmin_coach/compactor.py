"""Deterministic generation of athlete_profile.md and management of coach_notes.md."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from garmin_coach.db import GarminDB

DEFAULT_NOTES_TEMPLATE = """# Coach Notes

## Current Goals

## Injuries, Fatigue, and Constraints

## Session Feedback
"""

CATEGORY_HEADINGS = {
    "goal": "## Current Goals",
    "goals": "## Current Goals",
    "objectif": "## Current Goals",
    "injury": "## Injuries, Fatigue, and Constraints",
    "fatigue": "## Injuries, Fatigue, and Constraints",
    "constraint": "## Injuries, Fatigue, and Constraints",
    "feedback": "## Session Feedback",
    "note": "## Session Feedback",
}


def _format_hr_zones(zones_record: dict[str, Any] | None) -> list[str]:
    if not zones_record:
        return ["- HR zones: not available"]
    fetched_date = str(zones_record.get("fetched_at_utc", ""))[:10]
    hr_section = (zones_record.get("zones") or {}).get("heart_rate") or {}
    buckets = hr_section.get("zones") or []
    if not buckets:
        return [f"- HR zones (checked {fetched_date}): none configured"]
    lines = [f"- HR zones (fetched {fetched_date}):"]
    for idx, z in enumerate(buckets, start=1):
        z_min = z.get("min", "?")
        z_max = z.get("max", -1)
        upper = "+" if z_max == -1 else f" to {z_max}"
        lines.append(f"  - Z{idx}: {z_min}{upper} bpm")
    return lines


def render_athlete_profile(db: GarminDB) -> str:
    now = datetime.now(timezone.utc)
    now_str = now.strftime("%Y-%m-%d %H:%M UTC")
    sync = db.get_sync_state()
    overview = db.get_overview_stats()

    twelve_months_ago = int((now - timedelta(days=365)).timestamp())
    max_hr_12m = db.get_observed_max_hr(since_epoch=twelve_months_ago)
    max_hr_all = db.get_observed_max_hr(since_epoch=None)
    zones = db.get_athlete_zones()

    yearly = db.get_yearly_sport_breakdown()
    monthly = db.get_recent_monthly_breakdown(months=6)
    records = db.get_notable_records()

    lines: list[str] = [
        "# Athlete Profile (Auto-Generated from Local SQLite)",
        "",
        f"Generated: {now_str} | Last sync: {sync.get('last_sync_utc') or 'never'}",
        "",
        "## 1. Overview and Heart Rate Physiology",
        "",
        f"- Total activities: {overview['total']} ({overview['major_count']} major, {overview['minor_count']} minor)",
        f"- History span: {overview['first_date'] or 'n/a'} to {overview['last_date'] or 'n/a'}",
    ]

    if max_hr_12m:
        lines.append(
            f"- Observed Max HR (last 12 months): {max_hr_12m['max_hr']} bpm "
            f"(recorded {max_hr_12m['date']} during {max_hr_12m['sport_type']}: {max_hr_12m['activity_name']})"
        )
    else:
        lines.append("- Observed Max HR (last 12 months): no HR data")

    if max_hr_all:
        lines.append(
            f"- Observed Max HR (all-time): {max_hr_all['max_hr']} bpm "
            f"(recorded {max_hr_all['date']} during {max_hr_all['sport_type']}: {max_hr_all['activity_name']})"
        )
    else:
        lines.append("- Observed Max HR (all-time): no HR data")

    lines.extend(_format_hr_zones(zones))
    lines.append("")

    lines.extend(["## 2. Annual Breakdown by Sport (Major Activities)", ""])
    if yearly:
        lines.append("| Year | Sport | Sessions | Distance (km) | Time (h) | Elev (m) | Avg Pace | Avg HR |")
        lines.append("| - | - | - | - | - | - | - | - |")
        for row in yearly:
            hr_str = f"{row['avg_hr']} bpm" if row["avg_hr"] else "n/a"
            lines.append(
                f"| {row['year']} | {row['sport_type']} | {row['sessions']} | "
                f"{row['distance_km']} | {row['duration_h']} | {row['elevation_m']} | "
                f"{row['avg_pace']} | {hr_str} |"
            )
    else:
        lines.append("No major activities recorded yet.")
    lines.append("")

    lines.extend(["## 3. Last 6 Months (Monthly Trend)", ""])
    if monthly:
        lines.append("| Month | Sessions | Total km | Time (h) | Elev (m) | Run km | Run Pace | Run HR | Efficiency (m/beat) |")
        lines.append("| - | - | - | - | - | - | - | - | - |")
        for row in monthly:
            hr_str = f"{row['run_avg_hr']}" if row["run_avg_hr"] else "n/a"
            eff_str = f"{row['run_efficiency']}" if row["run_efficiency"] else "n/a"
            lines.append(
                f"| {row['month']} | {row['sessions']} | {row['distance_km']} | "
                f"{row['duration_h']} | {row['elevation_m']} | {row['run_distance_km']} | "
                f"{row['run_avg_pace']} | {hr_str} | {eff_str} |"
            )
    else:
        lines.append("No monthly data available yet.")
    lines.append("")

    lines.extend(["## 4. Notable Records and Benchmarks", ""])
    if records["longest_by_sport"]:
        lines.append("### Longest Activities by Sport")
        for r in records["longest_by_sport"]:
            lines.append(
                f"- {r['sport_type']}: {r['distance_km']} km in {r['duration']} "
                f"({r['date']}, {r['name']})"
            )
        lines.append("")

    if records["biggest_climb"]:
        c = records["biggest_climb"]
        lines.append(
            f"- Biggest elevation gain: {c['elevation_m']} m over {c['distance_km']} km "
            f"({c['sport_type']}, {c['date']}, {c['name']})"
        )
        lines.append("")

    if records["fastest_runs"]:
        lines.append("### Fastest Average Run Paces by Distance Bucket")
        for r in records["fastest_runs"]:
            hr_part = f", avg HR {r['avg_hr']} bpm" if r["avg_hr"] else ""
            lines.append(
                f"- {r['bucket']}: {r['pace']} over {r['distance_km']} km{hr_part} "
                f"({r['date']}, {r['name']})"
            )
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def write_athlete_profile(db: GarminDB, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = render_athlete_profile(db)
    output_path.write_text(content, encoding="utf-8")
    return output_path


def ensure_coach_notes(notes_file: Path) -> Path:
    notes_file.parent.mkdir(parents=True, exist_ok=True)
    if not notes_file.exists():
        notes_file.write_text(DEFAULT_NOTES_TEMPLATE, encoding="utf-8")
    return notes_file


def read_coach_notes(notes_file: Path) -> str:
    ensure_coach_notes(notes_file)
    return notes_file.read_text(encoding="utf-8")


def append_coach_note(notes_file: Path, category: str, note: str) -> str:
    ensure_coach_notes(notes_file)
    heading = CATEGORY_HEADINGS.get(category.strip().lower(), "## Session Feedback")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    entry = f"- [{today}] {note.strip()}"

    content = notes_file.read_text(encoding="utf-8")
    lines = content.splitlines()

    inserted = False
    for idx, line in enumerate(lines):
        if line.strip() == heading:
            insert_at = idx + 1
            while insert_at < len(lines) and not lines[insert_at].startswith("## "):
                insert_at += 1
            lines.insert(insert_at, entry)
            inserted = True
            break

    if not inserted:
        lines.extend(["", heading, entry])

    updated = "\n".join(lines).strip() + "\n"
    notes_file.write_text(updated, encoding="utf-8")
    return entry
