from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from source.adapters import machine_ssh_target
from source.core.project_ledger import ProjectLedger
from source.mcp import mcp_server as bird
from source.workspace import workspace_bridge as bridge


def test_imports_create_no_dot_birdeye_or_dot_lbe_or_local_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    fake_state = tmp_path / "isolated_state"
    monkeypatch.setenv("BIRDEYE_LOCAL_STATE_ROOT", str(fake_state))

    code = (
        "import agent\n"
        "from source.control import control_center_api, control_center_modules\n"
        "from source.indexing import eye_query\n"
        "from source.mcp import mcp_server\n"
        "from source.workspace import workspace_bridge\n"
    )
    res = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(Path(__file__).resolve().parents[1]),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr
    assert not (fake_home / ".birdeye").exists()
    assert not (fake_home / ".lbe").exists()
    assert not (fake_state / "project_ledger.sqlite3").exists()
    assert not (fake_state / "workspace.db").exists()


def test_validate_persistent_storage_rejects_dot_folders_unc_and_non_oracle_clients(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "machine_hosts": {"oracle": "letterblack-oracle", "mini": "LetterBlack_Min"},
                "machines": [
                    {"id": "oracle", "hostname": "letterblack-oracle", "service_url": "https://agent.letterblack.net/mcp"},
                    {"id": "mini", "hostname": "LetterBlack_Min"},
                ],
                "roots": [],
                "ssh_targets": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("BIRDEYE_EPHEMERAL_EXECUTION", raising=False)
    monkeypatch.delenv("BIRDEYE_EXECUTION_CLIENT", raising=False)

    with pytest.raises(PermissionError, match=r"\.birdeye"):
        machine_ssh_target.validate_persistent_storage_path(tmp_path / ".birdeye" / "state", config_path=cfg)
    with pytest.raises(PermissionError, match=r"\.lbe"):
        machine_ssh_target.validate_persistent_storage_path(tmp_path / ".lbe" / "state", config_path=cfg)
    with pytest.raises(PermissionError, match=r"SMB/UNC"):
        machine_ssh_target.validate_persistent_storage_path(r"\\10.78.0.1\Birdeye_MCP\current\state", config_path=cfg)

    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "LetterBlack_Min")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "LetterBlack_Min")
    with pytest.raises(PermissionError, match=r"owned exclusively by Oracle"):
        machine_ssh_target.validate_persistent_storage_path(tmp_path / "local_state", config_path=cfg)


