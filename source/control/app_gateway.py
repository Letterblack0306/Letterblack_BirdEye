from __future__ import annotations

import asyncio
import atexit
import os
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import websockets
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.websockets import WebSocket, WebSocketDisconnect


@dataclass(frozen=True)
class AppSpec:
    id: str
    name: str
    description: str
    path: str
    workspace: Path
    command: tuple[str, ...]


APPS: dict[str, AppSpec] = {}

_processes: dict[str, subprocess.Popen[Any]] = {}
_ports: dict[str, int] = {}
_start_lock = asyncio.Lock()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _running(app_id: str) -> bool:
    proc = _processes.get(app_id)
    return bool(proc and proc.poll() is None and _ports.get(app_id))


async def _wait_ready(port: int, timeout: float = 25.0) -> None:
    deadline = time.monotonic() + timeout
    async with httpx.AsyncClient(timeout=1.5) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(f"http://127.0.0.1:{port}/")
                if response.status_code < 500:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.25)
    raise RuntimeError(f"app did not become ready on internal port {port}")


async def ensure_app(app_id: str) -> int:
    spec = APPS[app_id]
    if _running(app_id):
        return _ports[app_id]

    async with _start_lock:
        if _running(app_id):
            return _ports[app_id]

        if not spec.workspace.exists():
            raise RuntimeError(f"workspace not found: {spec.workspace}")

        port = _free_port()
        env = os.environ.copy()
        env.update(
            {
                "PORT": str(port),
                "HOST": "127.0.0.1",
                "FRAME_EDIT_BASE_PATH": spec.path,
                "DISABLE_HMR": "true",
            }
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            list(spec.command),
            cwd=str(spec.workspace),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        _processes[app_id] = proc
        _ports[app_id] = port
        try:
            await _wait_ready(port)
        except Exception:
            proc.terminate()
            _processes.pop(app_id, None)
            _ports.pop(app_id, None)
            raise
        return port


def stop_apps() -> None:
    for proc in list(_processes.values()):
        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
    _processes.clear()
    _ports.clear()


atexit.register(stop_apps)


_MARK_SVG = (
    '<svg viewBox="0 0 300 300" fill="none" aria-hidden="true">'
    '<rect x="10" y="10" width="280" height="280" rx="12" fill="#0d0e12" stroke="#374151" stroke-width="4"/>'
    '<rect x="42" y="42" width="216" height="216" rx="6" fill="none" stroke="#e8edf2" stroke-width="14"/>'
    '<path d="M122 96 H98 V204 H122" fill="none" stroke="#e8edf2" stroke-width="16" stroke-linecap="square"/>'
    '<path d="M178 96 H202 V204 H178" fill="none" stroke="#e8edf2" stroke-width="16" stroke-linecap="square"/>'
    '<rect x="142" y="90" width="16" height="120" fill="#d94a4a"/>'
    '</svg>'
)
_ARROW_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M7 17 17 7M9 7h8v8"/></svg>'
)


