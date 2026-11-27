"""Interactive one-command setup wizard for garmin-coach."""

from __future__ import annotations

import getpass
import json
import os
import re
import shutil
import sys
from pathlib import Path

from garmin_coach.compactor import ensure_coach_notes, write_athlete_profile
from garmin_coach.db import GarminDB
from garmin_coach.garmin_client import (
    GarminClient,
    login_with_credentials,
    verify_saved_tokens,
)
from garmin_coach.paths import (
    data_dir,
    db_path,
    garmin_tokens_dir,
    notes_path,
    profile_path,
)


def _mcp_executable_path() -> Path:
    exe_name = "garmin-coach-mcp.exe" if os.name == "nt" else "garmin-coach-mcp"
    candidate = Path(sys.executable).resolve().parent / exe_name
    if candidate.exists():
        return candidate
    found = shutil.which(exe_name)
    if found:
        return Path(found)
    return candidate


def _update_json_mcp_config(config_path: Path, command_path: Path) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    if config_path.exists() and config_path.stat().st_size > 0:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    else:
        data = {}
    servers = data.setdefault("mcpServers", {})
    servers["garmin-coach"] = {
        "command": str(command_path),
        "args": [],
        "env": {},
    }
    config_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def configure_antigravity(command_path: Path) -> None:
    cfg = Path.home() / ".gemini" / "config" / "mcp_config.json"
    _update_json_mcp_config(cfg, command_path)
    print(f"Updated Antigravity MCP config: {cfg}")

    src_skill = Path(__file__).resolve().parent / "SKILL.md"
    if src_skill.exists():
        dst_skill = Path.home() / ".gemini" / "config" / "skills" / "garmin-coach" / "SKILL.md"
        dst_skill.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_skill, dst_skill)
        print(f"Installed Antigravity coach skill: {dst_skill}")


def configure_claude_desktop(command_path: Path) -> None:
    if sys.platform == "darwin":
        cfg = Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    elif os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        cfg = base / "Claude" / "claude_desktop_config.json"
    else:
        cfg = Path.home() / ".config" / "Claude" / "claude_desktop_config.json"

    _update_json_mcp_config(cfg, command_path)
    print(f"Updated Claude Desktop MCP config: {cfg}")


def configure_codex_cli(command_path: Path) -> None:
    cfg = Path.home() / ".codex" / "config.toml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    existing = cfg.read_text(encoding="utf-8") if cfg.exists() else ""

    escaped_cmd = str(command_path).replace("\\", "\\\\").replace('"', '\\"')
    block = (
        '[mcp_servers.garmin-coach]\n'
        f'command = "{escaped_cmd}"\n'
        'args = []\n'
    )

    pattern = re.compile(
        r"(?ms)^\[mcp_servers\.garmin-coach\]\n.*?(?=^\[|\Z)"
    )
    if pattern.search(existing):
        updated = pattern.sub(block + "\n", existing)
    else:
        sep = "\n" if existing and not existing.endswith("\n") else ""
        prefix = f"{existing}{sep}\n" if existing.strip() else ""
        updated = f"{prefix}{block}"

    cfg.write_text(updated, encoding="utf-8")
    print(f"Updated Codex CLI MCP config: {cfg}")


def run_initial_sync() -> dict[str, object]:
    print("\nImporting Garmin Connect history into local SQLite database...")
    with GarminDB(db_path()) as db, GarminClient() as client:
        activities = client.fetch_activities(after_epoch=0)
        count = db.upsert_activities(activities)
        hr_sample_id = next(
            (a["id"] for a in activities if a.get("average_heartrate")),
            None,
        )
        zones = client.fetch_athlete_zones(sample_activity_id=hr_sample_id)
        if zones:
            db.save_athlete_zones(zones)
        state = db.update_sync_state()
        p_file = write_athlete_profile(db, profile_path())
        n_file = ensure_coach_notes(notes_path())

    print(f"Imported {count} activities (total in SQLite: {state['total_activities']}).")
    print(f"Generated athlete profile: {p_file}")
    print(f"Coach notes file ready:    {n_file}")
    return {
        "imported": count,
        "total": state["total_activities"],
        "profile_path": str(p_file),
        "notes_path": str(n_file),
    }


def main() -> None:
    print("Garmin Coach Setup (Garmin Connect + Local SQLite MCP)")
    print("======================================================")
    storage = data_dir(create=True)
    token_dir = garmin_tokens_dir(create=False)
    print(f"Private data directory: {storage}")
    print(f"Garmin tokens folder:   {token_dir}\n")

    need_auth = True
    if verify_saved_tokens(token_dir):
        ans = input("Valid Garmin OAuth tokens already exist. Reuse them? [Y/n]: ").strip().lower()
        need_auth = ans in {"n", "no"}

    if need_auth:
        print("Enter your Garmin Connect credentials once to generate local OAuth tokens.")
        print("Your password is never stored on disk.\n")
        email = input("Garmin email: ").strip()
        password = getpass.getpass("Garmin password: ")
        if not email or not password:
            print("Email and password are required.", file=sys.stderr)
            sys.exit(1)
        try:
            saved_dir = login_with_credentials(
                email=email,
                password=password,
                token_dir=garmin_tokens_dir(create=True),
                prompt_mfa=lambda: input("Garmin MFA code: ").strip(),
            )
            print(f"OAuth tokens saved locally in {saved_dir}")
        except Exception as exc:
            print(f"Garmin authentication failed: {exc}", file=sys.stderr)
            sys.exit(1)

    run_initial_sync()

    cmd_path = _mcp_executable_path()
    print("\nWhich AI client(s) do you want to configure automatically?")
    print("  1. Antigravity")
    print("  2. Claude Desktop")
    print("  3. Codex CLI")
    print("  4. All of the above")
    print("  0. Skip (manual config)")
    choice = input("Selection (comma-separated, e.g. 1 or 1,2) [1]: ").strip() or "1"
    picks = {part.strip() for part in choice.split(",")}

    if "0" not in picks:
        if "4" in picks or "1" in picks:
            configure_antigravity(cmd_path)
        if "4" in picks or "2" in picks:
            configure_claude_desktop(cmd_path)
        if "4" in picks or "3" in picks:
            configure_codex_cli(cmd_path)

    print("\nSetup complete. Restart or reload MCP servers in your AI client to start talking to your coach.")


if __name__ == "__main__":
    main()
