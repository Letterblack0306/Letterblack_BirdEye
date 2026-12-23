"""EYES configuration loader for BirdEye workspace, memory, and skills roots.

EYES is deliberately a small, read-only configuration layer. It loads the
three domain files in config/ and combines them into the existing
BirdEye ``roots`` shape. It does not scan, copy, move, delete, or modify source
files. The existing ``config.json`` remains available as a rollback/fallback
until the migration is explicitly adopted by the runtime.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import socket
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any


EYE_ROOT = Path(__file__).resolve().parents[2]
EYE_WORKSPACE_PATH = EYE_ROOT / "config" / "eye_workspace.json"
EYE_MEMORY_PATH = EYE_ROOT / "config" / "eye_memory.json"
EYE_SKILLS_PATH = EYE_ROOT / "config" / "eye_skills.json"
EYE_CONFIG_PATH = EYE_ROOT / "config" / "config.json"

SOURCE_CATEGORIES = ("built-in-agent", "custom-user", "birdeye-operational", "project-memory-plans")
AGENT_SOURCE_DEFINITIONS_VERSION = 1
AGENT_SOURCE_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "agent": "antigravity-cli",
        "source_category": "built-in-agent",
        "source_class": "agent-runtime",
        "windows": (".gemini", "antigravity-cli", "brain"),
        "linux": (".gemini", "antigravity-cli", "brain"),
    },
    {
        "agent": "codex",
        "source_category": "built-in-agent",
        "source_class": "agent-runtime",
        "windows": (".codex", "sessions"),
        "linux": (".codex", "sessions"),
    },
    {
        "agent": "codex-logs",
        "source_category": "built-in-agent",
        "source_class": "agent-runtime",
        "windows": ("Documents", "Codex"),
        "linux": None,
    },
    {
        "agent": "claude",
        "source_category": "built-in-agent",
        "source_class": "agent-runtime",
        "windows": (".claude", "projects"),
        "linux": (".claude", "projects"),
    },
    {
        "agent": "cline",
        "source_category": "built-in-agent",
        "source_class": "agent-runtime",
        "windows": (".cline", "data"),
        "linux": (".cline", "data"),
    },
    {
        "agent": "opencode",
        "source_category": "built-in-agent",
        "source_class": "agent-runtime",
        "windows": (".local", "share", "opencode"),
        "linux": (".local", "share", "opencode"),
    },
    {
        "agent": "powershell-terminal",
        "source_category": "built-in-agent",
        "source_class": "terminal-history",
        "windows": ("AppData", "Roaming", "Microsoft", "Windows", "PowerShell", "PSReadLine", "ConsoleHost_history.txt"),
        "linux": None,
    },
)


def classify_memory_source(source: dict[str, Any]) -> str:
    explicit = str(source.get("source_category") or "").strip().lower()
    if explicit in SOURCE_CATEGORIES:
        return explicit
    if str(source.get("kind") or "").strip().lower() == "remote-mcp-memory":
        return "project-memory-plans"
    sclass = str(source.get("source_class") or "").strip().lower()
    if sclass in {"birdeye-operational", "decision-ledger"}:
        return "birdeye-operational"
    if sclass in {"project-plans", "project-memory-plans"}:
        return "project-memory-plans"
    if sclass in {"user-path", "custom-user"}:
        return "custom-user"
    return "built-in-agent"


def _load_registry_config(config_path: Path | None = None) -> tuple[dict[str, Any] | None, str | None]:
    target = config_path or EYE_CONFIG_PATH
    from source.adapters.machine_ssh_target import _load_config_result
    return _load_config_result(target)


def resolve_memory_source(
    source: dict[str, Any],
    *,
    registry_config: dict[str, Any] | None = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """Resolve a single Memory source preserving remote paths and diagnosing unresolved machines."""
    raw_path = str(source.get("path") or "").strip()
    machine = source.get("machine")
    source_category = classify_memory_source(source)
    if str(source.get("kind") or "").strip().lower() == "remote-mcp-memory":
        return {
            **source,
            "source_category": source_category,
            "resolution_status": "remote-mcp",
        }
    if machine is None or (isinstance(machine, str) and not machine.strip()):
        resolved = str(_configured_path(raw_path)) if raw_path else raw_path
        return {
            **source,
            "source_category": source_category,
            "path": resolved,
            "resolution_status": "local",
        }

    cfg = registry_config
    cfg_err: str | None = None
    if cfg is None:
        cfg, cfg_err = _load_registry_config(config_path)
    if cfg is None:
        return {
            **source,
            "source_category": source_category,
            "path": raw_path,
            "resolution_status": "unresolved",
            "resolution_error": cfg_err or "Machine configuration unavailable",
        }
    from source.adapters.machine_ssh_target import resolve_machine_identity
    identity = resolve_machine_identity(machine, config=cfg)
    status = identity["status"]
    if status == "local":
        resolved = str(_configured_path(raw_path)) if raw_path else raw_path
        return {**source, "source_category": source_category, "path": resolved, "resolution_status": "local"}
    if status == "remote":
        return {**source, "source_category": source_category, "path": raw_path, "resolution_status": "remote"}
    return {
        **source,
        "source_category": source_category,
        "path": raw_path,
        "resolution_status": "unresolved",
        "resolution_error": identity.get("message") or f"Unregistered machine identity '{machine}'",
    }


def _agent_definition_subpath(defn: dict[str, Any], os_name: str) -> tuple[str, ...] | None:
    key = "windows" if os_name.casefold().startswith("win") else "linux"
    sub = defn.get(key)
    return tuple(sub) if sub else None


def _join_os_path(base: str, parts: tuple[str, ...], os_name: str) -> str:
    if os_name.casefold().startswith("win"):
        return str(PureWindowsPath(base).joinpath(*parts))
    return str(PurePosixPath(base).joinpath(*parts))


def resolve_builtin_agent_sources(
    machine: Any,
    *,
    users: list[str] | None = None,
    definitions: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
    config: dict[str, Any] | None = None,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """Resolve versioned built-in agent directories for a registered machine and user profiles."""
    cfg = config
    if cfg is None:
        cfg, cfg_err = _load_registry_config(config_path)
        if cfg is None:
            return {"ok": False, "status": "UNRESOLVED", "error": "SSH_TARGET_CONFIGURATION", "message": cfg_err}

    from source.adapters.machine_ssh_target import resolve_machine_identity, run_ssh_program

    identity = resolve_machine_identity(machine, config=cfg)
    if identity["status"] == "unresolved":
        return {
            "ok": False,
            "status": "UNRESOLVED",
            "error": identity.get("error", "SSH_TARGET_UNAVAILABLE"),
            "message": identity.get("message"),
            "machine": machine,
        }

    defs = list(definitions if definitions is not None else AGENT_SOURCE_DEFINITIONS)
    serial_defs = [
        {"agent": d["agent"], "source_category": d["source_category"], "source_class": d["source_class"],
         "windows": list(d["windows"]) if d.get("windows") else None,
         "linux": list(d["linux"]) if d.get("linux") else None}
        for d in defs
    ]
    req_users = [str(u).strip() for u in (users or []) if isinstance(u, str) and str(u).strip()]

    probe_py = (
        "import os, platform, socket\n"
        "from pathlib import Path\n"
        f"defs = {serial_defs!r}\n"
        f"req_users = {req_users!r}\n"
        "sysname = platform.system()\n"
        "is_win = sysname.lower().startswith('win')\n"
        "home = Path.home()\n"
        "homes = []\n"
        "if req_users:\n"
        "    for u in req_users:\n"
        "        cand = (Path('C:/Users') / u) if is_win else (Path('/home') / u)\n"
        "        if u.lower() == home.name.lower() or cand == home:\n"
        "            homes.append((u, home))\n"
        "        else:\n"
        "            homes.append((u, cand))\n"
        "else:\n"
        "    homes.append((home.name, home))\n"
        "resolved = []\n"
        "for uname, uhome in homes:\n"
        "    for d in defs:\n"
        "        sub = d['windows'] if is_win else d['linux']\n"
        "        if not sub:\n"
        "            continue\n"
        "        target = uhome.joinpath(*sub)\n"
        "        exists = target.exists()\n"
        "        resolved.append({\n"
        "            'agent': d['agent'],\n"
        "            'user': uname,\n"
        "            'source_category': d['source_category'],\n"
        "            'source_class': d['source_class'],\n"
        "            'path': str(target),\n"
        "            'exists': exists,\n"
        "            'status': 'FOUND' if exists else 'NOT FOUND',\n"
        "        })\n"
        "return {'ok': True, 'hostname': socket.gethostname(), 'os': sysname, 'users': [u for u, _ in homes], 'sources': resolved}\n"
    )

    if identity["status"] == "local":
        ns: dict[str, Any] = {}
        exec("def _run_probe():\n" + "\n".join("    " + ln for ln in probe_py.splitlines()), ns)
        res = ns["_run_probe"]()
        res["transport"] = "local"
        res["machine"] = identity["machine"]
        res["definitions_version"] = AGENT_SOURCE_DEFINITIONS_VERSION
        return res

    run_res = run_ssh_program(identity["target"], probe_py, timeout=30)
    if not run_res.get("ok"):
        return run_res
    out = dict(run_res["result"])
    out["transport"] = "lan-ssh"
    out["machine"] = identity["machine"]
    out["definitions_version"] = AGENT_SOURCE_DEFINITIONS_VERSION
    return out


def upsert_memory_sources(
    entries: list[dict[str, Any]],
    *,
    config_path: Path | None = None,
) -> dict[str, Any]:
    """Idempotently register built-in, custom, or operational memory sources without duplicates."""
    target_cfg = config_path or EYE_CONFIG_PATH
    original = target_cfg.read_bytes()
    data = json.loads(original.decode("utf-8-sig"))
    mem_root = next((r for r in data.get("roots", []) if isinstance(r, dict) and r.get("id") == "memory"), None)
    if mem_root is None:
        raise EyeConfigError("memory root must be configured before registering sources")
    existing = list(mem_root.get("sources") or [])

    def _norm_key(item: dict[str, Any]) -> tuple[str, str, str]:
        return (
            classify_memory_source(item),
            str(item.get("machine") or "").strip().casefold(),
            str(item.get("path") or "").strip().casefold(),
        )

    by_id = {str(x.get("id")): idx for idx, x in enumerate(existing) if x.get("id")}
    by_key = {_norm_key(x): idx for idx, x in enumerate(existing)}
    added, updated = 0, 0
    for entry in entries:
        sid = str(entry.get("id") or "").strip()
        if not sid or not str(entry.get("path") or "").strip():
            raise EyeConfigError("Memory source entry requires non-empty 'id' and 'path'")
        clean = dict(entry)
        clean["source_category"] = classify_memory_source(clean)
        key = _norm_key(clean)
        idx = by_id.get(sid)
        if idx is None:
            idx = by_key.get(key)
        if idx is not None:
            existing[idx] = {**existing[idx], **clean}
            by_id[sid] = idx
            by_key[key] = idx
            updated += 1
        else:
            existing.append(clean)
            idx = len(existing) - 1
            by_id[sid] = idx
            by_key[key] = idx
            added += 1

    mem_root["sources"] = existing
    from source.control import control_center_api as api
    orig_root = api.ROOT
    try:
        api.ROOT = target_cfg.parents[1]
        saved, err = api._persist_config_and_eyes(original, data)
    finally:
        api.ROOT = orig_root
    if err:
        raise EyeConfigError(err)
    return {"ok": True, "added": added, "updated": updated, "total": len(existing), "changed": saved != original}


class EyeConfigError(RuntimeError):
    """Raised when an EYES configuration file is missing or invalid."""


def _configured_path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = EYE_ROOT / path
    return path.resolve()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise EyeConfigError(f"missing EYES configuration: {path}") from exc
    except json.JSONDecodeError as exc:
        raise EyeConfigError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise EyeConfigError(f"EYES configuration must be an object: {path}")
    return value


def load_documents() -> dict[str, dict[str, Any]]:
    """Load the three domain-specific EYES JSON documents."""
    return {
        "workspace": _read_json(EYE_WORKSPACE_PATH),
        "memory": _read_json(EYE_MEMORY_PATH),
        "skills": _read_json(EYE_SKILLS_PATH),
    }


def load_config() -> dict[str, Any]:
    """Return the combined configuration in BirdEye's existing root format."""
    documents = load_documents()
    workspace_roots = documents["workspace"].get("roots", [])
    memory_root = documents["memory"].get("root")
    skills_root = documents["skills"].get("root")

    if not isinstance(workspace_roots, list):
        raise EyeConfigError("eye_workspace.json roots must be an array")
    if memory_root is not None and not isinstance(memory_root, dict):
        raise EyeConfigError("eye_memory.json root must be an object or null")
    if skills_root is not None and not isinstance(skills_root, dict):
        raise EyeConfigError("eye_skills.json root must be an object or null")

    workspace_roots = [
        {**root, "path": root["path"].strip() if root["path"].strip().startswith("ssh://") else str(_configured_path(root["path"]))}
        if isinstance(root, dict) and isinstance(root.get("path"), str) and root["path"].strip()
        else root
        for root in workspace_roots
    ]
    registry_cfg, _ = _load_registry_config()
    if memory_root is not None:
        memory_root = {
            **memory_root,
            "path": str(_configured_path(memory_root["path"]))
            if isinstance(memory_root.get("path"), str) and memory_root["path"].strip()
            else memory_root.get("path"),
            "sources": [
                resolve_memory_source(source, registry_config=registry_cfg)
                if isinstance(source, dict) and isinstance(source.get("path"), str) and source["path"].strip()
                else source
                for source in memory_root.get("sources", [])
            ],
        }
    if skills_root is not None:
        skills_root = {
            **skills_root,
            "path": str(_configured_path(skills_root["path"]))
            if isinstance(skills_root.get("path"), str) and skills_root["path"].strip()
            else skills_root.get("path"),
        }
    roots = [
        *workspace_roots,
        *([memory_root] if memory_root is not None else []),
        *([skills_root] if skills_root is not None else []),
    ]
    ids = [root.get("id") for root in roots if isinstance(root, dict)]
    if any(not isinstance(root, dict) for root in roots):
        raise EyeConfigError("EYES roots must contain only objects")
    if len(ids) != len(set(ids)):
        raise EyeConfigError("EYES root ids must be unique")

    return {
        "schema_version": 1,
        "indexes": {
            "shared_vector": {
                "path": str(EYE_ROOT / "eye_Databa" / "eye_memory_query_01.db"),
                "gitignored": True,
                "namespaces": ["memory"],
            },
            "skills_query": {
                "path": str(EYE_ROOT / "eye_Databa" / "eye_skills_query_01.db"),
                "gitignored": True,
                "namespaces": ["skills"],
            }
        },
        "roots": roots,
        "source": "EYES",
        "source_files": {
            "workspace": str(EYE_WORKSPACE_PATH),
            "memory": str(EYE_MEMORY_PATH),
            "skills": str(EYE_SKILLS_PATH),
        },
    }


def validate() -> dict[str, Any]:
    """Validate all EYES files and return a compact summary."""
    config = load_config()
    roots = config["roots"]
    memory = next((root for root in roots if root.get("id") == "memory"), None)
    return {
        "ok": True,
        "source": "EYES",
        "files": config["source_files"],
        "workspace_roots": sum(1 for root in roots if root.get("class") == "workspace"),
        "memory_sources": len(memory.get("sources", [])) if memory else 0,
        "skills_roots": sum(1 for root in roots if root.get("id") == "skills"),
        "index_path": config["indexes"]["shared_vector"]["path"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and print the EYES configuration map.")
    parser.add_argument("--json", action="store_true", help="print the combined configuration")
    args = parser.parse_args()
    try:
        result = load_config() if args.json else validate()
    except EyeConfigError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())