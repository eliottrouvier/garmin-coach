"""Private data paths stored outside the repository in ~/.garmin-coach and ~/.garminconnect."""

from __future__ import annotations

import os
from pathlib import Path


def data_dir(create: bool = False) -> Path:
    custom = os.environ.get("GARMIN_COACH_HOME")
    path = Path(custom).expanduser() if custom else Path.home() / ".garmin-coach"
    if create:
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
    return path


def garmin_tokens_dir(create: bool = False) -> Path:
    custom = os.environ.get("GARMINTOKENS")
    path = Path(custom).expanduser() if custom else Path.home() / ".garminconnect"
    if create:
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
    return path


def db_path() -> Path:
    return data_dir(create=False) / "garmin.db"


def profile_path() -> Path:
    return data_dir(create=False) / "athlete_profile.md"


def notes_path() -> Path:
    return data_dir(create=False) / "coach_notes.md"
