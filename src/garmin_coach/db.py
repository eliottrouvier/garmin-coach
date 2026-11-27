"""SQLite persistence and analytical queries for Garmin Coach."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from garmin_coach.analytics import (
    aerobic_efficiency,
    format_duration,
    format_pace,
    is_minor_activity,
    pct_delta,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS activities (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    sport_type TEXT NOT NULL,
    start_date_utc TEXT NOT NULL,
    start_epoch INTEGER NOT NULL,
    distance_m REAL NOT NULL DEFAULT 0,
    moving_time_s INTEGER NOT NULL DEFAULT 0,
    elapsed_time_s INTEGER NOT NULL DEFAULT 0,
    total_elevation_gain_m REAL NOT NULL DEFAULT 0,
    average_speed_mps REAL,
    max_speed_mps REAL,
    average_heartrate REAL,
    max_heartrate REAL,
    average_cadence REAL,
    average_watts REAL,
    suffer_score REAL,
    description TEXT,
    is_minor INTEGER NOT NULL DEFAULT 0,
    details_fetched INTEGER NOT NULL DEFAULT 0,
    raw_summary_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_activities_epoch ON activities(start_epoch DESC);
CREATE INDEX IF NOT EXISTS idx_activities_sport_epoch ON activities(sport_type, start_epoch DESC);

CREATE TABLE IF NOT EXISTS activity_laps (
    activity_id INTEGER NOT NULL,
    lap_index INTEGER NOT NULL,
    name TEXT,
    distance_m REAL NOT NULL DEFAULT 0,
    moving_time_s INTEGER NOT NULL DEFAULT 0,
    average_speed_mps REAL,
    average_heartrate REAL,
    max_heartrate REAL,
    total_elevation_gain_m REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (activity_id, lap_index),
    FOREIGN KEY (activity_id) REFERENCES activities(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sync_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_activity_epoch INTEGER NOT NULL DEFAULT 0,
    last_sync_utc TEXT,
    total_activities INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS athlete_zones (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    zones_json TEXT NOT NULL,
    fetched_at_utc TEXT NOT NULL
);
"""


def parse_iso_to_epoch(iso_str: str) -> int:
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def date_bound_to_epoch(date_str: str, end_of_day: bool = False) -> int:
    text = date_str.strip()
    if len(text) == 10:
        dt = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        if end_of_day:
            dt = dt + timedelta(days=1) - timedelta(seconds=1)
        return int(dt.timestamp())
    return parse_iso_to_epoch(text)


