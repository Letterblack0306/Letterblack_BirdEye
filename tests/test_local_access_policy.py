"""Tests for user-controlled local-access-policy.json enforcement."""
from __future__ import annotations

import json
import os
from pathlib import Path

from source.adapters.windows_runtime_sync import REMOTE_LOCAL_POLICY_SNIPPET


def _load_policy_helpers():
    ns: dict = {"os": os, "json": json, "Path": Path}
    exec(REMOTE_LOCAL_POLICY_SNIPPET, ns)
    return ns["_check_local_workspace_policy"], ns["_check_local_system_policy"]


def _write_policy(tmp_path: Path, monkeypatch, payload) -> Path:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    p = tmp_path / "BirdEye" / "local-access-policy.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, str):
        p.write_text(payload, encoding="utf-8")
    else:
        p.write_text(json.dumps(payload), encoding="utf-8")
    return p


def test_no_policy_file_allows_backward_compat(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    check_ws, check_sys = _load_policy_helpers()
    assert check_ws(str(tmp_path)) == (None, None)
    assert check_sys(is_status=False) == (None, None)


def test_paused_policy_denies_workspace_and_system(tmp_path, monkeypatch):
    _write_policy(tmp_path, monkeypatch, {"system_access": True, "paused": True, "allowed_paths": []})
    check_ws, check_sys = _load_policy_helpers()

    deny_ws, _ = check_ws(str(tmp_path))
    assert deny_ws is not None and deny_ws["error"] == "LOCAL_USER_PAUSED"
    assert deny_ws["status"] == "DENIED"
    assert deny_ws["authority"]["decision"] == "DENY"

    deny_sys, summary = check_sys(is_status=False)
    assert deny_sys is not None and deny_sys["state"] == "PAUSED"
    assert summary["paused"] is True

    status_deny, status_summary = check_sys(is_status=True)
    assert status_deny is None
    assert status_summary["paused"] is True


def test_workspace_only_enforces_approved_paths_and_permissions(tmp_path, monkeypatch):
    approved_rw = tmp_path / "projects" / "app"
    approved_ro = tmp_path / "assets"
    unapproved = tmp_path / "private"
    for d in (approved_rw, approved_ro, unapproved):
        d.mkdir(parents=True)

    _write_policy(
        tmp_path,
        monkeypatch,
        {
            "system_access": False,
            "paused": False,
            "allowed_paths": [
                {"path": str(approved_rw), "permission": "write_allowed", "lbe_enabled": True},
                {"path": str(approved_ro), "permission": "read_only", "lbe_enabled": False},
            ],
        },
    )
    check_ws, check_sys = _load_policy_helpers()

    # Unapproved path denied with clear top-level reason, structured reason_detail (with stable machine_id), and actionable next_action
    deny, _ = check_ws(str(unapproved))
    assert deny is not None and deny["error"] == "LOCAL_WORKSPACE_POLICY_DENY"
    assert list(deny.keys())[:4] == ["reason", "reason_detail", "still_allowed", "next_action"]
    assert deny["status"] == "DENIED"
    assert deny["authority"]["decision"] == "DENY"
    assert "Workspace-Only mode" in deny["reason"]
    assert str(approved_rw) in deny["reason"]
    assert deny["reason_detail"]["code"] == "WORKSPACE_NOT_APPROVED"
    assert deny["reason_detail"]["machine_id"].startswith("machine-")
    assert deny["reason_detail"]["policy"] == "WORKSPACE_ONLY"
    assert isinstance(deny["still_allowed"], list) and len(deny["still_allowed"]) >= 2
    assert deny["next_action"]["tool"] == "workspace_identity"

    # Approved RW path + nested subdir allowed as write_allowed with LBE enabled
    nested = approved_rw / "sub"
    nested.mkdir()
    deny_rw, ctx_rw = check_ws(str(nested))
    assert deny_rw is None and ctx_rw["permission"] == "write_allowed" and ctx_rw["lbe_enabled"] is True

    # Approved RO path allowed as read_only with LBE disabled
    deny_ro, ctx_ro = check_ws(str(approved_ro))
    assert deny_ro is None and ctx_ro["permission"] == "read_only" and ctx_ro["lbe_enabled"] is False

    # Desktop/Browser UI interaction remains allowed under its own boundaries even in Workspace-Only mode
    deny_sys, summary = check_sys(is_status=False)
    assert deny_sys is None
    assert summary["system_access"] is False and summary["allowed_paths_count"] == 2
    assert check_sys(is_status=True)[0] is None


def test_system_access_enabled_allows_all(tmp_path, monkeypatch):
    _write_policy(tmp_path, monkeypatch, {"system_access": True, "paused": False, "allowed_paths": []})
    check_ws, check_sys = _load_policy_helpers()

    deny_ws, ctx = check_ws(str(tmp_path / "anywhere"))
    assert deny_ws is None and ctx["permission"] == "write_allowed"

    deny_sys, summary = check_sys(is_status=False)
    assert deny_sys is None and summary["system_access"] is True


def test_corrupt_policy_fails_closed(tmp_path, monkeypatch):
    _write_policy(tmp_path, monkeypatch, "{not valid json")
    check_ws, check_sys = _load_policy_helpers()

    deny_ws, _ = check_ws(str(tmp_path))
    assert deny_ws is not None and deny_ws["error"] == "LOCAL_POLICY_CORRUPT"

    deny_sys, _ = check_sys(is_status=False)
    assert deny_sys is not None and deny_sys["state"] == "DENIED"
