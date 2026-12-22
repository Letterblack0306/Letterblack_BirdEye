import sys
from source.mcp import mcp_server as bird


def test_job_timeout_closes_children_and_filters_environment(local_workspace, monkeypatch):
    import os
    import psutil
    import pytest
    from source.workspace import workspace_bridge as bridge

    if os.name != "nt":
        pytest.skip("Windows job lifecycle")
    root, cfg = local_workspace
    monkeypatch.setenv("BIRDEYE_TEST_PRIVATE", "disposable")
    program = root / "worker.py"
    program.write_text(
        "import os,subprocess,sys,time\n"
        "assert 'BIRDEYE_TEST_PRIVATE' not in os.environ\n"
        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(20)'])\n"
        "open('child.pid','w').write(str(p.pid))\n"
        "time.sleep(20)\n"
    )
    result = bridge.run_command(bridge.RunRequest("project", (sys.executable, "worker.py"),
                                                   timeout_seconds=2), cfg)
    assert result["timed_out"]
    assert not psutil.pid_exists(int((root / "child.pid").read_text()))
    outside = root.parent / "outside"
    with pytest.raises(bridge.BridgeError, match="DENY"):
        bridge.run_command(bridge.RunRequest("project", (sys.executable, "worker.py", str(outside))), cfg)
    assert not outside.exists()


def test_posix_command_releases_owned_descendants(local_workspace):
    import os
    import signal
    from pathlib import Path
    import time
    import pytest
    from source.workspace import workspace_bridge as bridge

    if not sys.platform.startswith("linux"):
        pytest.skip("Linux process group lifecycle")
    root, cfg = local_workspace
    program = root / "owned_worker.py"
    program.write_text(
        "import subprocess,sys,time\n"
        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],"
        "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n"
        "open('owned.pid','w').write(str(p.pid))\n"
        "if len(sys.argv)>1: time.sleep(60)\n"
    )
    for timed in (False, True):
        args = (sys.executable, program.name) + (("wait",) if timed else ())
        result = bridge.run_command(bridge.RunRequest("project", args, timeout_seconds=2), cfg)
        pid = int((root / "owned.pid").read_text())
        stat = Path(f"/proc/{pid}/stat")
        def running():
            try:
                return stat.read_text().split(") ", 1)[1][0] != "Z"
            except FileNotFoundError:
                return False
        try:
            assert bool(result["timed_out"]) == timed
            if not timed:
                assert result["exit_code"] == 0
            deadline = time.monotonic() + 2
            while running() and time.monotonic() < deadline:
                time.sleep(.05)
            assert not running(), "owned descendant still running after command"
        finally:
            if running():
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def test_embedded_lbe_scope_and_no_effect(local_workspace):
    import json
    from pathlib import Path
    import pytest
    from source.workspace import workspace_bridge as bridge

    root, cfg = local_workspace
    data = json.loads(cfg.read_text())
    item = data["roots"][0]
    item.pop("permission")
    cfg.write_text(json.dumps(data))
    marker = root / "blocked"
    args = (sys.executable, "-c", "open('blocked','w').close()")
    with pytest.raises(bridge.BridgeError, match="ESCALATE"):
        bridge.run_command(bridge.RunRequest("project", args, capability="inspect"), cfg)
    with pytest.raises(bridge.BridgeError, match="DENY"):
        bridge.run_command(bridge.RunRequest("project", ("cmd.exe", "/c", "echo blocked > blocked")), cfg)
    assert not marker.exists()
    result = bridge.run_command(bridge.RunRequest("project", (sys.executable, "--version")), cfg)
    receipt = json.loads(Path(result["execution_history"]["receipt_path"]).read_text())
    assert receipt["authority"]["decision"] == "ALLOW"
    assert receipt["authority"]["authority"] == "embedded-lbe"
    entries = bridge.command_history(cfg)["records"]
    assert {"LBE_DENY", "LBE_ESCALATE", "LBE_ALLOW"} <= {e["classification"] for e in entries}
    for change in ({"class": "knowledge"}, {"class": "memory"}, {"class": "workspace", "enabled": False}):
        item.update(change)
        cfg.write_text(json.dumps(data))
        with pytest.raises(bridge.BridgeError, match="unregistered"):
            bridge.run_command(bridge.RunRequest("project", args), cfg)
    assert not marker.exists()


def test_key_checked_before_command(local_workspace):
    root, _ = local_workspace
    args = {"workspace": "project", "idempotency_key": "repeat-local",
            "argv": [sys.executable, "-c", "open('marker','a').write('x')"]}
    first = bird.invoke("workspace_run", args)
    assert first.get("exit_code") == 0, first
    replay = bird.invoke("workspace_run", args)
    assert replay["idempotent_replay"]
    assert replay["execution_history"] == first["execution_history"]
    conflict = bird.invoke("workspace_run", dict(args, task_id="different"))
    assert conflict["error"] == "IdempotencyConflict"
    assert (root / "marker").read_text() == "x"


