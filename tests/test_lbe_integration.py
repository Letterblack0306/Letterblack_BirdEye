from __future__ import annotations

from pathlib import Path
import sys

import pytest

from agent import Context, GovernanceError, KnowledgeRoot
from lbe_system import integration


def _context(root: Path) -> Context:
    return Context(
        config={},
        governance={"allowed_read_paths": ["."], "forbidden_globs": []},
        roots=(KnowledgeRoot("project", root, "workspace"),),
    )


def test_status_without_historical_archive(tmp_path, monkeypatch):
    missing = tmp_path / "absent.db"
    monkeypatch.setattr(integration, "LBE_MEMORY_ARCHIVE", missing)
    result = integration.lbe_status()
    assert result["ok"] and result["memory_archive"]["available"] is False
    with pytest.raises(FileNotFoundError):
        integration.lbe_memory_search("fixture")
    assert not missing.exists()


def _use_or_build_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if integration.LBE_MEMORY_ARCHIVE.is_file():
        return
    import sqlite3
    archive = tmp_path / "source-workspace.db"
    con = sqlite3.connect(archive)
    con.execute(
        "CREATE TABLE workspace_memory (id INTEGER PRIMARY KEY, memory_key TEXT, validation_status TEXT, "
        "authority REAL, confidence REAL, updated_at TEXT, source_path TEXT, source_hash TEXT)"
    )
    con.execute("CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT)")
    for i in range(13):
        con.execute(
            "INSERT INTO workspace_memory VALUES (?, ?, 'verified', 1.0, 1.0, '2026-12-01T00:00:00Z', ?, ?)",
            (i + 1, f"verified-item-{i}", f"docs/v_{i}.md", f"hash_v_{i}"),
        )
    for i in range(3):
        con.execute(
            "INSERT INTO workspace_memory VALUES (?, ?, 'unverified', 0.5, 0.5, '2026-12-01T00:00:00Z', ?, ?)",
            (100 + i, f"task-completion:tui-task-turn-{i}", f"docs/u_{i}.md", f"hash_u_{i}"),
        )
    con.execute("INSERT INTO files VALUES (1, 'README.md')")
    con.commit()
    con.close()
    monkeypatch.setattr(integration, "LBE_MEMORY_ARCHIVE", archive)


def test_lbe_memory_search_preserves_historical_validation_and_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_or_build_archive(tmp_path, monkeypatch)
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


def test_lbe_lifecycle_context_is_bounded_and_available(tmp_path, monkeypatch):
    from source.mcp import mcp_server

    ctx = _context(tmp_path)
    monkeypatch.setattr(integration, "_load_context", lambda: ctx)
    monkeypatch.setattr(integration, "inspect_file", lambda _ctx, path: {"content": ""})

    result = integration.lbe_lifecycle_context("project", "Implement and verify lifecycle guidance")

    assert result["ok"] is True
    assert result["workspace"] == "project"
    assert result["intent"] == "Implement and verify lifecycle guidance"
    assert result["read_only"] is True
    assert set(result["lifecycle"]) == {
        "task_initiation",
        "investigation",
        "planning",
        "pre_execution",
        "during_execution",
        "after_execution",
        "failure_recovery",
        "completion",
    }
    assert mcp_server.validate_tool_arguments(
        "lbe",
        {"operation": "context", "workspace": "project", "intent": "Implement and verify lifecycle guidance"},
    ) == []
    assert "lbe operation=context" in mcp_server.BIRDEYE_MCP_INSTRUCTIONS


