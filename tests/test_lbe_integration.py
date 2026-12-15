from __future__ import annotations

from pathlib import Path

import pytest

from agent import Context, GovernanceError, KnowledgeRoot
from lbe_system import integration


def _context(root: Path) -> Context:
    return Context(
        config={},
        governance={"allowed_read_paths": ["."], "forbidden_globs": []},
        roots=(KnowledgeRoot("project", root, "workspace"),),
    )


def test_lbe_memory_search_preserves_historical_validation_and_provenance() -> None:
    status = integration.lbe_status()
    assert status["memory_archive"]["validation_status_counts"] == {
        "verified": 13,
        "unverified": 3,
    }
    assert status["memory_archive"]["read_only"] is True
    assert status["memory_archive"]["model_weights"] is False

    verified = integration.lbe_memory_search(
        "task-completion:tui-task-turn",
        validation_status="verified",
    )
    unverified = integration.lbe_memory_search(
        "task-completion:tui-task-turn",
        validation_status="unverified",
    )

    assert verified["match_count"] == 0
    assert len(unverified["records"]) == 3
    assert unverified["historical_only"] is True
    assert unverified["current_workspace_authority"] is False
    assert all(record["validation_status"] == "unverified" for record in unverified["records"])
    assert all("source_path" in record and "source_hash" in record for record in unverified["records"])


def test_lbe_workspace_profile_uses_birdeye_governed_signal_reads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest = tmp_path / "src" / "CSXS" / "manifest.xml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("<ExtensionManifest/>", encoding="utf-8")
    ctx = _context(tmp_path)
    inspected: list[str] = []

    def fake_inspect(_ctx: Context, virtual_path: str) -> dict[str, str]:
        inspected.append(virtual_path)
        return {"content": manifest.read_text(encoding="utf-8")}

    monkeypatch.setattr(integration, "_load_context", lambda: ctx)
    monkeypatch.setattr(integration, "inspect_file", fake_inspect)

    result = integration.lbe_workspace_profile("project")

    assert inspected == ["project/src/CSXS/manifest.xml"]
    assert "cep" in result["profile"]["guard_packs"]
    assert "cep.manifest_exists" in result["guard_catalog"]["optional_guard_ids"]


def test_live_guard_requires_exact_manifest_path(tmp_path, monkeypatch):
    import agent
    ctx = _context(tmp_path)
    monkeypatch.setattr(Context, "load", classmethod(lambda cls: ctx))
    monkeypatch.setattr(integration, "_load_context", lambda: ctx)
    monkeypatch.setattr(agent, "STATE_DIR", tmp_path.parent / (tmp_path.name + "-state"))
    monkeypatch.setattr(agent, "DATABASE_PATH", agent.STATE_DIR / "workspace.db")
    monkeypatch.setattr(agent, "LAST_SEARCH_PATH", agent.STATE_DIR / "search.json")
    monkeypatch.setattr(agent, "PROGRESS_PATH", agent.STATE_DIR / "progress.json")
    monkeypatch.setattr(agent, "SUMMARY_PATH", agent.STATE_DIR / "summary.json")
    manifest = tmp_path / "CSXS" / "manifest.xml"
    manifest.parent.mkdir()
    manifest.write_text('<ExtensionManifest Version="7.0"/>', encoding="utf8")
    agent.trace_workspace(ctx)
    result = integration.lbe_guard_run("project", "ExtensionManifest", "cep.manifest_exists")
    assert result["result"]["guard_result"]["verdict"] == "PASS"
    assert result["result"]["rule_result"]["evidence"]["path"] == "project/CSXS/manifest.xml"


def test_lbe_evidence_search_uses_birdeye_index_callback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _context(tmp_path)
    search_calls: list[dict[str, object]] = []

    def fake_search(
        _ctx: Context,
        query: str,
        *,
        max_results: int,
        extensions: list[str] | None = None,
        roots: list[str] | None = None,
        path_prefix: str | None = None,
        verify_freshness: bool = False,
    ) -> dict[str, object]:
        search_calls.append(
            {
                "query": query,
                "max_results": max_results,
                "roots": roots,
                "verify_freshness": verify_freshness,
            }
        )
        return {"search_completed": True, "outcome": "no_matches", "results": []}

    monkeypatch.setattr(integration, "_load_context", lambda: ctx)
    monkeypatch.setattr(Context, "load", classmethod(lambda cls: ctx))
    monkeypatch.setattr(integration, "search_workspace", fake_search)

    components = integration._load_lbe_components()
    evidence_service = components["EvidenceService"]
    monkeypatch.setattr(
        evidence_service,
        "_search_current_workspace",
        lambda self, **_kwargs: [],
    )

    result = integration.lbe_evidence_search("project", "callback issue")

    assert result["indexed_source"] == "BirdEye.search_workspace"
    assert search_calls == [
        {
            "query": "callback issue",
            "max_results": 10,
            "roots": ["project"],
            "verify_freshness": True,
        }
    ]


def test_lbe_tools_are_registered_and_unconfigured_roots_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import mcp_server

    assert mcp_server.validate_tool_arguments("lbe_status", {}) == []
    status_receipt = mcp_server.invoke("lbe_status", {})
    assert status_receipt["ok"] is True
    assert status_receipt["transport"]["oracle_fallback"] is False
    assert mcp_server.validate_tool_arguments(
        "lbe_memory_search",
        {"query": "history", "validation_status": "unknown"},
    )

    monkeypatch.setattr(
        integration,
        "_load_context",
        lambda: Context(config={}, governance={}, roots=()),
    )
    with pytest.raises(GovernanceError, match="not configured"):
        integration.lbe_workspace_profile("missing")


def test_control_center_diagnostics_surfaces_local_lbe_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import control_center_modules

    def fake_invoke(tool: str, _params: dict[str, object]) -> dict[str, object]:
        if tool == "lbe_status":
            return {
                "ok": True,
                "memory_archive": {"memory_records": 16},
                "transport": {"oracle_fallback": False},
            }
        if tool == "birdeye_roots":
            return {"ok": True, "knowledge_roots": []}
        return {"ok": True}

    monkeypatch.setattr(control_center_modules, "_read_jsonl_tail", lambda *_args: [])
    monkeypatch.setattr(
        control_center_modules.api,
        "recent_receipts",
        lambda *_args: {"records": []},
    )
    monkeypatch.setattr(control_center_modules.bird, "invoke", fake_invoke)

    diagnostics = control_center_modules._read_diagnostics_state()

    assert diagnostics["lbe"]["ok"] is True
    assert diagnostics["lbe"]["memory_archive"]["memory_records"] == 16
