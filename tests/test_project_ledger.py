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
    assert json.loads(task["requirements_json"]) == ["verify-effect"]
    assert "acceptance" in json.loads(task["evidence_json"])


def test_partial_task_update_preserves_original_intent_and_scope(tmp_path):
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="partial", title="Original", workspace="project", intent="Deliver the effect", requirements=["effect"], evidence={"original": True})
    ledger.record_task(task_id="partial", title="Progress", evidence={"progress": True})
    digest = ledger.task_continuity_digest("partial")
    assert digest["task"]["intent"] == "Deliver the effect"
    assert digest["task"]["workspace"] == "project"
    assert digest["unverified_requirements"] == ["effect"]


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
        argv=["python", "--version"],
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

    # An actual successful rerun of the same command resolves its obligation.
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
    assert done["publication"]["publication_scope"] == "task"
    assert done["publication"]["acceptance_status"] == "NOT_APPLICABLE"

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


def _ledger_with_lbe_receipt(tmp_path: Path, monkeypatch, mutation: str | None = None, *, real_observation=False):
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
    revision = "revision-1"
    if real_observation:
        import hashlib, subprocess
        artifact = root / "artifact.txt"
        artifact.write_text("actual acceptance artifact")
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "add", "artifact.txt"], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "commit", "-qm", "fixture"], cwd=root, check=True)
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        expected_hash = hashlib.sha256(artifact.read_bytes()).hexdigest()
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
                "source_revision": revision,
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
                "source_revision": revision,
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
    if not real_observation:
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


def test_explicit_task_publication_does_not_fall_back_to_unrelated_owed(tmp_path):
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="a", title="One", workspace="shared")
    ledger.record_task(task_id="b", title="Two", workspace="shared")
    ledger.owe(task_id="b", area="execution-verification", description="Unrelated")
    check = ledger.publication_gate(target="shared", evidence={"task_id": "a"})
    assert check["publication_scope"] == "task"
    assert check["open_owed_count"] == 0
    assert check["ready"] is False
    assert check["reason"] == "task completion not verified"
    unknown = ledger.publication_gate(target="shared", evidence={"task_id": "missing"})
    assert unknown["ready"] is False
    assert unknown["reason"] == "unknown task"
    assert ledger.publication_gate(target="shared")["open_owed_count"] == 1

@pytest.mark.parametrize("task_id", ["unfinished", "missing", "", "   "])
def test_task_status_and_publication_share_readiness(tmp_path, task_id):
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="unfinished", title="Unfinished", workspace="project")
    gate = ledger.publication_gate(target="project", evidence={"task_id": task_id})
    assert gate["ready"] is False
    for view in ("summary", "full"):
        status = ledger.status(task_id=task_id, view=view)
        assert status["publication_ready"] is False
        assert status["publication_scope"] == "task"
        assert status["outcome_accepted"] is False
        assert status["publication"]["reason"] == gate["reason"]


def test_update_preserves_requirements_even_if_explicitly_omitted(tmp_path):
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="t", title="Original", requirements=["R1", "R2"])
    for supplied in (["R1"], [], None, ["R3"]):
        ledger.record_task(task_id="t", title="Progress", requirements=supplied)
        reqs = ledger.task_continuity_digest("t")["unverified_requirements"]
        assert reqs[:2] == ["R1", "R2"]
    assert reqs == ["R1", "R2", "R3"]


def test_receipts_scoped_and_current_acceptance_rechecked(tmp_path, monkeypatch):
    ledger, task_id = _ledger_with_lbe_receipt(tmp_path, monkeypatch)
    ledger.record_task(task_id="unrelated", title="Unrelated", workspace="project")
    ledger.owe(task_id="unrelated", area="test", description="Unrelated obligation")
    done = ledger.complete_task(task_id=task_id)
    assert done["ok"] and done["publication"]["ready"]
    assert done["publication"]["outcome_accepted"]
    pub_id = done["publication"]["publication_id"]
    status = ledger.status(task_id=task_id, view="full")
    assert status["publication_ready"] and status["outcome_accepted"]
    receipt = next(r for r in status["publication_receipts"] if r["publication_id"] == pub_id)
    assert receipt["task_id"] == task_id
    assert receipt["publication_scope"] == "task"
    assert receipt["completion_scope"] == "contract"
    assert receipt["acceptance_status"] == "WORKING"
    assert receipt["completion_event_id"] == done["event"]["event_id"]
    assert ledger.status(task_id="unrelated", view="full")["publication_receipts"] == []
    from source.evidence import execution_evidence
    monkeypatch.setattr(execution_evidence, "task_snapshot", lambda *a, **kw: {"reason": "stale workspace"})
    assert ledger.status(task_id=task_id, view="summary")["publication_ready"] is False
    assert not ledger.publication_gate(target="project", evidence={"task_id": task_id})["ready"]
    assert not ledger.task_continuity_digest(task_id)["outcome_accepted"]


