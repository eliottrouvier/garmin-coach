"""Integration test for the MCP stdio server handshake and tool exposure."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

EXPECTED_TOOLS = {
    "sync_activities",
    "get_athlete_profile",
    "get_recent_activities",
    "get_activity_details",
    "get_training_summary",
    "compare_periods",
    "manage_coach_notes",
}


def test_mcp_stdio_handshake_and_tools(tmp_path: Path) -> None:
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    env = {**os.environ, "GARMIN_COACH_HOME": str(tmp_path)}
    boot = f"import sys; sys.path.insert(0, {src_dir!r}); from garmin_coach.server import main; main()"
    proc = subprocess.Popen(
        [sys.executable, "-c", boot],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    assert proc.stdin is not None and proc.stdout is not None

    try:
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1.0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "manage_coach_notes",
                    "arguments": {"action": "append", "category": "goal", "note": "Run 10k under 40m"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "get_athlete_profile", "arguments": {}},
            },
        ]
        for msg in messages:
            proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()

        resp_init = json.loads(proc.stdout.readline())
        resp_list = json.loads(proc.stdout.readline())
        resp_note = json.loads(proc.stdout.readline())
        resp_prof = json.loads(proc.stdout.readline())

        assert resp_init["result"]["serverInfo"]["name"] == "Garmin Coach"
        names = {t["name"] for t in resp_list["result"]["tools"]}
        assert names == EXPECTED_TOOLS
        assert "Run 10k under 40m" in json.dumps(resp_note)
        assert "Athlete Profile" in json.dumps(resp_prof)
    finally:
        proc.terminate()
        proc.wait(timeout=5)
