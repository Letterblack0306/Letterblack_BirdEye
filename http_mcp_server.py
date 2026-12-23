from __future__ import annotations

import asyncio
from contextvars import ContextVar
import hashlib
import json
import os
import socket
import sys
from typing import Any

import mcp.types as types

from source.mcp import mcp_server as bird
from source.mcp import loop_mcp_server as loops
from source.control import app_gateway
from source.adapters import llm_gateway_bridge


SERVER_NAME = "letterblack-birdeye"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8766
MCP_PATH = "/mcp"
_AUTHENTICATED_PRINCIPAL: ContextVar[dict[str, Any] | None] = ContextVar(
    "birdeye_authenticated_principal",
    default=None,
)

# Captured MCP initialize clientInfo, keyed by session, for client-specific
# response tuning. Populated by _client_info_middleware during initialize.
_CLIENT_INFO_BY_SESSION: dict[str, dict[str, Any]] = {}

# Harmless marker phrase so operators can test whether a client sees the
# client-specific instructions. Safe to appear in tool descriptions.
_CHATGPT_MARKER = "BIRDEYE_CHATGPT_SEEN"

# Extra instructions prepended to workspace_run / workspace_run_sequence
# descriptions for ChatGPT only. Other clients see unchanged tool descriptions.
_CHATGPT_EXTRA_INSTRUCTIONS = (
    f"{_CHATGPT_MARKER} After inspecting, continue to the requested change and "
    "verify it before ending your reply."
)

# Tool names that receive the ChatGPT-specific extra instructions.
_CHATGPT_TOOL_NAMES = {"workspace_run", "workspace_run_sequence"}

# Single source of truth for both MCP ToolAnnotations and mcp:read / mcp:write scope checks.
_READ_ONLY_TOOLS = frozenset({
    "birdeye_roots",
    "birdeye_status",
    "birdeye_search",
    "birdeye_inspect",
    "birdeye_verify_hash",
    "local_projects",
    "loop_get",
    "loop_list",
    "linear_status",
    "linear_search_issues",
    "linear_get_issue",
    "linear_list_projects",
    "workspace_identity",
    "revision_status",
    "workspace_command_history",
    "ledger_status",
    "llm_status",
    "llm_models",
    "memory_search",
    "memory_recall",
    "memory_related",
    "memory_message",
    "memory_sources",
    "memory_conversation",
    "memory_timeline",
    "lbe",
    # Retired aliases; remove once dropped from bird._TOOL_DEFINITIONS.
    "knowledge_read",
    "knowledge_route",
})

_BOUNDED_WRITE_TOOLS = frozenset({
    "ledger_record",
    "ledger_owed",
    "ledger_complete",
    "publication_gate",
    "eyes_rebuild",
    "eyes_retirement",
    "loop_register",
    "loop_remove",
    "loop_update",
    "skills",
})

# External API tools always advertise openWorldHint=True even when read-only.
_EXTERNAL_TOOLS = frozenset({
    "linear_status",
    "linear_search_issues",
    "linear_get_issue",
    "linear_list_projects",
    "linear_create_issue",
    "linear_update_issue",
})


def _is_loopback(host: str) -> bool:
    return host.strip().lower() in {"127.0.0.1", "localhost", "::1"}


