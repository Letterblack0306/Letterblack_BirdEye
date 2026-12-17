import json
import socket
import pytest
from source.workspace import workspace_bridge as bridge
from source.mcp import mcp_server as bird


def test_native_scope(local_workspace, monkeypatch):
    root, cfg = local_workspace
    other = root.parent / "ordinary"
    other.mkdir()
    saved = cfg.read_bytes()
    def fail(*a, **kw):
        raise AssertionError("unexpected LBE admission")
    monkeypatch.setattr(bridge, "_governed_execute", fail)
    res = bird.invoke("workspace_run", dict(workspace=str(other), argv=["hostname"], task_id="diagnostic"))
    assert res.get("ok") and res["stdout"].strip() == socket.gethostname(), res
    assert res["authority"]["registered"] is False
    seq = bridge.run_sequence(bridge.RunSequenceRequest.from_mapping(
        dict(workspace=str(other), commands=[dict(argv=["pwd"]), dict(argv=["hostname"])])), cfg)
    assert seq["commands"][0]["stdout"].strip() == str(other)
    assert seq["sequence_status"] == "completed"
    assert seq["exit_code"] == 0 and not seq["timed_out"]
    assert seq["execution_evidence"]["overall_evidence"] == "PROVEN"
    assert cfg.read_bytes() == saved and not list(other.iterdir())
    for argv in [["sh", "-c", "echo unsafe"], ["hostname", "newname"], ["git", "reset", "--hard"]]:
        with pytest.raises(bridge.BridgeError):
            bridge.run_command(bridge.RunRequest(str(other), tuple(argv)), cfg)


def test_registered_scope(local_workspace):
    root, cfg = local_workspace
    (root / "pyproject.toml").write_text("[project]")
    res = bridge.run_command(bridge.RunRequest(str(root), ("hostname",)), cfg)
    assert res["authority"]["authority"] == "embedded-lbe"
    guidance = res["authority"]["workspace_context"]
    assert "python" in guidance["project_types"], guidance
    assert guidance["advisory"] and guidance["references"][1]["hash"]
    for override in [{"enabled": False}, {"class": "memory"}]:
        cfg.write_text(json.dumps({"roots":[{"id":"project","path":str(root),**override}]}))
        with pytest.raises(bridge.BridgeError):
            bridge.run_command(bridge.RunRequest(str(root), ("hostname",)), cfg)


def test_history_scope(tmp_path, monkeypatch):
    import sqlite3
    from lbe_system import integration as lbe

    archive = tmp_path / "history.db"
    with sqlite3.connect(archive) as db:
        db.execute("CREATE TABLE workspace_memory(memory_id,subject,predicate,canonical_workspace_root,"
                   "validation_status,superseded_by,updated_at)")
        db.executemany("INSERT INTO workspace_memory VALUES(?, 'check', 'result', ?, ?, ?, 1)", [
            ("good", "/project", "verified", None), ("other", "/other", "verified", None),
            ("obsolete", "/project", "verified", "good"), ("bad", "/project", "unverified", None)])
    monkeypatch.setattr(lbe, "LBE_MEMORY_ARCHIVE", archive)
    refs, state = lbe.scoped_history("/project", "check", ephemeral=False)
    assert state == "matched" and [x["memory_id"] for x in refs] == ["good"]
    assert lbe.scoped_history("/project", "check", ephemeral=True) == ([], "oracle_only")
    assert lbe.scoped_history("/project", "other", ephemeral=False) == ([], "no_scoped_match")


def test_remote_memory_binding(tmp_path, monkeypatch):
    import sqlite3
    from lbe_system import integration as lbe
    archive = tmp_path / "archive.db"
    with sqlite3.connect(archive) as db:
        db.execute("CREATE TABLE snapshot_metadata(host)")
        db.execute("INSERT INTO snapshot_metadata VALUES ('mini')")
        db.execute("CREATE TABLE workspace_memory(memory_id,subject,predicate,canonical_workspace_root,"
                   "validation_status,superseded_by,updated_at)")
        db.execute("INSERT INTO workspace_memory VALUES ('r', 'check', 'result', 'C:/app', 'verified', NULL, 1)")
    monkeypatch.setattr(lbe, "LBE_MEMORY_ARCHIVE", archive)
    assert lbe.scoped_history('C:/app', 'check', ephemeral=False, host='MINI')[1] == 'matched'
    assert lbe.scoped_history('C:/app', 'check', ephemeral=False, host='MAIN')[0] == []


def test_native_policy_and_version(local_workspace):
    import sys
    root, cfg = local_workspace
    other = root.parent / "outside"
    other.mkdir()
    res = bridge.run_command(bridge.RunRequest(str(other), (sys.executable, "--version")), cfg)
    assert res["evaluation"]["status"] == "PASS"
    (cfg.parent / "governance.json").write_text(json.dumps({"blocked_commands":["hostname"]}))
    with pytest.raises(bridge.BridgeError, match="policy"):
        bridge.run_command(bridge.RunRequest(str(other), ("hostname",)), cfg)


def test_remote_mcp_source_is_never_a_local_file(tmp_path, monkeypatch):
    import agent
    from source.indexing import eye_query

    src = {"kind": "remote-mcp-memory", "id": "project-memory-plans"}
    root = {"id": "memory", "class": "memory", "authority": "historical",
            "path": str(tmp_path), "sources": [src]}
    monkeypatch.setattr(eye_query, "_memory_root", lambda: root)
    local, ssh, statuses = eye_query._memory_source_plan()
    assert not local and not ssh and statuses[0]["machine"] == "remote-mcp"
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"roots": [root]}))
    monkeypatch.setattr(agent, "CONFIG_PATH", cfg)
    monkeypatch.setenv("BIRDEYE_EYES_ACTIVE", "0")
    assert not agent.Context.load().roots[0].sources
