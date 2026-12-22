from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from agent import Context, KnowledgeRoot
from lbe_system import integration as lbe_integration
from source.core.project_ledger import ProjectLedger
from source.evidence.execution_evidence import ExecutionHistory, task_snapshot
from source.mcp import mcp_server as bird
from source.workspace import workspace_bridge as bridge


def test_duplicate_execution_and_owed_writes_are_idempotent_across_receipt_paths(tmp_path: Path) -> None:
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="dup-task", title="Prevent duplicate writes", workspace="main")

    first = ledger.record_execution(
        task_id="dup-task",
        workspace="main",
        execution_id="bird-20261218-100000-aaaaaaaa",
        argv=["python", "-c", "raise SystemExit(1)"],
        exit_code=1,
        timed_out=False,
        overall_evidence="FAILED",
        evaluation_status="FAIL",
        requirement_status=None,
        receipt_path=r"\\10.78.0.1\Birdeye_MCP\current\state\executions\bird-20261218-100000-aaaaaaaa\receipt.json",
        receipt_sha256="deadbeef" * 8,
        event_history_sha256="cafebabe" * 8,
    )
    second = ledger.record_execution(
        task_id="dup-task",
        workspace="main",
        execution_id="bird-20261218-100000-aaaaaaaa",
        argv=["python", "-c", "raise SystemExit(1)"],
        exit_code=1,
        timed_out=False,
        overall_evidence="FAILED",
        evaluation_status="FAIL",
        requirement_status=None,
        receipt_path="/srv/Birdeye_MCP/current/state/executions/bird-20261218-100000-aaaaaaaa/receipt.json",
        receipt_sha256="deadbeef" * 8,
        event_history_sha256="cafebabe" * 8,
    )
    assert second["replayed"] is True
    assert first["event_id"] == second["event_id"]

    # Calling owe() directly with the same execution_id/reason also stays idempotent.
    owe1 = ledger.owe(
        task_id="dup-task",
        area="execution-verification",
        description="Execution bird-20261218-100000-aaaaaaaa failed verification (exit_code=1)",
        evidence={"execution_id": "bird-20261218-100000-aaaaaaaa", "reason": "exit_code=1"},
    )
    assert owe1.get("replayed") is True

    full = ledger.status(task_id="dup-task", view="full")
    exec_events = [e for e in full["events"] if e["kind"] == "execution.recorded"]
    assert len(exec_events) == 1
    assert full["open_owed_count"] == 1