def test_concurrent_http_retries(local_workspace):
    import asyncio
    import socket

    import uvicorn
    from http_mcp_server import build_app
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from tools.smoke_birdeye_http import _payload

    root, _ = local_workspace
    args = {"workspace": "project", "idempotency_key": "concurrent-local",
            "argv": [sys.executable, "-c", "open('count','a').write('1')"]}

    async def exercise():
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
            server = uvicorn.Server(uvicorn.Config(build_app(), log_level="error"))
            running = asyncio.create_task(server.serve(sockets=[sock]))
            try:
                while not server.started:
                    if running.done():
                        await running
                        raise RuntimeError("BirdEye did not start")
                    await asyncio.sleep(0.01)
                async with streamable_http_client(url) as streams:
                    async with ClientSession(*streams[:2]) as session:
                        await session.initialize()
                        calls = [session.call_tool("workspace_run", args) for _ in range(2)]
                        results = [_payload(r) for r in await asyncio.gather(*calls)]
                        denied = _payload(await session.call_tool(
                            "workspace_run", {"workspace": "unknown", "argv": args["argv"]}))
            finally:
                server.should_exit = True
                await running
        assert denied["ok"] is False and "unregistered" in denied["message"]
        assert all(r.get("exit_code") == 0 for r in results), results
        assert sum(bool(r.get("idempotent_replay")) for r in results) == 1
        assert results[0]["execution_id"] == results[1]["execution_id"]
        assert (root / "count").read_text() == "1"

    asyncio.run(asyncio.wait_for(exercise(), timeout=30))


def test_corrupt_or_pending_cache_blocks_dispatch(local_workspace):
    root, _ = local_workspace
    args = {"workspace": "project", "idempotency_key": "test-pending",
            "argv": [sys.executable, "-c", "open('unexpected','w').close()"]}
    for contents in ('{', '{"test-pending":{"pending":true}}'):
        bird._IDEMPOTENCY_CACHE_PATH.write_text(contents)
        result = bird.invoke("workspace_run", args)
        assert result["status"] == "BLOCKED"
        assert not (root / "unexpected").exists()
        assert bird._IDEMPOTENCY_CACHE_PATH.read_text() == contents


def test_governance_allowlist_and_journal_receipt_binding(local_workspace):
    import json
    import pytest
    from source.workspace import workspace_bridge as bridge

    root, cfg = local_workspace
    cfg.with_name("governance.json").write_text(
        json.dumps({
            "allowed_commands": [["python", "--version"]],
            "mutation_commands": [["git", "add"]],
            "blocked_commands": ["hostname"],
        }),
        encoding="utf-8",
    )
    with pytest.raises(bridge.BridgeError, match="governance\\.allowed_commands"):
        bridge.run_command(bridge.RunRequest("project", (sys.executable, "-c", "print(1)")), cfg)

    allowed = bridge.run_command(bridge.RunRequest("project", (sys.executable, "--version")), cfg)
    assert allowed["exit_code"] == 0
    eid = allowed["execution_history"]["execution_id"]
    records = bridge.command_history(cfg, workspace="project")["records"]
    assert any(r.get("receipt_id") == eid for r in records)


