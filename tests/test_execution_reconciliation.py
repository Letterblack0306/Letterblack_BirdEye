import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from source.evidence import execution_evidence as evidence
from source.mcp import mcp_server as bird
from source.workspace import workspace_bridge as bridge


def init(root, commit=True):
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    if commit:
        subprocess.run(["git", "-c", "user.name=BirdEye", "-c", "user.email=test@example.invalid",
                        "commit", "-q", "--allow-empty", "-m", "fixture"], cwd=root, check=True)


def invoke(*commands, sequence=True):
    params = dict(workspace="project", task_id="LET-113", requirement_id="capture")
    if sequence:
        params.update(commands=[{"argv": cmd} for cmd in commands], stop_on_failure=False)
    else:
        params.update(argv=commands[0])
    return bird.invoke("workspace_run_sequence" if sequence else "workspace_run", params)


def receipt(result):
    history = result["execution_history"]
    record = json.loads(Path(history["receipt_path"]).read_text(encoding="utf8"))
    digest = record.pop("receipt_sha256")
    assert digest == history["receipt_sha256"] == hashlib.sha256(
        json.dumps(record, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return record


PROBE = [sys.executable, "--version"]


@pytest.mark.parametrize("sequence", [True, False])
def test_unborn_git_real_effect_is_not_reconciled(local_workspace, sequence):
    root, _ = local_workspace
    init(root, commit=False)
    result = invoke([sys.executable, "-c", "open('marker','w').write('observed')"], sequence=sequence)
    assert (root / "marker").read_text() == "observed"
    step = result["commands"][0] if sequence else result
    assert step["exit_code"] == 0
    assert step["execution_evidence"]["evidence_status"] == "UNVERIFIED"
    assert step["reconciliation"]["performed"] is False
    assert receipt(result)["overall_evidence"] == "UNVERIFIED"
    if sequence:
        assert result["status"] == "NOT WORKING" and result["sequence_status"] == "unverified"


def test_capture_exception_not_hidden_by_success(local_workspace, monkeypatch):
    init(local_workspace[0])
    build = evidence.build_execution_receipt
    first = True

    def fail_once(**kwargs):
        nonlocal first
        if first:
            first = False
            raise OSError("capture error")
        return build(**kwargs)

    monkeypatch.setattr(evidence, "build_execution_receipt", fail_once)
    result = invoke(PROBE, PROBE)
    assert [s["reconciliation"]["performed"] for s in result["commands"]] == [False, True]
    record = receipt(result)
    assert record["overall_evidence"] == "UNVERIFIED"
    assert "capture error" in record["steps"][0]["execution_evidence"]["error"]
    assert result["status"] == "NOT WORKING" and result["sequence_status"] == "unverified"


def test_verified_sequence(local_workspace):
    init(local_workspace[0])
    result = invoke(PROBE, PROBE)
    assert all(s["reconciliation"]["performed"] for s in result["commands"])
    assert result["status"] == "NOT WORKING" and result["sequence_status"] == "completed"
    saved = receipt(result)
    assert saved["overall_evidence"] == "PROVEN"
    assert saved["steps"][0]["stdout"] == result["commands"][0]["stdout"]
    assert saved["steps"][0]["stderr"] == result["commands"][0]["stderr"]
    assert saved["steps"][0]["stdout_truncated"] is False

@pytest.mark.parametrize("invalid", [{}, {"evidence_status": "VERIFIED"},
    {"evidence_status": "VERIFIED", "execution_evidence_sha256": "0" * 64},
    {"evidence_status": "UNVERIFIED", "overall_evidence": "PROVEN", "execution_evidence_sha256": "x"}])
def test_invalid_receipt_never_verifies(local_workspace, monkeypatch, invalid):
    init(local_workspace[0])
    monkeypatch.setattr(evidence, "build_execution_receipt", lambda **kw: invalid)
    result = invoke(PROBE, sequence=False)
    assert not result["reconciliation"]["performed"]
    assert receipt(result)["overall_evidence"] == "UNVERIFIED"
    assert result["evaluation"]["status"] == "UNVERIFIED"


@pytest.mark.parametrize("change", ["drift", "tamper"])
def test_independent_observation_rejects_mismatch(local_workspace, monkeypatch, change):
    root, _ = local_workspace
    init(root)
    original = evidence.build_execution_receipt

    def alter(**kwargs):
        stored = original(**kwargs)
        if change == "drift":
            (root / "unexpected").write_text("after capture")
        else:
            stored["stdout_sha256"] = "a" * 64
        return stored

    monkeypatch.setattr(evidence, "build_execution_receipt", alter)
    result = invoke(PROBE)
    assert result["evaluation"]["status"] == "UNVERIFIED"
    assert not result["commands"][0]["reconciliation"]["performed"]
    assert receipt(result)["overall_evidence"] == "UNVERIFIED"


def test_execution_tracking_task_ignores_caller_requirement_binding(local_workspace):
    root, cfg = local_workspace
    init(root)
    state_dir = cfg.parent / "state"
    ledger = __import__("source.core.project_ledger", fromlist=["ProjectLedger"]).ProjectLedger(
        state_dir, config_path=cfg
    )
    ledger.record_task(task_id="tracking-no-contract", title="Diagnostic run", workspace="project")

    snapshot = evidence.task_snapshot(
        cfg, state_dir, root, "project", "tracking-no-contract", "caller-invented-requirement"
    )

    assert snapshot["contract_applicable"] is False
    assert snapshot["reason"] == "No acceptance contract is registered for this execution-tracking task"


def test_receipt_persists_stdout_stderr_and_truncation_disclosure(local_workspace):
    root, _ = local_workspace
    init(root)
    command = [
        sys.executable, "-c",
        "import sys; print('stdout-marker'); print('stderr-marker', file=sys.stderr)",
    ]
    result = invoke(command, sequence=False)
    saved = receipt(result)

    assert "stdout-marker" in saved["stdout"]
    assert "stderr-marker" in saved["stderr"]
    assert saved["stdout_truncated"] is False
    assert saved["stderr_truncated"] is False
    assert saved["stdout_chars"] == len(saved["stdout"])
    assert saved["stderr_chars"] == len(saved["stderr"])


def test_receipt_discloses_truncated_output(local_workspace):
    root, _ = local_workspace
    init(root)
    command = [sys.executable, "-c", f"print('x' * {bridge.MAX_OUTPUT_CHARS + 50})"]
    result = invoke(command, sequence=False)
    saved = receipt(result)

    assert saved["stdout_truncated"] is True
    assert saved["stdout_chars"] == bridge.MAX_OUTPUT_CHARS + 51
    assert "...[truncated" in saved["stdout"]


def test_execution_tracking_task_with_caller_requirement_is_not_applicable(local_workspace):
    from types import SimpleNamespace
    from source.core.project_ledger import ProjectLedger, project_ledger_state_dir

    root, cfg = local_workspace
    init(root)
    state_dir = project_ledger_state_dir(cfg)
    ledger = ProjectLedger(state_dir, config_path=cfg)
    ledger.record_task(task_id="tracking-caller-requirement", title="Diagnostic run", workspace="project")
    snapshot = evidence.task_snapshot(
        cfg, state_dir, root, "project", "tracking-caller-requirement", "caller-invented-requirement"
    )

    result = evidence.task_summary(
        SimpleNamespace(execution_id="tracking-execution"),
        SimpleNamespace(task_id="tracking-caller-requirement", requirement_id="caller-invented-requirement"),
        [{"evaluation": {"evaluation_id": "tracking-execution:1", "status": "PASS"}}],
        snapshot,
        snapshot,
    )

    assert result["status"] == "NOT_APPLICABLE"
    assert result["contract_applicable"] is False
    assert result["requirements"] == []
    assert ledger.status(task_id="tracking-caller-requirement")["open_owed_count"] == 0

    live = bird.invoke("workspace_run", {"workspace": "project", "task_id": "tracking-caller-requirement",
        "requirement_id": "caller-invented-requirement", "argv": PROBE})
    assert live["exit_code"] == 0
    assert live["requirement_evaluation"]["status"] == "NOT_APPLICABLE"
    assert ledger.status(task_id="tracking-caller-requirement")["open_owed_count"] == 0


def test_failed_command_not_masked_when_continuing(local_workspace):
    init(local_workspace[0])
    result = invoke([sys.executable, "-c", "raise SystemExit(4)"], PROBE)
    assert [s["exit_code"] for s in result["commands"]] == [4, 0]
    assert result["evaluation"]["status"] == "FAIL"
    assert receipt(result)["overall_evidence"] == "FAILED"
    assert result["status"] == "NOT WORKING" and result["sequence_status"] == "failed"


def test_verified_change_and_correlated_evaluation(local_workspace):
    root, _ = local_workspace
    init(root)
    result = invoke([sys.executable, "-c", "open('observed','w').write('ok')"], sequence=False)
    record = receipt(result)
    assert (root / "observed").read_text() == "ok"
    assert record["overall_evidence"] == "REVIEW"
    assert record["reconciliation"]["changed"]
    assert record["evaluation"]["status"] == "PASS"
    assert record["evaluation"]["scope"] == "command_and_git_observation"
    assert record["evaluation"]["source_revision"] == subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    assert record["evaluation"]["evidence"][1]["reference"] == evidence.capture_diff_state(root)["diff_state_sha256"]
    events = Path(result["execution_history"]["events_path"]).read_text().splitlines()
    event, = [json.loads(e) for e in events if json.loads(e)["event"] == "execution.evaluated"]
    assert event["evaluation"] == record["evaluation"] == result["evaluation"]
    assert event["task_id"] == "LET-113" and event["requirement_id"] == "capture"
    assert event["execution_id"] == record["execution_id"]


def test_non_repository_has_no_diff_proof(local_workspace):
    result = invoke(PROBE, sequence=False)
    assert result["exit_code"] == 0
    assert result["evaluation"]["status"] == "UNVERIFIED"
    assert not result["reconciliation"]["performed"]
    assert receipt(result)["overall_evidence"] == "UNVERIFIED"


@pytest.mark.parametrize("sequence", [True, False])
def test_exit_zero_does_not_complete_named_requirement(local_workspace, sequence):
    root, cfg = local_workspace
    init(root)
    approve_fixture(root, cfg)
    result = invoke([sys.executable, "-c", "pass"], sequence=sequence)
    assert not (root / "expected").exists()
    assert receipt(result)["requirement_evaluation"]["requirements"][0]["audit_finding"] == "UNVERIFIED"
    assert result["evaluation"]["status"] == "PASS"  # command observation only
    assert result["requirement_evaluation"]["status"] == "NOT WORKING"
    record = receipt(result)
    assert record["requirement_evaluation"] == result["requirement_evaluation"]
    assert record["event_history_sha256"] == result["execution_history"]["event_history_sha256"]


def test_incomplete_file_capture(local_workspace):
    root, _ = local_workspace
    init(root)
    (root / "large").write_bytes(b"x" * (evidence._MAX_UNTRACKED_FILE_BYTES + 1))
    result = invoke(PROBE)
    assert not result["commands"][0]["reconciliation"]["performed"]
    assert receipt(result)["overall_evidence"] == "UNVERIFIED"


@pytest.fixture(autouse=True)
def disposable_owner(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from source.core import project_ledger
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(project_ledger, "_owner_public_key", key.public_key().public_bytes_raw)
    monkeypatch.setitem(globals(), "_fixture_sign", key.sign)


def approve_fixture(root, config, *, revision=None, pin=True, workspace="project", path="effect", criterion=None):
    from source.core.project_ledger import ProjectLedger

    expected = hashlib.sha256(b"x").hexdigest()
    ledger = ProjectLedger(config.parent / "state")
    checks = {"root": str(root.resolve()), "source_revision": revision or subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
        "artifacts": {"capture": criterion if criterion is not None else {"path": path, "sha256": expected},
                      "second": {"path": "other", "sha256": expected}}}
    event = ledger.record_task(task_id="LET-113", title="fixture", workspace=workspace,
                               requirements=["capture", "second"], evidence={"acceptance": checks})["event"]
    if pin:
        message = json.dumps(["BirdEye/task-approval/v1", event["event_id"], event["payload_sha256"]],
                             separators=(",", ":")).encode()
        config.with_name("governance.json").write_text(json.dumps({
            "task_owner_signatures": {"LET-113": _fixture_sign(message).hex()}}))
    return ledger


WRITE = [sys.executable, "-c", "open('effect','wb').write(b'x');open('other','wb').write(b'x')"]


@pytest.mark.parametrize("sequence", [True, False])
def test_approved_task_effects_and_stale_retry(local_workspace, sequence):
    root, cfg = local_workspace
    init(root)
    approve_fixture(root, cfg)
    result = invoke(WRITE, sequence=sequence)
    task = result["requirement_evaluation"]
    assert task["status"] == "WORKING", task
    assert task["completion_gate"]["satisfied_requirement_ids"] == ["capture", "second"]
    assert task["completion_gate"]["status"] == "WORKING"
    assert task["completion_gate"]["claimed_complete"] is False
    assert task["execution_id"] == result["execution_history"]["execution_id"]
    assert receipt(result)["requirement_evaluation"] == task
    assert [r["status"] for r in task["requirements"]] == ["WORKING", "WORKING"]
    retry = invoke(PROBE, sequence=sequence)
    assert retry["requirement_evaluation"]["status"] == "NOT WORKING"
    stale = receipt(retry)["requirement_evaluation"]
    assert stale["failed_command_ids"] == []
    assert all(r["audit_finding"] == "UNVERIFIED" and not r["acceptance_satisfied"]
               for r in stale["requirements"])
    assert stale["continue_work"] and not stale["task_closed"]
    assert receipt(result)["requirement_evaluation"] == task


def test_handler_failure_is_not_reported_as_policy_denial(local_workspace, monkeypatch):
    root, _ = local_workspace
    init(root)

    def fail_runner(*args, **kwargs):
        raise RuntimeError("runner failed")

    monkeypatch.setattr(bridge, "_workspace_process", fail_runner)
    result = invoke([sys.executable, "-c", "pass"], sequence=False)

    assert result["decision"] == "ALLOW"
    assert result["failure_kind"] == "tool-execution-failure"
    assert result["error_code"] == "TOOL_EXECUTION_FAILED"
    assert result["receipt_error_message"] == "RuntimeError: runner failed"
    assert result["executed"] is False


def test_independent_task_results(local_workspace):
    root, cfg = local_workspace
    init(root)
    approve_fixture(root, cfg)
    result = invoke([sys.executable, "-c", "open('effect','wb').write(b'x');open('other','wb').write(b'y')"], PROBE)
    assert result["evaluation"]["status"] == "PASS"
    task = receipt(result)["requirement_evaluation"]
    assert task["status"] == "NOT WORKING"
    assert task["completion_gate"]["failed_requirement_ids"] == ["second"]
    assert task["completion_gate"]["satisfied_requirement_ids"] == ["capture"]
    assert [r["status"] for r in task["requirements"]] == ["WORKING", "NOT WORKING"]
    assert [(r["audit_finding"], r["acceptance_satisfied"]) for r in task["requirements"]] == [
        ("PASS", True), ("FAIL", False)]
    assert task["failed_command_ids"] == []


@pytest.mark.parametrize("options", [{"pin": False}, {"workspace": "wrong"}, {"revision": "deadbeef"},
                                     {"path": "../outside"}, {"path": ".git/config"}])
def test_untrusted_or_wrong_scope_cannot_pass(local_workspace, options):
    root, cfg = local_workspace
    init(root)
    approve_fixture(root, cfg, **options)
    result = invoke(WRITE)
    assert result["requirement_evaluation"]["status"] == "NOT WORKING"


@pytest.mark.parametrize("sequence", [True, False])
def test_task_replay_is_historical(local_workspace, sequence):
    root, cfg = local_workspace
    init(root)
    approve_fixture(root, cfg)
    params = dict(workspace="project", task_id="LET-113", argv=WRITE, idempotency_key="task-replay")
    tool = "workspace_run_sequence" if sequence else "workspace_run"
    if sequence:
        params["commands"] = [{"argv":params.pop("argv")}]
    first = bird.invoke(tool, params)
    assert first["requirement_evaluation"]["status"] == "WORKING"
    (root / "effect").write_text("changed")
    replay = bird.invoke(tool, params)
    assert replay["ok"] is False and replay["status"] == "NOT WORKING"
    assert replay["idempotent_replay"] and replay["requirement_evaluation"]["status"] == "NOT WORKING"
    assert (root / "effect").read_text() == "changed"


def test_changed_ledger_during_execution(local_workspace, monkeypatch):
    from source.workspace import workspace_bridge
    root, cfg = local_workspace
    init(root)
    ledger = approve_fixture(root, cfg)
    run = workspace_bridge._workspace_process

    def change_contract(*args, **kwargs):
        result = run(*args, **kwargs)
        ledger.record_task(task_id="LET-113", workspace="project", title="replacement")
        return result

    monkeypatch.setattr(workspace_bridge, "_workspace_process", change_contract)
    result = invoke(WRITE, sequence=False)
    assert result["evaluation"]["status"] == "PASS"
    assert result["requirement_evaluation"]["status"] == "NOT WORKING"


def test_requirement_mismatch_and_failed_step(local_workspace):
    root, cfg = local_workspace
    init(root)
    approve_fixture(root, cfg)
    wrong = bird.invoke("workspace_run", dict(workspace="project", task_id="LET-113",
                                             requirement_id="unknown", argv=PROBE))
    assert wrong["requirement_evaluation"]["status"] == "NOT WORKING"
    result = invoke([sys.executable, "-c", "raise SystemExit(1)"], WRITE)
    failed = receipt(result)["requirement_evaluation"]
    assert failed["failed_command_ids"] == [result["commands"][0]["evaluation"]["evaluation_id"]]
    assert all(not r["acceptance_satisfied"] for r in failed["requirements"])
    assert receipt(result)["requirement_evaluation"]["status"] == "NOT WORKING"
    assert (root / "effect").read_bytes() == b"x"


def test_missing_artifact_cannot_borrow_sibling_evidence(local_workspace):
    root, cfg = local_workspace
    init(root)
    approve_fixture(root, cfg)
    result = invoke([sys.executable, "-c", "open('effect','wb').write(b'x')"])
    task = receipt(result)["requirement_evaluation"]
    assert task["status"] == "NOT WORKING"
    assert task["completion_gate"]["missing_requirement_ids"] == ["second"]
    assert task["completion_gate"]["satisfied_requirement_ids"] == ["capture"]
    assert task["requirements"][1]["reason"] == "Expected artifact missing"

@pytest.mark.parametrize("sequence", [False, True])
@pytest.mark.parametrize("attack", ["replace-key", "digest-only", "rewrite-ledger", "resubmit"])
def test_caller_cannot_approve(local_workspace, sequence, attack):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    root, cfg = local_workspace
    init(root)
    ledger = approve_fixture(root, cfg)
    policy = cfg.with_name("governance.json")
    row = ledger.status(task_id="LET-113")["events"][0]
    digest = row["payload_sha256"]
    if attack == "rewrite-ledger":
        with ledger._connect() as db:
            db.execute("UPDATE tasks SET requirements_json='[]'")
    elif attack == "resubmit":
        # A changed contract creates a new event and cannot reuse the old signature.
        approve_fixture(root, cfg, pin=False, path="changed-effect")
        assert ledger.status(task_id="LET-113")["events"][-1]["event_id"] != row["event_id"]
    else:
        attacker = Ed25519PrivateKey.generate()
        fake = {"task_contract_sha256": {"LET-113": digest}}
        if attack == "replace-key":
            message = json.dumps(["BirdEye/task-approval/v1", row["event_id"], digest],
                                 separators=(",", ":")).encode()
            fake["task_owner_signatures"] = {"LET-113": attacker.sign(message).hex()}
            fake["owner_key"] = attacker.public_key().public_bytes_raw().hex()
        policy.write_text(json.dumps(fake))
    result = invoke(WRITE, sequence=sequence)
    assert result["status"] == "NOT WORKING"
    assert receipt(result)["requirement_evaluation"]["status"] == "NOT WORKING"


@pytest.mark.parametrize("sequence", [False, True])
def test_exact_signed_contract_replay_keeps_original_event(local_workspace, sequence):
    root, cfg = local_workspace
    init(root)
    ledger = approve_fixture(root, cfg)
    event = ledger.status(task_id="LET-113")["events"][0]
    approve_fixture(root, cfg, pin=False)
    events = ledger.status(task_id="LET-113")["events"]
    assert [row["event_id"] for row in events] == [event["event_id"]]
    result = invoke(WRITE, sequence=sequence)
    assert result["status"] == "WORKING"
    assert receipt(result)["requirement_evaluation"]["status"] == "WORKING"


@pytest.mark.parametrize("sequence", [False, True])
def test_unsupported_is_failure_and_sibling_still_runs(local_workspace, sequence):
    root, cfg = local_workspace
    init(root)
    approve_fixture(root, cfg, criterion={"path":"effect", "caller_status":"WORKING"})
    result = invoke(WRITE, sequence=sequence)
    task = receipt(result)["requirement_evaluation"]
    assert task["status"] == result["status"] == "NOT WORKING"
    assert task["outcomes"] == {"requirement:capture":"NOT WORKING", "requirement:second":"WORKING"}
    events = Path(result["execution_history"]["events_path"]).read_text().splitlines()
    assert [json.loads(e)["evaluation"] for e in events if json.loads(e)["event"]=="task.evaluated"] == [task]


def test_fresh_removal_required(local_workspace):
    root, cfg = local_workspace
    init(root)
    (root/"effect").write_text("temporary")
    approve_fixture(root, cfg, criterion={"path":"effect", "absent":True})
    result = invoke([sys.executable, "-c", "import os;os.unlink('effect');open('other','wb').write(b'x')"])
    assert not (root/"effect").exists()
    assert receipt(result)["requirement_evaluation"]["status"] == "WORKING"
    assert invoke(PROBE)["requirement_evaluation"]["status"] == "NOT WORKING"


@pytest.mark.parametrize("first", [[sys.executable, "-c", "raise SystemExit(1)"], ["cmd.exe","/c","echo ignored"]])
def test_independent_operations_continue_after_failure(local_workspace, first):
    root,cfg = local_workspace
    init(root)
    approve_fixture(root,cfg)
    result = bird.invoke("workspace_run_sequence", dict(workspace="project", task_id="LET-113", commands=[
        {"step_id":"one","argv":first},
        {"step_id":"dependent","depends_on":["one"],"argv":[sys.executable,"-c","open('bad','w')"]},
        {"step_id":"independent","depends_on":[],"argv":WRITE}]))
    assert result["status"] == "NOT WORKING" and not (root/"bad").exists()
    assert (root/"other").read_bytes() == b"x"
    record = receipt(result)
    assert record["incomplete_operations"][-1]["dependencies"] == ["one"]
    assert record["task_id"] == "LET-113" and record["requirement_evaluation"]["continue_work"]
    assert not record["requirement_evaluation"]["task_closed"]


FAIL = [sys.executable, "-c", "raise SystemExit(3)"]
FAIL_MARK = [sys.executable, "-c",
             "from pathlib import Path\n"
             "p = Path('attempts')\n"
             "p.write_text(str(int(p.read_text()) + 1) if p.exists() else '1')\n"
             "raise SystemExit(3)"]


def circuit_state(cfg):
    return json.loads((cfg.parent / "state" / "workspace_circuits.json").read_text(encoding="utf-8"))


def route_call(argv, *, sequence, **extra):
    if sequence:
        return bird.invoke("workspace_run_sequence",
                           dict(workspace="project", commands=[{"argv": argv}], **extra))
    return bird.invoke("workspace_run", dict(workspace="project", argv=argv, **extra))


def test_failure_classification_and_intent_helpers():
    assert bridge._intent_for(("python", "-c", "x"), "  Build ") == "build"
    assert bridge._intent_for(("Python", "-m", "pytest", "tests")) == "python -m pytest"
    assert bridge._failure_class({"timed_out": True, "exit_code": None}) == "timeout"
    assert bridge._failure_class({"timed_out": False, "exit_code": 2}) == "process_failure"
    assert bridge._failure_class({"timed_out": False, "exit_code": None, "ok": False}) == "execution_failure"
    assert bridge._failure_class({"timed_out": False, "exit_code": 0, "ok": True}) is None


@pytest.mark.parametrize("sequence", [False, True])
def test_circuit_opens_after_repeated_failures_and_requires_new_evidence(local_workspace, sequence):
    root, cfg = local_workspace
    init(root)
    first = route_call(FAIL_MARK, sequence=sequence, intent="build")
    first_step = first["commands"][0] if sequence else first
    assert first_step["exit_code"] == 3
    assert first_step["authority"]["intent"] == "build"
    assert first_step["authority"]["circuit_key"] == "project:build"
    state = circuit_state(cfg)["project:build"]
    assert state["count"] == 1 and state["tripped"] is False

    second = route_call(FAIL_MARK, sequence=sequence, intent="build")
    second_step = second["commands"][0] if sequence else second
    assert second_step["exit_code"] == 3
    state = circuit_state(cfg)["project:build"]
    assert state["count"] == 2 and state["tripped"] is True
    assert state["failure_class"] == "process_failure"
    assert (root / "attempts").read_text() == "2"
    pinned_hash = state["evidence_hash"]

    blocked = route_call(FAIL_MARK, sequence=sequence, intent="build")
    assert blocked["ok"] is False and blocked["error"] == "BridgeError"
    assert "WORKSPACE_CIRCUIT_OPEN" in blocked["message"]
    assert blocked["decision"] == "CIRCUIT_OPEN"
    assert blocked["failure_class"] == "process_failure"
    assert blocked["circuit_key"] == "project:build"
    assert (root / "attempts").read_text() == "2"
    assert bridge.command_history(cfg)["records"][-1]["classification"] == "WORKSPACE_CIRCUIT_OPEN"

    independent = route_call(PROBE, sequence=sequence, intent="check")
    independent_step = independent["commands"][0] if sequence else independent
    assert independent_step["exit_code"] == 0
    assert independent_step["authority"]["circuit_key"] == "project:check"
    assert "project:build" in circuit_state(cfg)

    stale = route_call(PROBE, sequence=sequence, intent="build", context_evidence={})
    assert stale["ok"] is False and stale["decision"] == "CIRCUIT_OPEN"

    recovered = route_call(PROBE, sequence=sequence, intent="build",
                           context_evidence={"recovery": "after-inspection"})
    recovered_step = recovered["commands"][0] if sequence else recovered
    assert recovered_step["exit_code"] == 0
    assert recovered_step["authority"]["context_evidence"] is True
    assert recovered_step["authority"]["evidence_hash"] != pinned_hash
    assert "project:build" not in circuit_state(cfg)


def test_diagnostic_route_uses_same_circuit_and_recovery_contract(local_workspace):
    root, cfg = local_workspace
    init(root, commit=False)
    request = bridge.DiagnosticRequest.from_mapping({
        "workspace": "project", "operation": "git.head", "intent": "inspect-head",
    })
    assert request.intent == "inspect-head" and request.context_evidence is None
    for _ in range(2):
        result = bridge.execute(request, cfg)
        assert result["exit_code"] != 0
        assert result["authority"]["circuit_key"] == "project:inspect-head"
        assert result["authority"]["intent"] == "inspect-head"
    state = circuit_state(cfg)["project:inspect-head"]
    assert state["count"] == 2 and state["tripped"] is True
    assert state["failure_class"] == "process_failure"

    with pytest.raises(bridge.BridgeError) as blocked:
        bridge.execute(request, cfg)
    assert blocked.value.details["decision"] == "CIRCUIT_OPEN"
    assert blocked.value.details["circuit_key"] == "project:inspect-head"
    assert bridge.command_history(cfg)["records"][-1]["classification"] == "WORKSPACE_CIRCUIT_OPEN"

    init(root, commit=True)
    stale = bridge.DiagnosticRequest(workspace="project", operation="git.head", intent="inspect-head",
                                     context_evidence={})
    with pytest.raises(bridge.BridgeError) as stale_blocked:
        bridge.execute(stale, cfg)
    assert stale_blocked.value.details["decision"] == "CIRCUIT_OPEN"

    recovered = bridge.DiagnosticRequest(workspace="project", operation="git.head", intent="inspect-head",
                                         context_evidence={"repository": "initialized"})
    result = bridge.execute(recovered, cfg)
    assert result["exit_code"] == 0
    assert result["authority"]["context_evidence"] is True
    assert "project:inspect-head" not in circuit_state(cfg)


def test_context_evidence_recovery_is_bounded(local_workspace):
    root, cfg = local_workspace
    init(root)
    for _ in range(2):
        result = route_call(FAIL_MARK, sequence=False, intent="deploy")
        assert result["exit_code"] == 3
    assert circuit_state(cfg)["project:deploy"]["tripped"] is True
    assert (root / "attempts").read_text() == "2"

    evidence = {"diagnosis": "upstream repaired", "round": 1}
    reset = route_call(FAIL_MARK, sequence=False, intent="deploy", context_evidence=evidence)
    assert reset["exit_code"] == 3
    assert (root / "attempts").read_text() == "3"
    state = circuit_state(cfg)["project:deploy"]
    assert state["count"] == 1 and state["tripped"] is False

    same_again = route_call(FAIL_MARK, sequence=False, intent="deploy", context_evidence=evidence)
    assert same_again["exit_code"] == 3
    assert (root / "attempts").read_text() == "4"
    state = circuit_state(cfg)["project:deploy"]
    assert state["count"] == 2 and state["tripped"] is True

    stale = route_call(FAIL_MARK, sequence=False, intent="deploy", context_evidence=evidence)
    assert stale["ok"] is False and stale["decision"] == "CIRCUIT_OPEN"
    assert (root / "attempts").read_text() == "4"

    fresh = route_call(FAIL_MARK, sequence=False, intent="deploy",
                       context_evidence={"diagnosis": "upstream repaired", "round": 2})
    assert fresh["exit_code"] == 3
    assert (root / "attempts").read_text() == "5"
    state = circuit_state(cfg)["project:deploy"]
    assert state["count"] == 1 and state["tripped"] is False


def test_sequence_circuit_open_defers_failed_intent_and_independent_step_runs(local_workspace):
    root, cfg = local_workspace
    init(root)
    approve_fixture(root, cfg)
    for _ in range(2):
        result = route_call(FAIL_MARK, sequence=False)
        assert result["exit_code"] == 3
    key = bridge._intent_for(tuple(FAIL_MARK))
    assert f"project:{key}" in circuit_state(cfg)
    (root / "attempts").unlink()

    result = bird.invoke("workspace_run_sequence", dict(
        workspace="project", task_id="LET-113", requirement_id="capture",
        commands=[
            {"step_id": "failed-op", "argv": FAIL_MARK},
            {"step_id": "independent", "depends_on": [], "argv": WRITE},
        ]))
    assert not (root / "attempts").exists()
    assert (root / "effect").read_bytes() == b"x"
    assert (root / "other").read_bytes() == b"x"
    task = result["requirement_evaluation"]
    assert result["status"] == task["status"] == "NOT WORKING"
    assert result["ok"] is False and task["continue_work"] is True
    assert task["completion_gate"]["status"] == "NOT WORKING"
    incomplete = result["incomplete_operations"]
    assert incomplete[0]["step_id"] == "failed-op"
    assert incomplete[0]["authority"]["decision"] == "CIRCUIT_OPEN"
    assert incomplete[0]["authority"]["failure_class"] == "process_failure"
    record = receipt(result)
    assert record["task_id"] == "LET-113"
    assert record["requirement_evaluation"] == task
    assert record["incomplete_operations"] == incomplete


@pytest.mark.parametrize("sequence", [False, True])
def test_circuit_recovery_retries_original_task_to_working(local_workspace, sequence):
    root, cfg = local_workspace
    init(root)
    approve_fixture(root, cfg)
    for _ in range(2):
        result = route_call(FAIL, sequence=False, intent="deliver")
        assert result["exit_code"] == 3

    blocked = route_call(WRITE, sequence=sequence, intent="deliver",
                         task_id="LET-113", requirement_id="capture")
    assert blocked["status"] == "NOT WORKING" and blocked["ok"] is False
    assert not (root / "effect").exists() and not (root / "other").exists()

    retried = route_call(WRITE, sequence=sequence, intent="deliver",
                         task_id="LET-113", requirement_id="capture",
                         context_evidence={"diagnosis": "repaired", "attempt": 2})
    assert retried["status"] == "WORKING" and retried["ok"] is True
    assert (root / "effect").read_bytes() == b"x"
    assert (root / "other").read_bytes() == b"x"
    task = retried["requirement_evaluation"]
    assert task["completion_gate"]["status"] == "WORKING"
    assert receipt(retried)["requirement_evaluation"] == task
    assert "project:deliver" not in circuit_state(cfg)


def test_receipt_hashes_preexisting_dirty_file(local_workspace):
    root, _ = local_workspace
    init(root)
    path = root / "config.json"
    path.write_bytes(b"original")
    subprocess.run(["git", "add", "config.json"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=BirdEye", "-c", "user.email=test@example.invalid", "commit", "-qm", "config"], cwd=root, check=True)
    path.write_bytes(b"already dirty")
    result = invoke([sys.executable, "-c", "open('config.json','wb').write(b'corrected')"], sequence=False)
    saved = receipt(result)
    assert saved["before"]["dirty_file_sha256"]["config.json"] == hashlib.sha256(b"already dirty").hexdigest()
    assert saved["after"]["dirty_file_sha256"]["config.json"] == hashlib.sha256(b"corrected").hexdigest()
    assert result["reconciliation"]["performed"] is True
