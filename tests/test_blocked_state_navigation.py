"""Tests for specific blocked-state responses (reason, still_allowed, next_action) and tool descriptions."""
from __future__ import annotations

from source.mcp import mcp_server as bird


def test_birdeye_status_degraded_puts_reason_still_allowed_next_action_first(monkeypatch):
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
    assert list(res.keys())[:3] == ["reason", "still_allowed", "next_action"]
    assert res["ok"] is False
    assert res["core_runtime"] == "WORKING"
    assert res["indexing_status"] == "DEGRADED"
    assert "not an authorization restriction" in res["still_allowed"]
    assert res["next_action"] == {"tool": "birdeye_roots", "arguments": {}}


def test_missing_file_returns_birdeye_search_next_action_first():
    res = bird.invoke("birdeye_inspect", {"path": "skills/does-not-exist-app.yaml"})
    assert list(res.keys())[:3] == ["reason", "still_allowed", "next_action"]
    assert res["ok"] is False
    assert res["status"] == "FAILED"
    assert "No authorization restriction" in res["still_allowed"]
    assert "authority" not in res
    assert res["next_action"] == {"tool": "birdeye_search", "arguments": {"query": "does-not-exist-app.yaml"}}


def test_unassigned_workspace_returns_birdeye_roots_next_action_first():
    res = bird.invoke("workspace_identity", {"workspace": "__nonexistent_workspace_999__"})
    assert list(res.keys())[:3] == ["reason", "still_allowed", "next_action"]
    assert res["ok"] is False
    assert res["status"] == "FAILED"
    assert "No global authorization restriction" in res["still_allowed"]
    assert "authority" not in res
    assert res["next_action"] == {"tool": "birdeye_roots", "arguments": {}}


def test_denied_command_stays_denied_and_points_to_read_only_review():
    res = bird._blocked_response(
        "workspace_run",
        {"workspace": "main", "argv": ["bash", "-c", "rm -rf /"]},
        bird.BridgeError("LBE DENY [policy-denial] (governance.blocked_commands)"),
        "LBE DENY [policy-denial] (governance.blocked_commands)",
    )
    assert list(res.keys())[:3] == ["reason", "still_allowed", "next_action"]
    assert res["status"] == "DENIED"
    assert res["authority"]["decision"] == "DENY"
    assert "remains denied" in res["still_allowed"]
    assert res["next_action"] == {"tool": "workspace_command_history", "arguments": {"workspace": "main", "limit": 5}}


def test_denied_git_branch_delete_points_to_branch_list():
    res = bird._blocked_response(
        "workspace_run",
        {"workspace": "/srv/Birdeye_MCP/current", "argv": ["git", "branch", "-D", "feature-x"]},
        bird.BridgeError("Destructive command blocked by hard safety rule: destructive git: git branch -D feature-x"),
        "Destructive command blocked by hard safety rule: destructive git: git branch -D feature-x",
    )
    assert res["status"] == "DENIED"
    assert res["authority"]["decision"] == "DENY"
    assert res["next_action"] == {
        "tool": "workspace_run",
        "arguments": {"workspace": "/srv/Birdeye_MCP/current", "argv": ["git", "branch", "--list", "feature-x"]},
    }


def test_instructions_and_main_tool_descriptions():
    expected_top = (
        "For troubleshooting, live inspection, history, logs and reports are available evidence sources. "
        "Select and sequence them according to the problem; use proportionate checks.\n"
        "Response reasons describe observed conditions. next_action is recovery guidance, not a mandatory "
        "sequence or permission grant. Only enforced policy determines authorization."
    )
    assert bird.BIRDEYE_MCP_INSTRUCTIONS.startswith(expected_top)
    main_tools = {
        "birdeye_search", "birdeye_inspect", "birdeye_roots", "birdeye_status",
        "memory_recall", "memory_search", "skills", "lbe", "ledger_status",
        "workspace_identity", "revision_status", "workspace_run",
        "workspace_run_sequence", "workspace_command_history", "desktop_action", "browser_action",
    }
    by_name = {t["name"]: t["description"] for t in bird._TOOL_DEFINITIONS}
    for name in main_tools:
        desc = by_name[name]
        assert desc.startswith("Use when "), f"{name} description must start with 'Use when ': {desc}"
        assert "Fallback:" in desc, f"{name} description must name a fallback tool: {desc}"


def test_authorized_failed_execution_not_wrapped_as_blocked(monkeypatch):
    def fake_dispatch(tool, params):
        return {
            "ok": False,
            "exit_code": 1,
            "authority": {"decision": "ALLOW"},
            "stderr": "command exited 1",
        }

    monkeypatch.setattr(bird, "_contract_invoke", fake_dispatch)
    res = bird.invoke("workspace_run", {"workspace": "main", "argv": ["git", "status"]})
    assert res["ok"] is False
    assert res["authority"]["decision"] == "ALLOW"
    assert res.get("reason") != "Tool request blocked"
    assert "next_action" not in res


def test_workspace_command_history_includes_ok_true():
    res = bird.invoke("workspace_command_history", {"limit": 1})
    assert res.get("ok") is True


def test_remote_result_paths_stay_qualified_with_owning_machine():
    from source.adapters.machine_ssh_target import _qualify_remote_result_paths

    raw = {
        "workspace": r"D:\Developments\40_AEP_Letterblack_GenAI\Letterblack_Gen_AI",
        "next_action": {
            "tool": "workspace_run",
            "arguments": {
                "workspace": r"D:\Developments\40_AEP_Letterblack_GenAI\Letterblack_Gen_AI",
                "argv": ["git", "branch", "--list", "x"],
            },
        },
    }
    out = _qualify_remote_result_paths(raw, "main")
    assert out["workspace"] == r"main:D:\Developments\40_AEP_Letterblack_GenAI\Letterblack_Gen_AI"
    assert out["next_action"]["arguments"]["workspace"] == r"main:D:\Developments\40_AEP_Letterblack_GenAI\Letterblack_Gen_AI"