def dashboard_html() -> str:
    cards = "".join(
        (
            '<a class="card" href="' + spec.path + '">'
            '<div class="icon">' + _MARK_SVG + '</div>'
            '<div class="copy"><strong>' + spec.name + '</strong><span>' + spec.description + '</span></div>'
            '<span class="arrow">' + _ARROW_SVG + '</span></a>'
        )
        for spec in APPS.values()
    )
    cards += ('<a class="card" href="/apps/birdeye-control/">'
              '<div class="icon icon-crimson">' + _MARK_SVG + '</div>'
              '<div class="copy"><strong>BirdEye Control Center</strong>'
              '<span>Workspaces, tools, skills, execution receipts and configuration.</span></div>'
              '<span class="arrow">' + _ARROW_SVG + '</span></a>')
    return """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#0b0c0e">
<title>LetterBlack</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#0b0c0e;color:#e8edf2;font:14px/1.45 Inter,"Segoe UI",sans-serif}
main{max-width:780px;margin:0 auto;padding:64px 24px}
header{display:flex;align-items:center;gap:14px;margin-bottom:24px}
.hero-mark{width:38px;height:38px;display:grid;place-items:center;flex:none}
.hero-mark svg,.icon svg{width:100%;height:100%;display:block}
h1{font-size:20px;margin:0 0 4px;letter-spacing:-.02em;color:#e8edf2}
p{margin:0;color:#8b95a5;font-size:13px}
.grid{display:grid;gap:10px}
.card{display:flex;align-items:center;gap:14px;padding:16px;border:1px solid #1e2028;border-radius:10px;background:#0d0e12;color:#e8edf2;text-decoration:none;transition:border-color .15s,background .15s,transform .15s}
.card:hover{background:#14161d;border-color:#374151;transform:translateY(-1px)}
.card:focus-visible{outline:2px solid #f0b5b5;outline-offset:2px}
.icon{width:38px;height:38px;border-radius:8px;display:grid;place-items:center;flex:none;background:#0d0e12;border:1px solid #374151;padding:3px}
.icon-crimson{border-color:rgba(217,74,74,.55)}
.copy{flex:1;display:flex;flex-direction:column;gap:4px}
.copy strong{font-size:14px;color:#e8edf2}
.copy span{color:#d1d5db;font-size:12px}
.arrow{width:18px;height:18px;color:#8b95a5;flex:none;display:grid;place-items:center}
.arrow svg{width:16px;height:16px}
.card:hover .arrow{color:#d94a4a}
footer{margin-top:22px;color:#8b95a5;font:12px ui-monospace,Consolas,monospace}
code{color:#e8edf2;background:#14161d;padding:2px 6px;border-radius:4px;border:1px solid #1e2028}
@media (prefers-reduced-motion:reduce){.card{transition:none}.card:hover{transform:none}}
</style>
</head>
<body><main><header><span class="hero-mark">""" + _MARK_SVG + """</span><div><h1>LetterBlack</h1><p>Local tools through one gateway.</p></div></header>
<div class="grid">""" + cards + """</div>
<footer>MCP <code>/mcp</code> · Health <code>/health</code></footer>
</main></body></html>"""


async def dashboard(_request: Request) -> HTMLResponse:
    return HTMLResponse(dashboard_html())


async def app_status(_request: Request) -> JSONResponse:
    return JSONResponse({"ok": True, "apps": [
        {"id": spec.id, "name": spec.name, "path": spec.path, "running": _running(spec.id)}
        for spec in APPS.values()
    ]})

_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


async def proxy_http(request: Request) -> Response:
    app_id = str(request.path_params["app_id"])
    if app_id not in APPS:
        return JSONResponse({"error": "unknown app"}, status_code=404)

    port = await ensure_app(app_id)
    tail = str(request.path_params.get("path") or "")
    target_path = "/" + tail if tail else "/"
    query = request.url.query
    url = f"http://127.0.0.1:{port}{target_path}" + (("?" + query) if query else "")

    headers = {key: value for key, value in request.headers.items() if key.lower() not in _HOP_HEADERS}
    body = await request.body()

    async with httpx.AsyncClient(follow_redirects=False, timeout=120.0) as client:
        upstream = await client.request(request.method, url, headers=headers, content=body)

    response_headers = {
        key: value
        for key, value in upstream.headers.items()
        if key.lower() not in _HOP_HEADERS and key.lower() != "content-encoding"
    }
    return Response(content=upstream.content, status_code=upstream.status_code, headers=response_headers)


async def proxy_websocket(websocket: WebSocket) -> None:
    app_id = str(websocket.path_params["app_id"])
    if app_id not in APPS:
        await websocket.close(code=1008)
        return

    port = await ensure_app(app_id)
    tail = str(websocket.path_params.get("path") or "ws")
    upstream_url = f"ws://127.0.0.1:{port}/" + tail.lstrip("/")

    await websocket.accept()
    try:
        async with websockets.connect(upstream_url, max_size=None) as upstream:
            async def client_to_upstream() -> None:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    if message.get("text") is not None:
                        await upstream.send(message["text"])
                    elif message.get("bytes") is not None:
                        await upstream.send(message["bytes"])

            async def upstream_to_client() -> None:
                async for message in upstream:
                    if isinstance(message, bytes):
                        await websocket.send_bytes(message)
                    else:
                        await websocket.send_text(message)

            tasks = [
                asyncio.create_task(client_to_upstream()),
                asyncio.create_task(upstream_to_client()),
            ]
            _done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
    except (WebSocketDisconnect, websockets.ConnectionClosed):
        pass
    finally:
        try:
            await websocket.close()
        except RuntimeError:
            pass


