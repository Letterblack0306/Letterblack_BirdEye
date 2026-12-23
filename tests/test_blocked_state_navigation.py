"""Tests for navigable blocked-state fallback paths and core/index health separation."""
from __future__ import annotations

from source.mcp import mcp_server as bird


def test_birdeye_status_separates_core_runtime_and_provides_fallback_when_index_degraded(monkeypatch):
    from source.indexing import eye_query

    monkeypatch.setattr(
        eye_query,
        "health",
        lambda: {
            "ok": False,
            "domains": {
                "workspace": {"local_projection_enabled": False, "schema_valid": True, "status": "UNCONFIGURED"},
                "memory": {"local_projection_enabled": True, "schema_valid": True, "lag": 1, "status": "DEGRADED"},
                "skills": {"local_projection_enabled": True, "schema_valid": True, "lag": 0, "status": "CURRENT"},
            },
        },
    )
    res = bird.birdeye_status()
    assert res["ok"] is False
    assert res["core_runtime"] == "WORKING"
    assert res["indexing_status"] == "DEGRADED"
    nav = res["navigation"]
    assert nav["blocked_state"] == "INDEX_DEGRADED"
    assert nav["is_dead_end"] is False
    stages = [step["stage"] for step in nav["fallback_path"]]
    assert stages == [
        "governance_context",
        "safe_inspection",
        "evidence_and_history",
        "next_action_or_escalate",
    ]


def test_unassigned_workspace_error_returns_navigable_fallback_path():
    res = bird.invoke("workspace_identity", {"workspace": "__nonexistent_workspace_999__"})
    assert res["ok"] is False
    nav = res.get("navigation")
    assert isinstance(nav, dict)
    assert nav["blocked_state"] == "WORKSPACE_UNASSIGNED"
    assert nav["is_dead_end"] is False
    assert len(nav["fallback_path"]) == 4


def test_instructions_define_navigable_blocked_state():
    assert "Blocked is a navigable state, not a dead end." in bird.BIRDEYE_MCP_INSTRUCTIONS


def test_workspace_command_history_includes_ok_true():
    res = bird.invoke("workspace_command_history", {"limit": 1})
    assert res.get("ok") is True
