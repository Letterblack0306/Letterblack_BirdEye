"""Modular Control Center backend APIs for BirdEye administration.

All endpoints read and write existing authoritative BirdEye configuration and
state files (config.json + synchronized eye_*.json, governance.json,
linear-policy.json, state/access_tunnel.json, state/executions,
state/workspace_journal.jsonl, state/config_changes.jsonl). No duplicate
configuration store or simulated control is introduced.
"""
from __future__ import annotations
import logging

import asyncio
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from starlette.responses import FileResponse

from source.control import control_center_api as api
from source.mcp import mcp_server as bird
from source.core.project_ledger import ProjectLedger

STARTED_MONOTONIC = time.monotonic()
STARTED_AT = api.utc_now()
_PROJECT_LEDGER: ProjectLedger | None = None


def _ledger() -> ProjectLedger:
    if _PROJECT_LEDGER is not None:
        return _PROJECT_LEDGER
    return ProjectLedger(api.STATE)

MODULE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,48}$")
MODULE_SCRIPT_RE = re.compile(r"^[a-zA-Z0-9_.-]+\.js$")
BACKUP_NAME_RE = re.compile(r"^.*\.json$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

_ALLOWED_GOVERNANCE_FIELDS = {
    "allowed_read_paths",
    "forbidden_globs",
    "allowed_commands",
    "blocked_commands",
    "require_clean_base_hash",
    "store_only_verified_repairs",
}


def _modules_dir() -> Path:
    return api.ROOT / "ui" / "control_modules"


def _audit(event: dict[str, Any]) -> bool:
    try:
        api.STATE.mkdir(parents=True, exist_ok=True)
        with (api.STATE / "config_changes.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return True
    except OSError:
        return False


def _client_mcp_config_path() -> Path:
    raw = os.environ.get("BIRDEYE_CLIENT_MCP_CONFIG", "").strip()
    if raw:
        return Path(os.path.expandvars(raw)).expanduser().resolve()
    return (Path.home() / ".gemini" / "config" / "mcp_config.json").resolve()


def _builtin_modules() -> list[dict[str, Any]]:
    return [
        {
            "id": "workspaces", "name": "Workspaces", "eyebrow": "SOURCE & CONTEXT",
            "subtitle": "Inspect workspaces, live files, git state, and root indexing.",
            "desc": "Roots, paths & indexing", "glyph": "workspaces", "group": "core", "order": 10, "builtin": True,
        },
        {
            "id": "tools", "name": "MCP", "eyebrow": "DISCOVER CAPABILITIES",
            "subtitle": "Live MCP tools, loopback endpoint, and client exposure.",
            "desc": "Capabilities & endpoints", "glyph": "tools", "group": "core", "order": 20, "builtin": True,
        },
        {
            "id": "plans", "name": "Plans & Issues", "eyebrow": "LOCAL WORKSPACE PLANNER",
            "subtitle": "Author Markdown plans inside BirdEye while users and agents mark issues, verified solutions, and threaded comments.",
            "desc": "Markdown plans, issues & solutions", "glyph": "file", "group": "core",
            "order": 25, "script": "plans.js", "builtin": False,
        },
        {
            "id": "access", "name": "Access & Devices", "eyebrow": "AUTH, KEYS & PCS",
            "subtitle": "Oracle-managed OAuth, legacy Bearer compatibility, multi-user API keys, and PC registration/activation.",
            "desc": "OAuth, user keys & PC activation", "glyph": "shield", "group": "operations",
            "order": 30, "script": "access.js", "builtin": False,
        },
        {
            "id": "tunnels", "name": "Tunnels & Access", "eyebrow": "TUNNELS & ACCESS",
            "subtitle": "Registered tunnel/SSH targets, destination identity, access lease, and client routing.",
            "desc": "Tunnels, identity & lease", "glyph": "connections", "group": "operations",
            "order": 40, "script": "tunnels.js", "builtin": False,
        },
        {
            "id": "integrations", "name": "Integrations", "eyebrow": "CONNECTED SERVICES",
            "subtitle": "Linear policy & live issues, FreeLLMAPI, Browser Relay, and GitHub.",
            "desc": "Linear & local services", "glyph": "skills", "group": "operations",
            "order": 50, "script": "integrations.js", "builtin": False,
        },
        {
            "id": "runtime", "name": "Runtime", "eyebrow": "SERVICE LIFECYCLE",
            "subtitle": "Live service health, root re-indexing, EYES rebuild, self-test, and config recovery.",
            "desc": "Lifecycle, health & backups", "glyph": "activity", "group": "operations",
            "order": 60, "script": "runtime.js", "builtin": False,
        },
        {
            "id": "governance", "name": "Governance", "eyebrow": "POLICIES & AUTHORITY",
            "subtitle": "BirdEye execution policies, authorization status, and audit trail.",
            "desc": "Policies & authorization", "glyph": "shield", "group": "operations",
            "order": 70, "script": "governance.js", "builtin": False,
        },
        {
            "id": "diagnostics", "name": "Diagnostics", "eyebrow": "VERIFICATION EVIDENCE",
            "subtitle": "Execution history, LBE status, journal errors, receipts, and live self-verification.",
            "desc": "LBE, history & receipts", "glyph": "activity", "group": "operations",
            "order": 80, "script": "diagnostics.js", "builtin": False,
        },
        {
            "id": "skills", "name": "Skills & Knowledge", "eyebrow": "KNOWLEDGE LAYER",
            "subtitle": "Search curated skills and verify index integrity.",
            "desc": "Shared skill catalog", "glyph": "skills", "group": "core", "order": 90, "builtin": True,
        },
        {
            "id": "git", "name": "Git History", "eyebrow": "VISUAL COMMIT GRAPH",
            "subtitle": "Trace local branches, commits, and changed files.",
            "desc": "Branches & commits", "glyph": "git", "group": "core", "order": 100, "builtin": True,
        },
        {
            "id": "execution", "name": "Execution Ledger", "eyebrow": "EVIDENCE & RECEIPTS",
            "subtitle": "Machine-qualified command history with verifiable receipts.",
            "desc": "Command receipts", "glyph": "activity", "group": "core", "order": 110, "builtin": True,
        },
        {
            "id": "data", "name": "Memory & Data", "eyebrow": "DATA LINEAGE",
            "subtitle": "Inspect storage provenance, memory sources, and EYES projections.",
            "desc": "Storage provenance", "glyph": "database", "group": "core", "order": 120, "builtin": True,
        },
        {
            "id": "connections", "name": "Connections", "eyebrow": "RUNTIME SURFACES",
            "subtitle": "Manage SSH machine targets and inspect local runtime surfaces.",
            "desc": "SSH & runtime endpoints", "glyph": "connections", "group": "core", "order": 130, "builtin": True,
        },
        {
            "id": "settings", "name": "Configuration", "eyebrow": "WORKSPACE SETTINGS",
            "subtitle": "Register roots, edit paths/exclusions, and validate changes.",
            "desc": "Roots & exclusions", "glyph": "settings", "group": "core", "order": 140, "builtin": True,
        },
        {
            "id": "planning", "name": "Task Planning", "eyebrow": "PLAN & VERIFY",
            "subtitle": "Prepare workspace-specific task plans and verification criteria.",
            "desc": "Agent-owned workflow", "glyph": "activity", "group": "core", "order": 150, "builtin": True,
        },
    ]


def discover_modules() -> list[dict[str, Any]]:
    """Return built-in plus dynamically discovered control_modules/*.json modules."""
    entries: dict[str, dict[str, Any]] = {}
    mod_dir = _modules_dir()
    for item in _builtin_modules():
        entry = dict(item)
        script = entry.get("script")
        if script:
            if not (mod_dir / script).is_file():
                continue
            entry["scriptUrl"] = "/control/modules/" + script
        entries[entry["id"]] = entry

    if mod_dir.is_dir():
        for manifest in sorted(mod_dir.glob("*.json")):
            try:
                raw = json.loads(manifest.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if not isinstance(raw, dict):
                continue
            mid = raw.get("id")
            script = raw.get("script")
            if (
                not isinstance(mid, str)
                or not MODULE_ID_RE.fullmatch(mid)
                or not isinstance(script, str)
                or not MODULE_SCRIPT_RE.fullmatch(script)
                or not (mod_dir / script).is_file()
            ):
                continue
            entries[mid] = {
                "id": mid,
                "name": str(raw.get("name") or mid)[:64],
                "eyebrow": str(raw.get("eyebrow") or "EXTENSION MODULE")[:64],
                "subtitle": str(raw.get("subtitle") or "Dynamically loaded Control Center module.")[:200],
                "desc": str(raw.get("desc") or "Custom module")[:80],
                "glyph": str(raw.get("glyph") or "settings")[:32],
                "group": str(raw.get("group") or "extensions")[:32],
                "order": int(raw.get("order", 200)) if isinstance(raw.get("order", 200), int) else 200,
                "script": script,
                "scriptUrl": "/control/modules/" + script,
                "builtin": False,
                "external": True,
                "manifest": manifest.name,
            }
    return sorted(entries.values(), key=lambda m: (m.get("order", 200), m["id"]))


async def list_modules(request):
    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    modules = await asyncio.to_thread(discover_modules)
    return api.response({
        "ok": True,
        "modules": modules,
        "modules_dir": str(_modules_dir()),
        "observed_at": api.utc_now(),
    })


async def serve_module_script(request):
    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    name = str(request.path_params.get("name") or "")
    if not MODULE_SCRIPT_RE.fullmatch(name):
        return api.failure("invalid module script name", 400)
    mod_dir = _modules_dir().resolve()
    target = (mod_dir / name).resolve()
    try:
        target.relative_to(mod_dir)
    except ValueError:
        return api.failure("invalid module path", 400)
    if not target.is_file():
        return api.failure("module script not found", 404)
    return FileResponse(target, media_type="text/javascript", headers=api.NO_CACHE)


# ---------------------------------------------------------------------------
# GPT Tunnels, Access Lease & Client MCP Routing
# ---------------------------------------------------------------------------

def _read_access_lease() -> dict[str, Any]:
    lease_path = api.STATE / "access_tunnel.json"
    if not lease_path.is_file():
        return {"open": False, "status": "CLOSED", "path": str(lease_path), "expires_at": None, "opened_at": None}
    try:
        data = json.loads(lease_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"open": False, "status": "INVALID", "path": str(lease_path), "error": "Unreadable lease file"}
    expires_raw = data.get("expires_at")
    is_open = bool(data.get("open") is True)
    expired = False
    if is_open and isinstance(expires_raw, str):
        try:
            exp = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
            if datetime.now(timezone.utc) >= exp:
                is_open = False
                expired = True
        except ValueError:
            is_open = False
    return {
        "open": is_open,
        "status": "OPEN" if is_open else ("EXPIRED" if expired else "CLOSED"),
        "path": str(lease_path),
        "opened_at": data.get("opened_at"),
        "expires_at": expires_raw,
        "idle_minutes": data.get("idle_minutes"),
    }


def _read_client_mcp_binding() -> dict[str, Any]:
    cfg = _client_mcp_config_path()
    if not cfg.is_file():
        return {"exists": False, "path": str(cfg), "birdeye_url": None, "disabled": None}
    try:
        data = json.loads(cfg.read_text(encoding="utf-8-sig"))
        entry = (data.get("mcpServers") or {}).get("birdeye") or {}
        return {
            "exists": True,
            "path": str(cfg),
            "birdeye_url": entry.get("serverUrl"),
            "disabled": bool(entry.get("disabled", False)),
            "has_oauth": bool(entry.get("oauth")),
        }
    except (OSError, ValueError, AttributeError):
        return {"exists": True, "path": str(cfg), "birdeye_url": None, "error": "Unreadable MCP client config"}


def _read_tunnels_state() -> dict[str, Any]:
    cfg_raw = (api.ROOT / "config" / "config.json").read_bytes()
    cfg = json.loads(cfg_raw)
    targets = []
    for t in cfg.get("ssh_targets", []):
        if not isinstance(t, dict):
            continue
        identity_path = str(t.get("identity_file") or "")
        expanded_identity = Path(identity_path).expanduser() if identity_path else None
        targets.append({
            "id": t.get("id"),
            "host": t.get("host"),
            "port": t.get("port", 22),
            "user": t.get("user"),
            "expected_hostname": t.get("expected_hostname"),
            "workspace": t.get("default_workspace"),
            "transport": t.get("transport", "lan-ssh"),
            "identity_configured": bool(identity_path),
            "identity_exists": expanded_identity.is_file() if expanded_identity is not None else False,
        })
    http_host = os.environ.get("BIRDEYE_HTTP_HOST", "127.0.0.1")
    http_port = os.environ.get("BIRDEYE_HTTP_PORT", "8766")
    default_mcp_url = f"http://{http_host}:{http_port}/mcp"
    endpoint_file = api.STATE / "http_endpoint.json"
    if endpoint_file.is_file():
        try:
            ep = json.loads(endpoint_file.read_text(encoding="utf-8-sig"))
            if isinstance(ep, dict) and isinstance(ep.get("url"), str) and ep["url"].strip():
                default_mcp_url = ep["url"].strip()
        except (OSError, ValueError):
            pass
    bridge_url = os.environ.get("BIRDEYE_REMOTE_BRIDGE_URL", "http://127.0.0.1:8765/health")
    return {
        "ok": True,
        "revision": api.root_revision(cfg_raw),
        "access_lease": _read_access_lease(),
        "ssh_targets": targets,
        "client_binding": _read_client_mcp_binding(),
        "default_mcp_url": default_mcp_url,
        "local_mini_bridge_url": bridge_url,
        "local_mini_bridge": api.service_probe(bridge_url),
        "remote_transport_script": str(api.ROOT / "source/adapters/remote_transport.py"),
        "observed_at": api.utc_now(),
    }


def _mutate_tunnels(payload: dict[str, Any]) -> dict[str, Any]:
    action = str(payload.get("action") or "").strip()
    if action == "open_access":
        try:
            idle = int(payload.get("idle_minutes", 30))
        except (TypeError, ValueError):
            return {"ok": False, "error": "idle_minutes must be an integer"}
        if not 5 <= idle <= 120:
            return {"ok": False, "error": "idle_minutes must be between 5 and 120"}
        now = datetime.now(timezone.utc)
        lease_data = {
            "open": True,
            "opened_at": now.isoformat(),
            "expires_at": (now + timedelta(minutes=idle)).isoformat(),
            "last_activity": round(now.timestamp(), 3),
            "idle_minutes": idle,
            "opened_by": "control-center",
            "host": socket.gethostname(),
        }
        lease_path = api.STATE / "access_tunnel.json"
        api._atomic_write_bytes(lease_path, (json.dumps(lease_data, indent=2) + "\n").encode("utf-8"))
        _audit({"timestamp": api.utc_now(), "source": "control-center-tunnels", "action": "open_access", "idle_minutes": idle})
        return {"ok": True, "access_lease": _read_access_lease()}

    if action == "close_access":
        lease_path = api.STATE / "access_tunnel.json"
        lease_data = {
            "open": False,
            "closed_at": api.utc_now(),
            "closed_by": "control-center",
            "host": socket.gethostname(),
        }
        api._atomic_write_bytes(lease_path, (json.dumps(lease_data, indent=2) + "\n").encode("utf-8"))
        _audit({"timestamp": api.utc_now(), "source": "control-center-tunnels", "action": "close_access"})
        return {"ok": True, "access_lease": _read_access_lease()}

    if action == "probe_target":
        tid = str(payload.get("id") or "").strip()
        cfg = json.loads((api.ROOT / "config" / "config.json").read_text(encoding="utf-8-sig"))
        target = next((t for t in cfg.get("ssh_targets", []) if t.get("id") == tid), None)
        if not target:
            return {"ok": False, "error": "Unknown SSH/tunnel target"}
        host = str(target.get("host") or "")
        port = int(target.get("port", 22))
        started = time.monotonic()
        try:
            with socket.create_connection((host, port), timeout=3.0):
                ms = round((time.monotonic() - started) * 1000, 1)
                return {"ok": True, "id": tid, "reachable": True, "latency_ms": ms, "target": f"{host}:{port}"}
        except OSError as exc:
            return {"ok": True, "id": tid, "reachable": False, "error": type(exc).__name__, "target": f"{host}:{port}"}

    if action == "set_client_endpoint":
        url = str(payload.get("server_url") or "").strip()
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return {"ok": False, "error": "server_url must be a valid http(s) URL"}
        if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            return {"ok": False, "error": "Plain HTTP is only allowed for loopback endpoints; use HTTPS for remote tunnels"}
        cfg_path = _client_mcp_config_path()
        if not cfg_path.is_file():
            data: dict[str, Any] = {"mcpServers": {}}
            before_url = None
        else:
            api._backup_file(cfg_path, "mcp_config.json")
            data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            before_url = ((data.get("mcpServers") or {}).get("birdeye") or {}).get("serverUrl")
        servers = data.setdefault("mcpServers", {})
        entry = servers.setdefault("birdeye", {"disabled": False})
        entry["disabled"] = False
        entry["serverUrl"] = url
        if parsed.hostname in ("127.0.0.1", "localhost", "::1"):
            entry.pop("oauth", None)
        api._atomic_write_bytes(cfg_path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        verified = _read_client_mcp_binding().get("birdeye_url") == url
        _audit({
            "timestamp": api.utc_now(), "source": "control-center-tunnels",
            "action": "set_client_endpoint", "before": before_url, "after": url, "effect_verified": verified,
        })
        return {"ok": verified, "client_binding": _read_client_mcp_binding()}

    return {"ok": False, "error": "Unsupported tunnel action"}


async def tunnels_endpoint(request):
    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    if request.method == "GET":
        return api.response(await asyncio.to_thread(_read_tunnels_state))
    if not api.same_origin(request):
        return api.failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return api.failure("invalid JSON")
    if not isinstance(payload, dict):
        return api.failure("expected JSON object")
    result = await asyncio.to_thread(_mutate_tunnels, payload)
    return api.response(result, 200 if result.get("ok") else 400)


# ---------------------------------------------------------------------------
# Integrations (Linear, FreeLLMAPI, Browser Relay, GitHub)
# ---------------------------------------------------------------------------

def _read_integrations_state() -> dict[str, Any]:
    from source.adapters import linear_gateway as lg

    linear_status = lg.invoke("linear_status", {})
    policy_path = lg.POLICY
    policy_data: dict[str, Any] = {"allow_write": False, "team_id": ""}
    policy_rev = ""
    if policy_path.is_file():
        raw = policy_path.read_bytes()
        policy_rev = api.root_revision(raw)
        try:
            parsed = json.loads(lg._decode_text_bytes(raw))
            if isinstance(parsed, dict):
                policy_data = {
                    "allow_write": bool(parsed.get("allow_write", False)),
                    "team_id": str(parsed.get("team_id") or ""),
                }
        except (OSError, ValueError):
            pass

    ports_path = api.ROOT / "config" / "managed_child_ports.json"
    child_ports = {}
    if ports_path.is_file():
        try:
            child_ports = json.loads(ports_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            pass

    gh_available = False
    try:
        proc = subprocess.run(
            ["gh", "--version"], shell=False, capture_output=True, text=True, timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        gh_available = proc.returncode == 0
    except OSError:
        gh_available = False

    return {
        "ok": True,
        "linear": {
            "status": linear_status,
            "policy_path": str(policy_path),
            "policy_revision": policy_rev,
            "policy": policy_data,
        },
        "freellmapi": {
            "port": (child_ports.get("services") or {}).get("freellmapi", 8767),
            "probe": api.service_probe("http://127.0.0.1:8767/api/ping"),
        },
        "browser_relay": {
            "port": 7726,
            "probe": api.service_probe("http://127.0.0.1:7726/health"),
        },
        "github": {
            "cli_available": gh_available,
            "birdeye_remote": api.github_repository_for_root("__birdeye__"),
        },
        "observed_at": api.utc_now(),
    }


def _mutate_integrations(payload: dict[str, Any]) -> dict[str, Any]:
    from source.adapters import linear_gateway as lg

    action = str(payload.get("action") or "").strip()
    if action == "update_linear_policy":
        allow_write = payload.get("allow_write")
        team_id = str(payload.get("team_id") or "").strip()
        if type(allow_write) is not bool:
            return {"ok": False, "error": "allow_write must be boolean"}
        if allow_write and not UUID_RE.fullmatch(team_id):
            return {"ok": False, "error": "A valid 36-character Linear team UUID is required when writes are enabled"}
        if team_id and not UUID_RE.fullmatch(team_id):
            return {"ok": False, "error": "team_id must be empty or a valid 36-character UUID"}
        policy_path = lg.POLICY
        before = None
        rev_before = ""
        if policy_path.is_file():
            raw = policy_path.read_bytes()
            rev_before = api.root_revision(raw)
            if payload.get("revision") and payload.get("revision") != rev_before:
                return {"ok": False, "error": "Linear policy changed concurrently. Reload before saving.", "conflict": True}
            before = json.loads(lg._decode_text_bytes(raw))
        updated_obj = {"allow_write": allow_write, "team_id": team_id}
        if payload.get("validate_only") is True:
            return {"ok": True, "valid": True, "policy": updated_obj}
        backup = api._backup_file(policy_path, "linear-policy.json")
        encoded = (json.dumps(updated_obj, indent=2) + "\n").encode("utf-8")
        api._atomic_write_bytes(policy_path, encoded)
        fresh = policy_path.read_bytes()
        verified = json.loads(fresh.decode("utf-8")) == updated_obj
        _audit({
            "timestamp": api.utc_now(), "source": "control-center-integrations",
            "target": str(policy_path), "before": before, "after": updated_obj,
            "backup": backup, "effect_verified": verified,
        })
        return {
            "ok": verified, "changed": before != updated_obj,
            "policy": updated_obj, "policy_revision": api.root_revision(fresh),
            "status": lg.invoke("linear_status", {}), "backup": backup,
        }

    if action == "set_linear_key":
        secret = payload.get("api_key")
        try:
            lg.save_key_secret(secret if isinstance(secret, str) else "")
        except (ValueError, RuntimeError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        status = lg.invoke("linear_status", {})
        _audit({
            "timestamp": api.utc_now(),
            "source": "control-center-integrations",
            "action": "set_linear_key",
            "target": str(lg.STORE),
            "credential_stored": status.get("credential_stored"),
            "credential_usable": status.get("credential_usable"),
            "effect_verified": bool(status.get("credential_usable")),
        })
        return {"ok": bool(status.get("credential_usable")), "changed": True, "status": status}

    if action == "clear_linear_key":
        removed = lg.clear_key_secret()
        status = lg.invoke("linear_status", {})
        _audit({
            "timestamp": api.utc_now(),
            "source": "control-center-integrations",
            "action": "clear_linear_key",
            "target": str(lg.STORE),
            "changed": removed,
            "effect_verified": not status.get("credential_stored"),
        })
        return {"ok": True, "changed": removed, "status": status}

    if action == "linear_projects":
        return lg.invoke("linear_list_projects", {"limit": int(payload.get("limit", 15))})

    if action == "linear_search":
        q = str(payload.get("query") or "").strip()
        if not q:
            return {"ok": False, "error": "Enter a search query"}
        return lg.invoke("linear_search_issues", {"query": q, "limit": min(25, max(1, int(payload.get("limit", 12))))})

    return {"ok": False, "error": "Unsupported integration action"}


async def integrations_endpoint(request):
    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    if request.method == "GET":
        return api.response(await asyncio.to_thread(_read_integrations_state))
    if not api.same_origin(request):
        return api.failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return api.failure("invalid JSON")
    if not isinstance(payload, dict):
        return api.failure("expected JSON object")
    result = await asyncio.to_thread(_mutate_integrations, payload)
    return api.response(result, 200 if result.get("ok") else 409 if result.get("conflict") else 400)


# ---------------------------------------------------------------------------
# Runtime Status & Lifecycle Controls
# ---------------------------------------------------------------------------

def _read_lock_pid(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return "locked-active"


def _read_runtime_state() -> dict[str, Any]:
    with bird.diagnostics_view():
        eyes = bird.invoke("birdeye_status", {})
        roots = bird.invoke("birdeye_roots", {})
    return {
        "ok": True,
        "service": {
            "server": "letterblack-birdeye",
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "python": sys.executable,
            "http_host": os.environ.get("BIRDEYE_HTTP_HOST", "127.0.0.1"),
            "http_port": int(os.environ.get("BIRDEYE_HTTP_PORT", "8766")),
            "auth": "bearer" if os.environ.get("BIRDEYE_HTTP_TOKEN") else "loopback-only",
            "started_at": STARTED_AT,
            "uptime_seconds": round(time.monotonic() - STARTED_MONOTONIC, 1),
            "mcp_lock": _read_lock_pid(api.STATE / "birdeye-mcp.lock"),
            "watcher_lock": _read_lock_pid(api.STATE / "watcher.lock"),
        },
        "eyes": eyes,
        "roots_summary": [
            {
                "id": r.get("id"), "status": r.get("status"),
                "index_enabled": r.get("index_enabled"),
                "indexed_files": r.get("indexed_files"), "hashed_files": r.get("hashed_files"),
                "last_completed_at": r.get("last_completed_at"),
            }
            for r in (roots.get("knowledge_roots") or [])
        ],
        "backups_count": len(list((api.STATE / "config_backups").glob("*.json"))) if (api.STATE / "config_backups").is_dir() else 0,
        "observed_at": api.utc_now(),
    }


def _execute_runtime_action(payload: dict[str, Any]) -> dict[str, Any]:
    action = str(payload.get("action") or "").strip()
    if action == "reindex_roots":
        import agent
        ctx = agent.Context.load()
        summary = agent.trace_workspace(ctx)
        _audit({"timestamp": api.utc_now(), "source": "control-center-runtime", "action": "reindex_roots"})
        return {"ok": True, "action": "reindex_roots", "summary": summary, "observed_at": api.utc_now()}

    if action == "rebuild_eyes":
        domain = str(payload.get("domain") or "workspace").strip()
        if domain not in ("workspace", "memory", "skills"):
            return {"ok": False, "error": "domain must be workspace, memory, or skills"}
        result = bird.invoke("eyes_rebuild", {"domain": domain})
        _audit({"timestamp": api.utc_now(), "source": "control-center-runtime", "action": "rebuild_eyes", "domain": domain})
        return {"ok": bool(result.get("ok", True)), "action": "rebuild_eyes", "result": result, "observed_at": api.utc_now()}

    if action == "refresh_skills":
        with bird.diagnostics_view():
            result = bird.invoke("skills", {"operation": "status"})
        return {"ok": bool(result.get("ok")), "action": "refresh_skills", "result": result, "observed_at": api.utc_now()}

    if action == "self_test":
        checks = []
        with bird.diagnostics_view():
            st = bird.invoke("birdeye_status", {})
            roots = bird.invoke("birdeye_roots", {})
            skills = bird.invoke("skills", {"operation": "status"})
        checks.append({"name": "EYES health", "ok": bool(st.get("ok") and (st.get("eyes") or {}).get("ok")),
                       "detail": f"generation_lag_zero={(st.get('eyes') or {}).get('generation_lag_zero')}"})
        root_list = roots.get("knowledge_roots") or []
        unavail = [r["id"] for r in root_list if r.get("status") == "UNAVAILABLE"]
        checks.append({"name": "Configured roots reachable", "ok": bool(roots.get("ok")) and len(unavail) == 0,
                       "detail": f"{len(root_list)} roots, {len(unavail)} unavailable"})
        ident = bird.invoke("workspace_identity", {"workspace": str(api.ROOT)})
        checks.append({"name": "Gateway workspace_identity", "ok": bool(ident.get("ok")),
                       "detail": f"branch={(ident.get('git') or {}).get('branch')}"})
        # External integrations are optional. The local check must work offline.
        checks.append({"name": "Local Skills service", "ok": bool(skills.get("ok")),
                       "detail": str(skills.get("status", "unknown"))})
        return {
            "ok": True,
            "action": "self_test",
            "all_passed": all(c["ok"] for c in checks),
            "checks": checks,
            "observed_at": api.utc_now(),
        }

    if action == "reload_service":
        apply_flag = bool(payload.get("apply", False))
        script = api.ROOT / "tools" / "reload_birdeye_http.py"
        if not script.is_file():
            return {"ok": False, "error": "reload_birdeye_http.py not found"}
        argv = [sys.executable, str(script)] + (["--apply"] if apply_flag else [])
        completed = subprocess.run(
            argv, cwd=str(api.ROOT), shell=False, capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.returncode != 0:
            return {"ok": False, "error": (completed.stderr or completed.stdout or "reload check failed").strip()[:300]}
        try:
            detail = json.loads(completed.stdout)
        except ValueError:
            detail = {"output": completed.stdout.strip()[:300]}
        _audit({"timestamp": api.utc_now(), "source": "control-center-runtime", "action": "reload_service", "apply": apply_flag})
        return {"ok": True, "action": "reload_service", "detail": detail}

    return {"ok": False, "error": "Unsupported runtime action"}


async def runtime_endpoint(request):
    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    if request.method == "GET":
        return api.response(await asyncio.to_thread(_read_runtime_state))
    if not api.same_origin(request):
        return api.failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return api.failure("invalid JSON")
    if not isinstance(payload, dict):
        return api.failure("expected JSON object")
    result = await asyncio.to_thread(_execute_runtime_action, payload)
    return api.response(result, 200 if result.get("ok") else 400)


# ---------------------------------------------------------------------------
# BirdEye Governance
# ---------------------------------------------------------------------------

def _read_jsonl_tail(path: Path, limit: int = 30) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in reversed(lines[-200:]):
        if len(out) >= limit:
            break
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except ValueError:
            continue
    return out


def _read_governance_state() -> dict[str, Any]:
    gov_path = api.ROOT / "config" / "governance.json"
    raw = gov_path.read_bytes()
    gov = json.loads(raw)
    cfg = api.read_config()
    try:
        from source.control import auth_manager as _am
        auth_settings = _am.get_auth_store().get_settings()
        enforcement_mode = "enforced" if os.environ.get("BIRDEYE_HTTP_TOKEN") else str(auth_settings.get("enforcement_mode", "optional"))
    except Exception:
        enforcement_mode = "enforced" if os.environ.get("BIRDEYE_HTTP_TOKEN") else "optional"
    return {
        "ok": True,
        "revision": api.root_revision(raw),
        "governance_path": str(gov_path),
        "governance": gov,
        "authority": {
            "mode": "oracle-gateway" if (os.environ.get("BIRDEYE_STATE_ROOT") or api.ROOT.name == "current") else "local-gateway",
            "host": socket.gethostname(),
            "enforcement_mode": enforcement_mode,
            "registered_workspaces": [
                {
                    "id": r.get("id"),
                    "class": r.get("class"),
                    "enabled": r.get("enabled", True),
                    "path": r.get("path"),
                    "machine": r.get("machine"),
                    "permission": r.get("permission"),
                    "config_state": "enabled" if r.get("enabled", True) else "disabled",
                }
                for r in cfg.get("roots", [])
            ],
        },
        "recent_audit": _read_jsonl_tail(api.STATE / "config_changes.jsonl", 20),
        "observed_at": api.utc_now(),
    }


def _validate_and_save_governance(payload: dict[str, Any]) -> dict[str, Any]:
    with api._CONFIG_WRITE_LOCK:
        gov_path = api.ROOT / "config" / "governance.json"
        original = gov_path.read_bytes()
        rev = api.root_revision(original)
        if payload.get("revision") != rev:
            return {"ok": False, "error": "Governance policy changed concurrently. Reload before saving.", "conflict": True}
        patch = payload.get("patch")
        if not isinstance(patch, dict) or not patch or set(patch) - _ALLOWED_GOVERNANCE_FIELDS:
            return {"ok": False, "error": "Unsupported governance policy fields"}

        normalized: dict[str, Any] = {}
        for key, value in patch.items():
            if key in ("require_clean_base_hash", "store_only_verified_repairs"):
                if type(value) is not bool:
                    return {"ok": False, "error": f"{key} must be boolean"}
                normalized[key] = value
            elif key in ("allowed_read_paths", "forbidden_globs", "blocked_commands"):
                if not isinstance(value, list) or len(value) > 200 or any(not isinstance(x, str) or not x.strip() or len(x) > 200 for x in value):
                    return {"ok": False, "error": f"{key} must be a list of up to 200 non-empty strings"}
                normalized[key] = [x.strip() for x in value]
            elif key == "allowed_commands":
                if not isinstance(value, list) or len(value) > 100:
                    return {"ok": False, "error": "allowed_commands must be a list of up to 100 argv lists"}
                cleaned = []
                for cmd in value:
                    if not isinstance(cmd, list) or not cmd or any(not isinstance(tok, str) or not tok.strip() for tok in cmd):
                        return {"ok": False, "error": "Each allowed command must be a non-empty list of strings"}
                    cleaned.append([tok.strip() for tok in cmd])
                normalized[key] = cleaned

        if payload.get("validate_only") is True:
            return {"ok": True, "valid": True, "revision": rev, "patch": normalized}

        data = json.loads(original)
        before = {k: data.get(k) for k in normalized}
        if before == normalized:
            return {"ok": True, "changed": False, "revision": rev, "governance": data}
        data.update(normalized)
        updated = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        if gov_path.read_bytes() != original:
            return {"ok": False, "error": "Governance policy changed concurrently. Reload before saving.", "conflict": True}
        backup = api._backup_file(gov_path, "governance.json")
        api._atomic_write_bytes(gov_path, updated)
        fresh = gov_path.read_bytes()
        saved = json.loads(fresh)
        verified = all(saved.get(k) == v for k, v in normalized.items())
        event = {
            "timestamp": api.utc_now(), "source": "control-center-governance",
            "target": "governance.json", "fields": sorted(normalized.keys()),
            "backup": backup, "sha256_before": rev, "sha256_after": api.root_revision(fresh),
            "effect_verified": verified,
        }
        audited = _audit(event)
        return {
            "ok": verified, "changed": True, "revision": api.root_revision(fresh),
            "governance": saved, "backup": backup, "audit_saved": audited, "evidence": event,
        }


async def governance_endpoint(request):
    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    if request.method == "GET":
        return api.response(await asyncio.to_thread(_read_governance_state))
    if not api.same_origin(request):
        return api.failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return api.failure("invalid JSON")
    if not isinstance(payload, dict):
        return api.failure("expected JSON object")
    if payload.get("action") == "approve_operation":
        from source.workspace import workspace_bridge as wb
        op_id = str(payload.get("operation_id") or "").strip()
        if not op_id:
            return api.response({"ok": False, "error": "operation_id is required"}, 400)
        entry = await asyncio.to_thread(
            wb.record_operation_approval,
            op_id,
            api.ROOT / "config" / "config.json",
            approved_by="control-center",
            note=str(payload.get("note") or "")[:200],
        )
        await asyncio.to_thread(_audit, {
            "timestamp": api.utc_now(),
            "source": "control-center-governance",
            "action": "approve_operation",
            "operation_id": op_id,
            "effect_verified": True,
        })
        return api.response({"ok": True, "approval": entry})
    result = await asyncio.to_thread(_validate_and_save_governance, payload)
    return api.response(result, 200 if result.get("ok") else 409 if result.get("conflict") else 400)


# ---------------------------------------------------------------------------
# Diagnostics & Config Backup/Recovery
# ---------------------------------------------------------------------------

def _read_diagnostics_state() -> dict[str, Any]:
    journal = _read_jsonl_tail(api.STATE / "workspace_journal.jsonl", 40)
    errors = [row for row in journal if row.get("exit_code") not in (0, None) or row.get("timed_out") or row.get("error")]
    audit = _read_jsonl_tail(api.STATE / "config_changes.jsonl", 30)
    receipts = api.recent_receipts("", 25)
    with bird.diagnostics_view():
        eyes = bird.invoke("birdeye_status", {})
        roots = bird.invoke("birdeye_roots", {})
        lbe = bird.invoke("lbe", {"operation": "status"})
    return {
        "ok": True,
        "receipts": receipts,
        "journal": journal,
        "errors": errors,
        "audit": audit,
        "eyes": eyes,
        "lbe": lbe,
        "root_issues": [
            {
                "id": r.get("id"), "status": r.get("status"),
                "unresolved_files": r.get("unresolved_files"),
                "size_limited_files": r.get("size_limited_files"),
                "unreadable_files": r.get("unreadable_files"),
                "last_error": r.get("last_error"),
                "examples": (r.get("unresolved_examples") or [])[:5],
            }
            for r in (roots.get("knowledge_roots") or [])
            if r.get("status") not in ("CURRENT", "EXCLUDED")
        ],
        "observed_at": api.utc_now(),
    }


async def diagnostics_endpoint(request):
    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    return api.response(await asyncio.to_thread(_read_diagnostics_state))


async def ledger_endpoint(request):
    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    if request.method == "GET":
        task_id = request.query_params.get("task_id")
        return api.response(await asyncio.to_thread(_ledger().status, task_id=task_id))
    if not api.same_origin(request):
        return api.failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return api.failure("invalid JSON")
    if not isinstance(payload, dict):
        return api.failure("expected JSON object")
    ledger = _ledger()
    action = str(payload.get("action") or "")
    if action == "record":
        result = await asyncio.to_thread(
            ledger.record_task,
            task_id=payload.get("task_id"),
            title=str(payload.get("title") or "").strip(),
            workspace=payload.get("workspace"),
            owner=payload.get("owner"),
            intent=payload.get("intent"),
            requirements=payload.get("requirements"),
            evidence=payload.get("evidence"),
        )
    elif action == "owe":
        result = await asyncio.to_thread(
            ledger.owe,
            task_id=str(payload.get("task_id") or ""),
            area=str(payload.get("area") or ""),
            description=str(payload.get("description") or ""),
            evidence=payload.get("evidence"),
        )
    elif action == "resolve":
        result = await asyncio.to_thread(
            ledger.resolve_owed,
            owed_id=str(payload.get("owed_id") or ""),
            evidence=payload.get("evidence"),
        )
    elif action == "complete":
        result = await asyncio.to_thread(
            ledger.complete_task,
            task_id=str(payload.get("task_id") or ""),
            summary=payload.get("summary"),
            target=payload.get("target"),
            evidence=payload.get("evidence"),
        )
    elif action == "gate":
        result = await asyncio.to_thread(
            ledger.publication_gate,
            target=str(payload.get("target") or ""),
            evidence=payload.get("evidence"),
        )
    else:
        result = {"ok": False, "error": "unsupported ledger action"}
    return api.response(result, 200 if result.get("ok") else 400)


def _list_backups() -> dict[str, Any]:
    backup_dir = api.STATE / "config_backups"
    items = []
    if backup_dir.is_dir():
        for path in sorted(backup_dir.glob("*.json"), key=lambda p: p.name, reverse=True)[:30]:
            try:
                stat = path.stat()
                items.append({
                    "name": path.name,
                    "bytes": stat.st_size,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                    "target": path.name.split("_", 1)[1] if "_" in path.name else path.name,
                })
            except OSError:
                continue
    return {"ok": True, "backups": items, "observed_at": api.utc_now()}


def _restore_backup(name: str) -> dict[str, Any]:
    from source.adapters import linear_gateway as lg

    if not isinstance(name, str) or not BACKUP_NAME_RE.fullmatch(name):
        return {"ok": False, "error": "Invalid backup filename"}
    backup_dir = (api.STATE / "config_backups").resolve()
    source = (backup_dir / name).resolve()
    try:
        source.relative_to(backup_dir)
    except ValueError:
        return {"ok": False, "error": "Invalid backup path"}
    if not source.is_file():
        return {"ok": False, "error": "Backup file not found"}
    raw = source.read_bytes()
    try:
        parsed = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        return {"ok": False, "error": "Backup file is not valid JSON"}
    if not isinstance(parsed, dict):
        return {"ok": False, "error": "Backup JSON must be an object"}

    target_label = name.split("_", 1)[1] if "_" in name else ""
    target_map = {
        "config.json.json": api.ROOT / "config" / "config.json",
        "config.json": api.ROOT / "config" / "config.json",
        "governance.json.json": api.ROOT / "config" / "governance.json",
        "governance.json": api.ROOT / "config" / "governance.json",
        "linear-policy.json.json": lg.POLICY,
        "linear-policy.json": lg.POLICY,
        "mcp_config.json.json": _client_mcp_config_path(),
        "mcp_config.json": _client_mcp_config_path(),
    }
    target = target_map.get(target_label)
    if target is None:
        return {"ok": False, "error": f"Unsupported backup target: {target_label}"}

    with api._CONFIG_WRITE_LOCK:
        safety_backup = api._backup_file(target, f"pre_restore_{target.name}")
        api._atomic_write_bytes(target, raw)
        synced = api._sync_eyes_from_config(parsed) if target.name == "config.json" else []
        if target.name != "config.json":
            api._maybe_refresh_live_runtime()
        verified = target.read_bytes() == raw
        event = {
            "timestamp": api.utc_now(), "source": "control-center-recovery",
            "action": "restore_backup", "backup": name, "target": str(target),
            "safety_backup": safety_backup, "eyes_synced": synced, "effect_verified": verified,
        }
        _audit(event)
        return {
            "ok": verified, "restored": name, "target": str(target),
            "safety_backup": safety_backup, "eyes_synced": synced, "evidence": event,
        }


async def backups_endpoint(request):
    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    return api.response(await asyncio.to_thread(_list_backups))


async def restore_backup_endpoint(request):
    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    if not api.same_origin(request):
        return api.failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return api.failure("invalid JSON")
    if not isinstance(payload, dict) or not payload.get("name"):
        return api.failure("expected backup name")
    result = await asyncio.to_thread(_restore_backup, str(payload["name"]))
    return api.response(result, 200 if result.get("ok") else 400)


def _sync_pc_to_config(pc_record: dict[str, Any]) -> bool:
    """Optionally register a PC entry in config/config.json machines list without clobbering existing entries."""
    cfg_path = api.ROOT / "config" / "config.json"
    if not cfg_path.is_file():
        return False
    try:
        with api._CONFIG_WRITE_LOCK:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            machines = cfg.setdefault("machines", [])
            if not isinstance(machines, list):
                return False
            pid = str(pc_record.get("pc_id") or "").strip().lower()
            host = str(pc_record.get("hostname") or "").strip()
            existing = next((m for m in machines if isinstance(m, dict) and str(m.get("id") or "").lower() == pid), None)
            if existing is None:
                entry: dict[str, Any] = {
                    "id": pid,
                    "hostname": host,
                    "os": str(pc_record.get("os") or "Windows"),
                    "aliases": [pid, host] if host and host.lower() != pid else [pid],
                }
                if pc_record.get("ssh_user"):
                    entry["users"] = [str(pc_record["ssh_user"])]
                machines.append(entry)
                api._backup_file(cfg_path, "config.json")
                api._atomic_write_bytes(cfg_path, (json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
                return True
    except (OSError, ValueError):
        return False
    return False


async def access_endpoint(request):
    from source.control import auth_manager

    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    store = auth_manager.get_auth_store()
    if request.method == "GET":
        return api.response(await asyncio.to_thread(store.snapshot_for_ui))
    if not api.same_origin(request):
        return api.failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return api.failure("invalid JSON")
    if not isinstance(payload, dict):
        return api.failure("expected JSON object")
    action = str(payload.get("action") or "").strip()

    def _run_action() -> dict[str, Any]:
        if action == "update_settings":
            updated = store.save_settings(payload.get("settings") or payload)
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "enforcement_mode": updated.get("enforcement_mode"), "oauth_enabled": updated.get("oauth_enabled"),
                    "issuer_url": updated.get("issuer_url")})
            return {"ok": True, "settings": store.snapshot_for_ui()["settings"]}
        if action == "set_passphrase":
            uid = str(payload.get("user_id") or "owner").strip()
            res = store.set_user_passphrase(uid, str(payload.get("passphrase") or ""))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action, "user_id": uid})
            return res
        if action == "add_legacy_token":
            res = store.add_legacy_bearer_token(
                str(payload.get("token") or ""),
                label=str(payload.get("label") or "legacy-profile"),
            )
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "sha256_prefix": res.get("sha256_prefix")})
            return res
        if action == "remove_legacy_token":
            res = store.remove_legacy_bearer_hash(str(payload.get("id") or ""))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "removed": res.get("removed")})
            return res
        if action == "create_user":
            scopes = payload.get("scopes")
            if isinstance(scopes, str):
                scopes = [s.strip() for s in scopes.split(",") if s.strip()]
            res = store.create_user(
                username=str(payload.get("username") or ""),
                display_name=payload.get("display_name"),
                role=str(payload.get("role") or "member"),
                scopes=scopes if isinstance(scopes, list) else None,
                passphrase=(str(payload["passphrase"]) if payload.get("passphrase") else None),
            )
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "user_id": res["user_id"], "username": res["username"], "role": res["role"]})
            return res
        if action == "set_user_status":
            res = store.set_user_status(str(payload.get("user_id") or ""), str(payload.get("status") or ""))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action, **res})
            return res
        if action == "create_key":
            exp = payload.get("expires_days")
            exp_int = int(exp) if exp not in (None, "", 0, "0") else None
            res = store.create_api_key(
                user_id=str(payload.get("user_id") or "owner"),
                label=str(payload.get("label") or ""),
                expires_days=exp_int,
            )
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "key_id": res["key_id"], "user_id": res["user_id"], "key_prefix": res["key_prefix"]})
            return res
        if action == "revoke_key":
            res = store.revoke_api_key(str(payload.get("key_id") or ""))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action, **res})
            return res
        if action == "rotate_key":
            res = store.rotate_api_key(str(payload.get("key_id") or ""))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "key_id": res["key_id"], "rotated_from": res.get("rotated_from"), "key_prefix": res["key_prefix"]})
            return res
        if action == "register_pc":
            res = store.register_pc(
                pc_id=str(payload.get("pc_id") or ""),
                name=str(payload.get("name") or ""),
                hostname=str(payload.get("hostname") or ""),
                os_name=str(payload.get("os") or "Windows"),
                owner_user_id=str(payload.get("owner_user_id") or "owner"),
                ssh_host=payload.get("ssh_host"),
                ssh_port=payload.get("ssh_port"),
                ssh_user=payload.get("ssh_user"),
                default_workspace=payload.get("default_workspace"),
                auto_activate=bool(payload.get("auto_activate", False)),
            )
            if payload.get("sync_config", True):
                res["config_synced"] = _sync_pc_to_config({
                    "pc_id": res["pc_id"],
                    "hostname": res["hostname"],
                    "os": payload.get("os") or "Windows",
                    "ssh_user": payload.get("ssh_user"),
                })
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "pc_id": res["pc_id"], "hostname": res["hostname"], "status": res["status"]})
            return res
        if action == "activate_pc":
            res = store.activate_pc(str(payload.get("pc_id") or ""), issue_device_key=bool(payload.get("issue_device_key", True)))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "pc_id": res["pc_id"], "key_prefix": res.get("key_prefix")})
            return res
        if action == "regenerate_pc_code":
            res = store.regenerate_pc_activation_code(str(payload.get("pc_id") or ""))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action, "pc_id": res["pc_id"]})
            return res
        if action == "set_pc_status":
            res = store.set_pc_status(str(payload.get("pc_id") or ""), str(payload.get("status") or ""))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action, **res})
            return res
        if action == "delete_pc":
            res = store.delete_pc(str(payload.get("pc_id") or ""))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action, **res})
            return res
        if action == "approve_oauth":
            redirect_url, _ = store.approve_pending_auth(
                str(payload.get("request_id") or ""),
                user_id=str(payload.get("user_id") or "owner"),
            )
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "request_id": str(payload.get("request_id") or "")[:12]})
            return {"ok": True, "redirect_url": redirect_url}
        if action == "deny_oauth":
            redirect_url = store.deny_pending_auth(str(payload.get("request_id") or ""))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "request_id": str(payload.get("request_id") or "")[:12]})
            return {"ok": True, "redirect_url": redirect_url}
        if action == "revoke_oauth_client":
            res = store.revoke_client_tokens(
                str(payload.get("client_id") or ""),
                delete_client=bool(payload.get("delete_client", False)),
            )
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action, **res})
            return res
        if action == "register_oauth_client":
            raw_uris = payload.get("redirect_uris")
            if isinstance(raw_uris, str):
                uris = [u.strip() for u in re.split(r"[\r\n,]+", raw_uris) if u.strip()]
            elif isinstance(raw_uris, list):
                uris = [str(u).strip() for u in raw_uris if str(u).strip()]
            else:
                uris = []
            res = store.upsert_static_oauth_client(
                client_id=str(payload.get("client_id") or ""),
                client_name=payload.get("client_name"),
                redirect_uris=uris,
                scope=payload.get("scope"),
                token_endpoint_auth_method=str(payload.get("token_endpoint_auth_method") or "none"),
                client_secret=payload.get("client_secret"),
            )
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action,
                    "client_id": res["client_id"], "has_secret": res["has_secret"]})
            return res
        if action == "remove_oauth_client":
            res = store.remove_static_oauth_client(str(payload.get("client_id") or ""))
            _audit({"timestamp": api.utc_now(), "source": "control-center-access", "action": action, **res})
            return res
        raise ValueError(f"Unsupported access action: {action}")

    try:
        result = await asyncio.to_thread(_run_action)
        return api.response(result, 200)
    except ValueError as exc:
        return api.failure(str(exc), 400)