def test_registered_mutation_requires_intent(tmp_path):
    from source.workspace import workspace_bridge

    cfg = tmp_path / "config.json"
    cfg.write_text(
        '{"roots":[{"id":"project","class":"workspace","permission":"write_allowed","path":"'
        + str(tmp_path / "project").replace("\\", "\\\\")
        + '"}]}',
        encoding="utf-8",
    )
    root = tmp_path / "project"
    root.mkdir()
    workspace = workspace_bridge.Workspace(
        name="project",
        path=root,
        permission="write_allowed",
        git_enabled=False,
        machine="",
        registered=True,
        allow_external_paths=False,
    )

    class Ledger:
        pass

    with pytest.raises(workspace_bridge.BridgeError, match="MUTATION_INTENT_REQUIRED"):
        workspace_bridge._validate_registered_mutation_contract(
            cfg,
            workspace,
            (sys.executable, "-c", "print('change')"),
            intent=None,
            task_id=None,
            ledger=Ledger(),
        )


def test_lbe_preflight_is_bound_to_workspace_intent_and_task(tmp_path, monkeypatch):
    ctx = _context(tmp_path)
    monkeypatch.setattr(integration, "_load_context", lambda: ctx)
    monkeypatch.setattr(integration, "inspect_file", lambda _ctx, path: {"content": ""})
    monkeypatch.setattr(
        integration,
        "lbe_evidence_search",
        lambda workspace, query, max_results=10: {
            "ok": True,
            "evidence_package": {
                "workspace": workspace,
                "query": query,
                "current_workspace_evidence": [],
            },
        },
    )

    result = integration.lbe_preflight(
        "project",
        "implement lifecycle enforcement",
        "task-lifecycle-1",
    )

    assert result["ok"] is True
    preflight = result["preflight"]
    assert preflight["status"] == "PASS"
    assert preflight["workspace"] == "project"
    assert preflight["intent"] == "implement lifecycle enforcement"
    assert preflight["task_id"] == "task-lifecycle-1"
    assert len(preflight["sha256"]) == 64


def test_single_lbe_tool_is_registered_and_unconfigured_roots_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_or_build_archive(tmp_path, monkeypatch)
    from source.mcp import mcp_server

    names = {definition["name"] for definition in mcp_server._TOOL_DEFINITIONS}
    assert "lbe" in names
    assert not {name for name in names if name.startswith("lbe_")}
    assert mcp_server.validate_tool_arguments("lbe", {"operation": "status"}) == []
    assert mcp_server.validate_tool_arguments("lbe", {})
    assert mcp_server.validate_tool_arguments("lbe", {"operation": "unknown"})
    assert mcp_server.validate_tool_arguments(
        "lbe", {"operation": "status", "surprise": True}
    )

    status_receipt = mcp_server.invoke("lbe", {"operation": "status"})
    assert status_receipt["ok"] is True
    assert status_receipt["transport"]["oracle_fallback"] is False

    with pytest.raises(GovernanceError, match="operation must be one of"):
        integration.invoke("unknown", {})
    with pytest.raises(GovernanceError, match="does not accept"):
        integration.invoke("status", {"query": "x"})
    with pytest.raises(GovernanceError, match="requires: workspace"):
        integration.invoke("profile", {})
    with pytest.raises(ValueError, match="validation_status must be"):
        integration.invoke("memory", {"query": "history", "validation_status": "unknown"})

    memory_receipt = integration.invoke(
        "memory", {"query": "task-completion:tui-task-turn", "validation_status": "unverified"}
    )
    assert len(memory_receipt["records"]) == 3
    assert memory_receipt["historical_only"] is True

    monkeypatch.setattr(
        integration,
        "_load_context",
        lambda: Context(config={}, governance={}, roots=()),
    )
    with pytest.raises(GovernanceError, match="not configured"):
        integration.invoke("profile", {"workspace": "missing"})


def test_control_center_diagnostics_surfaces_local_lbe_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from source.control import control_center_modules

    seen: list[tuple[str, dict[str, object]]] = []

    def fake_invoke(tool: str, params: dict[str, object]) -> dict[str, object]:
        seen.append((tool, dict(params)))
        if tool == "lbe":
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

    assert ("lbe", {"operation": "status"}) in seen
    assert diagnostics["lbe"]["ok"] is True
    assert diagnostics["lbe"]["memory_archive"]["memory_records"] == 16