def test_existing_publication_records_migrate_without_inventing_task_scope(tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "project_ledger.sqlite3")
    db.execute("CREATE TABLE publication_receipts (publication_id TEXT PRIMARY KEY,target TEXT NOT NULL,status TEXT NOT NULL,evidence_sha256 TEXT,reason TEXT,observed_at TEXT NOT NULL)")
    db.execute("INSERT INTO publication_receipts VALUES ('old','project','ready','hash','old','2026-01-01')")
    db.commit()
    db.close()
    ledger = ProjectLedger(tmp_path)
    old = ledger.status()["publication_receipts"][0]
    assert old["publication_id"] == "old"
    assert old["task_id"] is None and old["publication_scope"] is None
    ledger.record_task(task_id="new", title="New", workspace="project")
    assert ledger.status(task_id="new")["publication_receipts"] == []
    assert ledger.publication_gate(target="project", evidence={"task_id":"new"})["ready"] is False


def test_completed_tracking_does_not_claim_outcome_and_tampering_invalidates_readiness(tmp_path):
    from source.evidence.execution_evidence import ExecutionHistory
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="tracking", title="Tracking", workspace="project")
    h = ExecutionHistory(tmp_path, "project", ["python", "--version"])
    r = h.finalize(tmp_path, {"exit_code": 0, "overall_evidence": "PROVEN", "task_id": "tracking"})
    ledger.record_execution(task_id="tracking", workspace="project", execution_id=r["execution_id"],
                            argv=["python", "--version"], exit_code=0, timed_out=False,
                            overall_evidence="PROVEN", evaluation_status="PASS", requirement_status=None,
                            receipt_path=r["receipt_path"], receipt_sha256=r["receipt_sha256"],
                            event_history_sha256=r["event_history_sha256"])
    done = ledger.complete_task(task_id="tracking")
    assert done["ok"] and done["publication"]["ready"]
    assert not done["publication"]["outcome_accepted"]
    assert ledger.status(task_id="tracking", view="summary")["publication"]["acceptance_status"] == "NOT_APPLICABLE"
    Path(r["receipt_path"]).write_text("{}")
    assert not ledger.status(task_id="tracking", view="full")["publication_ready"]
    assert not ledger.publication_gate(target="project", evidence={"task_id": "tracking"})["ready"]


def test_real_git_artifact_is_revalidated_after_closure(tmp_path, monkeypatch):
    ledger, task_id = _ledger_with_lbe_receipt(tmp_path, monkeypatch, real_observation=True)
    done = ledger.complete_task(task_id=task_id)
    assert done["ok"], done
    assert ledger.status(task_id=task_id, view="summary")["outcome_accepted"]
    (tmp_path / "workspace" / "artifact.txt").write_text("changed after acceptance")
    for view in ("summary", "full"):
        assert not ledger.status(task_id=task_id, view=view)["publication_ready"]
    assert not ledger.publication_gate(target="project", evidence={"task_id": task_id})["ready"]