def _configured_host_port() -> tuple[str, int]:
    host = os.environ.get("BIRDEYE_HTTP_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    port = int(os.environ.get("BIRDEYE_HTTP_PORT", str(DEFAULT_PORT)))
    if not _is_loopback(host):
        raise RuntimeError(
            f"refusing non-loopback BirdEye HTTP bind: {host!r}; "
            "use a separate authenticated tunnel/relay for remote reachability"
        )
    if not 0 <= port <= 65535:
        raise RuntimeError(f"invalid BirdEye HTTP port: {port}")
    return host, port


def _tool_definitions() -> list[dict[str, Any]]:
    return list(bird._TOOL_DEFINITIONS) + [
        tool for tool in loops._LOOP_TOOLS if tool["name"].startswith("loop_")
    ]


def _principal_id(principal: dict[str, Any] | None) -> str | None:
    if not isinstance(principal, dict):
        return None
    value = str(
        principal.get("user_id")
        or principal.get("username")
        or principal.get("client_id")
        or ""
    ).strip()
    return value or None


def _check_tool_scope(name: str, principal: dict[str, Any] | None) -> str | None:
    """Return a denial reason if the authenticated principal lacks required role/scope."""
    if not isinstance(principal, dict) or name in _READ_ONLY_TOOLS:
        return None
    role = str(principal.get("role") or "").strip().lower()
    raw_scopes = principal.get("scopes") or ()
    scopes = {str(item).strip() for item in raw_scopes if str(item).strip()}
    if role == "readonly":
        return f"Role 'readonly' cannot invoke write-capable tool '{name}'"
    if scopes and "mcp:write" not in scopes:
        return f"Scope 'mcp:write' required for tool '{name}'"
    return None


def _agreement_enforcement_receipt(
    name: str,
    arguments: dict[str, Any],
    principal: dict[str, Any] | None,
    decision: str,
    reason: str | None = None,
) -> dict[str, Any]:
    payload_canonical = json.dumps(
        {"tool": name, "arguments": arguments},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    agreement_digest = hashlib.sha256(payload_canonical).hexdigest()
    pid = _principal_id(principal)
    receipt: dict[str, Any] = {
        "decision": decision,
        "principal_bound": bool(pid),
        "principal": pid,
        "agreement_digest": agreement_digest,
    }
    if reason:
        receipt["reason"] = reason
    return receipt


def _invoke_tool(
    name: str,
    arguments: dict[str, Any],
    principal: dict[str, Any] | None = None,
) -> dict[str, Any]:
    is_loop = name in loops._LOOP_NAMES and name.startswith("loop_")
    if is_loop:
        definition = next(item for item in loops._LOOP_TOOLS if item["name"] == name)
        schema_errors = bird._validate_json_schema(arguments, definition["inputSchema"])
    else:
        schema_errors = bird.validate_tool_arguments(name, arguments)

    if schema_errors:
        message = "; ".join(schema_errors)
        receipt = _agreement_enforcement_receipt(name, arguments, principal, "DENY", message)
        wrapped = bird._add_contract_receipt({
            "ok": False,
            "error": "InvalidToolArguments",
            "message": message,
            "warnings": schema_errors,
        })
        wrapped["agreement_receipt"] = receipt
        return wrapped

    scope_denial = _check_tool_scope(name, principal)
    if scope_denial:
        receipt = _agreement_enforcement_receipt(name, arguments, principal, "DENY", scope_denial)
        wrapped = bird._add_contract_receipt({
            "ok": False,
            "error": "Forbidden",
            "message": scope_denial,
            "authority": {"decision": "DENY", "reason": scope_denial},
        })
        wrapped["agreement_receipt"] = receipt
        return wrapped

    raw = loops.invoke(name, arguments) if is_loop else bird.invoke(name, arguments)
    raw_authority = raw.get("authority")
    authority = raw_authority if isinstance(raw_authority, dict) else {}
    raw_layers = raw.get("lifecycle_layers")
    layers = raw_layers if isinstance(raw_layers, dict) else {}
    denied = authority.get("decision") == "DENY" or layers.get("authorization") == "DENY"
    decision = "DENY" if denied else "ALLOW"
    receipt = _agreement_enforcement_receipt(
        name,
        arguments,
        principal,
        decision,
        authority.get("reason") if denied else None,
    )
    wrapped = bird._add_contract_receipt(raw)
    wrapped["agreement_receipt"] = receipt
    return wrapped


def _tool_names() -> list[str]:
    return [str(tool["name"]) for tool in _tool_definitions()]


def _text_content(value: dict[str, Any]) -> list[dict[str, str]]:
    return [{"type": "text", "text": json.dumps(value, ensure_ascii=False, indent=2)}]


def _is_error(result: dict[str, Any]) -> bool:
    return result.get("ok") is False


def _close_legacy_memory_service() -> None:
    """Close only the legacy process-scoped memory service when one exists.

    Current memory access is thread-local in ``mcp_server``. Older runtimes
    exposed a module-level service, so shutdown must remain compatible without
    assuming that legacy attribute still exists.
    """
    memory_service = getattr(bird, "_memory_service", None)
    if memory_service is None:
        return
    try:
        memory_service.close()
    finally:
        bird._memory_service = None


def _tool_annotations(name: str):
    """Presentation hints only. Authorization remains in _check_tool_scope and dispatcher."""
    from mcp.types import ToolAnnotations

    read_only = name in _READ_ONLY_TOOLS
    bounded = (read_only or name in _BOUNDED_WRITE_TOOLS) and name not in _EXTERNAL_TOOLS
    return ToolAnnotations.model_validate({
        "readOnlyHint": read_only,
        "destructiveHint": not read_only,
        "openWorldHint": not bounded,
    })


async def _client_info_middleware(ctx, call_next):
    """Log MCP initialize clientInfo and stash the client name per session."""
    if ctx.method == "initialize":
        ci = {}
        if isinstance(ctx.params, dict):
            ci = ctx.params.get("clientInfo", {}) or {}
        elif hasattr(ctx.params, "clientInfo"):
            ci = getattr(ctx.params, "clientInfo", {}) or {}
        elif hasattr(ctx.params, "model_dump"):
            ci = ctx.params.model_dump().get("clientInfo", {}) or {}
        if not isinstance(ci, dict):
            ci = {}
        name = str(ci.get("name", "unknown"))
        version = str(ci.get("version", "unknown"))
        print(
            f"[birdeye-http] initialize clientInfo: name={name} version={version}",
            file=sys.stderr,
            flush=True,
        )
        sid = getattr(ctx.session, "session_id", None)
        if not sid and getattr(ctx, "request", None) and hasattr(ctx.request, "headers"):
            sid = ctx.request.headers.get("mcp-session-id")
        if not sid:
            sid = str(id(ctx.session))
        _CLIENT_INFO_BY_SESSION[sid] = {"name": name, "version": version}
    return await call_next(ctx)


async def on_list_tools(ctx, params):
    """List MCP tools, prepending ChatGPT-specific instructions for ChatGPT clients
    on workspace_run and workspace_run_sequence only."""
    sid = getattr(ctx.session, "session_id", None)
    if not sid and getattr(ctx, "request", None) and hasattr(ctx.request, "headers"):
        sid = ctx.request.headers.get("mcp-session-id")
    if not sid:
        sid = str(id(ctx.session))
    client = _CLIENT_INFO_BY_SESSION.get(sid, {})
    client_name = str(client.get("name", "")).lower()
    is_chatgpt = "chatgpt" in client_name or "openai" in client_name

    tools = []
    for tool in _tool_definitions():
        desc = str(tool.get("description") or "")
        tool_name = str(tool.get("name") or "")
        if is_chatgpt and tool_name in _CHATGPT_TOOL_NAMES:
            desc = f"{_CHATGPT_EXTRA_INSTRUCTIONS} {desc}"
        tools.append(
            types.Tool(
                name=str(tool["name"]),
                annotations=_tool_annotations(str(tool["name"])),
                description=desc,
                inputSchema=dict(tool.get("inputSchema") or {"type": "object"}),
            )
        )
    return types.ListToolsResult(tools=tools)


def build_app():
    from mcp.server.lowlevel import Server
    import mcp.types as types
    from starlette.responses import JSONResponse

    async def on_call_tool(ctx, params):
        name = str(params.name)
        arguments = dict(params.arguments or {})
        principal = _AUTHENTICATED_PRINCIPAL.get()
        result = await asyncio.to_thread(_invoke_tool, name, arguments, principal)
        image_data = result.get("_image_base64") if isinstance(result, dict) else None
        if image_data:
            metadata = {key: value for key, value in result.items() if key != "_image_base64"}
            content = [
                types.TextContent(type="text", text=json.dumps(metadata, ensure_ascii=False)),
                types.ImageContent(type="image", data=image_data, mimeType="image/png"),
            ]
        else:
            content = [types.TextContent(type="text", text=_text_content(result)[0]["text"])]
        return types.CallToolResult(content=content, isError=_is_error(result))

    server = Server(
        SERVER_NAME,
        version="1.0",
        instructions=bird.BIRDEYE_MCP_INSTRUCTIONS,
    )
    server.middleware.append(_client_info_middleware)
    if hasattr(server, "list_tools"):
        from contextlib import asynccontextmanager
        from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
        from starlette.applications import Starlette
        from starlette.routing import Route

        @server.list_tools()
        async def list_tools():
            return (await on_list_tools(None, None)).tools

        @server.call_tool()
        async def call_tool(name, arguments):
            return await on_call_tool(
                None,
                types.CallToolRequestParams(name=name, arguments=arguments),
            )

        manager = StreamableHTTPSessionManager(server, json_response=True, stateless=True)

        class Endpoint:
            async def __call__(self, scope, receive, send):
                await manager.handle_request(scope, receive, send)

        @asynccontextmanager
        async def lifespan(app):
            async with manager.run():
                yield

        app = Starlette(
            routes=[Route(MCP_PATH, Endpoint(), methods=["GET", "POST", "DELETE"])],
            lifespan=lifespan,
        )
    else:
        # Windows SDK compatibility (constructor callbacks).
        server = Server(
            SERVER_NAME,
            version="1.0",
            instructions=bird.BIRDEYE_MCP_INSTRUCTIONS,
            on_list_tools=on_list_tools,
            on_call_tool=on_call_tool,
        )
        app = server.streamable_http_app(streamable_http_path=MCP_PATH)

    from source.control import auth_manager

    auth_store = auth_manager.get_auth_store()

    async def health(request):
        settings = auth_store.get_settings()
        env_token = bool(os.environ.get("BIRDEYE_HTTP_TOKEN", "").strip())
        mode = "enforced" if env_token else settings.get("enforcement_mode", "optional")
        return JSONResponse(
            {
                "ok": True,
                "server": SERVER_NAME,
                "schema_version": "1",
                "transport": "streamable-http",
                "mcp_path": MCP_PATH,
                "tool_count": len(_tool_names()),
                "auth": "bearer" if env_token else mode,
                "auth_details": {
                    "mode": mode,
                    "oauth_enabled": bool(settings.get("oauth_enabled", True)),
                    "allow_legacy_bearer": bool(settings.get("allow_legacy_bearer", True)),
                    "issuer_url": settings.get("issuer_url"),
                },
            }
        )

    app.router.add_route("/health", health, methods=["GET"])
    app_gateway.register_routes(app)
    llm_gateway_bridge.register_routes(app)
    try:
        auth_manager.register_oauth_routes(app, auth_store)
    except Exception as exc:
        print(f"[birdeye-http] OAuth routes unavailable: {exc}", file=sys.stderr, flush=True)

    # /v1/*, /v1beta/*, and /apps/* intentionally go through BirdEyeAuthMiddleware (C2).
    _PUBLIC_EXACT = {
        "/health",
        "/",
        "/api/ping",
        "/authorize",
        "/token",
        "/register",
        "/revoke",
        "/control.css",
        "/control.js",
    }
    _PUBLIC_PREFIXES = (
        "/.well-known/",
        "/oauth/",
        "/control/",
    )

    class BirdEyeAuthMiddleware:
        def __init__(self, wrapped, store: auth_manager.BirdEyeAuthStore):
            self.app = wrapped
            self.store = store

        async def __call__(self, scope, receive, send):
            path = scope.get("path") or ""
            if (
                scope["type"] != "http"
                or path in _PUBLIC_EXACT
                or path.startswith(_PUBLIC_PREFIXES)
            ):
                await self.app(scope, receive, send)
                return

            env_token = os.environ.get("BIRDEYE_HTTP_TOKEN", "").strip()
            settings = self.store.get_settings()
            mode = "enforced" if env_token else str(settings.get("enforcement_mode") or "optional")

            auth_headers = [
                value.decode("latin-1").strip()
                for key, value in (scope.get("headers") or [])
                if key.lower() == b"authorization"
            ]
            if len(auth_headers) > 1:
                await JSONResponse(
                    {"error": "invalid_request", "message": "Duplicate Authorization headers"},
                    status_code=400,
                    headers={"Cache-Control": "no-store"},
                )(scope, receive, send)
                return

            raw_auth = auth_headers[0] if auth_headers else ""
            bearer = raw_auth[7:].strip() if raw_auth.lower().startswith("bearer ") else ""

            if bearer:
                principal = self.store.verify_bearer_token(bearer)
                if principal is None:
                    issuer = str(settings.get("issuer_url") or "").rstrip("/")
                    www_auth = (
                        f'Bearer error="invalid_token", resource_metadata="{issuer}/.well-known/oauth-protected-resource/mcp"'
                        if issuer
                        else 'Bearer error="invalid_token"'
                    )
                    await JSONResponse(
                        {"error": "unauthorized", "message": "Invalid, expired, or revoked Bearer token"},
                        status_code=401,
                        headers={"WWW-Authenticate": www_auth, "Cache-Control": "no-store"},
                    )(scope, receive, send)
                    return
                scope = dict(scope)
                scope["birdeye_principal"] = principal
                principal_ctx = _AUTHENTICATED_PRINCIPAL.set(principal)
                try:
                    await self.app(scope, receive, send)
                finally:
                    _AUTHENTICATED_PRINCIPAL.reset(principal_ctx)
                return

            client = scope.get("client")
            client_host = str(client[0]) if client else ""
            requires_auth = mode == "enforced" or (
                mode == "loopback-only" and not _is_loopback(client_host)
            )
            if requires_auth:
                issuer = str(settings.get("issuer_url") or "").rstrip("/")
                www_auth = (
                    f'Bearer resource_metadata="{issuer}/.well-known/oauth-protected-resource/mcp"'
                    if issuer
                    else "Bearer"
                )
                await JSONResponse(
                    {"error": "unauthorized", "message": "Authentication required"},
                    status_code=401,
                    headers={"WWW-Authenticate": www_auth, "Cache-Control": "no-store"},
                )(scope, receive, send)
                return

            await self.app(scope, receive, send)

    return BirdEyeAuthMiddleware(app, auth_store)


async def run() -> None:
    bird.validate_runtime_config()
    host, port = _configured_host_port()

    try:
        import uvicorn
    except ImportError as exc:
        raise RuntimeError(
            "uvicorn is required for BirdEye Streamable HTTP transport"
        ) from exc

    watcher = None
    gateway = llm_gateway_bridge.ManagedGateway()
    process_lease = bird._McpProcessLease()
    listener = socket.socket(socket.AF_INET6 if host == "::1" else socket.AF_INET)
    endpoint = process_lease.path.with_name("http_endpoint.json")
    published = False
    watcher_state = {"watcher": None}
    refresh_registered = False
    previous_port = os.environ.get("BIRDEYE_HTTP_PORT")
    try:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((host, port))
        except OSError as exc:
            raise RuntimeError(
                f"Cannot bind {host}:{port}. Check the existing listener "
                f"or set BIRDEYE_HTTP_PORT=0 for automatic allocation. {exc}"
            ) from exc
        port = listener.getsockname()[1]
        os.environ["BIRDEYE_HTTP_PORT"] = str(port)
        if not process_lease.acquire():
            raise RuntimeError(
                "Another BirdEye process owns this checkout. Use its existing endpoint."
            )
        reconciled = bird.reconcile_registered_indexes()
        removed = sum(reconciled["eyes"].get("pruned", {}).values())
        print(
            f"[birdeye-http] local indexes reconciled; stale EYES records removed={removed}",
            file=sys.stderr,
            flush=True,
        )

        def _refresh_watcher() -> str:
            nonlocal watcher
            old = watcher_state.get("watcher")
            if old is not None:
                bird.stop_watcher(old)
                watcher_state["watcher"] = None
                watcher = None
            try:
                new_ctx = bird._load_ctx()
                if any(r.enabled and r.index_enabled for r in new_ctx.roots):
                    watcher_state["watcher"] = bird.start_watcher(new_ctx)
                    watcher = watcher_state["watcher"]
                    return "started" if watcher is not None else "already-owned"
                return "idle"
            except (bird.GovernanceError, OSError, RuntimeError, ValueError) as exc:
                return f"unavailable:{exc}"

        try:
            ctx = bird._load_ctx()
            if not any(root.enabled and root.index_enabled for root in ctx.roots):
                print(
                    "[birdeye-http] no enabled source roots configured; watcher idle",
                    file=sys.stderr,
                    flush=True,
                )
            else:
                watcher = bird.start_watcher(ctx)
                watcher_state["watcher"] = watcher
        except (bird.GovernanceError, OSError, RuntimeError, ValueError) as exc:
            print(
                f"[birdeye-http] watcher unavailable: {exc}",
                file=sys.stderr,
                flush=True,
            )
        bird.register_runtime_refresh_hook(_refresh_watcher)
        refresh_registered = True

        try:
            from source.indexing import oracle_index_sync

            if oracle_index_sync.on_mcp_connected():
                print(
                    "[birdeye-http] Oracle EYES sync consumer connected",
                    file=sys.stderr,
                    flush=True,
                )
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            print(
                f"[birdeye-http] Oracle EYES sync unavailable: {exc}",
                file=sys.stderr,
                flush=True,
            )

        try:
            if gateway is not None:
                gateway.start()
            if gateway is not None and not await gateway.wait_ready():
                print(
                    "[birdeye-http] FreeLLMAPI did not become ready",
                    file=sys.stderr,
                    flush=True,
                )
        except (OSError, RuntimeError) as exc:
            print(f"[birdeye-http] FreeLLMAPI unavailable: {exc}", file=sys.stderr, flush=True)

        app = build_app()
        address = "[::1]" if host == "::1" else host
        url = f"http://{address}:{port}{MCP_PATH}"
        temp = endpoint.with_suffix(".tmp")
        temp.write_text(
            json.dumps({"pid": os.getpid(), "url": url, "port": port}),
            encoding="utf-8",
        )
        os.replace(temp, endpoint)
        published = True
        print(
            f"[birdeye-http] listening {url} tools={len(_tool_names())}",
            file=sys.stderr,
            flush=True,
        )
        await uvicorn.Server(
            uvicorn.Config(app, host=host, port=port, log_level="warning")
        ).serve(sockets=[listener])
    finally:
        listener.close()
        if published:
            endpoint.unlink(missing_ok=True)
        if previous_port is None:
            os.environ.pop("BIRDEYE_HTTP_PORT", None)
        else:
            os.environ["BIRDEYE_HTTP_PORT"] = previous_port
        if gateway is not None:
            gateway.stop()
        if refresh_registered:
            bird.unregister_runtime_refresh_hook(_refresh_watcher)
        bird.stop_watcher(watcher_state.get("watcher") or watcher)
        process_lease.release()
        _close_legacy_memory_service()


def main() -> int:
    try:
        asyncio.run(run())
    except (RuntimeError, ValueError) as exc:
        print(f"[birdeye-http] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())