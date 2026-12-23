"""Tests enforcing mandatory verified receipts on owed-item resolution and task completion."""
from __future__ import annotations

from pathlib import Path

from source.core.project_ledger import ProjectLedger
from source.evidence.execution_evidence import ExecutionHistory


def _make_verified_receipt(state: Path, task_id: str, workspace: str = "main") -> tuple[str, dict]:
    h = ExecutionHistory(state, workspace, ["git", "status"])
    final = h.finalize(
        state,
        {
            "task_id": task_id,
            "exit_code": 0,
            "timed_out": False,
            "overall_evidence": "PROVEN",
            "evaluation": {"status": "PASS"},
        },
    )
    return h.execution_id, final


def test_resolve_owed_enforces_real_verified_receipt(tmp_path: Path):
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="job-1", title="Verify fix", workspace="main", intent="fix bug")
    owed = ledger.owe(task_id="job-1", area="execution-verification", description="Prior command timed out")
    oid = owed["owed_id"]

    # Empty / missing evidence rejected (informative: task/owed remains OPEN with needs)
    r_empty = ledger.resolve_owed(owed_id=oid, evidence={})
    assert r_empty["ok"] is False and r_empty["error"] == "missing_receipt_evidence"
    assert r_empty["status"] == "OPEN" and r_empty["needs"]

    # Vague placeholder words ("unknown", "n/a", "unverified") rejected even on non-execution owed items
    other_owed = ledger.owe(task_id="job-1", area="documentation", description="Verify docs")
    r_vague = ledger.resolve_owed(owed_id=other_owed["owed_id"], evidence={"status": "unknown"})
    assert r_vague["ok"] is False and r_vague["error"] == "vague_receipt_evidence"
    assert r_vague["status"] == "OPEN" and r_vague["needs"]
    r_na = ledger.resolve_owed(owed_id=other_owed["owed_id"], evidence={"note": "n/a"})
    assert r_na["ok"] is False and r_na["error"] == "vague_receipt_evidence"

    # Missing execution_id / receipt_sha256 rejected
    r_no_id = ledger.resolve_owed(owed_id=oid, evidence={"note": "checked output manually"})
    assert r_no_id["ok"] is False and r_no_id["error"] == "missing_execution_receipt"

    # Fabricated receipt rejected
    r_fake = ledger.resolve_owed(owed_id=oid, evidence={"execution_id": "bird-fake", "receipt_sha256": "0" * 64})
    assert r_fake["ok"] is False and r_fake["error"] == "unverified_receipt_evidence"

    # Real verified execution receipt succeeds
    exec_id, final = _make_verified_receipt(tmp_path, "job-1")
    ledger.record_execution(
        task_id="job-1",
        workspace="main",
        execution_id=exec_id,
        argv=["git", "status"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status="WORKING",
        receipt_path=final["receipt_path"],
        receipt_sha256=final["receipt_sha256"],
        event_history_sha256=final["event_history_sha256"],
    )
    r_ok = ledger.resolve_owed(
        owed_id=oid,
        evidence={"execution_id": exec_id, "receipt_sha256": final["receipt_sha256"]},
    )
    assert r_ok["ok"] is True and r_ok["status"] == "resolved"


def test_complete_task_rejects_mismatched_cited_receipt(tmp_path: Path):
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="job-2", title="Verify fix", workspace="main", intent="fix bug")
    exec_id, final = _make_verified_receipt(tmp_path, "job-2")
    ledger.record_execution(
        task_id="job-2",
        workspace="main",
        execution_id=exec_id,
        argv=["git", "status"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status="WORKING",
        receipt_path=final["receipt_path"],
        receipt_sha256=final["receipt_sha256"],
        event_history_sha256=final["event_history_sha256"],
    )
    bad = ledger.complete_task(
        task_id="job-2",
        summary="done",
        evidence={"execution_id": "bird-stale-wrong", "receipt_sha256": final["receipt_sha256"]},
    )
    assert bad["ok"] is False and bad["error"] == "cited_receipt_mismatch"

    good = ledger.complete_task(
        task_id="job-2",
        summary="done",
        evidence={"execution_id": exec_id, "receipt_sha256": final["receipt_sha256"]},
    )
    assert good["ok"] is True


def test_typed_receipt_evidence_enforced_and_surfaced(tmp_path: Path):
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="job-3", title="Run test and runtime checks", workspace="main", intent="verify")

    bad_kind = ledger.record_evidence(
        task_id="job-3",
        kind="madeup.evidence",
        summary="ran pytest",
        execution_id="bird-1",
        receipt_sha256="a" * 64,
    )
    assert bad_kind["ok"] is False and bad_kind["error"] == "invalid_evidence_kind"

    vague = ledger.record_evidence(
        task_id="job-3",
        kind="test.evidence",
        summary="unknown",
        execution_id="bird-1",
        receipt_sha256="a" * 64,
    )
    assert vague["ok"] is False and vague["error"] == "vague_receipt_evidence"

    fake = ledger.record_evidence(
        task_id="job-3",
        kind="test.evidence",
        summary="pytest passed 12 tests",
        execution_id="bird-fake",
        receipt_sha256="0" * 64,
    )
    assert fake["ok"] is False and fake["error"] == "unverified_receipt_evidence"

    # Real verified execution receipt succeeds for test/integration/runtime evidence
    exec_id, final = _make_verified_receipt(tmp_path, "job-3")
    ledger.record_execution(
        task_id="job-3",
        workspace="main",
        execution_id=exec_id,
        argv=["pytest", "-q"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status="WORKING",
        receipt_path=final["receipt_path"],
        receipt_sha256=final["receipt_sha256"],
        event_history_sha256=final["event_history_sha256"],
    )
    for kind, msg in (
        ("test", "pytest passed 39 tests"),
        ("integration.evidence", "live HTTP MCP check passed"),
        ("runtime.evidence", "birdeye-mcp.service active on Oracle"),
    ):
        rec = ledger.record_evidence(
            task_id="job-3",
            kind=kind,
            summary=msg,
            execution_id=exec_id,
            receipt_sha256=final["receipt_sha256"],
        )
        assert rec["ok"] is True

    digest = ledger.task_continuity_digest("job-3")
    assert digest["ok"] is True
    ev = digest["evidence_receipts"]
    assert len(ev["test.evidence"]) == 1
    assert len(ev["integration.evidence"]) == 1
    assert len(ev["runtime.evidence"]) == 1
    assert ev["test.evidence"][0]["execution_id"] == exec_id


def test_http_principal_binding_scope_fallback():
    import types as pytypes
    import http_mcp_server

    principal = {"user_id": "owner-oracle", "role": "admin", "scopes": ["mcp:read", "mcp:write"]}
    fake_request = pytypes.SimpleNamespace(scope={"birdeye_principal": principal})
    fake_ctx = pytypes.SimpleNamespace(request_context=pytypes.SimpleNamespace(request=fake_request))
    fake_server = pytypes.SimpleNamespace(request_context=pytypes.SimpleNamespace(request=fake_request))

    assert http_mcp_server._AUTHENTICATED_PRINCIPAL.get() is None
    assert http_mcp_server._resolve_request_principal(fake_ctx, None) == principal
    assert http_mcp_server._resolve_request_principal(None, fake_server) == principal

    receipt = http_mcp_server._agreement_enforcement_receipt(
        "birdeye_status", {}, principal, "ALLOW"
    )
    assert receipt["principal_bound"] is True
    assert receipt["principal"] == "owner-oracle"


def test_workspace_run_timeout_sets_completion_allowed_false(monkeypatch):
    from source.mcp import mcp_server

    monkeypatch.setattr(
        mcp_server,
        "_contract_invoke",
        lambda tool, params: {
            "ok": False,
            "timed_out": True,
            "exit_code": None,
            "execution_evidence": {"evidence_status": "VERIFIED"},
            "authority": {"decision": "ALLOW"},
        },
    )
    res = mcp_server.invoke("workspace_run", {"workspace": "main", "argv": ["sleep", "999"]})
    assert res["task_remains_open"] is True
    assert res["completion_allowed"] is False
    assert res["needs"] and "timed out" in res["needs"][0]
    assert "Task remains open" in res["continuity_note"]