class GarminDB:
    def __init__(self, db_location: Path | str) -> None:
        self.db_location = str(db_location)
        if self.db_location != ":memory:":
            Path(self.db_location).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_location)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA_SQL)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> GarminDB:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def upsert_activities(self, raw_activities: list[dict[str, Any]]) -> int:
        inserted_or_updated = 0
        with self.conn:
            for item in raw_activities:
                activity_id = int(item["id"])
                sport_type = item.get("sport_type") or item.get("type") or "Workout"
                start_date_utc = item.get("start_date") or item.get("start_date_local")
                start_epoch = parse_iso_to_epoch(start_date_utc)
                distance_m = float(item.get("distance") or 0.0)
                moving_time_s = int(item.get("moving_time") or 0)
                elapsed_time_s = int(item.get("elapsed_time") or moving_time_s)
                avg_hr = item.get("average_heartrate")
                minor_flag = int(
                    is_minor_activity(sport_type, moving_time_s, distance_m, avg_hr)
                )

                self.conn.execute(
                    """
                    INSERT INTO activities (
                        id, name, sport_type, start_date_utc, start_epoch,
                        distance_m, moving_time_s, elapsed_time_s, total_elevation_gain_m,
                        average_speed_mps, max_speed_mps, average_heartrate, max_heartrate,
                        average_cadence, average_watts, suffer_score, description,
                        is_minor, details_fetched, raw_summary_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name = excluded.name,
                        sport_type = excluded.sport_type,
                        start_date_utc = excluded.start_date_utc,
                        start_epoch = excluded.start_epoch,
                        distance_m = excluded.distance_m,
                        moving_time_s = excluded.moving_time_s,
                        elapsed_time_s = excluded.elapsed_time_s,
                        total_elevation_gain_m = excluded.total_elevation_gain_m,
                        average_speed_mps = excluded.average_speed_mps,
                        max_speed_mps = excluded.max_speed_mps,
                        average_heartrate = excluded.average_heartrate,
                        max_heartrate = excluded.max_heartrate,
                        average_cadence = excluded.average_cadence,
                        average_watts = excluded.average_watts,
                        suffer_score = excluded.suffer_score,
                        description = COALESCE(excluded.description, activities.description),
                        is_minor = excluded.is_minor,
                        raw_summary_json = excluded.raw_summary_json
                    """,
                    (
                        activity_id,
                        item.get("name") or "Untitled",
                        sport_type,
                        start_date_utc,
                        start_epoch,
                        distance_m,
                        moving_time_s,
                        elapsed_time_s,
                        float(item.get("total_elevation_gain") or 0.0),
                        item.get("average_speed"),
                        item.get("max_speed"),
                        avg_hr,
                        item.get("max_heartrate"),
                        item.get("average_cadence"),
                        item.get("average_watts"),
                        item.get("suffer_score"),
                        item.get("description"),
                        minor_flag,
                        json.dumps(item, ensure_ascii=False),
                    ),
                )
                inserted_or_updated += 1
        return inserted_or_updated

    def save_activity_details(
        self,
        activity_id: int,
        description: str | None,
        laps: list[dict[str, Any]],
    ) -> None:
        with self.conn:
            self.conn.execute(
                """
                UPDATE activities
                SET description = COALESCE(?, description),
                    details_fetched = 1
                WHERE id = ?
                """,
                (description, activity_id),
            )
            self.conn.execute(
                "DELETE FROM activity_laps WHERE activity_id = ?",
                (activity_id,),
            )
            for idx, lap in enumerate(laps, start=1):
                self.conn.execute(
                    """
                    INSERT INTO activity_laps (
                        activity_id, lap_index, name, distance_m, moving_time_s,
                        average_speed_mps, average_heartrate, max_heartrate,
                        total_elevation_gain_m
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        activity_id,
                        idx,
                        lap.get("name") or f"Split {idx}",
                        float(lap.get("distance") or lap.get("distance_m") or 0.0),
                        int(lap.get("moving_time") or lap.get("moving_time_s") or 0),
                        lap.get("average_speed") or lap.get("average_speed_mps"),
                        lap.get("average_heartrate"),
                        lap.get("max_heartrate"),
                        float(
                            lap.get("total_elevation_gain")
                            or lap.get("elevation_difference")
                            or lap.get("total_elevation_gain_m")
                            or 0.0
                        ),
                    ),
                )

    def update_sync_state(self, synced_at_utc: str | None = None) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT COALESCE(MAX(start_epoch), 0) AS max_epoch, COUNT(*) AS cnt FROM activities"
        ).fetchone()
        max_epoch = int(row["max_epoch"])
        total = int(row["cnt"])
        ts = synced_at_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO sync_state (id, last_activity_epoch, last_sync_utc, total_activities)
                VALUES (1, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    last_activity_epoch = excluded.last_activity_epoch,
                    last_sync_utc = excluded.last_sync_utc,
                    total_activities = excluded.total_activities
                """,
                (max_epoch, ts, total),
            )
        return {
            "last_activity_epoch": max_epoch,
            "last_sync_utc": ts,
            "total_activities": total,
        }

    def get_sync_state(self) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT last_activity_epoch, last_sync_utc, total_activities FROM sync_state WHERE id = 1"
        ).fetchone()
        if not row:
            return {
                "last_activity_epoch": 0,
                "last_sync_utc": None,
                "total_activities": 0,
            }
        return dict(row)

    def save_athlete_zones(
        self, zones: dict[str, Any], fetched_at_utc: str | None = None
    ) -> None:
        ts = fetched_at_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO athlete_zones (id, zones_json, fetched_at_utc)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    zones_json = excluded.zones_json,
                    fetched_at_utc = excluded.fetched_at_utc
                """,
                (json.dumps(zones, ensure_ascii=False), ts),
            )

    def get_athlete_zones(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT zones_json, fetched_at_utc FROM athlete_zones WHERE id = 1"
        ).fetchone()
        if not row:
            return None
        return {
            "zones": json.loads(row["zones_json"]),
            "fetched_at_utc": row["fetched_at_utc"],
        }

    def get_activity_by_id(self, activity_id: int) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_activity_laps(self, activity_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM activity_laps WHERE activity_id = ? ORDER BY lap_index ASC",
            (activity_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_recent_activities(
        self,
        limit: int = 10,
        days: int | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        sport_type: str | None = None,
        include_minor: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []

        if not include_minor:
            clauses.append("is_minor = 0")
        if sport_type:
            clauses.append("LOWER(sport_type) = LOWER(?)")
            params.append(sport_type.strip())
        if days is not None:
            since = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
            clauses.append("start_epoch >= ?")
            params.append(since)
        if start_date:
            clauses.append("start_epoch >= ?")
            params.append(date_bound_to_epoch(start_date, end_of_day=False))
        if end_date:
            clauses.append("start_epoch <= ?")
            params.append(date_bound_to_epoch(end_date, end_of_day=True))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 200)))

        rows = self.conn.execute(
            f"""
            SELECT id, name, sport_type, start_date_utc, distance_m, moving_time_s,
                   total_elevation_gain_m, average_speed_mps, average_heartrate,
                   max_heartrate, average_watts, suffer_score, is_minor, details_fetched
            FROM activities
            {where_sql}
            ORDER BY start_epoch DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

        results: list[dict[str, Any]] = []
        for r in rows:
            sport = r["sport_type"]
            speed = r["average_speed_mps"]
            hr = r["average_heartrate"]
            results.append(
                {
                    "id": r["id"],
                    "date": r["start_date_utc"][:10],
                    "name": r["name"],
                    "sport_type": sport,
                    "distance_km": round(r["distance_m"] / 1000.0, 2),
                    "duration": format_duration(r["moving_time_s"]),
                    "moving_time_s": r["moving_time_s"],
                    "elevation_gain_m": round(r["total_elevation_gain_m"], 1),
                    "pace": format_pace(speed, sport),
                    "avg_hr": round(hr, 1) if hr else None,
                    "max_hr": round(r["max_heartrate"], 1) if r["max_heartrate"] else None,
                    "avg_watts": round(r["average_watts"], 1) if r["average_watts"] else None,
                    "aerobic_efficiency": aerobic_efficiency(speed, hr),
                    "is_minor": bool(r["is_minor"]),
                }
            )
        return results

    def get_training_summary(
        self,
        start_date: str,
        end_date: str,
        sport_type: str | None = None,
        include_minor: bool = False,
    ) -> dict[str, Any]:
        start_ep = date_bound_to_epoch(start_date, end_of_day=False)
        end_ep = date_bound_to_epoch(end_date, end_of_day=True)

        base_clauses = ["start_epoch >= ?", "start_epoch <= ?"]
        base_params: list[Any] = [start_ep, end_ep]
        if sport_type:
            base_clauses.append("LOWER(sport_type) = LOWER(?)")
            base_params.append(sport_type.strip())

        minor_row = self.conn.execute(
            f"SELECT COUNT(*) AS cnt FROM activities WHERE {' AND '.join(base_clauses)} AND is_minor = 1",
            base_params,
        ).fetchone()
        minor_count = int(minor_row["cnt"])

        clauses = list(base_clauses)
        if not include_minor:
            clauses.append("is_minor = 0")

        rows = self.conn.execute(
            f"""
            SELECT sport_type, distance_m, moving_time_s, total_elevation_gain_m,
                   average_speed_mps, average_heartrate
            FROM activities
            WHERE {' AND '.join(clauses)}
            """,
            base_params,
        ).fetchall()

        total_sessions = len(rows)
        total_dist_m = sum(float(r["distance_m"] or 0) for r in rows)
        total_time_s = sum(int(r["moving_time_s"] or 0) for r in rows)
        total_elev_m = sum(float(r["total_elevation_gain_m"] or 0) for r in rows)

        dist_time_s = sum(
            int(r["moving_time_s"] or 0) for r in rows if (r["distance_m"] or 0) > 0
        )
        avg_speed = (total_dist_m / dist_time_s) if dist_time_s > 0 else None

        hr_weight = 0.0
        hr_sum = 0.0
        for r in rows:
            hr = r["average_heartrate"]
            t = float(r["moving_time_s"] or 0)
            if hr and hr > 0 and t > 0:
                hr_sum += float(hr) * t
                hr_weight += t
        avg_hr = (hr_sum / hr_weight) if hr_weight > 0 else None

        sports_breakdown: dict[str, int] = {}
        for r in rows:
            s = r["sport_type"]
            sports_breakdown[s] = sports_breakdown.get(s, 0) + 1

        effective_sport = sport_type
        if not effective_sport and len(sports_breakdown) == 1:
            effective_sport = next(iter(sports_breakdown))

        return {
            "start_date": start_date,
            "end_date": end_date,
            "sport_type": sport_type or "all",
            "sessions": total_sessions,
            "minor_sessions_in_period": minor_count,
            "included_minor": include_minor,
            "total_distance_km": round(total_dist_m / 1000.0, 2),
            "total_duration": format_duration(total_time_s),
            "total_moving_time_s": total_time_s,
            "total_elevation_gain_m": round(total_elev_m, 1),
            "avg_speed_mps": round(avg_speed, 4) if avg_speed else None,
            "avg_pace": format_pace(avg_speed, effective_sport) if avg_speed else None,
            "avg_hr": round(avg_hr, 1) if avg_hr else None,
            "aerobic_efficiency": aerobic_efficiency(avg_speed, avg_hr),
            "sports_breakdown": sports_breakdown,
        }

    def compare_periods(
        self,
        period_a_start: str,
        period_a_end: str,
        period_b_start: str,
        period_b_end: str,
        sport_type: str | None = None,
    ) -> dict[str, Any]:
        """Compare period A (recent/target) against period B (baseline)."""
        a = self.get_training_summary(period_a_start, period_a_end, sport_type=sport_type)
        b = self.get_training_summary(period_b_start, period_b_end, sport_type=sport_type)

        deltas = {
            "sessions_delta": a["sessions"] - b["sessions"],
            "distance_km_delta": round(a["total_distance_km"] - b["total_distance_km"], 2),
            "distance_pct": pct_delta(a["total_distance_km"], b["total_distance_km"]),
            "duration_pct": pct_delta(a["total_moving_time_s"], b["total_moving_time_s"]),
            "elevation_m_delta": round(
                a["total_elevation_gain_m"] - b["total_elevation_gain_m"], 1
            ),
            "speed_pct": pct_delta(a["avg_speed_mps"], b["avg_speed_mps"]),
            "avg_hr_delta": (
                round(a["avg_hr"] - b["avg_hr"], 1)
                if a["avg_hr"] is not None and b["avg_hr"] is not None
                else None
            ),
            "aerobic_efficiency_pct": pct_delta(
                a["aerobic_efficiency"], b["aerobic_efficiency"]
            ),
        }
        return {"period_a": a, "period_b": b, "deltas_a_vs_b": deltas}

    def get_observed_max_hr(self, since_epoch: int | None = None) -> dict[str, Any] | None:
        """Return highest plausible observed HR (100 to 220 bpm) with date and workout."""
        clauses = ["max_heartrate IS NOT NULL", "max_heartrate BETWEEN 100 AND 220"]
        params: list[Any] = []
        if since_epoch is not None:
            clauses.append("start_epoch >= ?")
            params.append(since_epoch)

        row = self.conn.execute(
            f"""
            SELECT max_heartrate, start_date_utc, name, sport_type
            FROM activities
            WHERE {' AND '.join(clauses)}
            ORDER BY max_heartrate DESC, start_epoch DESC
            LIMIT 1
            """,
            params,
        ).fetchone()
        if not row:
            return None
        return {
            "max_hr": round(float(row["max_heartrate"]), 1),
            "date": row["start_date_utc"][:10],
            "activity_name": row["name"],
            "sport_type": row["sport_type"],
        }

    def get_overview_stats(self) -> dict[str, Any]:
        row = self.conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN is_minor = 0 THEN 1 ELSE 0 END) AS major_count,
                SUM(CASE WHEN is_minor = 1 THEN 1 ELSE 0 END) AS minor_count,
                MIN(start_date_utc) AS first_date,
                MAX(start_date_utc) AS last_date
            FROM activities
            """
        ).fetchone()
        return {
            "total": int(row["total"] or 0),
            "major_count": int(row["major_count"] or 0),
            "minor_count": int(row["minor_count"] or 0),
            "first_date": row["first_date"][:10] if row["first_date"] else None,
            "last_date": row["last_date"][:10] if row["last_date"] else None,
        }

    def get_yearly_sport_breakdown(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT
                SUBSTR(start_date_utc, 1, 4) AS year,
                sport_type,
                COUNT(*) AS sessions,
                SUM(distance_m) AS distance_m,
                SUM(moving_time_s) AS moving_time_s,
                SUM(total_elevation_gain_m) AS elev_m,
                SUM(CASE WHEN distance_m > 0 THEN moving_time_s ELSE 0 END) AS dist_time_s,
                SUM(CASE WHEN average_heartrate > 0 THEN average_heartrate * moving_time_s ELSE 0 END) AS hr_num,
                SUM(CASE WHEN average_heartrate > 0 THEN moving_time_s ELSE 0 END) AS hr_den
            FROM activities
            WHERE is_minor = 0
            GROUP BY year, sport_type
            ORDER BY year DESC, sessions DESC
            """
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            speed = (r["distance_m"] / r["dist_time_s"]) if r["dist_time_s"] > 0 else None
            avg_hr = (r["hr_num"] / r["hr_den"]) if r["hr_den"] > 0 else None
            out.append(
                {
                    "year": r["year"],
                    "sport_type": r["sport_type"],
                    "sessions": int(r["sessions"]),
                    "distance_km": round(r["distance_m"] / 1000.0, 1),
                    "duration_h": round(r["moving_time_s"] / 3600.0, 1),
                    "elevation_m": int(round(r["elev_m"] or 0)),
                    "avg_pace": format_pace(speed, r["sport_type"]) or "n/a",
                    "avg_hr": round(avg_hr, 1) if avg_hr else None,
                }
            )
        return out

    def get_recent_monthly_breakdown(self, months: int = 6) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT
                SUBSTR(start_date_utc, 1, 7) AS month,
                COUNT(*) AS sessions,
                SUM(distance_m) AS distance_m,
                SUM(moving_time_s) AS moving_time_s,
                SUM(total_elevation_gain_m) AS elev_m,
                SUM(CASE WHEN LOWER(sport_type) IN ('run', 'trailrun', 'virtualrun') THEN distance_m ELSE 0 END) AS run_dist_m,
                SUM(CASE WHEN LOWER(sport_type) IN ('run', 'trailrun', 'virtualrun') THEN moving_time_s ELSE 0 END) AS run_time_s,
                SUM(CASE WHEN LOWER(sport_type) IN ('run', 'trailrun', 'virtualrun') AND average_heartrate > 0 THEN average_heartrate * moving_time_s ELSE 0 END) AS run_hr_num,
                SUM(CASE WHEN LOWER(sport_type) IN ('run', 'trailrun', 'virtualrun') AND average_heartrate > 0 THEN moving_time_s ELSE 0 END) AS run_hr_den
            FROM activities
            WHERE is_minor = 0
            GROUP BY month
            ORDER BY month DESC
            LIMIT ?
            """,
            (months,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            run_speed = (r["run_dist_m"] / r["run_time_s"]) if r["run_time_s"] > 0 else None
            run_hr = (r["run_hr_num"] / r["run_hr_den"]) if r["run_hr_den"] > 0 else None
            out.append(
                {
                    "month": r["month"],
                    "sessions": int(r["sessions"]),
                    "distance_km": round(r["distance_m"] / 1000.0, 1),
                    "duration_h": round(r["moving_time_s"] / 3600.0, 1),
                    "elevation_m": int(round(r["elev_m"] or 0)),
                    "run_distance_km": round(r["run_dist_m"] / 1000.0, 1),
                    "run_avg_pace": format_pace(run_speed, "Run") or "n/a",
                    "run_avg_hr": round(run_hr, 1) if run_hr else None,
                    "run_efficiency": aerobic_efficiency(run_speed, run_hr),
                }
            )
        return out

    def get_notable_records(self) -> dict[str, Any]:
        longest_by_sport = self.conn.execute(
            """
            SELECT a.sport_type, a.name, a.start_date_utc, a.distance_m, a.moving_time_s, a.average_speed_mps
            FROM activities a
            INNER JOIN (
                SELECT sport_type, MAX(distance_m) AS max_d
                FROM activities
                WHERE is_minor = 0 AND distance_m > 0
                GROUP BY sport_type
            ) m ON a.sport_type = m.sport_type AND a.distance_m = m.max_d
            WHERE a.is_minor = 0
            GROUP BY a.sport_type
            ORDER BY a.distance_m DESC
            """
        ).fetchall()

        biggest_climb = self.conn.execute(
            """
            SELECT name, sport_type, start_date_utc, total_elevation_gain_m, distance_m
            FROM activities
            WHERE is_minor = 0 AND total_elevation_gain_m > 0
            ORDER BY total_elevation_gain_m DESC
            LIMIT 1
            """
        ).fetchone()

        run_benchmarks: list[dict[str, Any]] = []
        for label, min_m in [("1 km+", 1000), ("5 km+", 5000), ("10 km+", 10000), ("21 km+", 21000)]:
            row = self.conn.execute(
                """
                SELECT name, start_date_utc, distance_m, moving_time_s, average_speed_mps, average_heartrate
                FROM activities
                WHERE is_minor = 0
                  AND LOWER(sport_type) IN ('run', 'trailrun', 'virtualrun')
                  AND distance_m >= ?
                  AND average_speed_mps > 0
                ORDER BY average_speed_mps DESC
                LIMIT 1
                """,
                (min_m,),
            ).fetchone()
            if row:
                run_benchmarks.append(
                    {
                        "bucket": label,
                        "date": row["start_date_utc"][:10],
                        "name": row["name"],
                        "distance_km": round(row["distance_m"] / 1000.0, 2),
                        "pace": format_pace(row["average_speed_mps"], "Run"),
                        "avg_hr": round(row["average_heartrate"], 1) if row["average_heartrate"] else None,
                    }
                )

        return {
            "longest_by_sport": [
                {
                    "sport_type": r["sport_type"],
                    "date": r["start_date_utc"][:10],
                    "name": r["name"],
                    "distance_km": round(r["distance_m"] / 1000.0, 2),
                    "duration": format_duration(r["moving_time_s"]),
                }
                for r in longest_by_sport
            ],
            "biggest_climb": (
                {
                    "date": biggest_climb["start_date_utc"][:10],
                    "name": biggest_climb["name"],
                    "sport_type": biggest_climb["sport_type"],
                    "elevation_m": int(round(biggest_climb["total_elevation_gain_m"])),
                    "distance_km": round(biggest_climb["distance_m"] / 1000.0, 2),
                }
                if biggest_climb
                else None
            ),
            "fastest_runs": run_benchmarks,
        }