def _session_actor(request) -> str:
    try:
        principal = api._request_principal(request)
        if principal and principal.get("username"):
            return str(principal["username"])
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to resolve request principal for audit actor: %s", exc)
        return "unknown"
    return "owner"


async def plans_detail_endpoint(request):
    from source.control import plans_store

    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    plan_id = str(request.path_params.get("plan_id") or "").strip()
    store = plans_store.get_plans_store(api.STATE)
    try:
        plan = await asyncio.to_thread(store.get_plan, plan_id)
        return api.response({"ok": True, "plan": plan})
    except LookupError as exc:
        return api.failure(str(exc), 404)
    except ValueError as exc:
        return api.failure(str(exc), 400)


async def plans_endpoint(request):
    from source.control import plans_store

    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    store = plans_store.get_plans_store(api.STATE)
    if request.method == "GET":
        workspace = request.query_params.get("workspace") or None
        status = request.query_params.get("status") or None
        plan_id = request.query_params.get("id") or None
        try:
            if plan_id:
                if request.query_params.get("export") == "md":
                    md = await asyncio.to_thread(store.export_plan_markdown, plan_id)
                    return api.response({"ok": True, "filename": f"{plan_id}.md", "markdown": md})
                plan = await asyncio.to_thread(store.get_plan, plan_id)
                return api.response({"ok": True, "plan": plan})
            plans = await asyncio.to_thread(store.list_plans, workspace=workspace, status=status)
            return api.response({"ok": True, "plans": plans})
        except LookupError as exc:
            return api.failure(str(exc), 404)
        except ValueError as exc:
            return api.failure(str(exc), 400)

    if not api.same_origin(request):
        return api.failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return api.failure("invalid JSON")
    if not isinstance(payload, dict):
        return api.failure("expected JSON object")
    action = str(payload.get("action") or "").strip()
    actor = _session_actor(request)

    def _run_plan_action() -> dict[str, Any]:
        if action == "create_plan":
            return {"ok": True, "plan": store.create_plan(payload, actor=actor)}
        if action == "update_plan":
            return {"ok": True, "plan": store.update_plan(str(payload.get("id") or ""), payload)}
        if action == "delete_plan":
            ok = store.delete_plan(str(payload.get("id") or ""))
            if not ok:
                raise LookupError("Plan not found")
            return {"ok": True, "deleted": True}
        if action == "export_plan":
            pid = str(payload.get("id") or "")
            return {"ok": True, "filename": f"{pid}.md", "markdown": store.export_plan_markdown(pid)}
        if action == "create_issue":
            return {"ok": True, "plan": store.create_issue(str(payload.get("plan_id") or ""), payload, actor=actor)}
        if action == "update_issue":
            return {"ok": True, "plan": store.update_issue(str(payload.get("id") or ""), payload)}
        if action == "delete_issue":
            return {"ok": True, "plan": store.delete_issue(str(payload.get("id") or ""))}
        if action == "create_solution":
            return {"ok": True, "plan": store.create_solution(str(payload.get("issue_id") or ""), payload, actor=actor)}
        if action == "update_solution":
            return {"ok": True, "plan": store.update_solution(str(payload.get("id") or ""), payload)}
        if action == "delete_solution":
            return {"ok": True, "plan": store.delete_solution(str(payload.get("id") or ""))}
        if action == "add_comment":
            return {"ok": True, "plan": store.add_comment(str(payload.get("plan_id") or ""), payload, actor=actor)}
        if action == "delete_comment":
            return {"ok": True, "plan": store.delete_comment(str(payload.get("id") or ""))}
        raise ValueError(f"Unsupported plans action: {action}")

    try:
        return api.response(await asyncio.to_thread(_run_plan_action), 200)
    except plans_store.RevisionConflictError as exc:
        return api.failure(str(exc), 409)
    except LookupError as exc:
        return api.failure(str(exc), 404)
    except ValueError as exc:
        return api.failure(str(exc), 400)