def test_contract_owed_items_require_exact_requirement_evidence(tmp_path: Path):
    import json
    import sqlite3
    from source.evidence.execution_evidence import ExecutionHistory

    state = tmp_path / "state"
    ledger = ProjectLedger(state)
    task_id = "requirement-scoped-obligations"
    ledger.record_task(
        task_id=task_id,
        title="Verify independent requirements",
        workspace="project",
        requirements=["req-a", "req-b"],
    )

    initial_eval = {
        "scope": "task_acceptance",
        "task_id": task_id,
        "status": "UNVERIFIED",
        "completion_gate": {
            "status": "UNVERIFIED",
            "satisfied_requirement_ids": [],
            "missing_requirement_ids": ["req-a", "req-b"],
            "failed_requirement_ids": [],
        },
        "requirements": [
            {"requirement_id": "req-a", "status": "UNVERIFIED", "acceptance_satisfied": False},
            {"requirement_id": "req-b", "status": "UNVERIFIED", "acceptance_satisfied": False},
        ],
    }
    # Receipt execution IDs are generated by ExecutionHistory; bind the evaluation
    # to the exact generated identity before persisting the receipt.
    initial_history = ExecutionHistory(state, "project", ["python", "--version"])
    initial_eval["execution_id"] = initial_history.execution_id
    initial_receipt = initial_history.finalize(
        state,
        {"task_id": task_id, "exit_code": 0, "timed_out": False,
         "overall_evidence": "PROVEN", "requirement_evaluation": initial_eval},
    )
    ledger.record_execution(
        task_id=task_id, workspace="project", execution_id=initial_receipt["execution_id"],
        argv=["python", "--version"], exit_code=0, timed_out=False,
        overall_evidence="PROVEN", evaluation_status="PASS",
        requirement_status="UNVERIFIED", requirement_evaluation=initial_eval,
        receipt_path=initial_receipt["receipt_path"], receipt_sha256=initial_receipt["receipt_sha256"],
        event_history_sha256=initial_receipt["event_history_sha256"],
    )
    assert ledger.status(task_id=task_id, view="full")["open_owed_count"] == 2

    # A successful unrelated execution with requirement_status absent cannot
    # satisfy even a superficially matching evaluation payload.
    unrelated = ExecutionHistory(state, "project", ["python", "--version"])
    unrelated_eval = {
        "scope": "task_acceptance", "task_id": task_id,
        "execution_id": unrelated.execution_id, "status": "WORKING",
        "completion_gate": {"status": "WORKING", "satisfied_requirement_ids": ["req-a"],
                            "missing_requirement_ids": [], "failed_requirement_ids": []},
        "requirements": [{"requirement_id": "req-a", "status": "WORKING", "acceptance_satisfied": True}],
    }
    unrelated_receipt = unrelated.finalize(
        state, {"task_id": task_id, "exit_code": 0, "timed_out": False,
                "overall_evidence": "PROVEN", "requirement_evaluation": unrelated_eval},
    )
    ledger.record_execution(
        task_id=task_id, workspace="project", execution_id=unrelated_receipt["execution_id"],
        argv=["python", "--version"], exit_code=0, timed_out=False,
        overall_evidence="PROVEN", evaluation_status="PASS", requirement_status=None,
        requirement_evaluation=unrelated_eval, receipt_path=unrelated_receipt["receipt_path"],
        receipt_sha256=unrelated_receipt["receipt_sha256"],
        event_history_sha256=unrelated_receipt["event_history_sha256"],
    )
    assert ledger.status(task_id=task_id, view="full")["open_owed_count"] == 2
    assert ledger.publication_gate(target="project", evidence={"task_id": task_id})["ready"] is False

    # A partial verification for req-a resolves only req-a; req-b remains open.
    verify_a = ExecutionHistory(state, "project", ["python", "--version"])
    eval_a = {
        "scope": "task_acceptance", "task_id": task_id,
        "execution_id": verify_a.execution_id, "status": "UNVERIFIED",
        "completion_gate": {"status": "UNVERIFIED", "satisfied_requirement_ids": ["req-a"],
                            "missing_requirement_ids": ["req-b"], "failed_requirement_ids": []},
        "requirements": [
            {"requirement_id": "req-a", "status": "WORKING", "acceptance_satisfied": True},
            {"requirement_id": "req-b", "status": "UNVERIFIED", "acceptance_satisfied": False},
        ],
    }
    receipt_a = verify_a.finalize(
        state, {"task_id": task_id, "exit_code": 0, "timed_out": False,
                "overall_evidence": "PROVEN", "requirement_evaluation": eval_a},
    )
    ledger.record_execution(
        task_id=task_id, workspace="project", execution_id=receipt_a["execution_id"],
        argv=["python", "--version"], exit_code=0, timed_out=False,
        overall_evidence="PROVEN", evaluation_status="PASS", requirement_status="UNVERIFIED",
        requirement_evaluation=eval_a, receipt_path=receipt_a["receipt_path"],
        receipt_sha256=receipt_a["receipt_sha256"],
        event_history_sha256=receipt_a["event_history_sha256"],
    )

    with sqlite3.connect(state / "project_ledger.sqlite3") as db:
        rows = db.execute("SELECT owed_id, status FROM owed_items WHERE task_id=?", (task_id,)).fetchall()
        opened = {}
        for owed_id, _status in rows:
            event = db.execute(
                "SELECT payload_json FROM ledger_events WHERE task_id=? AND kind='owed.opened' "
                "AND json_extract(payload_json, '$.owed_id')=?",
                (task_id, owed_id),
            ).fetchone()
            opened[owed_id] = json.loads(event[0])["evidence"].get("requirement_id") if event else None
    statuses_by_requirement = {
        requirement_id: [status for owed_id, status in rows if opened[owed_id] == requirement_id]
        for requirement_id in ("req-a", "req-b")
    }
    assert statuses_by_requirement["req-a"]
    assert set(statuses_by_requirement["req-a"]) == {"resolved"}
    assert statuses_by_requirement["req-b"]
    assert set(statuses_by_requirement["req-b"]) == {"open"}

    # Completion/publication for this contract still requires the contract gate.
    assert ledger.complete_task(task_id=task_id)["ok"] is False
    assert ledger.publication_gate(target="project", evidence={"task_id": task_id})["ready"] is False