def test_execution_client_runs_without_local_sqlite_or_dot_folders_and_oracle_ingests(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import agent

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    shared_root = tmp_path / "shared_root"
    (shared_root / "config").mkdir(parents=True)
    cfg = shared_root / "config" / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "roots": [{"id": "client-ws", "path": str(ws), "class": "workspace", "enabled": True, "permission": "write_allowed"}],
                "ssh_targets": [],
            }
        ),
        encoding="utf-8",
    )

    ephemeral_dir = tmp_path / "ephemeral"
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.setenv("BIRDEYE_EPHEMERAL_EXECUTION", "1")
    monkeypatch.setenv("BIRDEYE_LOCAL_STATE_ROOT", str(ephemeral_dir / "state"))
    monkeypatch.setenv("BIRDEYE_STATE_ROOT", str(ephemeral_dir / "state"))
    monkeypatch.setenv("BIRDEYE_EYE_DATA_DIR", str(ephemeral_dir / "eye_Databa"))

    with pytest.raises(agent.GovernanceError, match="execution clients cannot initialize local workspace.db"):
        agent.open_database()
    with pytest.raises(bird.GovernanceError, match="Execution clients cannot initialize local ProjectLedger"):
        bird._active_project_ledger()

    res = bridge.run_command(
        bridge.RunRequest.from_mapping({"workspace": "client-ws", "argv": [sys.executable, "--version"]}),
        cfg,
    )
    assert res["ok"] is True and res["exit_code"] == 0
    assert res["ledger_recorded"] is False
    assert Path(res["execution_history"]["receipt_path"]).is_relative_to(ephemeral_dir / "state")
    assert not (shared_root / "state" / "project_ledger.sqlite3").exists()
    assert not (ephemeral_dir / "state" / "project_ledger.sqlite3").exists()
    assert not (fake_home / ".birdeye").exists()
    assert not (fake_home / ".lbe").exists()

    # Oracle ingests returned artifacts into Oracle's authoritative ProjectLedger & journal.
    oracle_root = tmp_path / "oracle_root"
    (oracle_root / "config").mkdir(parents=True)
    oracle_cfg = oracle_root / "config" / "config.json"
    oracle_cfg.write_text(json.dumps({"schema_version": 2, "roots": [], "ssh_targets": []}), encoding="utf-8")
    receipt_txt = Path(res["execution_history"]["receipt_path"]).read_text(encoding="utf-8")
    events_txt = Path(res["execution_history"]["events_path"]).read_text(encoding="utf-8")
    eid = res["execution_history"]["execution_id"]
    payload = dict(res)
    payload["_remote_artifacts"] = {eid: {"receipt": receipt_txt, "events": events_txt}}

    monkeypatch.delenv("BIRDEYE_EPHEMERAL_EXECUTION", raising=False)
    monkeypatch.setenv("BIRDEYE_LOCAL_STATE_ROOT", str(oracle_root / "state"))
    monkeypatch.setattr(bird, "CONFIG_PATH", oracle_cfg)
    monkeypatch.setattr(bird, "_project_ledger", None)

    ingested = bird._ingest_remote_execution_receipt("workspace_run", {"workspace": "client-ws"}, payload)
    assert ingested["ledger_recorded"] is True
    assert Path(ingested["execution_history"]["receipt_path"]).is_relative_to(oracle_root / "state" / "executions")
    assert (oracle_root / "state" / "project_ledger.sqlite3").is_file()
    assert (oracle_root / "state" / "workspace_journal.jsonl").is_file()
    ledger = ProjectLedger(oracle_root / "state")
    assert ledger.status(task_id=ingested["task_id"])["task_count"] == 1
    assert ingested["task_id"] == res["task_id"]
    summary = ledger.status(view="summary")
    assert summary["auto_execution_task_count"] == 1
    assert summary["project_task_count"] == 0


def test_ssh_target_sets_ephemeral_flag_and_excludes_command_history_forwarding(tmp_path: Path) -> None:
    key_file = tmp_path / "id_ed25519"
    key_file.write_text("dummy", encoding="utf-8")
    target = {
        "id": "mini-host-oracle",
        "host": "127.0.0.1",
        "port": 22011,
        "user": "prave",
        "expected_hostname": "LetterBlack_Min",
        "identity_file": str(key_file),
        "birdeye_root": r"\\10.78.0.1\Birdeye_MCP\current",
    }
    captured: dict[str, str] = {}

    def fake_run_ssh(tgt, inner_code, *, timeout=120):
        captured["inner"] = inner_code
        return {"ok": True, "hostname": "LetterBlack_Min", "result": {"ok": True}}

    with patch.object(machine_ssh_target, "run_ssh_program", side_effect=fake_run_ssh):
        out = machine_ssh_target._invoke_target("workspace_run", {"workspace": "mini", "argv": ["hostname"]}, target, "mini", False)
    assert out["ok"] is True
    assert "BIRDEYE_EPHEMERAL_EXECUTION" in captured["inner"]
    assert "workspace_command_history" not in machine_ssh_target._TOOLS
    assert "WNetAddConnection2W" in captured["inner"]
    assert "PureWindowsPath(_root).anchor" in captured["inner"]
    assert "SSH_SHARED_ROOT_UNAVAILABLE" in captured["inner"]
    assert "['net','use',_root" not in captured["inner"]
    compile("def remote_wrapper():\n" + "\n".join("    "+line for line in captured["inner"].splitlines()), "<remote>", "exec")


 
