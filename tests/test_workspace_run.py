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
