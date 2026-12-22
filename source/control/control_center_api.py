from __future__ import annotations
import logging

import asyncio
import hashlib
import hmac
import json
import os
import re
import socket
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from urllib.request import urlopen

from starlette.responses import JSONResponse

from source.mcp import mcp_server as bird

ROOT = Path(__file__).resolve().parents[2]
STATE = Path(os.environ.get("BIRDEYE_LOCAL_STATE_ROOT") or os.environ.get("BIRDEYE_STATE_ROOT") or str(ROOT / "state"))
RECEIPT_ID = re.compile(r"^bird-[0-9]{8}-[0-9]{6}-[a-f0-9]{8}$")
NO_CACHE = {"Cache-Control": "no-store"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


SESSION_COOKIE_NAME = "birdeye_session"
_LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")


def _is_loopback_host(host: str | None) -> bool:
    return bool(host and host.strip().lower() in _LOOPBACK_HOSTS)


def _is_proxied(request) -> bool:
    headers = request.headers
    if any(headers.get(h) for h in ("x-forwarded-for", "x-forwarded-host", "forwarded")):
        return True
    return not _is_loopback_host(request.url.hostname)


def _configured_public_origins() -> set[str]:
    origins: set[str] = set()
    env_origin = os.environ.get("BIRDEYE_PUBLIC_ORIGIN", "").strip().rstrip("/")
    if env_origin.startswith(("http://", "https://")):
        origins.add(env_origin.lower())
    try:
        from source.control import auth_manager
        issuer = str(auth_manager.get_auth_store().get_settings().get("issuer_url") or "").strip().rstrip("/")
        if issuer.startswith(("http://", "https://")):
            origins.add(issuer.lower())
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to load auth issuer_url origin: %s", exc)
    return origins


def _request_principal(request) -> dict | None:
    try:
        from source.control import auth_manager
        store = auth_manager.get_auth_store()
    except Exception:
        return None
    raw_auth = str(request.headers.get("authorization") or "").strip()
    if raw_auth.lower().startswith("bearer "):
        bearer = raw_auth[7:].strip()
        if bearer:
            verified = store.verify_bearer_token(bearer)
            if verified:
                return verified
    cookie_tok = str(request.cookies.get(SESSION_COOKIE_NAME) or "").strip()
    if cookie_tok:
        return store.get_browser_session(cookie_tok)
    return None


def _is_https_request(request) -> bool:
    proto = str(request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto:
        return proto == "https"
    return str(request.url.scheme or "").lower() == "https"


def allowed(request) -> bool:
    client = request.client
    principal = _request_principal(request)
    token = os.environ.get("BIRDEYE_HTTP_TOKEN", "")
    remote_allowed = os.environ.get("BIRDEYE_ALLOW_REMOTE_CONTROL", "").strip() == "1"
    if not (client and _is_loopback_host(client.host)) and not remote_allowed and principal is None:
        return False
    if token:
        return hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + token) or (principal is not None)
    if _is_proxied(request):
        return principal is not None
    return True


def same_origin(request) -> bool:
    origin = request.headers.get("origin")
    if not origin:
        return False
    origin_clean = origin.strip().rstrip("/")
    origin_lower = origin_clean.lower()
    if _is_proxied(request):
        allowed_origins = _configured_public_origins()
        fwd_host = str(request.headers.get("x-forwarded-host") or "").split(",")[0].strip().lower()
        fwd_proto = str(request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower() or "https"
        if fwd_host:
            candidate = f"{fwd_proto}://{fwd_host}".rstrip("/")
            if candidate in allowed_origins or (not allowed_origins and fwd_proto == "https"):
                allowed_origins.add(candidate)
        return any(hmac.compare_digest(origin_lower, expected) for expected in allowed_origins)
    host = request.url.hostname
    port = request.url.port
    if not _is_loopback_host(host):
        return False
    host = "[::1]" if host == "::1" else host
    expected = f"http://{host}" + (f":{port}" if port not in (None, 80) else "")
    return hmac.compare_digest(origin_clean, expected.rstrip("/"))


async def session_status(request):
    principal = _request_principal(request)
    proxied = _is_proxied(request)
    env_token = bool(os.environ.get("BIRDEYE_HTTP_TOKEN", "").strip())
    mode = "optional"
    try:
        from source.control import auth_manager
        mode = str(auth_manager.get_auth_store().get_settings().get("enforcement_mode") or "optional")
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to load auth enforcement_mode; defaulting to optional: %s", exc)
    auth_required = proxied or env_token or not bool(request.client and _is_loopback_host(request.client.host))
    return response({
        "ok": True, "authenticated": principal is not None, "auth_required": auth_required,
        "proxied": proxied, "enforcement_mode": "enforced" if env_token else mode,
        "user": ({"user_id": principal.get("user_id"), "username": principal.get("username"),
                  "role": principal.get("role"), "auth_method": principal.get("auth_method") or principal.get("kind")}
                 if principal else None),
    })


async def login(request):
    if not same_origin(request):
        return failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return failure("invalid JSON")
    if not isinstance(payload, dict):
        return failure("expected JSON object")
    username = str(payload.get("username") or "").strip() or None
    secret_value = str(payload.get("secret") or payload.get("passphrase") or "")
    if not secret_value.strip():
        return failure("Enter your passphrase or API key", 400)
    from source.control import auth_manager
    store = auth_manager.get_auth_store()
    verified = await asyncio.to_thread(store.authenticate_consent_secret, username=username, secret_value=secret_value)
    if verified is None:
        return failure("Invalid username, passphrase, or API key", 401)
    sess = await asyncio.to_thread(store.create_browser_session, verified)
    resp = response({"ok": True, "authenticated": True, "user": {
        "user_id": sess["user_id"], "username": sess["username"], "role": sess["role"],
        "auth_method": verified.get("auth_method"), "expires_at": sess["expires_at"],
    }})
    resp.set_cookie(SESSION_COOKIE_NAME, sess["token"], max_age=sess["max_age"],
                    httponly=True, samesite="lax", secure=_is_https_request(request), path="/")
    return resp


async def logout(request):
    if not same_origin(request):
        return failure("same-origin browser request required", 403)
    cookie_tok = str(request.cookies.get(SESSION_COOKIE_NAME) or "").strip()
    if cookie_tok:
        try:
            from source.control import auth_manager
            await asyncio.to_thread(auth_manager.get_auth_store().revoke_browser_session, cookie_tok)
        except Exception as exc:
            logging.getLogger(__name__).warning("Failed to revoke browser session during logout: %s", exc)
    resp = response({"ok": True, "authenticated": False})
    resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return resp


def failure(reason: str, code: int = 400):
    return JSONResponse({"ok": False, "error": reason}, status_code=code, headers=NO_CACHE)


def response(data: dict, status: int = 200):
    return JSONResponse(data, status_code=status, headers=NO_CACHE)


def tool_category(name: str) -> str:
    if name.startswith(("workspace_", "revision_", "local_")):
        return "Execution"
    if name.startswith(("birdeye_", "eyes_")):
        return "Evidence"
    if name.startswith("memory_"):
        return "Memory"
    if name.startswith(("knowledge_", "skills")):
        return "Knowledge"
    if name.startswith(("browser_", "desktop_")):
        return "Control"
    if name == "lbe" or name.startswith("lbe_"):
        return "Governance"
    if name.startswith(("ledger_", "publication_")):
        return "Ledger"
    if name.startswith("image_"):
        return "Media"
    if name.startswith(("linear_", "chatgpt_")):
        return "Integrations"
    if name.startswith("llm_"):
        return "Models"
    if name.startswith("loop_"):
        return "Loops"
    return "Other"


def service_probe(url: str) -> dict:
    try:
        with urlopen(url, timeout=1.4) as conn:
            data = json.loads(conn.read(2048))
            healthy = bool(data.get("ok") is True or (conn.status == 200 and data.get("status") == "ok"))
            result = {"ok": healthy, "status": conn.status,
                      "version": data.get("browser_tool_version"), "process_id": data.get("process_id"),
                      "cdp": data.get("cdp")}
            # Browser relay process health is not proof the Chrome extension is attached.
            if data.get("service") == "birdeye-browser-relay":
                import time
                client = data.get("browser_client")
                seen = client.get("seen") if isinstance(client, dict) else None
                age = max(0.0, time.time() - seen) if isinstance(seen, (int, float)) else None
                result["client_connected"] = age is not None and age <= 30
                result["client_age_seconds"] = round(age, 1) if age is not None else None
                result["client_version"] = client.get("version") if isinstance(client, dict) else None
                if healthy and not result["client_connected"]:
                    result["client_reason"] = "Browser extension has not checked in within 30 seconds"
                    result["client_next_action"] = "Check installed Chrome extension and its polling connection to the existing relay"
            if not healthy:
                result["reason"] = "HTTP " + str(conn.status) + "; endpoint did not report healthy"
                result["next_action"] = "Inspect the service response and runtime owner"
            return result
    except (OSError, ValueError, TimeoutError) as exc:
        # Expose a bounded diagnostic, never the raw URL, token or traceback.
        result = {"ok": False, "reason": type(exc).__name__}
        if isinstance(exc, ConnectionRefusedError):
            result["next_action"] = "Check whether the existing service is running and listening on its configured port"
        elif isinstance(exc, TimeoutError):
            result["next_action"] = "Check service responsiveness, logs and current load"
        else:
            result["next_action"] = "Inspect the existing service task and local network listener"
        return result


def collect_snapshot() -> dict:
    from source.mcp import loop_mcp_server as loop
    from source.control import app_gateway
    tools = list(bird._TOOL_DEFINITIONS) + [t for t in loop._LOOP_TOOLS if t["name"].startswith("loop_")]
    definitions = []
    for tool in tools:
        schema = tool.get("inputSchema") or {}
        definitions.append({
            "name": tool["name"],
            "description": tool.get("description") or "",
            "category": tool_category(tool["name"]),
            "inputs": list((schema.get("properties") or {}).keys()),
            "required": schema.get("required") or [],
            "schema": schema,
        })
    with bird.diagnostics_view():
        root_info = bird.invoke("birdeye_roots", {})
        eyes = bird.invoke("birdeye_status", {})
        skills = bird.invoke("skills", {"operation": "status"})
    if any(x.get("ok") is False for x in (root_info, eyes, skills)):
        raise RuntimeError("BirdEye source health is unavailable")
    config = read_config()
    return {
        "ok": True,
        "host": socket.gethostname(),
        "observed_at": utc_now(),
        "transport": {"url": f"http://127.0.0.1:{int(os.environ.get('BIRDEYE_HTTP_PORT', '8766'))}/mcp",
                      "scope": "loopback-only"},
        "tools": definitions,
        "roots": root_info,
        "eyes": eyes,
        "skills": skills,
        "clients": {"http_tool_count": len(definitions), "direct_connector_count": None,
                    "note": "Client-exposed tools depend on the connected client"},
        "browser": service_probe("http://127.0.0.1:7726/health"),
        "llm": service_probe("http://127.0.0.1:8767/api/ping"),
        "apps": [{"id": spec.id, "name": spec.name, "path": spec.path,
                  "running": app_gateway._running(spec.id)}
                 for spec in app_gateway.APPS.values()],
        "source": {"host": socket.gethostname(), "mode": "live", "path": str(ROOT)},
        "config": {"root_count": len(config.get("roots", [])), "schema_version": config.get("schema_version")},
    }


async def snapshot(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    try:
        data = await asyncio.to_thread(collect_snapshot)
        data["transport"]["url"] = str(request.base_url).rstrip("/") + "/mcp"
        return response(data)
    except (ValueError, RuntimeError, OSError) as exc:
        return failure("snapshot unavailable: " + str(exc), 503)


async def skill_query(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    q = request.query_params.get("q", "").strip()
    if not 1 <= len(q) <= 160:
        return failure("query must be 1-160 characters")
    result = await asyncio.to_thread(bird.invoke, "skills", {"operation": "query", "query": q, "max_results": 16})
    return response(result, 200 if result.get("ok") else 503)


def read_config() -> dict:
    return json.loads((ROOT / "config" / "config.json").read_text(encoding="utf-8-sig"))


def resolve_root(root_id: str):
    config = read_config()
    if root_id == "__birdeye__":
        return ROOT, {"id": "birdeye", "class": "workspace", "enabled": True, "path": str(ROOT)}
    for item in config.get("roots", []):
        if item.get("id") == root_id:
            return _configured_path(item["path"]), item
    return None, None


def _configured_path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()


_DISCOVERY_SKIP_DIRS = frozenset({
    ".git", "node_modules", ".pnpm", ".venv", "__pycache__",
    ".pytest_cache", "dist", "build", "target", "coverage",
})
_PROJECT_MARKERS = (
    "AGENTS.md", "CLAUDE.md", "package.json", "pyproject.toml",
    "requirements.txt", "Cargo.toml", "go.mod", "pom.xml",
    "Gemfile", "Dockerfile", "Makefile", "README.md", ".git",
)


def _discover_projects(root_path: Path, limit: int = 24) -> list[dict[str, Any]]:
    """Discover project directories under a workspace root without requiring an index."""
    if not root_path.is_dir():
        return []
    projects: list[dict[str, Any]] = []

    def inspect_dir(directory: Path, depth: int) -> None:
        if len(projects) >= limit:
            return
        try:
            subdirs = sorted(
                (entry for entry in directory.iterdir()
                 if entry.is_dir() and entry.name not in _DISCOVERY_SKIP_DIRS and not entry.name.startswith(".")),
                key=lambda p: p.name.lower(),
            )
        except OSError:
            return
        for subdir in subdirs:
            if len(projects) >= limit:
                return
            try:
                markers = [name for name in _PROJECT_MARKERS if (subdir / name).exists()]
            except OSError:
                markers = []
            if markers:
                projects.append({
                    "name": subdir.relative_to(root_path).as_posix(),
                    "path": str(subdir),
                    "markers": markers[:6],
                })
            elif depth < 2:
                inspect_dir(subdir, depth + 1)

    inspect_dir(root_path, 1)
    return projects


def describe_workspace(root_id: str) -> dict:
    path, item = resolve_root(root_id)
    if item is None:
        return {"ok": False, "error": "unknown workspace root"}
    exists = path.is_dir()
    candidate_names = [
        "AGENTS.md", "CLAUDE.md", "README.md", "CONTRIBUTING.md",
        "package.json", "pnpm-workspace.yaml", "pyproject.toml", "requirements.txt",
        "Cargo.toml", "go.mod", "pom.xml", "Gemfile", "Dockerfile", "Makefile",
        "tasks/ACTIVE_TASK.json", ".github/copilot-instructions.md", "tsconfig.json",
        "vite.config.ts", "next.config.js", "next.config.mjs",
    ]
    found = [name for name in candidate_names if (path / name).is_file()] if exists else []
    signals = []
    if "package.json" in found:
        signals.append("Node.js manifest detected")
    if "pyproject.toml" in found or "requirements.txt" in found:
        signals.append("Python manifest detected")
    if "Cargo.toml" in found:
        signals.append("Rust manifest detected")
    if "go.mod" in found:
        signals.append("Go manifest detected")
    if "AGENTS.md" in found or "CLAUDE.md" in found:
        signals.append("Workspace instructions present")
    if "tasks/ACTIVE_TASK.json" in found:
        signals.append("Workspace task authority present")
    instructions = [n for n in found if n in ("AGENTS.md", "CLAUDE.md", ".github/copilot-instructions.md")]
    git = {}
    if exists:
        identity = bird.invoke("workspace_identity", {"workspace": str(path)})
        git = identity.get("git") or {}
    items = []
    if exists:
        try:
            items = sorted(({"name": entry.name, "directory": entry.is_dir()}
                            for entry in path.iterdir() if entry.name not in _DISCOVERY_SKIP_DIRS),
                           key=lambda x: (not x["directory"], x["name"].lower()))[:24]
        except OSError:
            items = []
    projects = _discover_projects(path) if exists else []
    return {"ok": True, "id": root_id, "path": str(path), "exists": exists,
            "root_class": item.get("class", "workspace"), "enabled": item.get("enabled", True),
            "index_enabled": bool(item.get("index", item.get("index_enabled", True))),
            "discovery_mode": "live", "projects": projects,
            "observed_at": utc_now(), "manifests": found, "instructions": instructions,
            "signals": signals, "entries": items, "git": {"is_repository": git.get("is_repository", False),
            "head_sha": git.get("head_sha"), "branch": git.get("branch"),
            "dirty": git.get("dirty")}, "evidence_source": "live filesystem and BirdEye workspace_identity"}


async def workspace_search(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    q = request.query_params.get("q", "").strip()
    if not 1 <= len(q) <= 200:
        return failure("query must be 1-200 characters")
    root_param = request.query_params.get("root", "").strip()
    try:
        max_results = max(1, min(int(request.query_params.get("max_results", "25")), 100))
    except ValueError:
        return failure("max_results must be an integer")

    def run_search():
        import agent

        ctx = agent.Context.load()
        if root_param == "__birdeye__":
            birdeye_ctx = agent.Context(
                config=ctx.config,
                governance=ctx.governance,
                roots=(agent.KnowledgeRoot("__birdeye__", ROOT.resolve(), "workspace", True, False, "sha256", False),),
            )
            return agent.search_workspace(birdeye_ctx, q, max_results=max_results, roots=["__birdeye__"])
        selected = [root_param] if root_param and root_param != "__all__" else None
        return agent.search_workspace(ctx, q, max_results=max_results, roots=selected)

    try:
        result = await asyncio.to_thread(run_search)
    except Exception as exc:
        return failure(str(exc), 400)
    return response(result, 200 if result.get("search_completed") else 500)


async def workspace(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    rid = request.query_params.get("root", "")
    result = await asyncio.to_thread(describe_workspace, rid)
    return response(result, 200 if result["ok"] else 404)


def _receipt_integrity(folder, saved, raw_events):
    """Local consistency only. Matching hashes confer no owner authority."""
    from source.evidence.execution_evidence import _canonical_sha256

    if not isinstance(saved, dict) or saved.get("execution_id") != folder.name:
        return "MISMATCH"
    payload = dict(saved)
    digest = payload.pop("receipt_sha256", None)
    if digest != _canonical_sha256(payload):
        return "MISMATCH"
    if "event_history_sha256" not in saved:
        return "UNVERIFIED"
    if saved["event_history_sha256"] != hashlib.sha256(raw_events).hexdigest():
        return "MISMATCH"
    return "HASH_MATCH"


def recent_receipts(workspace_id: str = "", limit: int = 24) -> dict:
    folder = STATE / "executions"
    try:
        directories = sorted((p for p in folder.iterdir() if p.is_dir() and RECEIPT_ID.fullmatch(p.name)),
                             key=lambda p: p.name, reverse=True)
    except OSError:
        directories = []
    records, scanned = [], 0
    for directory in directories:
        if scanned >= 2500 or len(records) >= limit:
            break
        scanned += 1
        try:
            data = json.loads((directory / "receipt.json").read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("workspace"), str):
                continue
            if workspace_id and data.get("workspace", "").casefold() != workspace_id.casefold():
                continue
            integrity = _receipt_integrity(directory, data, (directory / "events.jsonl").read_bytes())
            records.append({
                "integrity": integrity,
                "execution_id": directory.name,
                "workspace": data.get("workspace", ""),
                "completed_at": data.get("completed_at"),
                "argv": data.get("argv", []),
                "exit_code": data.get("exit_code"),
                "overall_evidence": data.get("overall_evidence") if integrity == "HASH_MATCH" else "UNVERIFIED",
                "receipt_sha256": data.get("receipt_sha256"),
                "execution_evidence_sha256": data.get("execution_evidence_sha256"),
                "changed": data.get("workspace_changed_by_command", False),
            })
        except (OSError, ValueError, TypeError):
            continue
    return {"ok": True, "records": records, "scanned": scanned,
            "scan_limit": 2500, "limited": scanned >= 2500,
            "observed_at": utc_now(), "source": "state/executions/*/receipt.json"}


async def history(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    rid = request.query_params.get("root", "")
    if rid and rid not in ("__all__", "__birdeye__"):
        path, item = resolve_root(rid)
        if item is None:
            return failure("unknown workspace root")
        selected = item["id"]
    else:
        selected = ""
    result = await asyncio.to_thread(recent_receipts, selected, 25)
    result["selected_workspace"] = selected
    return response(result)


async def receipt(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    execution_id = request.query_params.get("id", "")
    if not RECEIPT_ID.fullmatch(execution_id):
        return failure("invalid execution ID")
    folder = STATE / "executions" / execution_id
    try:
        saved = json.loads((folder / "receipt.json").read_text(encoding="utf-8"))
        raw_events = (folder / "events.jsonl").read_bytes()
        integrity = _receipt_integrity(folder, saved, raw_events)
        if integrity == "MISMATCH":
            return failure("Receipt or event history failed integrity checks", 409)
        events = [
            json.loads(line) for line in raw_events.decode("utf-8").splitlines()
            if line.strip()
        ]
    except (FileNotFoundError, OSError, ValueError):
        return failure("execution receipt not found", 404)
    return response({"ok": True, "integrity": integrity, "receipt": saved, "events": events[:80],
                     "events_truncated": len(events) > 80,
                     "source": str(folder), "observed_at": utc_now()})


async def storage(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    config = await asyncio.to_thread(read_config)
    root = next((r for r in config.get("roots", []) if r.get("class") == "memory"), {})
    from source.adapters.machine_ssh_target import resolve_machine_identity
    from source.indexing.eye import classify_memory_source
    sources = []
    for r in root.get("sources", []):
        raw_machine = r.get("machine")
        identity = resolve_machine_identity(raw_machine, config=config)
        res_status = identity["status"]
        exists = bool(r.get("path")) and _configured_path(r["path"]).exists() if res_status == "local" else False
        sources.append({
            "id": r.get("id"),
            "path": r.get("path"),
            "machine": raw_machine,
            "source_class": r.get("source_class"),
            "source_category": classify_memory_source(r),
            "resolution_status": res_status,
            "remote_target_configured": res_status == "remote",
            "exists": exists,
        })
    stores = [
        ("EYES workspace data", ROOT / "eye_Databa" / "eye_workspace_data_01.db", "Canonical indexed file metadata"),
        ("Workspace search projection", ROOT / "eye_Databa" / "eye_workspace_query_01.db", "Rebuildable query projection"),
        ("Skills search projection", ROOT / "eye_Databa" / "eye_skills_query_01.db", "Indexed skill metadata"),
        ("Legacy workspace DB", STATE / "workspace.db", "Compatibility query source; not retired"),
        ("Shared vector index", STATE / "vectors" / "semantic.db", "Semantic retrieval"),
        ("Memory canonical store", bird._active_memory_root() / "memory.db" if bird._active_memory_root() else None, "Historical canonical messages"),
        ("Memory derived store", bird._active_memory_root() / "derived.db" if bird._active_memory_root() else None, "Derived memory information"),
        ("Execution journal", STATE / "workspace_journal.jsonl", "Summarized command history"),
        ("Execution receipts", STATE / "executions", "Per-execution events and receipts"),
        ("Browser command store", STATE / "browser-commands.sqlite3", "Durable browser commands"),
        ("Loop registry", STATE / "loops.json", "Conversation routing state"),
    ]
    data = []
    for name, path, role in stores:
        if path is None:
            data.append({"name": name, "path": "", "role": role, "exists": False,
                         "status": "UNCONFIGURED", "bytes": None})
            continue
        try:
            present = path.exists()
            data.append({"name": name, "path": str(path), "role": role,
                         "exists": present, "bytes": path.stat().st_size if present and path.is_file() else None})
        except OSError:
            data.append({"name": name, "path": str(path), "role": role, "exists": False, "bytes": None})
    return response({"ok": True, "stores": data, "sources": sources, "observed_at": utc_now()})


async def config(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    if request.method == "GET":
        raw = await asyncio.to_thread((ROOT / "config" / "config.json").read_bytes)
        data = json.loads(raw)
        return response({
            "ok": True, "revision": root_revision(raw), "host": socket.gethostname(), "observed_at": utc_now(),
            "machines": [{"id": m.get("id"), "hostname": m.get("hostname"), "os": m.get("os")}
                         for m in data.get("machines", []) if isinstance(m, dict) and m.get("id")],
            "roots": [{"id": r["id"], "path": r["path"], "class": r.get("class"),
                       "permission": r.get("permission", "read_only"),
                       "allow_external_paths": bool(r.get("allow_external_paths", False)),
                       "machine": r.get("machine"),
                       "enabled": r.get("enabled", True), "index": r.get("index", True),
                       "hash": r.get("hash"), "git": r.get("git", False), "exclusions": r.get("exclusions", [])}
                      for r in data.get("roots", [])],
        })
    if not same_origin(request):
        return failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return failure("invalid JSON")
    if isinstance(payload, dict) and set(payload) == {"id", "patch", "revision"} and isinstance(payload["id"], str):
        result = await asyncio.to_thread(update_root, payload)
        return response(result, 200 if result["ok"] else 409 if result.get("conflict") else 400)
    if not isinstance(payload, dict) or set(payload) != {"id", "enabled"} or not isinstance(payload["id"], str) or type(payload["enabled"]) is not bool:
        return failure("expected root id and boolean enabled")
    def apply():
        path = ROOT / "config" / "config.json"
        original = path.read_bytes()
        data = json.loads(original)
        matches = [r for r in data.get("roots", []) if r.get("id") == payload["id"]]
        if len(matches) != 1:
            return {"ok": False, "error": "unknown or ambiguous root"}
        if matches[0].get("enabled", True) == payload["enabled"]:
            return {"ok": True, "changed": False, "id": payload["id"],
                    "enabled": payload["enabled"]}
        matches[0]["enabled"] = payload["enabled"]
        updated = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        if path.read_bytes() != original:
            return {"ok": False, "error": "config changed concurrently"}
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".birdeye-config-", suffix=".tmp", delete=False) as f:
            tmp = Path(f.name)
            f.write(updated)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        actual = next(r for r in read_config()["roots"] if r["id"] == payload["id"])["enabled"]
        if actual != payload["enabled"]:
            return {"ok": False, "error": "saved config verification failed"}
        event = {"timestamp": utc_now(), "source": "control-center-config",
                 "target": "config.json", "root_id": payload["id"],
                 "enabled_before": not payload["enabled"], "enabled_after": actual,
                 "sha256_before": hashlib.sha256(original).hexdigest(),
                 "sha256_after": hashlib.sha256(path.read_bytes()).hexdigest()}
        audit_error = None
        try:
            from source.adapters.machine_ssh_target import validate_persistent_storage_path
            validated_state = validate_persistent_storage_path(STATE, config_path=ROOT / "config" / "config.json")
            validated_state.mkdir(parents=True, exist_ok=True)
            audit_path = validated_state / "config_changes.jsonl"
            with audit_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, sort_keys=True) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        except (OSError, PermissionError) as exc:
            audit_error = type(exc).__name__
        live_refresh = _maybe_refresh_live_runtime(root_ids={str(payload["id"])})
        return {"ok": True, "changed": True, "id": payload["id"], "enabled": actual,
                **_refresh_flags(live_refresh),
                "evidence": event,
                "audit_saved": audit_error is None, "audit_error": audit_error}
    result = await asyncio.to_thread(apply)
    return response(result, 200 if result["ok"] else 409)

EDITABLE_ROOT_FIELDS = {"path", "enabled", "index", "git", "exclusions", "machine", "permission", "allow_external_paths"}
_CONFIG_WRITE_LOCK = __import__("threading").Lock()
_MACHINE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def _refresh_flags(live_refresh: dict | None) -> dict:
    refreshed = bool(live_refresh and live_refresh.get("ok"))
    out = {"restart_required": not refreshed, "live_refreshed": refreshed}
    if live_refresh and not refreshed and live_refresh.get("error"):
        out["live_refresh_error"] = live_refresh["error"]
    return out


def _maybe_refresh_live_runtime(
    root_ids: set[str] | None = None,
    source_ids: set[str] | None = None,
    *,
    reconcile_indexes: bool = True,
) -> dict | None:
    if ROOT.resolve() != bird.BIRDEYE_DIR.resolve():
        return None
    try:
        return bird.refresh_live_runtime(
            root_ids=root_ids,
            source_ids=source_ids,
            reconcile_indexes=reconcile_indexes,
        )
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _sync_eyes_from_config(data: dict) -> list[str]:
    updates = _eyes_config_updates(data)
    updated_files: list[str] = []
    for path, content in updates.items():
        if not path.exists() or path.read_bytes() != content:
            _atomic_write_bytes(path, content)
            updated_files.append(path.name)
    # Persistence and live reconciliation are separate; the mutation owner supplies scope.
    return updated_files


def root_revision(raw):
    return hashlib.sha256(raw).hexdigest()


def _backup_file(path: Path, label: str) -> str | None:
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        backups = STATE / "config_backups"
        backups.mkdir(parents=True, exist_ok=True)
        revision = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        target = backups / (
            datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            + f"-{revision[:6]}_{label}.json"
        )
        target.write_bytes(path.read_bytes())
        return str(target)
    except OSError:
        return None


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent,
        prefix=f".{path.name}-",
        suffix=".tmp",
        delete=False,
    ) as handle:
        temp = Path(handle.name)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _eyes_config_updates(data: dict) -> dict[Path, bytes]:
    roots = data.get("roots", [])
    if not isinstance(roots, list):
        raise ValueError("config.json roots must be an array")
    by_id = {root.get("id"): root for root in roots if isinstance(root, dict)}
    updates: dict[Path, bytes] = {}
    workspace_path = ROOT / "config" / "eye_workspace.json"
    if workspace_path.is_file():
        workspace_data = json.loads(workspace_path.read_text(encoding="utf-8-sig"))
        workspace_data["roots"] = [
            root for root in roots
            if isinstance(root, dict) and root.get("id") not in {"memory", "skills"}
        ]
        updates[workspace_path] = (
            json.dumps(workspace_data, indent=2, ensure_ascii=False) + "\n"
        ).encode("utf-8")
    for root_id, filename in (("memory", "eye_memory.json"), ("skills", "eye_skills.json")):
        path = ROOT / "config" / filename
        if not path.is_file():
            continue
        root = by_id.get(root_id)
        domain_data = json.loads(path.read_text(encoding="utf-8-sig"))
        domain_data["root"] = root
        updates[path] = (
            json.dumps(domain_data, indent=2, ensure_ascii=False) + "\n"
        ).encode("utf-8")
    return updates


def _persist_config_and_eyes(original: bytes, data: dict) -> tuple[bytes | None, str | None]:
    config_path = ROOT / "config" / "config.json"
    if config_path.read_bytes() != original:
        return None, "Configuration changed. Reload before saving."
    try:
        updates = _eyes_config_updates(data)
    except (OSError, ValueError, TypeError) as exc:
        return None, "Could not prepare active EYES configuration: " + str(exc)
    updated = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    targets = {
        path: content for path, content in updates.items()
        if path.read_bytes() != content
    }
    if config_path.read_bytes() != updated:
        targets[config_path] = updated
    if not targets:
        return original, None
    originals = {path: path.read_bytes() for path in targets}
    written: list[Path] = []
    try:
        for path, content in targets.items():
            _atomic_write_bytes(path, content)
            written.append(path)
    except OSError as exc:
        rollback_errors = []
        for path in reversed(written):
            try:
                _atomic_write_bytes(path, originals[path])
            except OSError as rollback_error:
                rollback_errors.append(f"{path}: {rollback_error}")
        detail = "Could not save configuration and active EYES roots: " + str(exc)
        if rollback_errors:
            detail += "; rollback also failed for " + "; ".join(rollback_errors)
        return None, detail
    return config_path.read_bytes(), None


def update_root(payload):
    with _CONFIG_WRITE_LOCK:
        path = ROOT / "config" / "config.json"
        original = path.read_bytes()
        revision = root_revision(original)
        if payload.get("revision") != revision:
            return {"ok": False, "error": "Configuration changed. Reload before saving.", "conflict": True}
        patch = payload.get("patch")
        if not isinstance(patch, dict) or not patch or set(patch) - EDITABLE_ROOT_FIELDS:
            return {"ok": False, "error": "Unsupported root settings"}
        data = json.loads(original)
        matches = [r for r in data.get("roots", []) if r.get("id") == payload.get("id")]
        if len(matches) != 1:
            return {"ok": False, "error": "Unknown or ambiguous root"}
        patch = dict(patch)
        for key, value in patch.items():
            if key in {"enabled", "index", "git"} and type(value) is not bool:
                return {"ok": False, "error": key + " must be boolean"}
            if key == "path" and value != matches[0].get("path"):
                resolved = _valid_registry_path(value, "directory")
                if not resolved:
                    return {"ok": False, "error": "Choose an existing absolute directory on this host"}
                patch[key] = resolved
            if key == "exclusions" and (not isinstance(value, list) or len(value) > 100 or any(not isinstance(v, str) or not v.strip() or len(v) > 200 for v in value)):
                return {"ok": False, "error": "Exclusions must be up to 100 nonempty patterns"}
            if key == "machine":
                if value in (None, ""):
                    patch[key] = None
                elif not isinstance(value, str) or not _MACHINE_NAME.fullmatch(value.strip()):
                    return {"ok": False, "error": "Invalid machine owner name"}
                else:
                    patch[key] = value.strip()
            if key == "permission":
                if matches[0].get("class") != "workspace":
                    return {"ok": False, "error": "permission only applies to workspace roots"}
                if value not in ("read_only", "write_allowed"):
                    return {"ok": False, "error": "permission must be read_only or write_allowed"}
            if key == "allow_external_paths":
                if matches[0].get("class") != "workspace":
                    return {"ok": False, "error": "allow_external_paths only applies to workspace roots"}
                if type(value) is not bool:
                    return {"ok": False, "error": "allow_external_paths must be boolean"}
        before = {key: matches[0].get(key) for key in patch}
        matches[0].update(patch)
        if before == patch:
            return {"ok": True, "changed": False, "revision": revision, "root": matches[0]}
        _backup_file(path, "config.json")
        saved, save_error = _persist_config_and_eyes(original, data)
        if save_error:
            conflict = save_error.startswith("Configuration changed.")
            return {"ok": False, "error": save_error, "conflict": conflict}
        if saved is None:
            return {"ok": False, "error": "Configuration was not saved"}
        actual = next(r for r in json.loads(saved)["roots"] if r["id"] == payload["id"])
        verified = all(actual.get(k) == v for k, v in patch.items())
        event = {"timestamp": utc_now(), "host": socket.gethostname(), "source": "control-center-config",
                 "target": str(path), "root_id": payload["id"], "before": before, "after": patch,
                 "sha256_before": revision, "sha256_after": root_revision(saved), "effect_verified": verified}
        try:
            with (STATE / "config_changes.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, sort_keys=True) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            audited = True
        except OSError:
            audited = False
        index_affecting = bool(set(patch) & {"path", "enabled", "index", "exclusions"})
        live_refresh = _maybe_refresh_live_runtime(
            root_ids={str(payload["id"])} if index_affecting else None,
            reconcile_indexes=index_affecting,
        )
        return {"ok": verified, "changed": True, "revision": root_revision(saved), "root": actual,
                **_refresh_flags(live_refresh),
                "audit_saved": audited, "evidence": event}


# Git history is a read-only source view; the workspace's own Git repository is authoritative.
# No fetch, checkout, reset, source modifications or global policy interpretation.
import subprocess

_GIT_SHA = re.compile(r"^[a-fA-F0-9]{40}$")
_GIT_MAX_COMMITS = 48


def _git_read(repo: Path, *argv: str, timeout: float = 8.0) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo), *argv],
        shell=False, text=True, encoding="utf-8", errors="replace",
        capture_output=True, timeout=timeout, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode != 0:
        raise RuntimeError((completed.stderr or "Git query unavailable").strip()[:250])
    return completed.stdout


def git_history_for_root(root_id: str) -> dict:
    path, item = resolve_root(root_id)
    if item is None:
        return {"ok": False, "error": "unknown configured root"}
    if not path.is_dir():
        return {"ok": True, "is_repository": False, "root": root_id,
                "path": str(path), "commits": [], "reason": "Directory unavailable on this machine",
                "observed_at": utc_now()}
    try:
        repo_path = _git_read(path, "rev-parse", "--show-toplevel", timeout=4).strip()
        head = _git_read(path, "rev-parse", "HEAD", timeout=4).strip()
        branch = _git_read(path, "branch", "--show-current", timeout=4).strip()
    except (RuntimeError, subprocess.TimeoutExpired, OSError):
        return {"ok": True, "is_repository": False, "root": root_id,
                "path": str(path), "commits": [],
                "reason": "No readable Git repository at the selected workspace",
                "observed_at": utc_now()}
    try:
        raw = _git_read(path, "log", "--all", "--topo-order",
                        "--decorate=short", "--max-count=" + str(_GIT_MAX_COMMITS),
                        "--pretty=format:%H%x1f%P%x1f%h%x1f%an%x1f%aI%x1f%s%x1f%D%x1e",
                        timeout=10)
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        return {"ok": False, "error": "Git history unavailable: " + str(exc)[:170]}
    commits = []
    for entry in raw.split("\x1e"):
        parts = entry.strip("\r\n ").split("\x1f", 6)
        if len(parts) != 7:
            continue
        sha, parents, short_sha, author, authored, title, refs = parts
        if not _GIT_SHA.fullmatch(sha):
            continue
        commits.append({
            "sha": sha, "short": short_sha,
            "parents": [p for p in parents.split() if _GIT_SHA.fullmatch(p)],
            "author": author, "date": authored, "subject": title,
            "refs": [r.strip() for r in refs.split(",") if r.strip()],
            "is_head": sha.lower() == head.lower(),
        })
    return {"ok": True, "is_repository": True, "root": root_id,
            "path": str(path), "repo_root": repo_path, "branch": branch or "(detached HEAD)",
            "head": head, "commits": commits, "worktree": git_worktree_status(path),
            "range": "all available local references",
            "limit": _GIT_MAX_COMMITS, "observed_at": utc_now()}


async def git_history(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    root_id = request.query_params.get("root", "__birdeye__")
    data = await asyncio.to_thread(git_history_for_root, root_id)
    return response(data, 200 if data["ok"] else 404)


def git_commit_for_root(root_id: str, sha: str) -> dict:
    if not _GIT_SHA.fullmatch(sha or ""):
        return {"ok": False, "error": "expected 40-character Git commit ID"}
    path, item = resolve_root(root_id)
    if item is None or not path.is_dir():
        return {"ok": False, "error": "unknown or inaccessible workspace"}
    try:
        commit_type = _git_read(path, "cat-file", "-t", sha, timeout=5).strip()
        if commit_type != "commit":
            return {"ok": False, "error": "requested object is not a Git commit"}
        output = _git_read(path, "show", "--no-renames", "--no-ext-diff",
                           "--format=", "--numstat", "--max-count=1", sha, timeout=12)
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        return {"ok": False, "error": "Git commit cannot be inspected: " + str(exc)[:150]}
    files = []
    for raw in output.splitlines():
        if len(files) >= 75:
            break
        parts = raw.split("\t", 2)
        if len(parts) != 3:
            continue
        added, deleted, file_path = parts
        files.append({
            "path": file_path[:320], "added": int(added) if added.isdecimal() else None,
            "deleted": int(deleted) if deleted.isdecimal() else None,
        })
    return {"ok": True, "root": root_id, "sha": sha,
            "files": files, "truncated": len(output.splitlines()) > 75,
            "observed_at": utc_now(), "source": "local Git commit tree"}


async def git_commit(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    root_id = request.query_params.get("root", "__birdeye__")
    sha = request.query_params.get("commit", "")
    result = await asyncio.to_thread(git_commit_for_root, root_id, sha)
    return response(result, 200 if result["ok"] else 400)

# Git status and remote work are observational. Local Git is the source of working
# tree truth; open issues/PRs are separate remote GitHub truth.
_GITHUB_OWNER_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_GITHUB_ISSUE_LIMIT = 100


def git_worktree_status(repo: Path) -> dict:
    try:
        text = _git_read(repo, "status", "--porcelain=v1", "--untracked-files=normal", timeout=8)
    except (RuntimeError, subprocess.TimeoutExpired, OSError):
        return {"available": False, "reason": "Git worktree status cannot be read"}
    status = {"available": True, "staged": 0, "unstaged": 0, "untracked": 0,
              "conflicted": 0, "dirty": False, "files": [], "file_list_limited": False,
              "ahead": None, "behind": None, "upstream": None}
    for line in text.splitlines():
        if len(line) < 4:
            continue
        flags = line[:2]
        if flags == "??":
            status["untracked"] += 1
        elif "U" in flags or flags in ("AA", "DD"):
            status["conflicted"] += 1
        else:
            if flags[0] != " ":
                status["staged"] += 1
            if flags[1] != " ":
                status["unstaged"] += 1
        if len(status["files"]) < 20:
            status["files"].append({"status": flags, "path": line[3:][:280]})
        else:
            status["file_list_limited"] = True
    status["dirty"] = any(status[k] for k in ("staged", "unstaged", "untracked", "conflicted"))
    try:
        upstream = _git_read(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name",
                             "@{upstream}", timeout=4).strip()
        counts = _git_read(repo, "rev-list", "--left-right", "--count",
                            "HEAD...@{upstream}", timeout=6).strip().split()
        if len(counts) == 2:
            status.update({"upstream": upstream, "ahead": int(counts[0]),
                           "behind": int(counts[1])})
    except (RuntimeError, subprocess.TimeoutExpired, OSError, ValueError):
        pass  # No upstream (or unable to compare) must not be reported as 0/0.
    return status


def github_repository_for_root(root_id: str) -> dict:
    path, info = resolve_root(root_id)
    if info is None:
        return {"ok": False, "reason": "Unknown configured workspace root"}
    if not path.is_dir():
        return {"ok": False, "reason": "Workspace directory is unavailable"}
    try:
        remote = _git_read(path, "remote", "get-url", "origin", timeout=5).strip()
    except (RuntimeError, subprocess.TimeoutExpired, OSError):
        return {"ok": False, "reason": "No readable origin remote for this workspace"}
    # Only explicitly recognized GitHub remote formats are used for API routing.
    prefix = None
    for candidate in ("https://github.com/", "git@github.com:",
                      "ssh://git@github.com/"):
        if remote.startswith(candidate):
            prefix = candidate
            break
    if prefix is None:
        return {"ok": False, "reason": "Origin is not a supported GitHub remote"}
    name = remote[len(prefix):]
    if name.endswith(".git"):
        name = name[:-4]
    parts = name.split("/")
    if len(parts) != 2 or not _GITHUB_OWNER_RE.fullmatch(parts[0]) or not _GITHUB_REPO_RE.fullmatch(parts[1]) or parts[1] in (".", ".."):
        return {"ok": False, "reason": "GitHub repository identity could not be validated"}
    return {"ok": True, "repository": parts[0] + "/" + parts[1],
            "url": "https://github.com/" + parts[0] + "/" + parts[1]}


def _github_get(repo: str, kind: str) -> list:
    # gh uses local credentials, no token is passed through the UI or returned.
    endpoint = "repos/" + repo + "/" + kind + "?state=open&per_page=" + str(_GITHUB_ISSUE_LIMIT)
    result = subprocess.run(["gh", "api", "-X", "GET", endpoint],
                            shell=False, capture_output=True, text=True, timeout=16,
                            encoding="utf-8", errors="replace", check=False,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError("GitHub API not available (authorization, connectivity, or repository access)")
    payload = json.loads(result.stdout)
    if not isinstance(payload, list):
        raise ValueError("Unexpected GitHub API response shape")
    return payload


def github_work_for_root(root_id: str) -> dict:
    remote = github_repository_for_root(root_id)
    base = {"ok": True, "available": False, "repository": remote.get("repository"),
            "repository_url": remote.get("url"), "root": root_id,
            "observed_at": utc_now(), "source": "GitHub via configured origin remote",
            "issues": [], "pull_requests": [],
            "issues_status": "unavailable", "pull_requests_status": "unavailable",
            "issues_limited": False, "pull_requests_limited": False}
    if not remote["ok"]:
        base["reason"] = remote["reason"]
        return base
    for kind, field, flag, status_key in (
            ("issues", "issues", "issues_limited", "issues_status"),
            ("pulls", "pull_requests", "pull_requests_limited", "pull_requests_status")):
        try:
            fetched = _github_get(remote["repository"], kind)
        except (FileNotFoundError, RuntimeError, subprocess.TimeoutExpired,
                OSError, ValueError, json.JSONDecodeError):
            base[status_key] = "unavailable"
            continue
        records = []
        for item in fetched:
            if not isinstance(item, dict) or (kind == "issues" and "pull_request" in item):
                continue
            number = item.get("number")
            if not isinstance(number, int):
                continue
            records.append({
                "number": number, "title": str(item.get("title") or "")[:300],
                "url": remote["url"] + ("/issues/" if kind == "issues" else "/pull/") + str(number),
                "updated_at": item.get("updated_at"),
                "labels": [str(label.get("name"))[:65] for label in item.get("labels", [])
                           if isinstance(label, dict) and label.get("name")][:8],
                "draft": bool(item.get("draft", False)) if kind == "pulls" else None,
                "head": str((item.get("head") or {}).get("ref") or "")[:120]
                        if kind == "pulls" else None,
                "base": str((item.get("base") or {}).get("ref") or "")[:120]
                        if kind == "pulls" else None,
            })
        base[field] = records
        base[flag] = len(fetched) >= _GITHUB_ISSUE_LIMIT
        base[status_key] = "live"
    base["available"] = base["issues_status"] == "live" and base["pull_requests_status"] == "live"
    if not base["available"]:
        base["reason"] = "At least one GitHub API query is unavailable. Unavailable is not zero."
    return base


async def github_work(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    root_id = request.query_params.get("root", "__birdeye__")
    if resolve_root(root_id)[1] is None:
        return failure("unknown configured root", 404)
    return response(await asyncio.to_thread(github_work_for_root, root_id))

REGISTRY_ID = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")


def _valid_registry_path(value, mode="either"):
    if not isinstance(value, str) or not value.strip() or len(value) > 2048:
        return None
    candidate = Path(value.strip())
    if not candidate.is_absolute():
        return None
    try:
        path = candidate.resolve(strict=True)
    except (OSError, ValueError, RuntimeError):
        return None
    if mode == "directory" and not path.is_dir():
        return None
    if mode == "file" and not path.is_file():
        return None
    if mode == "either" and not (path.is_dir() or path.is_file()):
        return None
    return str(path)


def _save_registry_change(raw: bytes, data: dict, change: dict) -> dict:
    path = ROOT / "config" / "config.json"
    fresh, save_error = _persist_config_and_eyes(raw, data)
    if save_error:
        return {
            "ok": False,
            "error": save_error,
            "conflict": save_error.startswith("Configuration changed."),
        }
    if fresh is None:
        return {"ok": False, "error": "Configuration was not saved"}
    verified = path.read_bytes() == fresh
    event = {
        "timestamp": utc_now(), "source": "control-center-registry",
        "action": change["action"], "id": change["id"],
        "root_ids": list(change.get("root_ids", [])),
        "source_ids": list(change.get("source_ids", [])),
        "reconcile_indexes": change.get("reconcile_indexes", True),
        "sha256_before": root_revision(raw), "sha256_after": root_revision(fresh),
        "effect_verified": verified,
    }
    audit_saved = False
    try:
        with (STATE / "config_changes.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        audit_saved = True
    except OSError:
        pass
    root_ids = set(str(value) for value in change.get("root_ids", [])) if "root_ids" in change else None
    source_ids = set(str(value) for value in change.get("source_ids", [])) if "source_ids" in change else None
    live_refresh = _maybe_refresh_live_runtime(
        root_ids=root_ids,
        source_ids=source_ids,
        reconcile_indexes=change.get("reconcile_indexes", True),
    )
    return {"ok": verified, "changed": True, "revision": root_revision(fresh),
            **_refresh_flags(live_refresh),
            "audit_saved": audit_saved, "evidence": event}


def update_registry(payload: dict) -> dict:
    with _CONFIG_WRITE_LOCK:
        original = (ROOT / "config" / "config.json").read_bytes()
        if payload.get("revision") != root_revision(original):
            return {"ok": False, "error": "Configuration changed. Reload before saving.", "conflict": True}
        data = json.loads(original)
        action = payload.get("action")
        rid = payload.get("id")
        if not isinstance(rid, str) or not REGISTRY_ID.fullmatch(rid):
            return {"ok": False, "error": "ID must be 2–64 lowercase letters, numbers, hyphens or underscores"}
        roots = data.setdefault("roots", [])
        refresh_scope = {"action": action, "id": rid}
        if action == "add_root":
            if any(r.get("id") == rid for r in roots) or rid == "birdeye":
                return {"ok": False, "error": "Root ID already registered"}
            path = _valid_registry_path(payload.get("path"), "directory")
            if not path:
                return {"ok": False, "error": "Enter any existing absolute directory on this machine"}
            if any(_configured_path(r.get("path", "")) == Path(path) for r in roots):
                return {"ok": False, "error": "Directory is already registered"}
            cls = payload.get("class")
            if cls not in ("workspace", "reference", "knowledge", "memory", "data"):
                return {"ok": False, "error": "Unsupported root category"}
            if (rid == "memory") != (cls == "memory"):
                return {"ok": False, "error": "The memory root must use ID 'memory'"}
            if rid == "skills" and cls != "knowledge":
                return {"ok": False, "error": "The skills root must use category 'knowledge'"}
            idx = payload.get("index", True)
            if not isinstance(idx, bool):
                return {"ok": False, "error": "index must be boolean"}
            git_flag = payload.get("git", cls == "workspace")
            if not isinstance(git_flag, bool):
                return {"ok": False, "error": "git must be boolean"}
            root = {"id": rid, "path": path, "class": cls, "enabled": True,
                    "index": idx, "hash": "sha256", "git": git_flag}
            if "machine" in payload and payload.get("machine") is not None:
                raw_machine = payload.get("machine")
                if not isinstance(raw_machine, str) or not _MACHINE_NAME.fullmatch(raw_machine.strip()):
                    return {"ok": False, "error": "Invalid machine owner name"}
                root["machine"] = raw_machine.strip()
            if cls == "workspace":
                permission = payload.get("permission", "read_only")
                if permission not in ("read_only", "write_allowed"):
                    return {"ok": False, "error": "Invalid workspace permission"}
                root["permission"] = permission
            if cls == "memory":
                root.update({"source_class": "historical-memory", "authority": "historical"})
            roots.append(root)
            refresh_scope["root_ids"] = [rid]
        elif action == "remove_root":
            matches = [r for r in roots if r.get("id") == rid]
            if len(matches) != 1:
                return {"ok": False, "error": "Root not found"}
            if matches[0].get("sources"):
                return {"ok": False, "error": "Remove registered sources before removing root"}
            roots.remove(matches[0])
            refresh_scope["root_ids"] = [rid]
        elif action in ("add_source", "remove_source"):
            parent = payload.get("root_id")
            root = next((r for r in roots if r.get("id") == parent), None)
            if root is None or root.get("class") not in ("memory", "knowledge", "data"):
                return {"ok": False, "error": "Select an existing memory, knowledge or data root"}
            refresh_scope["root_ids"] = [str(parent)]
            refresh_scope["source_ids"] = [rid]
            sources = root.setdefault("sources", [])
            if action == "add_source":
                if any(x.get("id") == rid for x in sources):
                    return {"ok": False, "error": "Source ID already registered"}
                raw_machine = payload.get("machine")
                raw_path = str(payload.get("path") or "").strip()
                if raw_machine is not None:
                    if not isinstance(raw_machine, str) or not _MACHINE_NAME.fullmatch(raw_machine.strip()):
                        return {"ok": False, "error": "Invalid machine owner name"}
                    raw_machine = raw_machine.strip()
                from source.adapters.machine_ssh_target import resolve_machine_identity
                identity = resolve_machine_identity(raw_machine, config=data)
                if identity["status"] == "unresolved":
                    return {"ok": False, "error": identity.get("message") or "Unregistered machine identity"}
                if identity["status"] == "remote":
                    win_abs = bool(len(raw_path) >= 3 and raw_path[1:3] == ":\\")
                    posix_abs = raw_path.startswith("/")
                    if not raw_path or len(raw_path) > 2048 or (not win_abs and not posix_abs):
                        return {"ok": False, "error": "Enter an absolute file or directory path on the target machine"}
                    if any(
                        str(x.get("path", "")).casefold() == raw_path.casefold()
                        and str(x.get("machine") or "").strip().casefold() == raw_machine.casefold()
                        for x in sources
                    ):
                        return {"ok": False, "error": "Source path already registered"}
                    entry = {
                        "id": rid, "path": raw_path, "machine": raw_machine,
                        "source_category": "custom-user", "source_class": "user-path",
                    }
                    if isinstance(payload.get("agent"), str) and payload["agent"].strip():
                        entry["agent"] = payload["agent"].strip().lower()
                    sources.append(entry)
                else:
                    path = _valid_registry_path(raw_path)
                    if not path:
                        return {"ok": False, "error": "Enter an existing file or directory path on this machine"}
                    if any(
                        resolve_machine_identity(x.get("machine"), config=data)["status"] == "local"
                        and Path(x.get("path", "")).resolve() == Path(path)
                        for x in sources
                    ):
                        return {"ok": False, "error": "Source path already registered"}
                    entry = {"id": rid, "path": path, "source_category": "custom-user", "source_class": "user-path"}
                    if raw_machine:
                        entry["machine"] = raw_machine
                    sources.append(entry)
            else:
                source = next((x for x in sources if x.get("id") == rid), None)
                if source is None:
                    return {"ok": False, "error": "Source not found"}
                sources.remove(source)
        elif action in ("add_connection", "remove_connection"):
            refresh_scope["reconcile_indexes"] = False
            targets = data.setdefault("ssh_targets", [])
            if action == "add_connection":
                if any(t.get("id") == rid for t in targets):
                    return {"ok": False, "error": "Connection ID already registered"}
                host, user = payload.get("host"), payload.get("user")
                expected_hostname = payload.get("expected_hostname")
                if not isinstance(expected_hostname, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", expected_hostname):
                    return {"ok": False, "error": "Provide the exact expected SSH machine hostname for identity verification"}
                port = payload.get("port", 22)
                identity = _valid_registry_path(payload.get("identity_file"), "file")
                if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}", host):
                    return {"ok": False, "error": "Invalid SSH host or IP"}
                if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", user):
                    return {"ok": False, "error": "Invalid SSH username"}
                if type(port) is not int or not 1 <= port <= 65535:
                    return {"ok": False, "error": "SSH port must be between 1 and 65535"}
                if not identity:
                    return {"ok": False, "error": "Select an existing SSH identity file on this machine"}
                directory = payload.get("workspace")
                if not isinstance(directory, str) or not directory.strip() or len(directory) > 2048 or not PureWindowsPath(directory).is_absolute():
                    return {"ok": False, "error": "Provide an absolute workspace path on the remote Windows machine"}
                birdeye_root = payload.get("birdeye_root") or directory
                if not isinstance(birdeye_root, str) or not birdeye_root.strip() or len(birdeye_root) > 2048 or not PureWindowsPath(birdeye_root).is_absolute():
                    return {"ok": False, "error": "Provide an absolute BirdEye root path on the remote Windows machine"}
                target_entry = {"id": rid, "host": host, "port": port, "user": user,
                                "expected_hostname": expected_hostname,
                                "identity_file": identity, "default_workspace": directory,
                                "birdeye_root": birdeye_root, "transport": "lan-ssh"}
                if isinstance(payload.get("default_workspace_id"), str) and payload["default_workspace_id"].strip():
                    target_entry["default_workspace_id"] = payload["default_workspace_id"].strip()
                targets.append(target_entry)
            else:
                target = next((x for x in targets if x.get("id") == rid), None)
                if target is None:
                    return {"ok": False, "error": "Connection not found"}
                targets.remove(target)
        elif action == "update_connection":
            targets = data.setdefault("ssh_targets", [])
            target = next((x for x in targets if x.get("id") == rid), None)
            if target is None:
                return {"ok": False, "error": "Connection not found"}
            host = payload.get("host", target.get("host"))
            user = payload.get("user", target.get("user"))
            port = payload.get("port", target.get("port", 22))
            expected_hostname = payload.get("expected_hostname", target.get("expected_hostname"))
            raw_identity = payload.get("identity_file")
            identity = _valid_registry_path(raw_identity, "file") if isinstance(raw_identity, str) and raw_identity.strip() else target.get("identity_file")
            if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,253}", host):
                return {"ok": False, "error": "Enter a valid hostname or IP address"}
            if not isinstance(expected_hostname, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", expected_hostname.strip()):
                return {"ok": False, "error": "Enter expected_hostname to verify the remote machine identity"}
            if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", user):
                return {"ok": False, "error": "Invalid SSH username"}
            if type(port) is not int or not 1 <= port <= 65535:
                return {"ok": False, "error": "SSH port must be between 1 and 65535"}
            if not identity:
                return {"ok": False, "error": "Select an existing SSH identity file on this machine"}
            directory = payload.get("workspace", target.get("default_workspace"))
            if not isinstance(directory, str) or not directory.strip() or len(directory) > 2048 or not (PureWindowsPath(directory).is_absolute() or directory.startswith("/")):
                return {"ok": False, "error": "Provide an absolute workspace path on the remote machine"}
            birdeye_root = payload.get("birdeye_root", target.get("birdeye_root") or directory)
            if not isinstance(birdeye_root, str) or not birdeye_root.strip() or len(birdeye_root) > 2048 or not (PureWindowsPath(birdeye_root).is_absolute() or birdeye_root.startswith("/")):
                return {"ok": False, "error": "Provide an absolute BirdEye root path on the remote machine"}
            target.update({"host": host, "port": port, "user": user, "expected_hostname": expected_hostname.strip(),
                           "identity_file": identity, "default_workspace": directory.strip(), "birdeye_root": birdeye_root.strip()})
            if "default_workspace_id" in payload:
                dwid = str(payload.get("default_workspace_id") or "").strip()
                if dwid:
                    target["default_workspace_id"] = dwid
                else:
                    target.pop("default_workspace_id", None)
        else:
            return {"ok": False, "error": "Unsupported registry operation"}
        return _save_registry_change(original, data, refresh_scope)


async def registry(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    if request.method == "GET":
        raw = await asyncio.to_thread((ROOT / "config" / "config.json").read_bytes)
        config_data = json.loads(raw)
        return response({"ok": True, "revision": root_revision(raw),
                         "roots": [{"id": r["id"], "class": r.get("class"),
                                    "permission": r.get("permission", "read_only"),
                                    "machine": r.get("machine"),
                                    "sources": r.get("sources", [])} for r in config_data.get("roots", [])],
                         "connections": [{"id": t.get("id"), "host": t.get("host"),
                                          "port": t.get("port"), "user": t.get("user"),
                                          "expected_hostname": t.get("expected_hostname"),
                                          "workspace": t.get("default_workspace"),
                                          "default_workspace_id": t.get("default_workspace_id"),
                                          "birdeye_root": t.get("birdeye_root"),
                                          "identity_configured": bool(t.get("identity_file"))}
                                         for t in config_data.get("ssh_targets", [])]})
    if not same_origin(request):
        return failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return failure("invalid JSON")
    if not isinstance(payload, dict):
        return failure("expected registry operation")
    result = await asyncio.to_thread(update_registry, payload)
    return response(result, 200 if result["ok"] else 409 if result.get("conflict") else 400)


_UPLOAD_LIMIT = 20 * 1024 * 1024
_UPLOAD_NAME = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f]{1,160}$")


def save_uploaded_file(filename: str, blob: bytes, revision: str) -> dict:
    if not isinstance(filename, str) or not _UPLOAD_NAME.fullmatch(filename) or filename in (".", "..") or filename.rstrip(" .") != filename:
        return {"ok": False, "error": "Choose a file with a safe Windows filename"}
    if not isinstance(blob, bytes) or not blob or len(blob) > _UPLOAD_LIMIT:
        return {"ok": False, "error": "File must contain 1 byte to 20 MB of data"}
    with _CONFIG_WRITE_LOCK:
        cfg = ROOT / "config" / "config.json"
        original = cfg.read_bytes()
        if revision != root_revision(original):
            return {"ok": False, "error": "Configuration changed. Reload before upload.", "conflict": True}
        config_data = json.loads(original)
        folder = ROOT / "user_data"
        if folder.exists() and (not folder.is_dir() or folder.is_symlink()):
            return {"ok": False, "error": "Managed upload directory is not a regular directory"}
        file_path = folder / filename
        if file_path.exists():
            return {"ok": False, "error": "File already exists. Rename the upload to avoid overwriting."}
        roots = config_data.setdefault("roots", [])
        root = next((r for r in roots if r.get("id") == "user-data"), None)
        if root and Path(root.get("path", "")).resolve() != folder.resolve():
            return {"ok": False, "error": "user-data root conflicts with existing directory"}
        folder.mkdir(exist_ok=True)
        fd = None
        try:
            fd = os.open(str(file_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
            with os.fdopen(fd, "wb") as stream:
                fd = None
                stream.write(blob)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            if fd is not None:
                os.close(fd)
            return {"ok": False, "error": "Could not save uploaded file"}
        if not root:
            roots.append({"id": "user-data", "path": str(folder), "class": "data",
                          "enabled": True, "index": True, "hash": "sha256", "git": False})
        result = _save_registry_change(original, config_data, {"action": "upload_file", "id": "user-data", "root_ids": ["user-data"]})
        if not result["ok"]:
            file_path.unlink(missing_ok=True)
            return result
        result["file"] = {"name": filename, "path": str(file_path),
                          "size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
        return result


async def upload_file(request):
    if not allowed(request):
        return failure("local authorization required", 403)
    if not same_origin(request):
        return failure("same-origin browser request required", 403)
    try:
        filename = request.query_params.get("name", "")
        revision = request.headers.get("x-config-revision", "")
        size = int(request.headers.get("content-length", "0"))
        if size < 1 or size > _UPLOAD_LIMIT:
            return failure("File size must be 1 byte to 20 MB", 413)
        body = await request.body()
        if len(body) != size:
            return failure("Upload length mismatch")
    except (ValueError, OSError):
        return failure("Invalid upload")
    result = await asyncio.to_thread(save_uploaded_file, filename, body, revision)
    return response(result, 200 if result["ok"] else 409 if result.get("conflict") else 400)
