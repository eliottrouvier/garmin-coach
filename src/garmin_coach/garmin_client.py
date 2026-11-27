"""Garmin Connect client normalizing activities, splits, and HR zones for SQLite."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from garminconnect import Garmin

from garmin_coach.paths import garmin_tokens_dir

logger = logging.getLogger(__name__)

SPORT_TYPE_MAP = {
    "running": "Run",
    "treadmill_running": "Run",
    "track_running": "Run",
    "street_running": "Run",
    "trail_running": "TrailRun",
    "cycling": "Ride",
    "road_biking": "Ride",
    "indoor_cycling": "VirtualRide",
    "virtual_ride": "VirtualRide",
    "mountain_biking": "MountainBikeRide",
    "gravel_cycling": "GravelRide",
    "e_bike_fitness": "EBikeRide",
    "swimming": "Swim",
    "lap_swimming": "Swim",
    "open_water_swimming": "Swim",
    "walking": "Walk",
    "casual_walking": "Walk",
    "speed_walking": "Walk",
    "hiking": "Hike",
    "yoga": "Yoga",
    "stretching": "Stretching",
    "mobility": "Mobility",
    "breathwork": "Meditation",
    "meditation": "Meditation",
    "strength_training": "WeightTraining",
}


class GarminAuthError(RuntimeError):
    """Raised when Garmin Connect tokens are missing or invalid."""


def normalize_sport_type(raw_type: dict[str, Any] | str | None) -> str:
    if isinstance(raw_type, dict):
        key = str(raw_type.get("typeKey") or "").strip().lower()
    else:
        key = str(raw_type or "").strip().lower()
    if not key:
        return "Workout"
    if key in SPORT_TYPE_MAP:
        return SPORT_TYPE_MAP[key]
    return "".join(part.capitalize() for part in key.split("_") if part)


def _garmin_start_to_iso_and_epoch(item: dict[str, Any]) -> tuple[str, int]:
    begin_ms = item.get("beginTimestamp")
    if begin_ms:
        epoch = int(round(float(begin_ms) / 1000.0))
        iso = datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return iso, epoch

    raw_gmt = str(item.get("startTimeGMT") or item.get("startTimeLocal") or "").strip()
    cleaned = raw_gmt.replace(" ", "T")
    if cleaned and not cleaned.endswith("Z") and "+" not in cleaned:
        cleaned = f"{cleaned}Z"
    dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ"), int(dt.timestamp())


def normalize_activity(item: dict[str, Any]) -> dict[str, Any]:
    """Convert a raw Garmin Connect activity dict to the canonical SQLite upsert shape."""
    start_iso, _ = _garmin_start_to_iso_and_epoch(item)
    duration = float(item.get("duration") or 0.0)
    moving = float(item.get("movingDuration") or duration)
    elapsed = float(item.get("elapsedDuration") or duration or moving)
    distance = float(item.get("distance") or 0.0)
    avg_speed = item.get("averageSpeed")
    if (not avg_speed or avg_speed <= 0) and distance > 0 and moving > 0:
        avg_speed = distance / moving

    cadence = item.get("averageRunningCadenceInStepsPerMinute") or item.get("averageBikingCadenceInRevPerMinute")

    return {
        "id": int(item["activityId"]),
        "name": item.get("activityName") or "Untitled",
        "sport_type": normalize_sport_type(item.get("activityType")),
        "start_date": start_iso,
        "distance": distance,
        "moving_time": int(round(moving)),
        "elapsed_time": int(round(elapsed)),
        "total_elevation_gain": float(item.get("elevationGain") or 0.0),
        "average_speed": float(avg_speed) if avg_speed else None,
        "max_speed": float(item["maxSpeed"]) if item.get("maxSpeed") else None,
        "average_heartrate": float(item["averageHR"]) if item.get("averageHR") else None,
        "max_heartrate": float(item["maxHR"]) if item.get("maxHR") else None,
        "average_cadence": float(cadence) if cadence else None,
        "average_watts": float(item["avgPower"]) if item.get("avgPower") else None,
        "suffer_score": float(item["activityTrainingLoad"]) if item.get("activityTrainingLoad") else None,
        "description": item.get("description"),
    }


def normalize_hr_zones(raw_zones: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """Convert Garmin activity HR timezones response to canonical heart_rate.zones ranges."""
    if not raw_zones or not isinstance(raw_zones, list):
        return None
    sorted_zones = sorted(
        [z for z in raw_zones if z.get("zoneLowBoundary") is not None],
        key=lambda z: int(z.get("zoneNumber") or 0),
    )
    if not sorted_zones:
        return None

    buckets: list[dict[str, int]] = []
    for idx, z in enumerate(sorted_zones):
        low = int(round(float(z["zoneLowBoundary"])))
        if idx + 1 < len(sorted_zones):
            high = int(round(float(sorted_zones[idx + 1]["zoneLowBoundary"])))
        else:
            high = -1
        buckets.append({"min": low, "max": high})
    return {"heart_rate": {"zones": buckets}}


def login_with_credentials(
    email: str,
    password: str,
    token_dir: Path | None = None,
    prompt_mfa: Callable[[], str] | None = None,
) -> Path:
    """Authenticate once with Garmin Connect credentials and persist OAuth tokens locally."""
    target = token_dir or garmin_tokens_dir(create=True)
    target.mkdir(parents=True, exist_ok=True)
    garmin = Garmin(email=email, password=password, prompt_mfa=prompt_mfa)
    garmin.login(str(target))
    garmin.client.dump(str(target))
    return target


def verify_saved_tokens(token_dir: Path | None = None) -> bool:
    target = token_dir or garmin_tokens_dir(create=False)
    if not target.exists():
        return False
    try:
        g = Garmin()
        g.login(str(target))
        return True
    except Exception:
        return False


class GarminClient:
    def __init__(self, token_dir: Path | None = None) -> None:
        self.token_dir = token_dir or garmin_tokens_dir(create=False)
        self._garmin: Garmin | None = None

    def _connect(self) -> Garmin:
        if self._garmin is not None:
            return self._garmin
        if not self.token_dir.exists():
            raise GarminAuthError(
                f"No Garmin tokens found at {self.token_dir}. Run 'garmin-coach-setup' first."
            )
        g = Garmin()
        g.login(str(self.token_dir))
        self._garmin = g
        return g

    def __enter__(self) -> GarminClient:
        return self

    def __exit__(self, *_: object) -> None:
        self._garmin = None

    def fetch_activities(
        self,
        after_epoch: int = 0,
        page_size: int = 100,
    ) -> list[dict[str, Any]]:
        """Fetch activities newer than after_epoch (descending pages with early stop)."""
        g = self._connect()
        collected: list[dict[str, Any]] = []
        start = 0

        while True:
            batch = g.get_activities(start, page_size)
            if not batch:
                break

            stop = False
            for raw in batch:
                _, ep = _garmin_start_to_iso_and_epoch(raw)
                if after_epoch > 0 and ep < after_epoch:
                    stop = True
                    break
                collected.append(normalize_activity(raw))

            if stop or len(batch) < page_size:
                break
            start += page_size

        return collected

    def fetch_activity_detail(self, activity_id: int) -> dict[str, Any]:
        """Fetch workout description and 1 km splits/laps from Garmin Connect."""
        g = self._connect()
        description: str | None = None
        try:
            meta = g.get_activity(activity_id)
            if isinstance(meta, dict):
                description = meta.get("description") or (meta.get("metadataDTO") or {}).get("description")
        except Exception as exc:
            logger.warning("Could not fetch Garmin metadata for %s: %s", activity_id, exc)

        splits_resp = g.get_activity_splits(activity_id)
        lap_dtos = (splits_resp.get("lapDTOs") or []) if isinstance(splits_resp, dict) else []

        laps = [
            {
                "name": f"Lap {lap.get('lapIndex', idx)}",
                "distance": float(lap.get("distance") or 0.0),
                "moving_time": int(round(float(lap.get("movingDuration") or lap.get("duration") or 0.0))),
                "average_speed": lap.get("averageMovingSpeed") or lap.get("averageSpeed"),
                "average_heartrate": lap.get("averageHR"),
                "max_heartrate": lap.get("maxHR"),
                "total_elevation_gain": float(lap.get("elevationGain") or 0.0),
            }
            for idx, lap in enumerate(lap_dtos, start=1)
        ]

        return {"description": description, "laps": laps}

    def fetch_athlete_zones(self, sample_activity_id: int | None = None) -> dict[str, Any] | None:
        """Read Garmin HR zone boundaries from a recent activity with HR data."""
        g = self._connect()
        target_id = sample_activity_id
        if target_id is None:
            recent = g.get_activities(0, 15)
            for item in recent or []:
                if item.get("averageHR"):
                    target_id = int(item["activityId"])
                    break
        if target_id is None:
            return None

        try:
            raw = g.get_activity_hr_in_timezones(target_id)
            return normalize_hr_zones(raw)
        except Exception as exc:
            logger.warning("Could not fetch Garmin HR zones: %s", exc)
            return None
