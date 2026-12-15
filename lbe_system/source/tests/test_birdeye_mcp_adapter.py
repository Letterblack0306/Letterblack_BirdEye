from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

from lbe_guard_inspector.runtime.external_capabilities import build_birdeye_mcp_handler
from lbe_guard_inspector.runtime.mode_controller import ModeDecision
from lbe_guard_inspector.runtime.tool_orchestration import ToolExecutionContext, ToolRequest


def _request(tmp_path: Path, arguments: dict[str, object]) -> ToolRequest:
    return ToolRequest(
        operation_id="birdeye-test",
        tool_id="mcp.birdeye.machines_status",
        arguments=arguments,
        context=ToolExecutionContext(
            mode_decision=ModeDecision(
                mode="coding",
                allowed_behaviors=("inspect",),
                capabilities=("inspect",),
                rationale="test",
            ),
            workspace_id="project-1",
            workspace_root=tmp_path,
            configured_root_id="project-1",
        ),
    )


@pytest.mark.parametrize("nested", [False, True])
def test_birdeye_forwards_direct_or_explicitly_nested_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nested: bool
) -> None:
    server = tmp_path / "mcp_server.py"
    server.touch()
    monkeypatch.setenv("LBE_BIRDEYE_MCP_SERVER", str(server))
    monkeypatch.delenv("LBE_BIRDEYE_MCP_URL", raising=False)
    captured: dict[str, object] = {}

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        captured.update(kwargs)
        captured["command"] = command
        encoded = str(kwargs["input"])
        messages = [json.loads(line) for line in encoded.splitlines() if line.strip()]
        captured["forwarded_arguments"] = messages[3]["params"]["arguments"]
        responses = [
            {"jsonrpc": "2.0", "id": 1, "result": {"serverInfo": {"name": "birdeye"}}},
            {"jsonrpc": "2.0", "id": 2, "result": {"tools": [{"name": "machines_status"}]}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "result": {"content": [{"type": "text", "text": json.dumps({"ok": True})}]},
            },
            {"jsonrpc": "2.0", "id": 4, "result": {}},
        ]
        return subprocess.CompletedProcess(
            command,
            0,
            stdout="\n".join(json.dumps(item) for item in responses) + "\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    supplied = {"machine": "main"}
    arguments = {"arguments": supplied} if nested else supplied
    result = build_birdeye_mcp_handler("machines_status")(_request(tmp_path, arguments))

    assert result.output == {"ok": True}
    assert captured["forwarded_arguments"] == supplied
    assert captured["timeout"] == 60.0
    assert captured["check"] is False


def test_birdeye_timeout_is_bounded_and_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    server = tmp_path / "mcp_server.py"
    server.touch()
    monkeypatch.setenv("LBE_BIRDEYE_MCP_SERVER", str(server))
    monkeypatch.delenv("LBE_BIRDEYE_MCP_URL", raising=False)

    def timeout_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs["timeout"] == 60.0
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timeout_run)
    with pytest.raises(RuntimeError, match="BirdEye MCP timed out after 60 seconds"):
        build_birdeye_mcp_handler("machines_status")(_request(tmp_path, {"arguments": {}}))


def test_missing_birdeye_server_names_recovery_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LBE_BIRDEYE_MCP_SERVER", str(tmp_path / "missing-mcp_server.py"))
    monkeypatch.delenv("LBE_BIRDEYE_MCP_URL", raising=False)
    with pytest.raises(FileNotFoundError) as caught:
        build_birdeye_mcp_handler("machines_status")(_request(tmp_path, {"arguments": {}}))
    message = str(caught.value)
    assert "LBE_BIRDEYE_MCP_SERVER" in message
    assert "LBE_BIRDEYE_MCP_PYTHON" in message


def test_remote_birdeye_http_endpoint_is_rejected_before_network_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LBE_BIRDEYE_MCP_URL", "http://10.77.0.1:18880/mcp")
    monkeypatch.delenv("LBE_BIRDEYE_MCP_SERVER", raising=False)

    with pytest.raises(ValueError, match="loopback"):
        build_birdeye_mcp_handler("machines_status")(
            _request(tmp_path, {"arguments": {}})
        )
