from pathlib import Path

from source.core.project_ledger import ProjectLedger


def test_record_owed_resolve_and_publication_gate(tmp_path: Path):
    ledger = ProjectLedger(tmp_path)

    recorded = ledger.record_task(
        task_id="task-local",
        title="Complete BirdEye local acceptance",
        workspace="BirdEye",
        requirements=["Verify restart", "Preserve source"],
        evidence={"health": "ok"},
    )
    assert recorded["ok"] is True

    blocked = ledger.publication_gate(target="project-memory", evidence={"status": "pending"})
    assert blocked["ready"] is True

    owed = ledger.owe(
        task_id="task-local",
        area="Project Memory",
        description="Publish verified acceptance evidence",
        evidence={"backend": "offline"},
    )
    assert owed["ok"] is True

    blocked = ledger.publication_gate(target="project-memory", evidence={"status": "blocked"})
    assert blocked["ready"] is False
    assert blocked["open_owed_count"] == 1

    resolved = ledger.resolve_owed(
        owed_id=owed["owed_id"],
        evidence={"backend": "connected", "readback": "verified"},
    )
    assert resolved["ok"] is True

    ready = ledger.publication_gate(target="project-memory", evidence={"status": "published"})
    assert ready["ready"] is True

    status = ledger.status(task_id="task-local")
    assert status["task_count"] == 1
    assert status["open_owed_count"] == 0
    assert status["owed_items"][0]["status"] == "resolved"


def test_complete_task_requires_verified_execution_and_resolved_owed(tmp_path: Path):
    import json
    from source.evidence.execution_evidence import ExecutionHistory

    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="t-1", title="Verify job", workspace="project")

    # Cannot complete before any execution receipt is bound.
    missing = ledger.complete_task(task_id="t-1")
    assert missing["ok"] is False
    assert missing["error"] == "missing_execution_receipt"

    # A failing execution opens an execution-verification obligation and blocks completion.
    ledger.record_execution(
        task_id="t-1",
        workspace="project",
        execution_id="exec-fail",
        argv=["python", "-c", "raise SystemExit(1)"],
        exit_code=1,
        timed_out=False,
        overall_evidence="FAILED",
        evaluation_status="FAIL",
        requirement_status=None,
        receipt_path=None,
        receipt_sha256=None,
        event_history_sha256=None,
    )
    blocked = ledger.complete_task(task_id="t-1")
    assert blocked["ok"] is False
    assert blocked["status"] == "BLOCKED"
    assert blocked["open_owed_count"] == 1

    # A verified execution receipt auto-resolves the execution-verification obligation and enables completion.
    history = ExecutionHistory(tmp_path, "project", ["python", "--version"])
    finalized = history.finalize(tmp_path, {"exit_code": 0, "overall_evidence": "PROVEN", "task_id": "t-1"})
    ledger.record_execution(
        task_id="t-1",
        workspace="project",
        execution_id=finalized["execution_id"],
        argv=["python", "--version"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status=None,
        receipt_path=finalized["receipt_path"],
        receipt_sha256=finalized["receipt_sha256"],
        event_history_sha256=finalized["event_history_sha256"],
    )
    done = ledger.complete_task(task_id="t-1", summary="Verified clean", target="project")
    assert done["ok"] is True
    assert done["status"] == "completed"
    assert done["publication"]["ready"] is True

    # Tampered receipt cannot be used to complete a task.
    ledger.record_task(task_id="t-2", title="Tamper test", workspace="project")
    h2 = ExecutionHistory(tmp_path, "project", ["python", "--version"])
    f2 = h2.finalize(tmp_path, {"exit_code": 0, "overall_evidence": "PROVEN", "task_id": "t-2"})
    ledger.record_execution(
        task_id="t-2",
        workspace="project",
        execution_id=f2["execution_id"],
        argv=["python", "--version"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status=None,
        receipt_path=f2["receipt_path"],
        receipt_sha256=f2["receipt_sha256"],
        event_history_sha256=f2["event_history_sha256"],
    )
    receipt_file = Path(f2["receipt_path"])
    data = json.loads(receipt_file.read_text(encoding="utf-8"))
    data["exit_code"] = 99
    receipt_file.write_text(json.dumps(data), encoding="utf-8")
    tampered = ledger.complete_task(task_id="t-2")
    assert tampered["ok"] is False
    assert tampered["error"] == "unverified_execution_receipt"