def test_execution_verification_obligations_require_matching_requirement_evidence(tmp_path: Path):
    import json
    import sqlite3

    ledger = ProjectLedger(tmp_path)
    task_id = "execution-owed-requirement-scope"
    ledger.record_task(
        task_id=task_id,
        title="Keep failed executions isolated",
        workspace="project",
        requirements=["req-a", "req-b"],
    )

    def failed(execution_id: str, requirement_id: str):
        evaluation = {
            "scope": "task_acceptance",
            "task_id": task_id,
            "execution_id": execution_id,
            "status": "NOT WORKING",
            "requirements": [
                {"requirement_id": requirement_id, "status": "NOT WORKING", "acceptance_satisfied": False}
            ],
        }
        ledger.record_execution(
            task_id=task_id, workspace="project", execution_id=execution_id,
            argv=["python", "-c", "raise SystemExit(1)"], exit_code=1, timed_out=False,
            overall_evidence="FAILED", evaluation_status="FAIL", requirement_status=None,
            requirement_evaluation=evaluation, receipt_path=None, receipt_sha256=None,
            event_history_sha256=None,
        )

    def successful(execution_id: str, requirement_ids: list[str] | None):
        evaluation = None
        requirement_status = None
        if requirement_ids is not None:
            evaluation = {
                "scope": "task_acceptance",
                "task_id": task_id,
                "execution_id": execution_id,
                "status": "WORKING",
                "completion_gate": {
                    "status": "WORKING",
                    "satisfied_requirement_ids": requirement_ids,
                    "missing_requirement_ids": [],
                    "failed_requirement_ids": [],
                },
                "requirements": [
                    {"requirement_id": rid, "status": "WORKING", "acceptance_satisfied": True}
                    for rid in requirement_ids
                ],
            }
            requirement_status = "WORKING"
        ledger.record_execution(
            task_id=task_id, workspace="project", execution_id=execution_id,
            argv=["python", "--version"], exit_code=0, timed_out=False,
            overall_evidence="PROVEN", evaluation_status="PASS", requirement_status=requirement_status,
            requirement_evaluation=evaluation, receipt_path=None, receipt_sha256=None,
            event_history_sha256=None,
        )

    failed("failed-a", "req-a")
    failed("failed-b", "req-b")
    assert ledger.status(task_id=task_id, view="full")["open_owed_count"] == 2

    # A successful execution with no requirement status/evidence is unrelated.
    successful("unrelated-success", None)
    assert ledger.status(task_id=task_id, view="full")["open_owed_count"] == 2
    assert ledger.publication_gate(target="project", evidence={"task_id": task_id})["ready"] is False

    # A verified req-a execution resolves only the failed req-a obligation.
    successful("verified-a", ["req-a"])
    with sqlite3.connect(tmp_path / "project_ledger.sqlite3") as db:
        rows = db.execute(
            "SELECT owed_id, status FROM owed_items WHERE task_id=? ORDER BY created_at",
            (task_id,),
        ).fetchall()
        opened = {}
        for owed_id, _status in rows:
            event = db.execute(
                "SELECT payload_json FROM ledger_events WHERE task_id=? AND kind='owed.opened' "
                "AND json_extract(payload_json, '$.owed_id')=?",
                (task_id, owed_id),
            ).fetchone()
            if event:
                opened[owed_id] = json.loads(event[0]).get("evidence", {}).get("requirement_evaluation", {})
    status_by_requirement = {}
    for owed_id, status in rows:
        evaluation = opened.get(owed_id) or {}
        records = evaluation.get("requirements") or []
        requirement_id = records[0].get("requirement_id") if records else None
        status_by_requirement[requirement_id] = status
    assert status_by_requirement == {"req-a": "resolved", "req-b": "open"}
    assert ledger.status(task_id=task_id, view="full")["open_owed_count"] == 1

    # The matching req-b verification resolves the remaining obligation.
    successful("verified-b", ["req-b"])
    assert ledger.status(task_id=task_id, view="full")["open_owed_count"] == 0