async def user_profiles_endpoint(request):
    from source.control import user_profiles

    if not api.allowed(request):
        return api.failure("local authorization required", 403)
    if request.method == "GET":
        selected = (request.query_params.get("user") or "").strip()
        def _read_profiles():
            names = user_profiles.list_user_profiles()
            out = {
                "ok": True,
                "profiles": names,
                "storage_dir": str(user_profiles.default_user_profiles_dir()),
            }
            if selected:
                out["profile"] = user_profiles.load_user_profile(selected)
            return out
        try:
            return api.response(await asyncio.to_thread(_read_profiles), 200)
        except FileNotFoundError as exc:
            return api.failure(str(exc), 404)
        except user_profiles.UserProfileError as exc:
            return api.failure(str(exc), 400)

    if not api.same_origin(request):
        return api.failure("same-origin browser request required", 403)
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return api.failure("invalid JSON", 400)
    if not isinstance(payload, dict):
        return api.failure("expected JSON object", 400)
    action = str(payload.get("action") or "save").strip().lower()
    user_name = str(payload.get("user_id") or payload.get("user_name") or "").strip()

    def _mutate():
        if action == "load":
            return {"ok": True, "profile": user_profiles.load_user_profile(user_name)}
        if action == "save":
            profile_data = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
            saved_path = user_profiles.save_user_profile(user_name, profile_data)
            return {
                "ok": True,
                "saved": saved_path.name,
                "profiles": user_profiles.list_user_profiles(),
                "profile": user_profiles.load_user_profile(user_name),
            }
        raise ValueError(f"Unsupported user_profiles action: {action}")

    try:
        return api.response(await asyncio.to_thread(_mutate), 200)
    except FileNotFoundError as exc:
        return api.failure(str(exc), 404)
    except (user_profiles.UserProfileError, ValueError) as exc:
        return api.failure(str(exc), 400)


