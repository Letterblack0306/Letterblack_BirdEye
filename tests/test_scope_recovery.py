import json
import socket
import sys
from pathlib import Path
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
    for argv in [["format", "C:"], ["hostname", "newname"], ["git", "reset", "--hard"]]:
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


def test_machine_scoped_write_allowed_permits_external_paths_and_shells(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import socket
    from source.adapters import machine_ssh_target
    from source.mcp import mcp_server as bird

    ws = tmp_path / "machine_ws"
    ws.mkdir()
    outside = tmp_path / "other_project"
    outside.mkdir()
    sample = outside / "file.txt"
    sample.write_text("cross-path-ok", encoding="utf-8")

    (tmp_path / "governance.json").write_text(
        json.dumps({"blocked_commands": ["EncodedCommand", "git reset --hard", "format"]}),
        encoding="utf-8",
    )
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps({
            "schema_version": 2,
            "machines": [
                {"id": "mini", "hostname": socket.gethostname(), "aliases": ["mini", socket.gethostname()]},
                {"id": "main", "hostname": "Letterblack", "ssh_target_id": "main-host", "aliases": ["main", "Letterblack"]},
            ],
            "roots": [
                {
                    "id": "mini",
                    "path": str(ws),
                    "class": "workspace",
                    "permission": "write_allowed",
                    "allow_external_paths": True,
                    "enabled": True,
                    "git": False,
                }
            ],
            "ssh_targets": [
                {
                    "id": "main-host",
                    "caller": socket.gethostname(),
                    "host": "127.0.0.1",
                    "port": 22010,
                    "user": "Letterblack",
                    "expected_hostname": "Letterblack",
                    "identity_file": str(tmp_path / "id_ed25519"),
                    "default_workspace": r"C:\\",
                    "birdeye_root": str(tmp_path),
                }
            ],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(bird, "CONFIG_PATH", cfg)

    # 1. Machine-scoped root with allow_external_paths executes commands touching external paths cleanly.
    out = bird.invoke("workspace_run", {
        "workspace": "mini",
        "argv": [sys.executable, "-c", f"print(open({str(sample)!r}).read())"],
    })
    assert out["ok"] is True and out["stdout"].strip() == "cross-path-ok", out

    # 2. Local machine prefixes (both :: and :) unwrap cleanly when targeting local host.
    assert machine_ssh_target.unwrap_local_machine_workspace(f"mini::{outside}", cfg) == str(outside)
    assert machine_ssh_target.unwrap_local_machine_workspace(f"mini:{outside}", cfg) == str(outside)
    prefixed = bird.invoke("workspace_run", {
        "workspace": f"mini:{outside}",
        "argv": [sys.executable, "-c", "import os; print(os.getcwd())"],
    })
    assert prefixed["ok"] is True and prefixed["stdout"].strip() == str(outside.resolve()), prefixed

    # 3. Bare local machine ID (e.g. 'mini' / 'oracle') resolves cleanly even without a matching root entry.
    cfg_no_root = tmp_path / "config_alias_only.json"
    cfg_no_root.write_text(
        json.dumps({
            "schema_version": 2,
            "machines": [{"id": "oracle", "hostname": socket.gethostname(), "aliases": ["oracle"]}],
            "roots": [],
            "ssh_targets": [],
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(bird, "CONFIG_PATH", cfg_no_root)
    alias_run = bird.invoke("workspace_run", {
        "workspace": "oracle",
        "argv": [sys.executable, "-c", f"print(open({str(sample)!r}).read())"],
    })
    assert alias_run["ok"] is True and alias_run["stdout"].strip() == "cross-path-ok", alias_run

    # 4. Single-colon remote machine prefix resolves to SSH target cleanly without colliding with C:\ drive paths.
    route_main = machine_ssh_target._route(r"main:C:\Projects\Demo", cfg)
    assert route_main is not None and route_main[0] == "target" and route_main[2] == r"C:\Projects\Demo"
    assert machine_ssh_target._route(r"C:\Projects\Demo", cfg) is None


def test_unregistered_sequence_failure_is_not_masked(local_workspace):
    from http_mcp_server import _invoke_tool
    root, cfg = local_workspace
    other = root.parent / "ordinary-sequence"
    other.mkdir()
    result = _invoke_tool("workspace_run_sequence", {
        "workspace": str(other), "stop_on_failure": True, "commands": [
            {"step_id": "identity", "argv": ["hostname"]},
            {"step_id": "expected-failure", "argv": [sys.executable, "-c", "raise SystemExit(7)"]},
            {"step_id": "independent", "argv": ["hostname"], "depends_on": []},
        ],
    })
    assert result["registered_workspace"] is False
    assert [step["exit_code"] for step in result["commands"]] == [0, 7, 0]
    assert result["sequence_status"] == "failed"
    assert result["status"] == "NOT WORKING" and result["ok"] is False
    assert result["lifecycle_layers"]["execution"] == "failed"
    assert result["lifecycle_layers"]["requirement_acceptance"] == "NOT_APPLICABLE"
    assert not list(other.iterdir())