def test_continuity_digest_uses_registered_task_requirements_only(tmp_path: Path):
    ledger = ProjectLedger(tmp_path)

    tracking_id = "tracking-no-contract-requirements"
    ledger.record_task(task_id=tracking_id, title="Inspection only", workspace="project")
    tracking_eval = {
        "scope": "task_acceptance",
        "task_id": tracking_id,
        "execution_id": "tracking-execution",
        "status": "UNVERIFIED",
        "requirements": [
            {"requirement_id": "caller-invented", "status": "UNVERIFIED", "acceptance_satisfied": False}
        ],
    }
    ledger.record_execution(
        task_id=tracking_id, workspace="project", execution_id="tracking-execution",
        argv=["python", "--version"], exit_code=0, timed_out=False,
        overall_evidence="PROVEN", evaluation_status="PASS", requirement_status=None,
        requirement_evaluation=tracking_eval, receipt_path=None, receipt_sha256=None,
        event_history_sha256=None,
    )
    tracking_digest = ledger.task_continuity_digest(tracking_id)
    assert tracking_digest["task"]["task_mode"] == "execution_tracking"
    assert tracking_digest["requirements"] == []
    assert tracking_digest["unverified_requirements"] == []

    contract_id = "contract-registered-requirements-only"
    ledger.record_task(
        task_id=contract_id, title="Contract task", workspace="project", requirements=["req-a"]
    )
    contract_eval = {
        "scope": "task_acceptance",
        "task_id": contract_id,
        "execution_id": "contract-execution",
        "status": "UNVERIFIED",
        "requirements": [
            {"requirement_id": "req-a", "status": "UNVERIFIED", "acceptance_satisfied": False},
            {"requirement_id": "caller-invented", "status": "UNVERIFIED", "acceptance_satisfied": False},
        ],
    }
    ledger.record_execution(
        task_id=contract_id, workspace="project", execution_id="contract-execution",
        argv=["python", "--version"], exit_code=0, timed_out=False,
        overall_evidence="PROVEN", evaluation_status="PASS", requirement_status=None,
        requirement_evaluation=contract_eval, receipt_path=None, receipt_sha256=None,
        event_history_sha256=None,
    )
    contract_digest = ledger.task_continuity_digest(contract_id)
    assert contract_digest["unverified_requirements"] == ["req-a"]


def test_tracking_recovery_requires_same_target_and_command(tmp_path):
    from source.evidence.execution_evidence import ExecutionHistory
    ledger = ProjectLedger(tmp_path)
    task_id = "tracking-recovery-isolation"
    ledger.record_task(task_id=task_id, title="Retry tests", workspace="project")
    cmd = ["python", "-m", "pytest", "test_target.py"]
    def record(workspace, argv, code, *, tamper=False):
        h = ExecutionHistory(tmp_path, workspace, argv)
        final = h.finalize(tmp_path, {"exit_code": code, "overall_evidence": "FAILED" if code else "PROVEN", "task_id": task_id})
        if tamper:
            Path(final["receipt_path"]).write_text("{}")
        return ledger.record_execution(task_id=task_id, workspace=workspace, execution_id=h.execution_id,
            argv=argv, exit_code=code, timed_out=False, overall_evidence="FAILED" if code else "PROVEN",
            evaluation_status="FAIL" if code else "PASS", requirement_status=None,
            receipt_path=final["receipt_path"], receipt_sha256=final["receipt_sha256"],
            event_history_sha256=final["event_history_sha256"])
    record("project", cmd, 1)
    record("project", ["python", "--version"], 0)
    record("other-machine", cmd, 0)
    record("project", cmd, 0, tamper=True)
    assert ledger.status(task_id=task_id)["open_owed_count"] == 1
    record("project", cmd, 0)
    assert ledger.status(task_id=task_id)["open_owed_count"] == 0
