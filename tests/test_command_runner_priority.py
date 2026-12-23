"""Regression tests for Command Runner read-only classification and non-inflating unbound inspections."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from source.workspace import workspace_bridge as wb


def test_safe_inspection_commands_classified_read_only():
    assert wb._is_read_only_command(("systemctl", "show", "birdeye-mcp.service", "-p", "MainPID")) is True
    assert wb._is_read_only_command(("systemctl", "is-active", "birdeye-mcp.service")) is True
    assert wb._is_read_only_command(("systemctl", "restart", "birdeye-mcp.service")) is False
    assert wb._is_read_only_command(("journalctl", "-u", "birdeye-mcp.service", "-n", "20", "--no-pager")) is True
    assert wb._is_read_only_command(("journalctl", "--vacuum-time=1d")) is False
    assert wb._is_read_only_command(("stat", "README.md")) is True
    assert wb._is_read_only_command(("cat", "README.md")) is True
    assert wb._is_read_only_command(("grep", "-n", "foo", "README.md")) is True
    assert wb._is_read_only_command(("grep", "-O", "out.txt", "foo", "README.md")) is False
    assert wb._is_read_only_command(("git", "rev-parse", "--short=12", "HEAD")) is True
    assert wb._is_read_only_command(("df", "-h")) is True
    assert wb._is_read_only_command(("free", "-m")) is True


def test_unbound_read_only_command_does_not_create_artificial_ledger_task(tmp_path: Path, monkeypatch):
    ws = tmp_path / "repo"
    ws.mkdir()
    state = tmp_path / "state"
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps({"roots": [{"id": "repo", "path": str(ws), "permission": "write_allowed", "git": False}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("BIRDEYE_LOCAL_STATE_ROOT", str(state))
    res = wb.run_command(wb.RunRequest(workspace="repo", argv=("hostname",)), cfg)
    assert res["ok"] is True
    assert res["ledger_recorded"] is False
    assert res["execution_history"]["receipt_path"]
    ledger_db = state / "project_ledger.sqlite3"
    if ledger_db.exists():
        conn = sqlite3.connect(str(ledger_db))
        try:
            count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
            assert count == 0
        finally:
            conn.close()