def test_task_continuity_resume_digest_and_lbe_context_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Acceptance test: 3 requirements, 5 executions including 1 failure, fresh-session resume."""
    state_dir = tmp_path / "state"
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    ledger = ProjectLedger(state_dir)
    ledger.record_task(
        task_id="resume-task",
        title="Task continuity verification",
        workspace="project",
        intent="Verify cross-session continuity",
        requirements=["req-1", "req-2", "req-3"],
    )

    receipts = []
    for idx in range(5):
        failed = idx == 2
        history = ExecutionHistory(state_dir, "project", ["python", "-c", f"print({idx})"])
        finalized = history.finalize(
            state_dir,
            {
                "task_id": "resume-task",
                "exit_code": 1 if failed else 0,
                "timed_out": False,
                "overall_evidence": "FAILED" if failed else "PROVEN",
            },
        )
        receipts.append(finalized)
        req_eval = None
        if idx == 1:
            req_eval = {
                "status": "WORKING",
                "requirements": [
                    {"requirement_id": "req-1", "status": "WORKING", "acceptance_satisfied": True, "audit_finding": "PASS"}
                ],
            }
        ledger.record_execution(
            task_id="resume-task",
            workspace="project",
            execution_id=finalized["execution_id"],
            argv=["python", "-c", f"print({idx})"],
            exit_code=1 if failed else 0,
            timed_out=False,
            overall_evidence="FAILED" if failed else "PROVEN",
            evaluation_status="FAIL" if failed else "PASS",
            requirement_status="WORKING" if idx == 1 else None,
            requirement_evaluation=req_eval,
            receipt_path=finalized["receipt_path"],
            receipt_sha256=finalized["receipt_sha256"],
            event_history_sha256=finalized["event_history_sha256"],
        )
        # Replay the failing execution with an alternate path to confirm zero duplication.
        if failed:
            ledger.record_execution(
                task_id="resume-task",
                workspace="project",
                execution_id=finalized["execution_id"],
                argv=["python", "-c", f"print({idx})"],
                exit_code=1,
                timed_out=False,
                overall_evidence="FAILED",
                evaluation_status="FAIL",
                requirement_status=None,
                receipt_path="/alt/path/receipt.json",
                receipt_sha256=finalized["receipt_sha256"],
                event_history_sha256=finalized["event_history_sha256"],
            )

    # Fresh session: new ProjectLedger instance reads summary view & continuity digest.
    fresh_ledger = ProjectLedger(state_dir)
    summary = fresh_ledger.status(task_id="resume-task", view="summary")
    assert summary["view"] == "summary"
    assert summary["task_count"] == 1
    continuity = summary["continuity"]
    assert continuity["execution_count"] == 5
    assert continuity["unverified_requirements"] == ["req-2", "req-3"]
    assert len(continuity["prior_failures"]) == 1
    assert continuity["prior_failures"][0]["count"] == 1
    assert continuity["prior_failures"][0]["signature"] == "exit_code=1"
    assert continuity["last_verified_execution"]["receipt_sha256"] == receipts[-1]["receipt_sha256"]
    assert Path(continuity["last_verified_execution"]["receipt_path"]).is_file()

    # lbe(operation="context", task_id=...) embeds the derived digest without storing new state.
    ctx = Context(
        config={},
        governance={"allowed_read_paths": ["."], "forbidden_globs": []},
        roots=(KnowledgeRoot("project", ws_dir, "workspace"),),
    )
    monkeypatch.setattr(lbe_integration, "_load_context", lambda: ctx)
    monkeypatch.setattr(lbe_integration, "inspect_file", lambda _ctx, _path: {"content": ""})
    monkeypatch.setattr(bird, "_active_project_ledger", lambda: fresh_ledger)
    context_res = lbe_integration.invoke(
        "context",
        {"workspace": "project", "intent": "Resume verification", "task_id": "resume-task"},
    )
    assert context_res["ok"] is True
    assert context_res["task_continuity"]["ok"] is True
    assert context_res["task_continuity"]["unverified_requirements"] == ["req-2", "req-3"]
    assert len(context_res["task_continuity"]["prior_failures"]) == 1


def test_read_only_command_classification_and_no_false_contract_owed_items(local_workspace) -> None:
    root, cfg = local_workspace
    assert bridge._is_read_only_command(("ls", "-la", ".")) is True
    assert bridge._is_read_only_command(("sed", "-n", "1,20p", "file.py")) is True
    assert bridge._is_read_only_command(("sed", "-i", "s/a/b/", "file.py")) is False
    assert bridge._is_read_only_command(("git", "-C", str(root), "status")) is True
    assert bridge._is_read_only_command(("git", "-C", str(root), "branch", "-D", "old")) is False
    assert bridge._is_read_only_command(("taskkill.exe", "/PID", "99999999")) is False
    assert bridge._is_read_only_command((sys.executable, "-B", "-c", "print('test')")) is True
    assert bridge._is_read_only_command((sys.executable, "-B", "-c", "open('x', 'w').write('bad')")) is False

    state_dir = cfg.parent / "state"
    ledger = ProjectLedger(state_dir, config_path=cfg)
    ledger.record_task(
        task_id="repair-task",
        title="Investigate BirdEye without owner signature yet",
        workspace="project",
        requirements=["fix-bug"],
    )

    # task_snapshot must never emit a raw KeyError when governance.json lacks task_owner_signatures.
    snap = task_snapshot(cfg, state_dir, root, "project", "repair-task", None)
    assert "KeyError" not in str(snap.get("reason", ""))
    assert snap.get("contract_state") == "unsigned"

    # A read-only investigative command bound to repair-task succeeds and opens 0 bogus owed items.
    res = bird.invoke(
        "workspace_run",
        {
            "workspace": "project",
            "task_id": "repair-task",
            "argv": [sys.executable, "--version"],
            "intent": "inspect python version",
        },
    )
    assert res["ok"] is True
    assert res.get("status") != "NOT WORKING"
    assert res["authority"]["mutation"] is False
    assert "governance_assessment" not in res["authority"]
    assert "lbe_rationale" not in res["authority"]
    assert res["lifecycle_layers"]["authorization"] == "ALLOW"
    assert res["lifecycle_layers"]["execution"] == "completed"
    assert res["lifecycle_layers"]["requirement_acceptance"] == "UNVERIFIED"
    assert res["lifecycle_layers"]["task_completion"] == "in_progress"
    assert res["requirement_evaluation"]["investigative_step"] is True
    assert ledger.status(task_id="repair-task", view="full")["open_owed_count"] == 0

    # Real task completion gate remains strictly enforced and cannot close without acceptance proof.
    completion = ledger.complete_task(task_id="repair-task")
    assert completion["ok"] is False


def test_execution_tracking_task_does_not_fail_on_explicit_task_id(local_workspace) -> None:
    root, cfg = local_workspace
    state_dir = cfg.parent / "state"
    ledger = ProjectLedger(state_dir, config_path=cfg)
    ledger.record_task(task_id="diag-track", title="Diagnostic run", workspace="project")

    res = bird.invoke(
        "workspace_run",
        {
            "workspace": "project",
            "task_id": "diag-track",
            "argv": [sys.executable, "--version"],
            "intent": "check runtime",
        },
    )
    assert res["ok"] is True
    assert res.get("status") != "NOT WORKING"
    assert res["lifecycle_layers"]["execution"] == "completed"
    assert res["requirement_evaluation"]["status"] == "NOT_APPLICABLE"
    assert res["requirement_evaluation"]["contract_applicable"] is False
    assert ledger.status(task_id="diag-track", view="full")["open_owed_count"] == 0


def test_missing_executable_returns_actionable_recovery_without_bloated_duplicates(local_workspace) -> None:
    _, cfg = local_workspace
    res = bird.invoke(
        "workspace_run",
        {
            "workspace": "project",
            "argv": ["__definitely_missing_executable_birdeye_test__"],
            "intent": "probe missing binary",
        },
    )
    assert res["ok"] is False
    assert res["error_code"] == "TOOL_EXECUTION_FAILED"
    assert res["recovery"] is not None
    assert "workspace_identity" in res["recovery"]
    assert "governance_assessment" not in res
    assert "governance_assessment" not in res["authority"]


def test_lbe_workspace_root_resolves_local_machine_alias(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from source.adapters import machine_ssh_target

    ctx = Context(config={}, governance={}, roots=())
    monkeypatch.setattr(lbe_integration, "_load_context", lambda: ctx)
    monkeypatch.setattr(
        machine_ssh_target,
        "resolve_local_machine_alias_root",
        lambda name, _cfg, _base: tmp_path if name == "oracle" else None,
    )
    _, resolved = lbe_integration._workspace_root("oracle")
    assert resolved.name == "oracle"
    assert resolved.path == tmp_path
    assert resolved.root_class == "workspace"


def test_continuation_advice_separates_execution_failure_from_task_acceptance() -> None:
    digest = {"open_owed_count": 0}

    # Outer ok=False can mean contract acceptance is still unverified even
    # though the command itself completed successfully.
    successful_but_unaccepted = {
        "ok": False,
        "exit_code": 0,
        "lifecycle_layers": {"execution": "completed"},
    }
    next_action = bird._continuation_next_action(
        successful_but_unaccepted, digest, tracking=False, accepted=False
    )
    assert "Recover or reconcile the failed operation" not in next_action
    assert "verify remaining requirements" in next_action

    failed = {
        "ok": False,
        "exit_code": 7,
        "lifecycle_layers": {"execution": "failed"},
    }
    assert "Recover or reconcile the failed operation" in bird._continuation_next_action(
        failed, digest, tracking=False, accepted=False
    )

    owed = {"open_owed_count": 2}
    action = bird._continuation_next_action(
        successful_but_unaccepted, owed, tracking=False, accepted=False
    )
    assert "requirement-bound evidence" in action
    assert "Recover or reconcile the failed operation" not in action
