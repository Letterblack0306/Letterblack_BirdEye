"""Behavioural regression tests for Wave 1 & Wave 2 agent lifecycle fixes."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from source.core.project_ledger import ProjectLedger
from source.mcp import mcp_server as bird
from source.workspace import workspace_bridge as wb


def _write_receipt(state_dir: Path, execution_id: str, task_id: str, workspace: str) -> tuple[Path, str, str]:
    from source.evidence.execution_evidence import _canonical_sha256
    import hashlib

    folder = state_dir / "executions" / execution_id
    folder.mkdir(parents=True, exist_ok=True)
    events_bytes = json.dumps({"kind": "execution.receipt", "execution_id": execution_id}).encode("utf-8") + b"\n"
    (folder / "events.jsonl").write_bytes(events_bytes)
    events_sha = hashlib.sha256(events_bytes).hexdigest()
    receipt = {
        "execution_id": execution_id,
        "task_id": task_id,
        "workspace": workspace,
        "exit_code": 0,
        "timed_out": False,
        "overall_evidence": "PROVEN",
        "event_history_sha256": events_sha,
    }
    receipt_sha = _canonical_sha256(receipt)
    receipt["receipt_sha256"] = receipt_sha
    receipt_path = folder / "receipt.json"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    return receipt_path, receipt_sha, events_sha


def test_different_idempotency_keys_execute_in_parallel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache_path = tmp_path / "idempotency-cache.json"
    monkeypatch.setattr(bird, "_IDEMPOTENCY_CACHE_PATH", cache_path)
    monkeypatch.setattr(bird, "validate_tool_arguments", lambda _tool, _params: [])

    barrier = threading.Barrier(2, timeout=5.0)
    entered: list[str] = []

    def fake_invoke(tool: str, params: dict) -> dict:
        entered.append(str(params.get("intent")))
        barrier.wait()
        return {"ok": True, "intent": params.get("intent"), "exit_code": 0}

    monkeypatch.setattr(bird, "_invoke", fake_invoke)

    results: list[dict] = []

    def run_one(key: str, intent: str) -> None:
        results.append(
            bird._contract_invoke(
                "workspace_run",
                {"workspace": "ws", "argv": ["echo", intent], "intent": intent, "idempotency_key": key},
            )
        )

    t1 = threading.Thread(target=run_one, args=("parallel-key-alpha-1", "alpha"))
    t2 = threading.Thread(target=run_one, args=("parallel-key-beta-2", "beta"))
    t1.start()
    t2.start()
    t1.join(timeout=6.0)
    t2.join(timeout=6.0)

    assert len(results) == 2
    assert all(r.get("ok") is True for r in results)
    assert set(entered) == {"alpha", "beta"}


def test_escalate_is_not_cached_under_idempotency_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache_path = tmp_path / "idempotency-cache.json"
    monkeypatch.setattr(bird, "_IDEMPOTENCY_CACHE_PATH", cache_path)
    monkeypatch.setattr(bird, "validate_tool_arguments", lambda _tool, _params: [])

    calls = {"count": 0}

    def fake_invoke(tool: str, params: dict) -> dict:
        calls["count"] += 1
        if calls["count"] == 1:
            return {
                "ok": False,
                "status": "BLOCKED",
                "decision": "ESCALATE",
                "authority": {"decision": "ESCALATE"},
                "message": "LBE ESCALATE: approval required",
            }
        return {"ok": True, "status": "WORKING", "exit_code": 0}

    monkeypatch.setattr(bird, "_invoke", fake_invoke)
    params = {"workspace": "ws", "argv": ["echo", "ok"], "idempotency_key": "escalate-retry-key-1"}

    first = bird._contract_invoke("workspace_run", params)
    assert first["ok"] is False
    assert first["decision"] == "ESCALATE"

    second = bird._contract_invoke("workspace_run", params)
    assert second["ok"] is True
    assert calls["count"] == 2
    assert second.get("idempotent_replay") is not True


def test_command_history_filters_workspace_before_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "config" / "config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("BIRDEYE_LOCAL_STATE_ROOT", str(tmp_path / "state"))

    wb._append_journal(cfg, workspace="mini", task_id="t1", argv=("hostname",), exit_code=0, duration=0.2, head_before=None, head_after=None, classification="remote-execution")
    wb._append_journal(cfg, workspace="mini", task_id="t2", argv=("whoami",), exit_code=0, duration=0.3, head_before=None, head_after=None, classification="remote-execution")
    for idx in range(10):
        wb._append_journal(cfg, workspace="oracle", task_id=f"o{idx}", argv=("pwd",), exit_code=0, duration=0.1, head_before=None, head_after=None, classification="success")

    hist = wb.command_history(cfg, limit=2, workspace="mini")
    assert hist["count"] == 2
    assert [r["task_id"] for r in hist["records"]] == ["t1", "t2"]


def test_remote_ingestion_records_elapsed_seconds_and_transport_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "config" / "config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("{}", encoding="utf-8")
    state_dir = tmp_path / "state"
    monkeypatch.setenv("BIRDEYE_LOCAL_STATE_ROOT", str(state_dir))
    monkeypatch.setattr(bird, "CONFIG_PATH", cfg)
    ledger = ProjectLedger(state_dir)
    monkeypatch.setattr(bird, "_active_project_ledger", lambda: ledger)

    # 1. Transport error without execution_history is still journaled
    err_res = bird._ingest_remote_execution_receipt(
        "workspace_run",
        {"workspace": "mini", "argv": ["hostname"], "task_id": "task-ssh-err"},
        {"ok": False, "error": "SSH_TRANSPORT_UNAVAILABLE", "elapsed_seconds": 1.25},
    )
    assert err_res["ok"] is False

    # 2. Successful remote run logs elapsed_seconds (not 0.0)
    rp, rsha, esha = _write_receipt(state_dir, "bird-20261222-170000-abcdef12", "job-bird-20261222-170000-abcdef12", "mini")
    bird._ingest_remote_execution_receipt(
        "workspace_run",
        {"workspace": "mini", "argv": ["hostname"]},
        {
            "ok": True,
            "workspace": "mini",
            "argv": ["hostname"],
            "exit_code": 0,
            "elapsed_seconds": 2.45,
            "execution_evidence": {"overall_evidence": "PROVEN"},
            "evaluation": {"status": "PASS"},
            "execution_history": {
                "execution_id": "bird-20261222-170000-abcdef12",
                "receipt_path": str(rp),
                "receipt_sha256": rsha,
                "event_history_sha256": esha,
            },
        },
    )

    hist = wb.command_history(cfg, limit=10, workspace="mini")
    assert hist["count"] == 2
    assert hist["records"][0]["classification"] == "remote-transport-error"
    assert hist["records"][0]["error"] == "SSH_TRANSPORT_UNAVAILABLE"
    assert hist["records"][1]["classification"] == "remote-execution"
    assert hist["records"][1]["duration"] == pytest.approx(2.45)


def test_ledger_auto_complete_global_gate_isolation_and_completion_summary(tmp_path: Path) -> None:
    ledger = ProjectLedger(tmp_path)

    # 1. Failed auto-initiated execution_tracking task opens an owed item on itself
    #    but MUST NOT poison global publication_gate.
    auto_fail_id = ledger.resolve_task_id(
        task_id=None,
        workspace="ws-a",
        fallback_id="job-bird-20261222-170001-11111111",
        title="Auto fail",
    )
    ledger.record_execution(
        task_id=auto_fail_id,
        workspace="ws-a",
        execution_id="bird-20261222-170001-11111111",
        argv=["false"],
        exit_code=1,
        timed_out=False,
        overall_evidence="FAILED",
        evaluation_status="FAIL",
        requirement_status=None,
        receipt_path=None,
        receipt_sha256=None,
        event_history_sha256=None,
    )
    global_gate = ledger.publication_gate(target="global")
    assert global_gate["ready"] is True
    assert global_gate["open_owed_count"] == 0

    # 2. Successful auto-initiated execution_tracking task emits task.completed and passes task publication_gate.
    auto_ok_id = ledger.resolve_task_id(
        task_id=None,
        workspace="ws-a",
        fallback_id="job-bird-20261222-170002-22222222",
        title="Auto ok",
    )
    rp, rsha, esha = _write_receipt(tmp_path, "bird-20261222-170002-22222222", auto_ok_id, "ws-a")
    ledger.record_execution(
        task_id=auto_ok_id,
        workspace="ws-a",
        execution_id="bird-20261222-170002-22222222",
        argv=["echo", "hi"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status=None,
        receipt_path=str(rp),
        receipt_sha256=rsha,
        event_history_sha256=esha,
    )
    auto_digest = ledger.task_continuity_digest(auto_ok_id)
    assert auto_digest["lifecycle_state"] == "completed"
    assert auto_digest["publication"]["ready"] is True

    # 3. Explicit tracking task completed with summary exposes completion_summary in task_continuity_digest.
    ledger.record_task(task_id="task-handoff-1", title="Handoff test", workspace="ws-a", intent="test handoff")
    rp2, rsha2, esha2 = _write_receipt(tmp_path, "bird-20261222-170003-33333333", "task-handoff-1", "ws-a")
    ledger.record_execution(
        task_id="task-handoff-1",
        workspace="ws-a",
        execution_id="bird-20261222-170003-33333333",
        argv=["echo", "done"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status=None,
        receipt_path=str(rp2),
        receipt_sha256=rsha2,
        event_history_sha256=esha2,
    )
    done = ledger.complete_task(task_id="task-handoff-1", summary="Verified handoff summary text")
    assert done["ok"] is True
    digest = ledger.task_continuity_digest("task-handoff-1")
    assert digest["completion_summary"] == "Verified handoff summary text"


def test_complete_task_rolls_back_when_publication_not_ready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = ProjectLedger(tmp_path)
    ledger.record_task(task_id="task-rollback-1", title="Rollback test", workspace="ws-a")
    rp, rsha, esha = _write_receipt(tmp_path, "bird-20261222-170004-44444444", "task-rollback-1", "ws-a")
    ledger.record_execution(
        task_id="task-rollback-1",
        workspace="ws-a",
        execution_id="bird-20261222-170004-44444444",
        argv=["echo", "ok"],
        exit_code=0,
        timed_out=False,
        overall_evidence="PROVEN",
        evaluation_status="PASS",
        requirement_status=None,
        receipt_path=str(rp),
        receipt_sha256=rsha,
        event_history_sha256=esha,
    )

    monkeypatch.setattr(
        ledger,
        "_task_publication_state",
        lambda _db, _tid: {
            "publication_scope": "task",
            "task_id": "task-rollback-1",
            "ready": False,
            "outcome_accepted": False,
            "open_owed_count": 0,
            "acceptance_status": "UNVERIFIED",
            "completion_scope": "execution_tracking",
            "completion_event_id": None,
            "latest_execution_id": "bird-20261222-170004-44444444",
            "latest_receipt_sha256": rsha,
            "reason": "simulated_drift",
        },
    )
    res = ledger.complete_task(task_id="task-rollback-1", summary="Should rollback")
    assert res["ok"] is False
    assert res["error"] == "completion_evidence_changed"

    # Task must remain in_progress (not stuck in completed)
    with ledger._lock, ledger._connect() as db:
        status = db.execute("SELECT status FROM tasks WHERE task_id=?", ("task-rollback-1",)).fetchone()["status"]
    assert status == "in_progress"
