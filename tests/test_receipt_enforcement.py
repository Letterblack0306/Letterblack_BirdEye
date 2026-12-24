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


def test_bidirectional_consumer_acceptance_enforced(tmp_path: Path):
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(
        task_id="job-bidir",
        title="Deliver asset to consumer",
        workspace="main",
        intent="deliver verified artifact",
        evidence={"required_consumer": "LBE Creative Engine"},
    )
    exec_id, final = _make_verified_receipt(tmp_path, "job-bidir")
    ledger.record_execution(
        task_id="job-bidir",
        workspace="main",
        execution_id=exec_id,
        argv=["python", "build.py"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status="WORKING",
        receipt_path=final["receipt_path"],
        receipt_sha256=final["receipt_sha256"],
        event_history_sha256=final["event_history_sha256"],
    )

    # Producer alone cannot close task when consumer acceptance is required
    early = ledger.complete_task(task_id="job-bidir", summary="producer built artifact")
    assert early["ok"] is False
    assert early["status"] == "OPEN"
    assert early["task_status"] == "in_progress"
    assert early["error"] == "missing_consumer_acceptance"
    assert early["needs"] and "LBE Creative Engine" in early["needs"][0]

    # Missing consumer identity rejected
    no_consumer = ledger.record_evidence(
        task_id="job-bidir",
        kind="consumer.acceptance",
        summary="accepted output",
        execution_id=exec_id,
        receipt_sha256=final["receipt_sha256"],
        details={},
    )
    assert no_consumer["ok"] is False and no_consumer["error"] == "missing_consumer_identity"

    # Consumer acceptance recorded -> task can now close
    accepted = ledger.record_evidence(
        task_id="job-bidir",
        kind="consumer.acceptance",
        summary="LBE Creative Engine loaded and validated artifact",
        execution_id=exec_id,
        receipt_sha256=final["receipt_sha256"],
        details={"consumer": "LBE Creative Engine"},
    )
    assert accepted["ok"] is True

    digest = ledger.task_continuity_digest("job-bidir")
    assert len(digest["evidence_receipts"]["consumer.acceptance"]) == 1

    closed = ledger.complete_task(task_id="job-bidir", summary="producer and consumer verified")
    assert closed["ok"] is True and closed["status"] == "completed"


def test_concurrent_change_attribution_warning(tmp_path: Path):
    from source.evidence.execution_evidence import build_execution_receipt

    before = {
        "is_repository": True,
        "verified": True,
        "error": None,
        "head": "abc123",
        "branch": "master",
        "changed_paths": ["other_agent_file.py"],
        "dirty_file_sha256": {"other_agent_file.py": "1" * 64},
        "dirty_file_hashes_truncated": False,
        "untracked_truncated": False,
        "diff_state_sha256": "a" * 64,
    }
    after = {
        **before,
        "changed_paths": ["other_agent_file.py", "concurrent_edit.py"],
        "dirty_file_sha256": {"other_agent_file.py": "1" * 64, "concurrent_edit.py": "2" * 64},
        "diff_state_sha256": "b" * 64,
    }
    rec = build_execution_receipt(
        root=tmp_path,
        argv=["git", "status"],
        exit_code=0,
        timed_out=False,
        stdout="",
        stderr="",
        started_at="2026-12-23T00:00:00+00:00",
        completed_at="2026-12-23T00:00:01+00:00",
        elapsed_seconds=1.0,
        before=before,
        after=after,
    )
    assert rec["concurrent_dirty_state_detected"] is True
    assert rec["mutation_attribution"] == "observed_unattributed"
    assert "preexisting dirty path(s)" in rec["concurrent_change_warning"]


def test_unverified_and_partially_verified_dodge_words_rejected(tmp_path: Path):
    from source.mcp import mcp_server

    assert "Final verdicts must be WORKING or NOT WORKING" in mcp_server.BIRDEYE_MCP_INSTRUCTIONS

    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="job-dodge", title="Check verdict discipline", workspace="main", intent="verify")
    owed = ledger.owe(task_id="job-dodge", area="documentation", description="Check doc")
    for dodge in ("partially verified", "untested", "not verified", "incomplete"):
        r = ledger.resolve_owed(owed_id=owed["owed_id"], evidence={"status": dodge})
        assert r["ok"] is False and r["error"] == "vague_receipt_evidence" and r["status"] == "OPEN"

    digest = ledger.task_continuity_digest("job-dodge")
    assert digest["lifecycle_state"] == "open_with_owed_items"


