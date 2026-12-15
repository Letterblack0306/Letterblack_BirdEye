"""Governed registration for external LBE capabilities.

This module does not execute external systems by itself. It classifies and
validates preconfigured adapters, then registers them into the existing
ToolRegistry so R6C authorization, R6E execution ordering, ToolReceipt evidence,
provider continuation, session ownership, and completion truth remain canonical.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import ipaddress
import json
import os
from pathlib import Path
import subprocess
from typing import Any, Iterable, Mapping
import urllib.error
from urllib.parse import urlparse
import urllib.request

from ..reasoning_provider import ProviderConfig
from ..session_memory_runtime import SessionMemoryRuntimeBridge
from .agent_guidance import build_agent_guidance
from .governed_coding import GovernedProviderReasoningController
from .tool_orchestration import (
    ToolAccessClass,
    ToolExecutionResult,
    ToolHandler,
    ToolNetworkBehavior,
    ToolRegistry,
    ToolRequest,
    ToolRiskClass,
    ToolSpec,
)


class ExternalCapabilityKind(StrEnum):
    MCP = "mcp"
    PLUGIN = "plugin"
    SUBAGENT = "subagent"
    NETWORK = "network"
    HOSTED_SERVICE = "hosted_service"


_KIND_PREFIX: dict[ExternalCapabilityKind, str] = {
    ExternalCapabilityKind.MCP: "mcp.",
    ExternalCapabilityKind.PLUGIN: "plugin.",
    ExternalCapabilityKind.SUBAGENT: "subagent.",
    ExternalCapabilityKind.NETWORK: "network.",
    ExternalCapabilityKind.HOSTED_SERVICE: "hosted.",
}

# Transport selection is installation/configuration authority, not provider input.
# External tool schemas may describe domain arguments, but may not let the
# reasoning provider select an endpoint, executable, shell, or raw command path.
_RESERVED_TRANSPORT_ARGUMENTS = frozenset({
    "endpoint",
    "base_url",
    "url",
    "transport",
    "executable",
    "command",
    "argv",
    "shell",
})


@dataclass(frozen=True)
class ExternalCapabilityRegistration:
    """One preconfigured external adapter registered behind LBE authority."""

    adapter_id: str
    kind: ExternalCapabilityKind
    tool_id: str
    description: str
    handler: ToolHandler
    required_arguments: tuple[str, ...] = ()
    optional_arguments: tuple[str, ...] = ()
    access_class: ToolAccessClass = ToolAccessClass.READ
    network_behavior: ToolNetworkBehavior = ToolNetworkBehavior.NONE
    risk_class: ToolRiskClass = ToolRiskClass.MEDIUM
    timeout_seconds: float = 30.0
    retry_policy: str = "none"
    expected_evidence: tuple[str, ...] = ("external capability receipt",)
    failure_modes: tuple[str, ...] = (
        "authorization failure",
        "adapter unavailable",
        "adapter execution failure",
    )

    def __post_init__(self) -> None:
        if not isinstance(self.kind, ExternalCapabilityKind):
            raise TypeError("kind must be ExternalCapabilityKind")
        adapter_id = str(self.adapter_id).strip()
        tool_id = str(self.tool_id).strip()
        description = str(self.description).strip()
        if not adapter_id:
            raise ValueError("adapter_id must be non-empty")
        if not tool_id:
            raise ValueError("tool_id must be non-empty")
        if not description:
            raise ValueError("description must be non-empty")
        if not callable(self.handler):
            raise TypeError("handler must be callable")
        prefix = _KIND_PREFIX[self.kind]
        if not tool_id.startswith(prefix) or tool_id == prefix:
            raise ValueError(f"tool_id for {self.kind.value} must start with '{prefix}'")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")

        argument_names = (*self.required_arguments, *self.optional_arguments)
        normalized = tuple(str(name).strip() for name in argument_names)
        if any(not name for name in normalized):
            raise ValueError("external tool argument names must be non-empty")
        if len(set(normalized)) != len(normalized):
            raise ValueError("external tool argument names must be unique")
        forbidden = sorted(set(normalized) & _RESERVED_TRANSPORT_ARGUMENTS)
        if forbidden:
            raise ValueError(
                "provider-controlled transport selection is forbidden: "
                + ", ".join(forbidden)
            )

        if self.kind in {ExternalCapabilityKind.NETWORK, ExternalCapabilityKind.HOSTED_SERVICE}:
            if self.network_behavior is not ToolNetworkBehavior.REQUIRED:
                raise ValueError(
                    f"{self.kind.value} registration requires network_behavior=REQUIRED"
                )

    @property
    def capability(self) -> str:
        return "modify" if self.access_class is ToolAccessClass.WRITE else "inspect"

    def tool_spec(self) -> ToolSpec:
        return ToolSpec(
            tool_id=self.tool_id,
            capability=self.capability,
            required_arguments=self.required_arguments,
            optional_arguments=self.optional_arguments,
            access_class=self.access_class,
            network_behavior=self.network_behavior,
            risk_class=self.risk_class,
            timeout_seconds=self.timeout_seconds,
            retry_policy=self.retry_policy,
            preconditions=(
                "adapter is pre-registered by LBE",
                "provider cannot select raw transport or endpoint",
                "existing R6C authorization precedes adapter execution",
            ),
            expected_evidence=self.expected_evidence,
            failure_modes=self.failure_modes,
        )

    def audit_payload(self) -> dict[str, object]:
        return {
            "adapter_id": self.adapter_id,
            "kind": self.kind.value,
            "tool_id": self.tool_id,
            "access_class": self.access_class.value,
            "network_behavior": self.network_behavior.value,
            "risk_class": self.risk_class.value,
        }


def register_external_capabilities(
    registry: ToolRegistry,
    registrations: Iterable[ExternalCapabilityRegistration],
) -> tuple[ExternalCapabilityRegistration, ...]:
    """Register validated external adapters into the existing ToolRegistry."""
    if not isinstance(registry, ToolRegistry):
        raise TypeError("registry must be ToolRegistry")

    items = tuple(registrations)
    adapter_ids: set[str] = set()
    tool_ids: set[str] = set()
    for registration in items:
        if not isinstance(registration, ExternalCapabilityRegistration):
            raise TypeError("registrations must contain ExternalCapabilityRegistration")
        if registration.adapter_id in adapter_ids:
            raise ValueError(f"duplicate external adapter_id: {registration.adapter_id}")
        if registration.tool_id in tool_ids:
            raise ValueError(f"duplicate external tool_id: {registration.tool_id}")
        adapter_ids.add(registration.adapter_id)
        tool_ids.add(registration.tool_id)

    for registration in items:
        registry.register(registration.tool_spec(), registration.handler)
    return items


def external_capability_descriptions(
    registrations: Iterable[ExternalCapabilityRegistration],
) -> dict[str, str]:
    return {item.tool_id: item.description for item in registrations}


def birdeye_mcp_tool_spec(tool: str) -> ToolSpec:
    """Return the bounded LBE-facing spec for one BirdEye read-only MCP tool."""
    normalized = str(tool).strip()
    if not normalized:
        raise ValueError("BirdEye MCP tool must be non-empty")
    return ToolSpec(
        tool_id=f"mcp.birdeye.{normalized}",
        capability="inspect",
        required_arguments=("arguments",),
        access_class=ToolAccessClass.READ,
        network_behavior=ToolNetworkBehavior.NONE,
        risk_class=ToolRiskClass.LOW,
        timeout_seconds=60.0,
        retry_policy="none",
        preconditions=(
            "BirdEye MCP tool is explicitly registered by LBE",
            "provider cannot select transport or endpoint",
            "LBE authorization precedes BirdEye invocation",
        ),
        expected_evidence=("BirdEye MCP result",),
        failure_modes=("invalid arguments", "BirdEye unavailable", "authorization failure"),
    )


_ACCEPTED_BIRDEYE_SERVER_NAMES = frozenset({"birdeye", "letterblack-birdeye"})


def _require_loopback_url(url: str) -> None:
    parsed = urlparse(url)
    hostname = parsed.hostname
    loopback = hostname == "localhost"
    if hostname and not loopback:
        try:
            loopback = ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            loopback = False
    if (
        parsed.scheme not in {"http", "https"}
        or not loopback
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("BirdEye HTTP MCP must use a credential-free loopback URL")


def _parse_mcp_http_payload(raw_body: str, content_type: str) -> dict[str, Any]:
    text = raw_body.strip()
    if not text:
        raise ValueError("BirdEye HTTP MCP returned an empty response body")
    if "text/event-stream" in content_type.lower() or text.startswith("event:") or text.startswith("data:"):
        data_lines = [
            line[5:].strip()
            for line in text.splitlines()
            if line.startswith("data:") and line[5:].strip()
        ]
        if not data_lines:
            raise ValueError("BirdEye HTTP MCP SSE stream contained no data frames")
        parsed = json.loads(data_lines[-1])
    else:
        parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("BirdEye HTTP MCP response must be a JSON object")
    return parsed


def _post_birdeye_http_jsonrpc(
    url: str,
    message: dict[str, Any],
    *,
    token: str | None,
    session_id: str | None,
    timeout_seconds: float = 30.0,
) -> tuple[dict[str, Any], str | None]:
    _require_loopback_url(url)
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    req = urllib.request.Request(
        url,
        data=json.dumps(message, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            next_session = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id") or session_id
            content_type = resp.headers.get("Content-Type", "application/json")
            return _parse_mcp_http_payload(raw, content_type), next_session
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            raise PermissionError(
                f"BirdEye HTTP MCP authentication required (HTTP {exc.code}) at {url}; "
                "configure LBE_BIRDEYE_TOKEN or BREW_BIRDEYE_TOKEN."
            ) from exc
        detail = exc.read().decode("utf-8", errors="replace")[:200] if hasattr(exc, "read") else str(exc)
        raise RuntimeError(f"BirdEye HTTP MCP returned HTTP {exc.code} at {url}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"BirdEye HTTP MCP unreachable at {url}: {exc}") from exc


def _invoke_birdeye_http_mcp(
    url: str,
    tool_name: str,
    arguments: Mapping[str, Any],
) -> ToolExecutionResult:
    _require_loopback_url(url)
    token = (
        os.environ.get("LBE_BIRDEYE_TOKEN", "").strip()
        or os.environ.get("BREW_BIRDEYE_TOKEN", "").strip()
        or None
    )
    init_resp, session_id = _post_birdeye_http_jsonrpc(
        url,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "lbe-guard-inspector", "version": "2.0.3"},
            },
        },
        token=token,
        session_id=None,
    )
    server_name = str(init_resp.get("result", {}).get("serverInfo", {}).get("name") or "").strip().lower()
    if server_name and server_name not in _ACCEPTED_BIRDEYE_SERVER_NAMES:
        raise ValueError(f"BirdEye MCP server identity mismatch: {server_name}")
    call_resp, _ = _post_birdeye_http_jsonrpc(
        url,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": dict(arguments)},
        },
        token=token,
        session_id=session_id,
    )
    if "error" in call_resp and call_resp["error"]:
        raise RuntimeError(f"BirdEye HTTP MCP error: {call_resp['error']}")
    content = call_resp.get("result", {}).get("content", [])
    text = next((item.get("text") for item in content if isinstance(item, dict) and item.get("type") == "text"), None)
    if not isinstance(text, str):
        raise ValueError("BirdEye HTTP MCP tools/call omitted text content")
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise ValueError("BirdEye HTTP MCP result must be an object")
    evidence = tuple(dict(item) for item in payload.get("evidence", []) if isinstance(item, dict))
    return ToolExecutionResult(output=payload, evidence=evidence)


def build_birdeye_mcp_handler(tool: str) -> ToolHandler:
    """Adapt one BirdEye MCP tool behind the LBE handler boundary.

    BirdEye MCP transport is explicitly configured and local-only. No Oracle or
    other remote endpoint is selected as a fallback.
    """
    normalized = str(tool).strip()
    if not normalized:
        raise ValueError("BirdEye MCP tool must be non-empty")

    def handler(request: ToolRequest) -> ToolExecutionResult:
        if "arguments" in request.arguments:
            arguments = request.arguments["arguments"]
        else:
            arguments = request.arguments
        if not isinstance(arguments, Mapping):
            raise ValueError("BirdEye MCP arguments must be an object")
        configured_url = os.environ.get("LBE_BIRDEYE_MCP_URL", "").strip()
        configured_server = os.environ.get("LBE_BIRDEYE_MCP_SERVER", "").strip()
        if configured_url:
            return _invoke_birdeye_http_mcp(configured_url, normalized, arguments)
        if not configured_server:
            raise FileNotFoundError(
                "BirdEye MCP server is not configured. Set LBE_BIRDEYE_MCP_SERVER "
                "to a local stdio mcp_server.py and LBE_BIRDEYE_MCP_PYTHON to its "
                "Python interpreter, or configure LBE_BIRDEYE_MCP_URL with a loopback URL."
            )
        server = Path(configured_server).expanduser().resolve()
        python = os.environ.get("LBE_BIRDEYE_MCP_PYTHON", "python")
        if not server.is_file():
            raise FileNotFoundError(
                f"BirdEye MCP server is unavailable: {server}. "
                "Set LBE_BIRDEYE_MCP_SERVER to a valid local stdio mcp_server.py "
                "and LBE_BIRDEYE_MCP_PYTHON to its Python interpreter."
            )
        request_message = lambda identifier, method, params: {
            "jsonrpc": "2.0", "id": identifier, "method": method, "params": params,
        }
        messages = [
            request_message(1, "initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "lbe-guard-inspector", "version": "0.1.0"},
            }),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            request_message(2, "tools/list", {}),
            request_message(3, "tools/call", {"name": normalized, "arguments": dict(arguments)}),
            request_message(4, "shutdown", {}),
        ]
        encoded = "\n".join(json.dumps(message, ensure_ascii=False) for message in messages) + "\n"
        try:
            completed = subprocess.run(
                [python, str(server), "--stdio"],
                cwd=str(server.parent),
                input=encoded,
                text=True,
                capture_output=True,
                check=False,
                timeout=60.0,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("BirdEye MCP timed out after 60 seconds") from exc
        if completed.returncode != 0:
            raise RuntimeError(f"BirdEye MCP exited unsuccessfully: {completed.returncode}")
        responses = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
        initialize = next((item for item in responses if item.get("id") == 1), None)
        server_name = str((initialize or {}).get("result", {}).get("serverInfo", {}).get("name") or "").strip().lower()
        if initialize is None or server_name not in _ACCEPTED_BIRDEYE_SERVER_NAMES:
            raise ValueError("BirdEye MCP server identity mismatch")
        tools = next((item for item in responses if item.get("id") == 2), {}).get("result", {}).get("tools", [])
        if not any(item.get("name") == normalized for item in tools):
            raise ValueError(f"BirdEye MCP tool was not advertised: {normalized}")
        call = next((item for item in responses if item.get("id") == 3), None)
        if call is None:
            raise ValueError("BirdEye MCP response omitted tools/call result")
        content = call.get("result", {}).get("content", [])
        text = next((item.get("text") for item in content if item.get("type") == "text"), None)
        if not isinstance(text, str):
            raise ValueError("BirdEye MCP tools/call omitted text content")
        payload = json.loads(text)
        if not isinstance(payload, dict):
            raise ValueError("BirdEye MCP result must be an object")
        evidence = tuple(dict(item) for item in payload.get("evidence", []) if isinstance(item, dict))
        return ToolExecutionResult(output=payload, evidence=evidence)

    return handler


class GovernedExternalCapabilityController(GovernedProviderReasoningController):
    """Existing governed provider loop with pre-registered external adapters.

    This is an integration seam, not a second runtime or executor. It inherits
    the canonical provider loop and registers adapters into the controller's
    existing ToolRegistry before any provider turn executes.
    """

    def __init__(
        self,
        *,
        runtime: SessionMemoryRuntimeBridge,
        provider_id: str,
        provider_config: ProviderConfig,
        external_capabilities: Iterable[ExternalCapabilityRegistration],
    ) -> None:
        super().__init__(
            runtime=runtime,
            provider_id=provider_id,
            provider_config=provider_config,
        )
        self._external_capabilities = register_external_capabilities(
            self._registry,
            external_capabilities,
        )
        # The base controller already owns guidance projection. Rebuild that
        # projection after registration so the provider sees only the final
        # governed registry, never adapter transport details.
        self._guidance = build_agent_guidance(
            mode_decision=self._context.mode_decision,
            workspace_root=self._runtime.workspace_root,
            tools=self._registry.specs(),
        )

    @property
    def external_capabilities(self) -> tuple[ExternalCapabilityRegistration, ...]:
        return self._external_capabilities

    def external_capability_audit_payload(self) -> tuple[dict[str, object], ...]:
        return tuple(item.audit_payload() for item in self._external_capabilities)