def register_routes(app: Any) -> None:
    methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    from source.control import control_center_modules
    control_center_modules.register_module_routes(app)
    from source.control.control_center_api import snapshot, skill_query, history, config, workspace, workspace_search, receipt, storage, git_history, git_commit, github_work, registry, upload_file, session_status, login, logout
    app.router.add_route("/", dashboard, methods=["GET"])
    app.router.add_route("/apps", dashboard, methods=["GET"])
    app.router.add_route("/apps/", dashboard, methods=["GET"])
    from starlette.responses import FileResponse
    app.router.add_route("/apps/birdeye-control/", lambda request: HTMLResponse((Path(__file__).resolve().parents[2].joinpath("ui/control_center.html")).read_text(encoding="utf-8")), methods=["GET"])
    app.router.add_route("/apps/birdeye-control", lambda request: HTMLResponse((Path(__file__).resolve().parents[2].joinpath("ui/control_center.html")).read_text(encoding="utf-8")), methods=["GET"])
    # The Control Center is a native BirdEye app, not an APPS reverse-proxy target.
    # Normalize alternate browser/launcher entrypoints before generic /apps/{app_id}.
    from starlette.responses import RedirectResponse
    async def control_center_alias(request: Request) -> Response:
        suffix = str(request.path_params.get("path") or "").strip("/")
        if suffix not in ("", "index.html"):
            return JSONResponse({"error": "unknown Control Center route"}, status_code=404)
        return RedirectResponse(url="/apps/birdeye-control/" + (("?" + request.url.query) if request.url.query else ""), status_code=307)
    app.router.add_route("/apps/birdeye-control/{path:path}", control_center_alias, methods=["GET"])

    app.router.add_route("/control.css", lambda request: FileResponse(Path(__file__).resolve().parents[2].joinpath("ui/control_center.css"), media_type="text/css", headers={"Cache-Control":"no-store"}), methods=["GET"])
    app.router.add_route("/control.js", lambda request: FileResponse(Path(__file__).resolve().parents[2].joinpath("ui/control_center.js"), media_type="text/javascript", headers={"Cache-Control":"no-store"}), methods=["GET"])
    app.router.add_route("/control/api/snapshot", snapshot, methods=["GET"])
    app.router.add_route("/control/api/skills", skill_query, methods=["GET"])
    app.router.add_route("/control/api/history", history, methods=["GET"])
    app.router.add_route("/control/api/workspace", workspace, methods=["GET"])
    app.router.add_route("/control/api/search", workspace_search, methods=["GET"])
    app.router.add_route("/control/api/git", git_history, methods=["GET"])
    app.router.add_route("/control/api/github", github_work, methods=["GET"])
    app.router.add_route("/control/api/git/commit", git_commit, methods=["GET"])
    app.router.add_route("/control/api/receipt", receipt, methods=["GET"])
    app.router.add_route("/control/api/storage", storage, methods=["GET"])
    app.router.add_route("/control/api/config", config, methods=["GET", "POST"])
    app.router.add_route("/control/api/registry", registry, methods=["GET", "POST"])
    app.router.add_route("/control/api/session", session_status, methods=["GET"])
    app.router.add_route("/control/api/login", login, methods=["POST"])
    app.router.add_route("/control/api/logout", logout, methods=["POST"])
    app.router.add_route("/control/api/upload", upload_file, methods=["POST"])
    app.router.add_route("/apps/status", app_status, methods=["GET"])
    app.router.add_route("/apps/{app_id}", proxy_http, methods=methods)
    app.router.add_route("/apps/{app_id}/{path:path}", proxy_http, methods=methods)
    app.router.add_websocket_route("/apps/{app_id}/{path:path}", proxy_websocket)