def register_module_routes(app: Any) -> None:
    app.router.add_route("/control/api/modules", list_modules, methods=["GET"])
    app.router.add_route("/control/modules/{name}", serve_module_script, methods=["GET"])
    app.router.add_route("/control/api/access", access_endpoint, methods=["GET", "POST"])
    app.router.add_route("/control/api/user-profiles", user_profiles_endpoint, methods=["GET", "POST"])
    app.router.add_route("/control/api/tunnels", tunnels_endpoint, methods=["GET", "POST"])
    app.router.add_route("/control/api/integrations", integrations_endpoint, methods=["GET", "POST"])
    app.router.add_route("/control/api/runtime", runtime_endpoint, methods=["GET", "POST"])
    app.router.add_route("/control/api/governance", governance_endpoint, methods=["GET", "POST"])
    app.router.add_route("/control/api/diagnostics", diagnostics_endpoint, methods=["GET"])
    app.router.add_route("/control/api/ledger", ledger_endpoint, methods=["GET", "POST"])
    app.router.add_route("/control/api/backups", backups_endpoint, methods=["GET"])
    app.router.add_route("/control/api/backups/restore", restore_backup_endpoint, methods=["POST"])
    app.router.add_route("/control/api/plans", plans_endpoint, methods=["GET", "POST"])
    app.router.add_route("/control/api/plans/{plan_id}", plans_detail_endpoint, methods=["GET"])
