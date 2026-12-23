from __future__ import annotations

import base64
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from source.control import control_center_api as api
from source.control import control_center_modules as mod_api
from source.adapters import linear_gateway
from source.adapters import machine_ssh_target
from source.mcp import mcp_server as bird
from source.adapters import remote_transport
from source.workspace import workspace_bridge as bridge


def test_linear_search_uses_search_issues_with_state_and_project() -> None:
    with patch.object(
        linear_gateway,
        "_request",
        return_value={"ok": True, "data": {"searchIssues": {"nodes": []}}},
    ) as stub:
        result = bird.invoke("linear_search_issues", {"query": "BirdEye", "limit": 5})
    assert result["ok"] is True
    query_str = stub.call_args.args[0]
    variables = stub.call_args.args[1]
    assert "searchIssues(term: $term, first: $limit)" in query_str
    assert "state { name }" in query_str
    assert "project { name }" in query_str
    assert variables == {"term": "BirdEye", "limit": 5}


def test_remote_transport_accepts_control_center_lease_and_mcp_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lease_file = tmp_path / "access_tunnel.json"
    now = datetime.now(timezone.utc)
    lease_file.write_text(
        json.dumps(
            {
                "open": True,
                "opened_at": now.isoformat(),
                "expires_at": (now + timedelta(minutes=20)).isoformat(),
                "idle_minutes": 20,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(remote_transport, "STATE_FILE", lease_file)
    assert remote_transport.lease_is_open(now=now.timestamp() + 60) is True
    assert remote_transport.lease_is_open(now=now.timestamp() + 1800) is False

    with patch.object(remote_transport.subprocess, "Popen") as popen:
        remote_transport._spawn_mcp()
    cmd = popen.call_args.args[0]
    assert cmd[1:3] == ["-m", "source.mcp.mcp_server"]
    assert cmd[3] == "--stdio"


@pytest.fixture
def isolated_execution(tmp_path, monkeypatch):
    from source.adapters import image_delivery

    adapter = Path("source/adapters/desktop_surface.py")
    (tmp_path / adapter).parent.mkdir(parents=True)
    (tmp_path / adapter).write_bytes((bird.BIRDEYE_DIR / adapter).read_bytes())
    monkeypatch.setattr(bridge, "__file__", str(tmp_path / "source/workspace/workspace_bridge.py"))
    monkeypatch.setattr(bird, "BIRDEYE_DIR", tmp_path)
    monkeypatch.setattr(bird, "_IDEMPOTENCY_CACHE_PATH", tmp_path / "state/idempotency-cache.json")
    monkeypatch.setattr(image_delivery, "BIRDEYE_DIR", tmp_path)
    monkeypatch.setattr(image_delivery, "CREATIVE_IMAGE_ROOT", tmp_path / "state/images")


def test_b1_escalated_workspace_run_succeeds_after_approval_granted(
    isolated_execution,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "ro_ws"
    ws.mkdir()
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "roots": [{"id": "ro", "path": str(ws), "class": "workspace", "enabled": True, "permission": "read_only"}],
                "ssh_targets": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(bird, "CONFIG_PATH", cfg)
    op_id = f"op-approve-{uuid.uuid4().hex}"
    args = {
        "workspace": "ro",
        "argv": [sys.executable, "-c", "open('approved.txt', 'w', encoding='utf-8').write('approved-ok')"],
        "request_id": op_id,
    }
    first = bird.invoke("workspace_run", args)
    assert first["ok"] is False
    assert first["decision"] == "ESCALATE"
    assert first["failure_kind"] == "authorization-prerequisite"
    assert first["operation_id"] == op_id
    assert not (ws / "approved.txt").exists()

    # An MCP agent cannot self-approve an escalation by injecting approval_granted.
    self_approve = bird.invoke("workspace_run", {**args, "approval_granted": True})
    assert self_approve["ok"] is False
    assert self_approve["error"] == "InvalidToolArguments"
    assert not (ws / "approved.txt").exists()

    # Genuine owner approval recorded in state/lbe_approvals.json authorizes continuation.
    bridge.record_operation_approval(op_id, cfg, approved_by="control-center")
    altered = bird.invoke("workspace_run", {**args, "argv": [sys.executable, "-c", "open('altered.txt','w').write('no')"]})
    assert altered["ok"] is False
    assert not (ws / "altered.txt").exists()
    assert bridge.has_owner_approval(op_id, cfg)
    second = bird.invoke("workspace_run", args)
    assert second["ok"] is True, second
    assert second["exit_code"] == 0
    assert Path(second["execution_history"]["receipt_path"]).is_relative_to(tmp_path / "state")
    assert second["authority"]["decision"] == "ALLOW"
    assert (ws / "approved.txt").read_text(encoding="utf-8") == "approved-ok"
    assert not bridge.has_owner_approval(op_id, cfg)


def test_b2_governed_tools_with_empty_registry_and_image_boundary(
    isolated_execution,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"schema_version": 2, "roots": [], "ssh_targets": []}), encoding="utf-8")
    monkeypatch.setattr(bird, "CONFIG_PATH", cfg)

    desktop_res = bird.invoke("remote_control", {"action": "cursor"})
    assert desktop_res["ok"] is False, desktop_res
    assert "Specify the registered Windows workspace" in desktop_res["message"]

    png_b64 = base64.b64encode(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
    ).decode("ascii")
    valid_deliver = bird.invoke("image_deliver", {"base64_data": png_b64, "format": "png"})
    try:
        assert valid_deliver["ok"] is True, valid_deliver
        assert valid_deliver["authority"]["decision"] == "ALLOW"
        assert Path(valid_deliver["path"]).is_file()
    finally:
        if valid_deliver.get("path"):
            Path(valid_deliver["path"]).unlink(missing_ok=True)

    outside_dest = tmp_path / "outside.png"
    denied_deliver = bird.invoke(
        "image_deliver",
        {"base64_data": png_b64, "destination": str(outside_dest)},
    )
    assert denied_deliver["ok"] is False
    assert denied_deliver["decision"] == "DENY"
    assert denied_deliver["rule"] == "image-delivery-destination-boundary"
    assert not outside_dest.exists()

    gen_schema = next(d for d in bird._TOOL_DEFINITIONS if d["name"] == "image_generate")
    assert "gemini-2.5-flash-image" in gen_schema["inputSchema"]["properties"]["model"]["enum"]
    with patch("source.adapters.image_generation._request") as net_call:
        denied_gen = bird.invoke(
            "image_generate",
            {"prompt": "test", "destination": str(outside_dest)},
        )
    net_call.assert_not_called()
    assert denied_gen["ok"] is False
    assert denied_gen["decision"] == "DENY"


def test_b3_governance_blocked_commands_and_let129_diagnostics(
    isolated_execution,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ws = tmp_path / "rw_ws"
    ws.mkdir()
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "roots": [{"id": "rw", "path": str(ws), "class": "workspace", "enabled": True, "permission": "write_allowed"}],
                "ssh_targets": [],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "governance.json").write_text(
        json.dumps({"blocked_commands": ["EncodedCommand", "Set-ExecutionPolicy", "git reset --hard"]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(bird, "CONFIG_PATH", cfg)

    # Authorized write_allowed workspace runs a native command autonomously with a receipt.
    native = ["powershell", "-NoProfile", "-Command", "Write-Output 'ps-ok'"] if sys.platform == "win32" else [sys.executable, "-c", "print('ps-ok')"]
    allowed_ps = bird.invoke("workspace_run", {"workspace": "rw", "argv": native})
    assert allowed_ps["ok"] is True, allowed_ps
    assert allowed_ps["exit_code"] == 0
    assert Path(allowed_ps["execution_history"]["receipt_path"]).is_relative_to(tmp_path / "state")
    assert "ps-ok" in allowed_ps["stdout"]
    assert allowed_ps["authority"]["decision"] == "ALLOW"

    # Encoded/policy-bypass flags remain denied with full LET-129 diagnostics.
    res = bird.invoke(
        "workspace_run",
        {"workspace": "rw", "argv": ["powershell", "-EncodedCommand", "ZQBjAGgAbwAgADEA"]},
    )
    assert res["ok"] is False
    assert res["decision"] == "DENY"
    assert res["failure_kind"] == "policy-denial"
    assert "governance.blocked_commands" in res["rule"]
    assert res.get("expected") and res.get("found") and res.get("receipt_id")


def test_b4_machine_owned_root_routes_ssh_or_fails_closed(tmp_path: Path) -> None:
    cfg = tmp_path / "config.json"
    key_file = tmp_path / "mini_id"
    key_file.write_text("dummy", encoding="utf-8")
    cfg.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "roots": [
                    {
                        "id": "mini-app",
                        "path": r"C:\Projects\MiniApp",
                        "class": "workspace",
                        "enabled": True,
                        "permission": "write_allowed",
                        "machine": "mini-host",
                    }
                ],
                "ssh_targets": [],
            }
        ),
        encoding="utf-8",
    )
    missing = machine_ssh_target.maybe_invoke(
        "workspace_run",
        {"workspace": "mini-app", "argv": ["python", "--version"]},
        cfg,
    )
    assert missing is not None and missing["ok"] is False
    assert missing["error"] == "SSH_TARGET_UNAVAILABLE"

    with pytest.raises(bridge.BridgeError, match="remote machine"):
        bridge.resolve_workspace(cfg, "mini-app")

    cfg.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "roots": [
                    {
                        "id": "mini-app",
                        "path": r"C:\Projects\MiniApp",
                        "remote_id": "mini-app",
                        "class": "workspace",
                        "enabled": True,
                        "permission": "write_allowed",
                        "machine": "mini-host",
                    }
                ],
                "ssh_targets": [
                    {
                        "id": "mini-host",
                        "host": "192.168.1.99",
                        "port": 22,
                        "user": "mini",
                        "expected_hostname": "MINI-PC",
                        "identity_file": str(key_file),
                        "default_workspace": r"C:\Projects\MiniApp",
                        "birdeye_root": r"C:\BirdEye",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    envelope = json.dumps({"hostname": "MINI-PC", "result": {"ok": True, "exit_code": 0}})
    completed = type("Completed", (), {"returncode": 0, "stdout": f"{machine_ssh_target._MARKER}{envelope}\n", "stderr": ""})()
    with patch.object(machine_ssh_target.subprocess, "run", return_value=completed) as run_mock:
        routed = machine_ssh_target.maybe_invoke(
            "workspace_run",
            {"workspace": "mini-app", "argv": ["python", "--version"]},
            cfg,
        )
    assert routed is not None and routed["ok"] is True
    assert routed["execution_target"]["verified"] is True
    assert routed["execution_target"]["machine"] == "mini-host"
    assert run_mock.called


def test_knowledge_root_priority_and_backup_restore_sync(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent import Context, KnowledgeRoot

    ctx = Context(
        config={},
        governance={},
        roots=(
            KnowledgeRoot("skills", tmp_path / "skills", "knowledge"),
            KnowledgeRoot("docs", tmp_path / "docs", "knowledge"),
        ),
    )
    chosen = bird._knowledge_root(ctx)
    assert chosen is not None and chosen.name == "docs"

    state = tmp_path / "state"
    backups = state / "config_backups"
    backups.mkdir(parents=True)
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "config").mkdir()
    (tmp_path / "config/config.json").write_text(json.dumps({"roots": [], "ssh_targets": []}), encoding="utf-8")
    for fname in ("eye_workspace.json", "eye_skills.json", "eye_memory.json"):
        (tmp_path / "config" / fname).write_text("{}", encoding="utf-8")
    backup_name = "20261215-000000-aaaaaa_config.json.json"
    (backups / backup_name).write_text(
        json.dumps({"roots": [{"id": "ws1", "path": str(ws), "class": "workspace", "enabled": True, "index": True}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(api, "ROOT", tmp_path)
    monkeypatch.setattr(api, "STATE", state)
    res = mod_api._restore_backup(backup_name)
    assert res["ok"] is True, res
    assert "eye_workspace.json" in res["eyes_synced"]
    eye_ws = json.loads((tmp_path / "config/eye_workspace.json").read_text(encoding="utf-8"))
    assert len(eye_ws["roots"]) == 1 and eye_ws["roots"][0]["id"] == "ws1"


def test_control_center_shell_and_module_loader_present() -> None:
    js = Path("ui/control_center.js").read_text(encoding="utf-8")
    assert "window.BirdEyeShell=" in js
    assert "registerModule(mod)" in js
    assert "openReceipt:" in js
    assert "/control/api/modules" in js
    assert "installAppControls();" in js


def test_cross_system_read_only_path_fallback_and_boundaries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key_file = tmp_path / "id_ed25519"
    key_file.write_text("dummy-key", encoding="utf-8")
    local_dir = tmp_path / "existing_local_repo"
    local_dir.mkdir()
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "roots": [],
                "ssh_targets": [
                    {
                        "id": "main-host",
                        "caller": "letterblack-oracle",
                        "host": "127.0.0.1",
                        "port": 22010,
                        "user": "Letterblack",
                        "expected_hostname": "Letterblack",
                        "identity_file": str(key_file),
                        "default_workspace": r"C:\\",
                        "birdeye_root": r"\\10.78.0.1\Birdeye_MCP\current",
                    },
                    {
                        "id": "mini-host-oracle",
                        "caller": "letterblack-oracle",
                        "host": "127.0.0.1",
                        "port": 22011,
                        "user": "prave",
                        "expected_hostname": "LetterBlack_Min",
                        "identity_file": str(key_file),
                        "default_workspace": r"C:\\",
                        "birdeye_root": r"\\10.78.0.1\Birdeye_MCP\current",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "letterblack-oracle")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "letterblack-oracle")
    monkeypatch.delenv("BIRDEYE_SSH_NO_FALLBACK", raising=False)

    # 1. Local existing absolute path stays local without SSH.
    with patch.object(machine_ssh_target, "run_ssh_program") as ssh_mock:
        local_hit = machine_ssh_target.maybe_invoke(
            "workspace_identity",
            {"workspace": str(local_dir)},
            cfg,
        )
    assert local_hit is None
    assert not ssh_mock.called

    # 2. Unqualified path missing locally probes main-host (missing), continues to mini-host-oracle (hit).
    remote_only_path = r"Q:\RemoteOnly_TestRepo"
    calls: list[tuple[str, str]] = []

    def fake_run_ssh(target: dict, inner_code: str, *, timeout: int = 120):
        alias = str(target["id"])
        calls.append((alias, inner_code))
        if alias == "main-host":
            return {
                "ok": True,
                "hostname": "Letterblack",
                "result": {
                    "ok": False,
                    "error": "GovernanceError",
                    "message": f"Workspace path does not exist: {remote_only_path}",
                },
            }
        return {
            "ok": True,
            "hostname": "LetterBlack_Min",
            "result": {
                "ok": True,
                "workspace_id": remote_only_path,
                "workspace_root": remote_only_path,
                "git": {"is_repository": True, "head_sha": "abc123"},
            },
        }

    with patch.object(machine_ssh_target, "run_ssh_program", side_effect=fake_run_ssh):
        found = machine_ssh_target.maybe_invoke(
            "workspace_identity",
            {"workspace": remote_only_path},
            cfg,
        )
    assert found is not None and found["ok"] is True
    assert [c[0] for c in calls] == ["main-host", "mini-host-oracle"]
    assert all("BIRDEYE_SSH_NO_FALLBACK" in c[1] for c in calls)
    assert found["execution_target"]["machine"] == "mini-host-oracle"
    assert found["execution_target"]["hostname"] == "LetterBlack_Min"
    assert found["execution_target"]["resolution"] == "cross-system-fallback"
    assert [entry["machine"] for entry in found["checked_systems"]] == [
        "letterblack-oracle",
        "main-host",
        "mini-host-oracle",
    ]
    assert [entry["resolved"] for entry in found["checked_systems"]] == [False, False, True]

    # 3. Missing on all systems returns structured WORKSPACE_PATH_NOT_FOUND listing every checked host.
    def fake_all_missing(target: dict, inner_code: str, *, timeout: int = 120):
        return {
            "ok": True,
            "hostname": target["expected_hostname"],
            "result": {"ok": False, "error": "GovernanceError", "message": "Workspace path does not exist"},
        }

    with patch.object(machine_ssh_target, "run_ssh_program", side_effect=fake_all_missing):
        missing = machine_ssh_target.maybe_invoke(
            "revision_status",
            {"workspace": r"Z:\Missing_Everywhere"},
            cfg,
        )
    assert missing is not None and missing["ok"] is False
    assert missing["error"] == "WORKSPACE_PATH_NOT_FOUND"
    assert [entry["machine"] for entry in missing["checked_systems"]] == [
        "letterblack-oracle",
        "main-host",
        "mini-host-oracle",
    ]

    # 4. Mutating workspace_run never silently crosses machines for unqualified paths.
    with patch.object(machine_ssh_target, "run_ssh_program") as ssh_mock:
        mutating = machine_ssh_target.maybe_invoke(
            "workspace_run",
            {"workspace": remote_only_path, "argv": ["hostname"]},
            cfg,
        )
    assert mutating is None
    assert not ssh_mock.called

    # 5. Recursion guard suppresses fallback when running inside a remote fallback probe.
    monkeypatch.setenv("BIRDEYE_SSH_NO_FALLBACK", "1")
    with patch.object(machine_ssh_target, "run_ssh_program") as ssh_mock:
        guarded = machine_ssh_target.maybe_invoke(
            "workspace_identity",
            {"workspace": r"Z:\Missing_Everywhere"},
            cfg,
        )
    assert guarded is None
    assert not ssh_mock.called