def test_oracle_ingestion_ignores_only_successful_deferred_requirement_placeholder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    oracle_root = tmp_path / "oracle"
    (oracle_root / "config").mkdir(parents=True)
    oracle_cfg = oracle_root / "config" / "config.json"
    oracle_cfg.write_text(json.dumps({"schema_version": 2, "roots": [], "ssh_targets": []}), encoding="utf-8")
    monkeypatch.delenv("BIRDEYE_EPHEMERAL_EXECUTION", raising=False)
    monkeypatch.delenv("BIRDEYE_EXECUTION_CLIENT", raising=False)
    monkeypatch.setenv("BIRDEYE_LOCAL_STATE_ROOT", str(oracle_root / "state"))
    monkeypatch.setattr(bird, "CONFIG_PATH", oracle_cfg)
    monkeypatch.setattr(bird, "_project_ledger", None)

    def ingest(eid: str, task_id: str, *, exit_code: int, overall: str, evaluation: str) -> dict:
        events_path = oracle_root / "state" / "executions" / eid / "events.jsonl"
        events_path.parent.mkdir(parents=True, exist_ok=True)
        event_text = json.dumps({"execution_id": eid}) + "\n"
        events_path.write_bytes(event_text.encode("utf-8"))
        event_history_hash = hashlib.sha256(events_path.read_bytes()).hexdigest()
        saved_receipt = {
            "execution_id": eid, "task_id": task_id, "workspace": "client-ws",
            "exit_code": exit_code, "timed_out": False, "overall_evidence": overall,
            "event_history_sha256": event_history_hash,
            "requirement_evaluation": {
                "status": "NOT WORKING",
                "reason": "Execution client defers ledger contract verification to Oracle",
                "requirements": [],
            },
        }
        embedded_hash = hashlib.sha256(json.dumps(saved_receipt, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        saved_receipt["receipt_sha256"] = embedded_hash
        receipt_path = oracle_root / "state" / "executions" / eid / "receipt.json"
        receipt_path.write_text(json.dumps(saved_receipt), encoding="utf-8")
        receipt = {
            "workspace": "client-ws", "task_id": task_id,
            "argv": ["python", "--version"], "exit_code": exit_code,
            "timed_out": False, "status": "completed" if exit_code == 0 else "failed",
            "execution_evidence": {"overall_evidence": overall},
            "evaluation": {"status": evaluation},
            "requirement_evaluation": {
                "status": "NOT WORKING",
                "reason": "Execution client defers ledger contract verification to Oracle",
            },
            "execution_history": {
                "execution_id": eid, "receipt_path": str(receipt_path), "events_path": str(events_path),
                "receipt_sha256": embedded_hash, "event_history_sha256": event_history_hash,
            },
            "_remote_artifacts": {
                eid: {"events": event_text, "receipt": json.dumps(saved_receipt)},
            },
        }
        return bird._ingest_remote_execution_receipt(
            "workspace_run", {"workspace": "client-ws", "task_id": task_id}, receipt
        )

    success_result = ingest("deferred-success", "deferred-success-task", exit_code=0, overall="PROVEN", evaluation="PASS")
    ingest("deferred-failure", "deferred-failure-task", exit_code=1, overall="FAILED", evaluation="FAIL")

    ledger = ProjectLedger(oracle_root / "state")
    with ledger._connect() as db:
        success_owed = db.execute(
            "SELECT owed_id FROM owed_items WHERE task_id=? AND status='open'",
            ("deferred-success-task",),
        ).fetchall()
        failure_owed = db.execute(
            "SELECT owed_id FROM owed_items WHERE task_id=? AND status='open'",
            ("deferred-failure-task",),
        ).fetchall()
        success_event = db.execute(
            "SELECT payload_json FROM ledger_events WHERE task_id=? AND kind='execution.recorded'",
            ("deferred-success-task",),
        ).fetchone()
    assert not success_owed
    assert failure_owed
    success_payload = json.loads(success_event["payload_json"])
    success_task = ledger.status(task_id="deferred-success-task")["tasks"][0]
    assert json.loads(success_task["evidence_json"])["task_mode"] == "execution_tracking"
    assert success_payload["requirement_status"] is None
    assert success_payload["requirement_evaluation"]["status"] == "NOT_APPLICABLE"
    assert success_result["requirement_evaluation"]["contract_applicable"] is False
    assert success_result["status"] == "completed" and success_result["ok"] is True
    completed = bird._active_project_ledger().complete_task(task_id="deferred-success-task")
    assert completed["ok"] is True
    assert completed["acceptance_status"] == "NOT_APPLICABLE"


def test_oracle_keeps_approved_deferred_contract_unverified_until_local_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from source.core import project_ledger
    from source.evidence.execution_evidence import ExecutionHistory

    oracle_root = tmp_path / "oracle-contract"
    config_dir = oracle_root / "config"
    config_dir.mkdir(parents=True)
    oracle_cfg = config_dir / "config.json"
    oracle_cfg.write_text(json.dumps({"schema_version": 2, "roots": [], "ssh_targets": []}), encoding="utf-8")
    monkeypatch.delenv("BIRDEYE_EPHEMERAL_EXECUTION", raising=False)
    monkeypatch.delenv("BIRDEYE_EXECUTION_CLIENT", raising=False)
    monkeypatch.setenv("BIRDEYE_LOCAL_STATE_ROOT", str(oracle_root / "state"))
    monkeypatch.setattr(bird, "CONFIG_PATH", oracle_cfg)
    monkeypatch.setattr(bird, "_project_ledger", None)
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(project_ledger, "_owner_public_key", key.public_key().public_bytes_raw)
    ledger = bird._active_project_ledger()
    task_id = "approved-deferred-task"
    recorded = ledger.record_task(
        task_id=task_id,
        title="Verify remote artifact",
        workspace="client-ws",
        owner="LBE",
        requirements=["artifact"],
        evidence={"acceptance": {"artifacts": {"artifact": {"path": "result.txt"}}}},
    )
    event = recorded["event"]
    signed_message = json.dumps(
        ["BirdEye/task-approval/v1", event["event_id"], event["payload_sha256"]],
        separators=(",", ":"),
    ).encode("ascii")
    (config_dir / "governance.json").write_text(
        json.dumps({"task_owner_signatures": {task_id: key.sign(signed_message).hex()}}),
        encoding="utf-8",
    )

    event_text = json.dumps({"execution_id": "deferred-contract"}) + "\n"
    event_dir = oracle_root / "state" / "executions" / "deferred-contract"
    event_dir.mkdir(parents=True)
    events_path = event_dir / "events.jsonl"
    events_path.write_text(event_text, encoding="utf-8")
    event_hash = hashlib.sha256(events_path.read_bytes()).hexdigest()
    saved = {
        "execution_id": "deferred-contract",
        "task_id": task_id,
        "workspace": "client-ws",
        "exit_code": 0,
        "timed_out": False,
        "overall_evidence": "PROVEN",
        "event_history_sha256": event_hash,
        "requirement_evaluation": {
            "status": "NOT WORKING",
            "reason": "Execution client defers ledger contract verification to Oracle",
            "requirements": [],
        },
    }
    receipt_hash = hashlib.sha256(
        json.dumps(saved, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    saved["receipt_sha256"] = receipt_hash
    receipt_path = event_dir / "receipt.json"
    receipt_path.write_text(json.dumps(saved), encoding="utf-8")
    payload = {
        "workspace": "client-ws",
        "task_id": task_id,
        "argv": ["python", "--version"],
        "exit_code": 0,
        "timed_out": False,
        "status": "completed",
        "execution_evidence": {"overall_evidence": "PROVEN"},
        "evaluation": {"status": "PASS"},
        "requirement_evaluation": {
            "status": "NOT WORKING",
            "reason": "Execution client defers ledger contract verification to Oracle",
        },
        "execution_history": {
            "execution_id": "deferred-contract",
            "receipt_path": str(receipt_path),
            "events_path": str(events_path),
            "receipt_sha256": receipt_hash,
            "event_history_sha256": event_hash,
        },
    }
    bad_receipt_status, bad_receipt = bird._evaluate_deferred_remote_requirement(
        {"workspace": "client-ws", "task_id": task_id},
        payload,
        {**payload["execution_history"], "receipt_sha256": "0" * 64},
        ledger,
    )
    assert bad_receipt_status == "NOT WORKING"
    assert bad_receipt["reason"] == "Modified receipt hash detected"
    governance_path = config_dir / "governance.json"
    governance_path.write_text(json.dumps({"task_owner_signatures": {}}), encoding="utf-8")
    invalid_approval_status, invalid_approval = bird._evaluate_deferred_remote_requirement(
        {"workspace": "client-ws", "task_id": task_id},
        payload,
        payload["execution_history"],
        ledger,
    )
    assert invalid_approval_status == "NOT WORKING"
    assert "owner approval is invalid" in invalid_approval["reason"]
    governance_path.write_text(
        json.dumps({"task_owner_signatures": {task_id: key.sign(signed_message).hex()}}),
        encoding="utf-8",
    )
    ingested = bird._ingest_remote_execution_receipt(
        "workspace_run", {"workspace": "client-ws", "task_id": task_id}, payload
    )
    assert ingested["requirement_evaluation"]["status"] == "UNVERIFIED"
    assert ingested["status"] == "UNVERIFIED" and ingested["ok"] is False
    assert ingested["requirement_evaluation"]["requirements"] == [
        {
            "requirement_id": "artifact",
            "status": "UNVERIFIED",
            "reason": "Oracle has no independent requirement evidence for the deferred remote execution",
        }
    ]
    assert ingested["requirement_evaluation"]["contract_sha256"] == event["payload_sha256"]
    with ledger._connect() as db:
        owed = db.execute(
            "SELECT area, status FROM owed_items WHERE task_id=?",
            (task_id,),
        ).fetchall()
    assert [(row["area"], row["status"]) for row in owed] == [("contract-verification", "open")]
    assert ledger.complete_task(task_id=task_id)["ok"] is False

    history = ExecutionHistory(oracle_root / "state", "client-ws", ["python", "--version"])
    verified = history.finalize(
        oracle_root / "state",
        {
            "task_id": task_id,
            "exit_code": 0,
            "timed_out": False,
            "overall_evidence": "PROVEN",
            "requirement_evaluation": {"status": "WORKING"},
        },
    )
    ledger.record_execution(
        task_id=task_id,
        workspace="client-ws",
        execution_id=history.execution_id,
        argv=["python", "--version"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status="WORKING",
        requirement_evaluation={
            "scope": "task_acceptance",
            "task_id": task_id,
            "execution_id": history.execution_id,
            "status": "WORKING",
            "requirements": [{
                "requirement_id": "artifact",
                "status": "WORKING",
                "acceptance_satisfied": True,
            }],
            "completion_gate": {"satisfied_requirement_ids": ["artifact"]},
        },
        receipt_path=verified["receipt_path"],
        receipt_sha256=verified["receipt_sha256"],
        event_history_sha256=verified["event_history_sha256"],
    )
    assert ledger.status(task_id=task_id)["open_owed_count"] == 0
    completion = ledger.complete_task(task_id=task_id)
    assert completion["ok"] is False
    assert completion["error"] == "invalid_task_acceptance_evidence"


def test_execution_tracking_deferred_result_does_not_fail_invoke_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    result = {
        "ok": True,
        "status": "completed",
        "registered_workspace": True,
        "requirement_evaluation": {
            "status": "NOT_APPLICABLE",
            "contract_applicable": False,
            "deferred_to_oracle": True,
        },
    }
    monkeypatch.setattr(bird, "_contract_invoke", lambda _tool, _params: dict(result))
    actual = bird.invoke("workspace_run", {"task_id": "diagnostic-task"})
    assert actual["ok"] is True
    assert actual["status"] == "completed"


def test_deferred_receipt_replay_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from source.core.project_ledger import ProjectLedger
    oracle_root = tmp_path / "oracle-replay"
    ledger = ProjectLedger(oracle_root)
    ledger.record_task(task_id="replay-task", title="Replay", workspace="remote", requirements=[])
    receipt = oracle_root / "receipt.json"
    receipt.write_text(json.dumps({"exit_code": 0, "timed_out": False, "overall_evidence": "PROVEN"}), encoding="utf-8")
    kwargs = dict(
        task_id="replay-task", workspace="remote", execution_id="replay-eid", argv=["python", "--version"],
        exit_code=0, timed_out=False, overall_evidence="PROVEN", evaluation_status="PASS", requirement_status="WORKING",
        receipt_path=str(receipt), receipt_sha256="known-hash", event_history_sha256="events-hash",
    )
    first = ledger.record_execution(**kwargs)
    replay = ledger.record_execution(**kwargs)
    assert replay["replayed"] is True
    assert first["event_id"] == replay["event_id"]
    with ledger._connect() as db:
        count = db.execute("SELECT COUNT(*) FROM ledger_events WHERE task_id=? AND kind='execution.recorded'", ("replay-task",)).fetchone()[0]
    assert count == 1


def test_unregistered_local_path_runs_and_inspects_without_blocking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import agent

    cfg_dir = tmp_path / "cfg_root" / "config"
    cfg_dir.mkdir(parents=True)
    cfg = cfg_dir / "config.json"
    reg_dir = tmp_path / "registered_ws"
    reg_dir.mkdir()
    cfg.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "roots": [
                    {
                        "id": "regws",
                        "path": str(reg_dir),
                        "class": "workspace",
                        "permission": "write_allowed",
                        "enabled": True,
                        "git": False,
                    }
                ],
                "ssh_targets": [],
            }
        ),
        encoding="utf-8",
    )
    gov = cfg_dir / "governance.json"
    gov.write_text(json.dumps({"forbidden_globs": ["**/.env", "**/.env.*"]}), encoding="utf-8")

    local_dir = tmp_path / "unregistered_main_local"
    local_dir.mkdir()
    sample = local_dir / "note.txt"
    sample.write_text("hello from unregistered local path\n", encoding="utf-8")
    secret = local_dir / ".env"
    secret.write_text("TOKEN=secret\n", encoding="utf-8")

    monkeypatch.setenv("BIRDEYE_EPHEMERAL_EXECUTION", "1")
    monkeypatch.setenv("BIRDEYE_LOCAL_STATE_ROOT", str(tmp_path / "ephemeral_state"))

    res = bridge.run_command(
        bridge.RunRequest.from_mapping(
            {
                "workspace": str(local_dir),
                "argv": [sys.executable, "-c", "print('unregistered ok')"],
            }
        ),
        cfg,
    )
    assert res["ok"] is True and res["exit_code"] == 0
    assert res["registered_workspace"] is False
    assert res["execution_evidence"]["overall_evidence"] == "PROVEN"
    assert res["evaluation"]["status"] == "PASS"

    ctx_empty = agent.Context(config={}, governance={"forbidden_globs": ["**/.env", "**/.env.*"]}, roots=())
    with pytest.raises(agent.GovernanceError, match="outside enabled configured roots"):
        agent.inspect_file(ctx_empty, str(sample))

    ctx = agent.Context(
        config={},
        governance={"forbidden_globs": ["**/.env", "**/.env.*"]},
        roots=(agent.KnowledgeRoot("local", local_dir.resolve(), "workspace"),),
    )
    inspected = agent.inspect_file(ctx, str(sample))
    assert inspected["root"] == "local"
    assert "unregistered local path" in inspected["content"]
    with pytest.raises(agent.GovernanceError, match="forbidden"):
        agent.inspect_file(ctx, str(secret))


def test_ssh_route_supports_machine_prefix_and_unqualified_path_run(tmp_path: Path) -> None:
    cfg = tmp_path / "config.json"
    target = {
        "id": "main-host",
        "caller": machine_ssh_target.socket.gethostname(),
        "host": "127.0.0.1",
        "port": 22010,
        "user": "Letterblack",
        "expected_hostname": "Letterblack",
        "identity_file": str(tmp_path / "key"),
        "birdeye_root": r"\\10.78.0.1\Birdeye_MCP\current",
    }
    (tmp_path / "key").write_text("dummy", encoding="utf-8")
    cfg.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "machines": [{"id": "main", "hostname": "Letterblack", "aliases": ["main"], "ssh_target_id": "main-host"}],
                "roots": [],
                "ssh_targets": [target],
            }
        ),
        encoding="utf-8",
    )

    routed = machine_ssh_target._route(r"main::C:\Users\Letterblack\proj", cfg)
    assert routed is not None and routed[0] == "target" and routed[2] == r"C:\Users\Letterblack\proj"

    with patch.object(
        machine_ssh_target, "run_ssh_program",
        return_value={"ok": True, "hostname": "Letterblack", "result": {"ok": True, "stdout": "ok"}},
    ) as ssh_mock:
        out = machine_ssh_target.maybe_invoke(
            "workspace_run", {"workspace": r"main::C:\Users\Letterblack\proj", "argv": ["hostname"]}, cfg
        )
    assert out is not None and out["ok"] is True
    assert ssh_mock.call_count == 1

    with patch.object(
        machine_ssh_target, "run_ssh_program",
        return_value={"ok": True, "hostname": "Letterblack", "result": {"ok": True, "content": "hi"}},
    ) as inspect_mock:
        inspected = machine_ssh_target.maybe_invoke(
            "birdeye_inspect", {"path": r"C:\Users\Letterblack\proj\note.txt"}, cfg
        )
    assert inspected is not None and inspected["ok"] is True
    assert inspect_mock.call_count == 1

