from pathlib import Path

import pytest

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


def test_execution_tracking_cannot_downgrade_a_registered_contract(tmp_path: Path):
    import json

    ledger = ProjectLedger(tmp_path)
    recorded = ledger.record_task(
        task_id="contract-mode",
        title="Contract task",
        workspace="project",
        requirements=["verify-effect"],
        evidence={"acceptance": {"artifacts": {"verify-effect": {"path": "effect"}}}},
    )
    assert recorded["task_mode"] == "contract"

    replaced = ledger.record_task(
        task_id="contract-mode",
        title="Attempted tracking downgrade",
        workspace="project",
        evidence={"task_mode": "execution_tracking"},
    )
    assert replaced["task_mode"] == "contract"
    task = ledger.status(task_id="contract-mode")["tasks"][0]
    assert json.loads(task["evidence_json"])["task_mode"] == "contract"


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


def _ledger_with_lbe_receipt(tmp_path: Path, monkeypatch, mutation: str | None = None):
    import json
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from source.core import project_ledger
    from source.evidence import execution_evidence
    from source.evidence.execution_evidence import ExecutionHistory

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    config_path = config_dir / "config.json"
    config_path.write_text(json.dumps({"schema_version": 2, "roots": [], "ssh_targets": []}), encoding="utf-8")
    root = tmp_path / "workspace"
    root.mkdir()
    state_dir = tmp_path / "state"
    ledger = ProjectLedger(state_dir, config_path=config_path)
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(project_ledger, "_owner_public_key", key.public_key().public_bytes_raw)

    task_id = "lbe-contract"
    requirement_id = "artifact"
    expected_hash = "a" * 64
    criterion = {"path": "artifact.txt", "sha256": expected_hash}
    recorded = ledger.record_task(
        task_id=task_id,
        title="Verify accepted artifact",
        workspace="project",
        owner="LBE",
        requirements=[requirement_id],
        evidence={
            "acceptance": {
                "root": str(root.resolve()),
                "source_revision": "revision-1",
                "artifacts": {requirement_id: criterion},
            }
        },
    )
    event = recorded["event"]
    signed_message = json.dumps(
        ["BirdEye/task-approval/v1", event["event_id"], event["payload_sha256"]],
        separators=(",", ":"),
    ).encode("ascii")
    governance_path = config_dir / "governance.json"
    governance_path.write_text(
        json.dumps({"task_owner_signatures": {task_id: key.sign(signed_message).hex()}}),
        encoding="utf-8",
    )

    history = ExecutionHistory(state_dir, "project", ["python", "--version"])
    execution_id = history.execution_id
    evaluation = {
        "scope": "task_acceptance",
        "task_id": task_id,
        "execution_id": execution_id,
        "task_closed": False,
        "status": "WORKING",
        "ledger_event_id": event["event_id"],
        "outcomes": {"requirement:artifact": "WORKING"},
        "completion_gate": {
            "status": "WORKING",
            "claimed_complete": False,
            "satisfied_requirement_ids": [requirement_id],
            "missing_requirement_ids": [],
            "failed_requirement_ids": [],
        },
        "requirements": [
            {
                "requirement_id": requirement_id,
                "status": "WORKING",
                "audit_finding": "PASS",
                "acceptance_satisfied": True,
                "criterion": criterion,
                "source_revision": "revision-1",
                "after": expected_hash,
                "evidence": [
                    {"kind": "task_contract", "reference": event["payload_sha256"]},
                    {"kind": "execution", "reference": execution_id},
                ],
            }
        ],
    }
    if mutation == "missing":
        evaluation = None
    elif mutation == "status":
        evaluation["status"] = "UNVERIFIED"
    elif mutation == "task_id":
        evaluation["task_id"] = "different-task"
    elif mutation == "execution_id":
        evaluation["execution_id"] = "different-execution"
    elif mutation == "contract_event":
        evaluation["ledger_event_id"] = "stale-contract-event"
    elif mutation == "requirement":
        evaluation["requirements"][0]["requirement_id"] = "different-requirement"
    elif mutation == "gate":
        evaluation["completion_gate"]["satisfied_requirement_ids"] = []
    elif mutation == "outcomes":
        evaluation["outcomes"] = {"requirement:artifact": "UNVERIFIED"}
    elif mutation == "source_revision":
        evaluation["requirements"][0]["source_revision"] = "stale-revision"
    elif mutation == "wrong_artifact_hash":
        evaluation["requirements"][0]["after"] = "b" * 64
    elif mutation == "stale_receipt":
        evaluation["requirements"][0]["after"] = "0" * 64

    receipt_fields = {
        "task_id": task_id,
        "exit_code": 0,
        "timed_out": False,
        "overall_evidence": "PROVEN",
    }
    if evaluation is not None:
        receipt_fields["requirement_evaluation"] = evaluation
    finalized = history.finalize(state_dir, receipt_fields)
    ledger.record_execution(
        task_id=task_id,
        workspace="project",
        execution_id=execution_id,
        argv=["python", "--version"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status="WORKING",
        requirement_evaluation=evaluation,
        receipt_path=finalized["receipt_path"],
        receipt_sha256=finalized["receipt_sha256"],
        event_history_sha256=finalized["event_history_sha256"],
    )
    current_hash = (
        "0" * 64 if mutation == "stale_observation"
        else "b" * 64 if mutation == "wrong_artifact_hash"
        else expected_hash
    )
    snapshot = (
        {"contract": None, "files": None}
        if mutation == "malformed_snapshot"
        else {"contract": {"event_id": event["event_id"]}, "files": {requirement_id: current_hash}}
    )
    monkeypatch.setattr(
        execution_evidence,
        "task_snapshot",
        lambda *_args, **_kwargs: snapshot,
    )
    if mutation == "invalid_signature":
        governance_path.write_text(
            json.dumps({"task_owner_signatures": {task_id: "0" * 128}}),
            encoding="utf-8",
        )
    return ledger, task_id


def test_lbe_verified_receipt_and_fresh_observation_close_contract_task(
    tmp_path: Path, monkeypatch
):
    ledger, task_id = _ledger_with_lbe_receipt(tmp_path, monkeypatch)

    completed = ledger.complete_task(task_id=task_id)

    assert completed["ok"] is True
    assert completed["acceptance_status"] == "WORKING"
    assert ledger.status(task_id=task_id)["tasks"][0]["status"] == "completed"


@pytest.mark.parametrize(
    "mutation",
    [
        "missing",
        "status",
        "task_id",
        "execution_id",
        "contract_event",
        "requirement",
        "gate",
        "outcomes",
        "source_revision",
        "wrong_artifact_hash",
        "stale_receipt",
        "stale_observation",
        "malformed_snapshot",
        "invalid_signature",
    ],
)
def test_invalid_or_stale_lbe_evidence_cannot_close_contract_task(
    tmp_path: Path, monkeypatch, mutation: str
):
    ledger, task_id = _ledger_with_lbe_receipt(tmp_path, monkeypatch, mutation)

    result = ledger.complete_task(task_id=task_id)

    assert result["ok"] is False
    assert result["error"] == "invalid_task_acceptance_evidence"