def test_ingest_remote_execution_receipt(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.setenv("BIRDEYE_LOCAL_STATE_ROOT", str(tmp_path))
    remote = {
        "workspace": "main",
        "argv": ["python", "--version"],
        "exit_code": 0,
        "execution_evidence": {"overall_evidence": "PROVEN"},
        "evaluation": {"status": "PASS"},
        "execution_history": {
            "execution_id": "bird-remote-1",
            "receipt_path": "C:/temp/receipt.json",
            "events_path": "C:/temp/events.jsonl",
            "receipt_sha256": "abc123",
            "event_history_sha256": "def456",
        },
        "_remote_artifacts": {
            "bird-remote-1": {"receipt": '{"ok":true}', "events": '{"event":"done"}\n'}
        },
    }
    out = bird._ingest_remote_execution_receipt("workspace_run", {"workspace": "main"}, remote)
    assert "_remote_artifacts" not in out
    assert out["ledger_recorded"] is True
    assert Path(out["execution_history"]["receipt_path"]).parent == tmp_path / "executions" / "bird-remote-1"
    assert (tmp_path / "executions" / "bird-remote-1" / "receipt.json").read_text(encoding="utf-8") == '{"ok":true}'


def test_informative_boundary_governance_reasons_allow_and_deny(local_workspace):
    import hashlib
    import json
    from pathlib import Path
    import pytest
    from source.workspace import workspace_bridge as bridge

    root, cfg = local_workspace
    gov_path = cfg.with_name("governance.json")
    gov_bytes = json.dumps({
        "allowed_commands": [],
        "blocked_commands": ["git reset --hard", "EncodedCommand"],
    }).encode("utf-8")
    gov_path.write_bytes(gov_bytes)
    expected_policy_sha = hashlib.sha256(gov_bytes).hexdigest()

    # 1. ALLOW: read-only command succeeds with decision-time provenance and matching disk receipt.
    res = bridge.run_command(bridge.RunRequest("project", ("hostname",)), cfg)
    assert res["exit_code"] == 0
    auth = res["authority"]
    assert auth["decision"] == "ALLOW"
    assert auth["capability"] == "inspect"
    assert auth["mutation"] is False
    assert auth["policy"]["path"] == str(gov_path.resolve())
    assert auth["policy"]["sha256"] == expected_policy_sha
    assert auth["policy"]["mode"] == "boundary-only"
    assert auth["workspace"] == "project"
    assert auth["workspace_root"] == str(root.resolve())
    assert auth["workspace_permission"] == "write_allowed"
    assert auth["mode"] == "coding"
    assert auth["mode_rationale"]
    assert auth["boundaries"]["blocked_commands"] == "cleared"
    assert auth["boundaries"]["command_allowlist"].startswith("inactive")
    assert expected_policy_sha[:12] in auth["reason"]

    receipt_path = Path(res["execution_history"]["receipt_path"])
    assert receipt_path.is_file()
    disk_receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert disk_receipt["receipt_sha256"] == res["execution_history"]["receipt_sha256"]
    assert disk_receipt["authority"]["policy"]["sha256"] == expected_policy_sha
    assert disk_receipt["authority"]["policy"]["path"] == str(gov_path.resolve())
    assert disk_receipt["authority"]["boundaries"] == auth["boundaries"]
    assert disk_receipt["authority"]["reason"] == auth["reason"]
    assert disk_receipt["exit_code"] == 0
    assert disk_receipt["stdout_sha256"] == hashlib.sha256(res["stdout"].encode("utf-8")).hexdigest()
    assert bridge.verify_receipt_policy_freshness(disk_receipt, cfg)["current"] is True

    # 2. DENY: hard boundary prevented execution and persisted a durable denial receipt on disk.
    with pytest.raises(bridge.BridgeError) as exc_info:
        bridge.run_command(bridge.RunRequest("project", ("git", "reset", "--hard")), cfg)
    details = exc_info.value.details
    assert details["decision"] == "DENY"
    assert details["executed"] is False
    assert details["exit_code"] is None
    assert "governance.blocked_commands" in details["rule"]
    assert details["policy"]["sha256"] == expected_policy_sha
    assert details["policy"]["path"] == str(gov_path.resolve())
    assert "git reset --hard" in details["why"]
    assert details["boundaries"]["blocked_commands"].startswith("violated")
    assert details["recovery"]
    deny_hist = details["execution_history"]
    deny_receipt_path = Path(deny_hist["receipt_path"])
    assert deny_receipt_path.is_file()
    deny_disk = json.loads(deny_receipt_path.read_text(encoding="utf-8"))
    assert deny_disk["receipt_sha256"] == deny_hist["receipt_sha256"]
    assert deny_disk["executed"] is False
    assert deny_disk["exit_code"] is None
    assert deny_disk["decision"] == "DENY"
    assert deny_disk["authority"]["policy"]["sha256"] == expected_policy_sha
    assert deny_disk["authority"]["boundaries"] == details["boundaries"]
    assert deny_disk["authority"]["reason"] == details["why"]


def test_escalate_approval_correlation_and_stale_policy_rejection(local_workspace):
    import hashlib
    import json
    import uuid
    from pathlib import Path
    from source.workspace import workspace_bridge as bridge

    root, cfg = local_workspace
    data = json.loads(cfg.read_text(encoding="utf-8"))
    data["roots"][0]["permission"] = "read_only"
    cfg.write_text(json.dumps(data), encoding="utf-8")

    gov_path = cfg.with_name("governance.json")
    v1_bytes = json.dumps({"allowed_commands": [], "blocked_commands": ["git reset --hard"]}).encode("utf-8")
    gov_path.write_bytes(v1_bytes)
    sha_v1 = hashlib.sha256(v1_bytes).hexdigest()

    op_id = f"op-stale-check-{uuid.uuid4().hex}"
    marker = root / "approved_effect.txt"
    args = {
        "workspace": "project",
        "argv": [sys.executable, "-c", "open('approved_effect.txt','w',encoding='utf-8').write('approved-v2')"],
        "request_id": op_id,
        "intent": "verify escalate approval correlation and stale policy check",
    }

    # 1. ESCALATE: no execution before approval; durable escalation receipt persisted on disk.
    esc = bird.invoke("workspace_run", args)
    assert esc["ok"] is False
    assert esc["decision"] == "ESCALATE"
    assert esc["executed"] is False
    assert esc["exit_code"] is None
    assert esc["operation_id"] == op_id
    assert esc["policy"]["sha256"] == sha_v1
    assert esc["policy"]["path"] == str(gov_path.resolve())
    assert esc["mode_rationale"]
    assert esc["recovery"]
    assert not marker.exists()
    esc_path = Path(esc["execution_history"]["receipt_path"])
    assert esc_path.is_file()
    esc_disk = json.loads(esc_path.read_text(encoding="utf-8"))
    assert esc_disk["receipt_sha256"] == esc["execution_history"]["receipt_sha256"]
    assert esc_disk["authority"]["policy"]["sha256"] == sha_v1
    assert esc_disk["decision"] == "ESCALATE"

    # Record approval under policy v1, then mutate governance.json to policy v2.
    approval_v1 = bridge.record_operation_approval(op_id, cfg, approved_by="owner-v1")
    assert approval_v1["policy_sha256"] == sha_v1

    v2_bytes = json.dumps({
        "allowed_commands": [],
        "blocked_commands": ["git reset --hard", "EncodedCommand"],
    }).encode("utf-8")
    gov_path.write_bytes(v2_bytes)
    sha_v2 = hashlib.sha256(v2_bytes).hexdigest()
    assert sha_v2 != sha_v1

    # Stale receipt freshness check must flag the v1 receipt as stale.
    freshness_v1 = bridge.verify_receipt_policy_freshness(esc_disk, cfg)
    assert freshness_v1["current"] is False
    assert freshness_v1["stale"] is True
    assert freshness_v1["receipt_policy_sha256"] == sha_v1
    assert freshness_v1["current_policy_sha256"] == sha_v2

    # Stale v1 approval must NOT authorize execution under policy v2.
    stale_attempt = bird.invoke("workspace_run", args)
    assert stale_attempt["ok"] is False
    assert stale_attempt["decision"] == "ESCALATE"
    assert stale_attempt["policy"]["sha256"] == sha_v2
    assert stale_attempt["approval"]["stale_rejected"] is True
    assert stale_attempt["approval"]["stale_policy_sha256"] == sha_v1
    assert sha_v1[:12] in stale_attempt["why"]
    assert not marker.exists()

    # Fresh approval under policy v2 authorizes execution with full correlation.
    approval_v2 = bridge.record_operation_approval(op_id, cfg, approved_by="owner-v2", note="approved-under-v2")
    assert approval_v2["policy_sha256"] == sha_v2
    approved = bird.invoke("workspace_run", args)
    assert approved["ok"] is True, approved
    assert approved["exit_code"] == 0
    assert marker.read_text(encoding="utf-8") == "approved-v2"
    auth = approved["authority"]
    assert auth["decision"] == "ALLOW"
    assert auth["policy"]["sha256"] == sha_v2
    assert auth["approval"]["applied"] is True
    assert auth["approval"]["consumed"] is True
    assert auth["approval"]["approved_by"] == "owner-v2"
    assert auth["approval"]["operation_id"] == op_id
    assert auth["approval"]["policy_sha256"] == sha_v2
    assert not bridge.has_owner_approval(op_id, cfg)

    app_disk = json.loads(Path(approved["execution_history"]["receipt_path"]).read_text(encoding="utf-8"))
    assert app_disk["receipt_sha256"] == approved["execution_history"]["receipt_sha256"]
    assert app_disk["authority"]["policy"]["sha256"] == sha_v2
    assert app_disk["authority"]["approval"]["applied"] is True
    assert bridge.verify_receipt_policy_freshness(app_disk, cfg)["current"] is True


def test_remote_ledger_lock_retries_ingestion_only(monkeypatch):
    import sqlite3
    from source.mcp import mcp_server as bird
    remote = {"ok": True, "exit_code": 0, "execution_history": {"execution_id": "existing"}}
    calls = []
    def ingest(tool, params, result):
        calls.append(result)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return {**result, "ledger_recorded": True}
    monkeypatch.setattr(bird, "_ingest_remote_execution_receipt", ingest)
    out = bird._ingest_remote_with_recovery("workspace_run", {}, remote)
    assert out["ledger_recorded"] is True and len(calls) == 2
    assert all(x is remote for x in calls)
    def locked(*args):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(bird, "_ingest_remote_execution_receipt", locked)
    out = bird._ingest_remote_with_recovery("workspace_run", {"task_id": "contract"}, remote)
    assert out["exit_code"] == 0 and out["ledger_recorded"] is False
    assert out["status"] == "UNVERIFIED" and out["task_continuation"]["outcome_accepted"] is False