def test_local_workspace_policy_uses_realpath_containment(tmp_path: Path, monkeypatch):
    from source.adapters.windows_runtime_sync import REMOTE_LOCAL_POLICY_SNIPPET

    approved = tmp_path / "approved_ws"
    outside = tmp_path / "outside_secret"
    approved.mkdir()
    outside.mkdir()
    link = approved / "escape_link"
    link.symlink_to(outside, target_is_directory=True)

    pol_dir = tmp_path / "localappdata" / "BirdEye"
    pol_dir.mkdir(parents=True)
    (pol_dir / "local-access-policy.json").write_text(
        __import__("json").dumps({
            "schema_version": 1,
            "system_access": False,
            "paused": False,
            "allowed_paths": [{"path": str(approved), "permission": "write_allowed", "lbe_enabled": True}],
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))

    ns = {"Path": Path, "os": __import__("os"), "json": __import__("json"), "socket": __import__("socket")}
    exec(REMOTE_LOCAL_POLICY_SNIPPET, ns)
    check = ns["_check_local_workspace_policy"]

    # Genuine subfolder inside approved workspace is allowed
    sub = approved / "sub"
    sub.mkdir()
    deny_ok, ctx_ok = check(str(sub))
    assert deny_ok is None and ctx_ok["permission"] == "write_allowed"

    # Symlink inside approved workspace pointing outside must be DENIED via realpath
    deny_esc, ctx_esc = check(str(link))
    assert deny_esc is not None and deny_esc["error"] == "LOCAL_WORKSPACE_POLICY_DENY"
    assert ctx_esc is None

 
# Real subprocess coverage: synchronization uses a ready marker and release marker
# outside the observed repository, rather than timing-dependent sleeps.
import pytest

@pytest.mark.parametrize("dirty", [False, True])
@pytest.mark.parametrize("command_change,external_change", [(False,False),(True,False),(False,True),(True,True)])
def test_real_process_receipt_attribution(tmp_path, dirty, command_change, external_change):
    import subprocess
    import sys
    from source.evidence.execution_evidence import capture_diff_state, build_execution_receipt
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git","init","-q",str(root)], check=True)
    (root / "tracked").write_text("base")
    subprocess.run(["git","-C",str(root),"add","."], check=True)
    subprocess.run(["git","-C",str(root),"-c","user.name=Test","-c","user.email=test@example.invalid","commit","-qm","base"], check=True)
    if dirty:
        (root / "tracked").write_text("dirty")
    before = capture_diff_state(root)
    child = """import sys
from pathlib import Path
if sys.argv[1] == 'True':
    Path('command').write_text('command')
Path(sys.argv[2]).touch(); print('ready', flush=True)
assert sys.stdin.readline().strip() == 'release'
"""
    argv = [sys.executable, "-c", child, str(command_change), str(tmp_path / "ready")]
    # The command remains alive until the independent external process finishes.
    with subprocess.Popen(argv, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
        try:
            # External process waits for command readiness using a pipe handshake.
            import time
            deadline = time.monotonic() + 10
            while not (tmp_path / "ready").exists():
                assert proc.poll() is None, "command exited before handshake"
                assert time.monotonic() < deadline, "command readiness timed out"
                time.sleep(.01)
            subprocess.run([sys.executable,"-c","from pathlib import Path; import sys; Path('external').write_text('external') if sys.argv[1]=='True' else None",str(external_change)],cwd=root,check=True,timeout=10)
            out, err = proc.communicate("release\n", timeout=10)
            assert proc.returncode == 0, err
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
    after = capture_diff_state(root)
    receipt = build_execution_receipt(root=root,argv=argv,exit_code=0,timed_out=False,stdout="ready\n"+out,stderr=err,started_at="2026-12-24T00:00:00+00:00",completed_at="2026-12-24T00:00:01+00:00",elapsed_seconds=1,before=before,after=after)
    changed = command_change or external_change
    assert receipt["receipt_semantics_version"] == 2
    assert receipt["workspace_changed_during_execution"] is changed
    assert receipt["workspace_changed_by_command"] is (None if changed else False)
    assert receipt["mutation_attribution"] == ("observed_unattributed" if changed else "none_observed")
    assert set(receipt["observed_introduced_paths"]) == ({"command"} if command_change else set()) | ({"external"} if external_change else set())
