"""Tests for LET-74 earned blocked gate: runner receipts + >=2 distinct routes + quoted reason."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from source.core.project_ledger import ProjectLedger


def _record_exec(ledger: ProjectLedger, tmp_path: Path, task_id: str, exec_id: str, argv: list[str], stderr: str, exit_code: int = 1):
    rfile = tmp_path / f"{exec_id}.json"
    rfile.write_text(json.dumps({"execution_id": exec_id, "argv": argv, "exit_code": exit_code, "stderr": stderr}), encoding="utf-8")
    digest = hashlib.sha256(f"{task_id}:{exec_id}".encode("utf-8")).hexdigest()
    ledger.record_execution(
        task_id=task_id,
        workspace="main",
        execution_id=exec_id,
        argv=argv,
        exit_code=exit_code,
        timed_out=False,
        overall_evidence="FAILED",
        evaluation_status="FAIL",
        requirement_status="NOT WORKING",
        receipt_path=str(rfile),
        receipt_sha256=digest,
        event_history_sha256=digest,
        requirement_evaluation={"reason": stderr},
    )


def _task_status(ledger: ProjectLedger, task_id: str) -> str:
    return ledger.status(task_id=task_id)["tasks"][0]["status"]


def test_block_task_rejected_without_runner_receipts(tmp_path: Path):
    ledger = ProjectLedger(tmp_path / "state")
    ledger.record_task(task_id="t-no-receipts", title="Test task", workspace="main")

    res = ledger.block_task(
        task_id="t-no-receipts",
        quoted_reason="PermissionError: access denied to protected key",
        needed_from_owner="Grant read access to key",
    )
    assert res["ok"] is False
    assert res["status"] == "DENIED"
    assert res["error"] == "no_runner_receipts"
    assert _task_status(ledger, "t-no-receipts") == "in_progress"


def test_block_task_rejected_with_only_one_route_even_if_retried(tmp_path: Path):
    ledger = ProjectLedger(tmp_path / "state")
    ledger.record_task(task_id="t-one-route", title="Test task", workspace="main")
    _record_exec(ledger, tmp_path, "t-one-route", "bird-1", ["git", "status"], "fatal: not a git repository", 128)
    _record_exec(ledger, tmp_path, "t-one-route", "bird-2", ["git", "status"], "fatal: not a git repository", 128)

    res = ledger.block_task(
        task_id="t-one-route",
        quoted_reason="fatal: not a git repository",
        needed_from_owner="Confirm target repository path",
    )
    assert res["ok"] is False
    assert res["status"] == "DENIED"
    assert res["error"] == "insufficient_routes_tried"
    assert _task_status(ledger, "t-one-route") == "in_progress"


def test_block_task_rejected_on_vague_or_unquoted_reason(tmp_path: Path):
    ledger = ProjectLedger(tmp_path / "state")
    ledger.record_task(task_id="t-vague", title="Test task", workspace="main")
    _record_exec(ledger, tmp_path, "t-vague", "bird-1", ["python", "--version"], "LBE ESCALATE: owner approval required for protected secret", 1)
    _record_exec(ledger, tmp_path, "t-vague", "bird-2", ["git", "status"], "fatal: permission denied on key file", 1)

    vague = ledger.block_task(task_id="t-vague", quoted_reason="unknown", needed_from_owner="Help me")
    assert vague["ok"] is False and vague["error"] == "vague_blocked_reason"

    paraphrased = ledger.block_task(
        task_id="t-vague",
        quoted_reason="Something went wrong and I cannot continue",
        needed_from_owner="Approve secret access",
    )
    assert paraphrased["ok"] is False and paraphrased["error"] == "unquoted_blocked_reason"
    assert _task_status(ledger, "t-vague") == "in_progress"


def test_block_task_accepted_with_two_distinct_routes_and_quoted_error(tmp_path: Path):
    ledger = ProjectLedger(tmp_path / "state")
    ledger.record_task(task_id="t-earned", title="Test task", workspace="main")
    _record_exec(ledger, tmp_path, "t-earned", "bird-1", ["python", "-c", "open('secret')"], "LBE ESCALATE: owner approval required", 1)
    _record_exec(ledger, tmp_path, "t-earned", "bird-2", ["git", "diff"], "fatal: key unreadable without owner approval", 1)

    res = ledger.block_task(
        task_id="t-earned",
        quoted_reason="LBE ESCALATE: owner approval required",
        needed_from_owner="Explicit owner approval to read protected secret",
    )
    assert res["ok"] is True
    assert res["status"] == "blocked"
    assert res["routes_tried"] == 2
    assert len(res["runner_receipts"]) == 2
    assert res["runner_receipts"][0]["execution_id"] == "bird-1"
    assert res["runner_receipts"][1]["execution_id"] == "bird-2"
    assert _task_status(ledger, "t-earned") == "blocked"
