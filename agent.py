from __future__ import annotations

import argparse
import fnmatch
import hashlib
import heapq
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

try:
    import yaml
except ImportError:  # pragma: no cover - fallback is exercised only without PyYAML.
    yaml = None

ROOT = Path(__file__).resolve().parent
STATE_DIR = Path(os.environ.get("BIRDEYE_LOCAL_STATE_ROOT", str(ROOT / "state")))
CONFIG_PATH = ROOT / "config" / "config.json"
GOVERNANCE_PATH = ROOT / "config" / "governance.json"
DATABASE_PATH = STATE_DIR / "workspace.db"
PROGRESS_PATH = STATE_DIR / "trace_progress.json"
SUMMARY_PATH = STATE_DIR / "workspace_trace.json"
LAST_SEARCH_PATH = STATE_DIR / "last_search.json"


def configured_path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()
LEGACY_RETIREMENT_PATH = STATE_DIR / "eyes_legacy_retired.json"

STATE_FILE_SCHEMA_VERSION = 1


def legacy_storage_retired() -> bool:
    """Return whether the persisted EYES retirement switch is active."""
    try:
        value = json.loads(LEGACY_RETIREMENT_PATH.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return False
    return isinstance(value, dict) and value.get("retired") is True

_AUTHORIZED_TRACE_TOP_FIELDS: frozenset[str] = frozenset({
    "run_id",
    "status",
    "started_at",
    "completed_at",
    "elapsed_seconds",
    "mode",
    "database",
    "knowledge_roots",
    "statistics",
    "schema_version",
})

_AUTHORIZED_TRACE_STATISTICS_FIELDS: frozenset[str] = frozenset({
    "files_seen_this_run",
    "files_hashed_this_run",
    "files_cached_this_run",
    "files_large_this_run",
    "files_unreadable_this_run",
    "metadata_errors_this_run",
    "bytes_seen_this_run",
    "bytes_hashed_this_run",
    "files_per_second",
    "indexed_file_count",
    "indexed_total_bytes",
    "indexed_hashed_records",
    "reconciled",
    "reconciliation_blocked_reason",
})

_AUTHORIZED_PROGRESS_FIELDS: frozenset[str] = frozenset({
    "run_id",
    "status",
    "updated_at",
    "started_at",
    "elapsed_seconds",
    "current_root",
    "current_file",
    "files_seen",
    "files_hashed",
    "files_cached",
    "files_large",
    "files_unreadable",
    "metadata_errors",
    "bytes_seen",
    "bytes_hashed",
    "files_per_second",
    "database",
    "reconciled",
    "reconciliation_blocked_reason",
    "schema_version",
})


_ALLOWED_ROOT_CLASSES: frozenset[str] = frozenset({"workspace", "reference", "knowledge", "memory", "skills"})



class GovernanceError(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Missing required file: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"Top-level JSON must be an object: {path}")
    return value


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Each writer owns its temporary file; concurrent readers see complete JSON.
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(value, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bounded_large_file_sha256(path: Path, initial_stat, limit_bytes: int) -> tuple[str | None, str, str | None]:
    """Stream a large file without loading its contents; reject files changed during the read."""
    name = path.name.lower()
    if not any(name.endswith(suffix) or (suffix + ".") in name
               for suffix in (".db", ".sqlite", ".sqlite3")):
        return None, "too_large", None
    if initial_stat.st_size > limit_bytes:
        return None, "too_large", None
    try:
        digest = sha256_file(path)
        final_stat = path.stat()
        if (final_stat.st_size, final_stat.st_mtime_ns) != (initial_stat.st_size, initial_stat.st_mtime_ns):
            return None, "unreadable", "File changed during streaming SHA-256; retry when stable"
        return digest, "hashed_large", None
    except (OSError, PermissionError) as exc:
        return None, "unreadable", f"{type(exc).__name__}: {exc}"


def human_bytes(value: int | float) -> str:
    number = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(number) < 1024 or unit == "PB":
            return f"{int(number)} {unit}" if unit == "B" else f"{number:.2f} {unit}"
        number /= 1024
    return f"{number:.2f} PB"


def human_duration(seconds: float) -> str:
    remaining = max(0, int(seconds))
    days, remaining = divmod(remaining, 86400)
    hours, remaining = divmod(remaining, 3600)
    minutes, remaining = divmod(remaining, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours:02d}h")
    if minutes or hours or days:
        parts.append(f"{minutes:02d}m")
    parts.append(f"{remaining:02d}s")
    return " ".join(parts)


def shorten(value: str, width: int = 100) -> str:
    if len(value) <= width:
        return value
    usable = width - 3
    left = usable // 2
    return value[:left] + "..." + value[-(usable - left):]


def safe_root_name(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9_.-]+", "-", value.strip()).strip("-.")
    if not normalized:
        raise GovernanceError("Knowledge root name cannot be empty")
    return normalized.lower()


_REFERENCE_METADATA_FIELDS = (
    "id",
    "record_type",
    "source_class",
    "authority_level",
    "verification_status",
    "workspace_scope",
    "execution_status",
    "guard_binding",
)


def reference_metadata(path: Path, content: str) -> tuple[str, dict[str, Any]]:
    """Return safe, structured metadata for a bundled YAML reference mapping."""
    if path.suffix.lower() not in {".yaml", ".yml"}:
        return "not_applicable", {}
    if yaml is None:
        parsed = _fallback_yaml_mapping(content)
    else:
        try:
            parsed = yaml.safe_load(content)
        except yaml.YAMLError:
            return "invalid", {}
    if not isinstance(parsed, dict):
        return "invalid", {}
    return "parsed", {
        field: parsed[field]
        for field in _REFERENCE_METADATA_FIELDS
        if field in parsed
    }


def _fallback_yaml_mapping(content: str) -> dict[str, Any] | None:
    """Parse the small, scalar-and-block mapping subset used by bundled records.

    This is deliberately non-general: it never constructs Python objects or
    interprets YAML tags, and exists only when PyYAML is unavailable.
    """
    lines = [line.rstrip() for line in content.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    result: dict[str, Any] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith((" ", "-")) or ":" not in line:
            return None
        key, value = line.split(":", 1)
        key, value = key.strip(), value.strip()
        if not key:
            return None
        if value:
            scalar = _yaml_scalar(value)
            if scalar is _INVALID_YAML_SCALAR:
                return None
            result[key] = scalar
            index += 1
            continue
        index += 1
        nested: dict[str, Any] = {}
        values: list[Any] = []
        while index < len(lines) and lines[index].startswith("  "):
            child = lines[index].strip()
            if child.startswith("- "):
                scalar = _yaml_scalar(child[2:].strip())
                if scalar is _INVALID_YAML_SCALAR:
                    return None
                values.append(scalar)
            elif ":" in child:
                child_key, child_value = child.split(":", 1)
                scalar = _yaml_scalar(child_value.strip())
                if not child_key.strip() or scalar is _INVALID_YAML_SCALAR:
                    return None
                nested[child_key.strip()] = scalar
            else:
                return None
            index += 1
        result[key] = values if values else nested
    return result


_INVALID_YAML_SCALAR = object()


def _yaml_scalar(value: str) -> Any:
    if value.startswith(("[", "{")) and not value.endswith(("]", "}")):
        return _INVALID_YAML_SCALAR
    if value in {"true", "True"}:
        return True
    if value in {"false", "False"}:
        return False
    if value in {"null", "Null", "NULL", "~"}:
        return None
    if value[:1] in {"'", '"'}:
        if len(value) < 2 or value[-1] != value[0]:
            return _INVALID_YAML_SCALAR
        return value[1:-1]
    return value


@dataclass(frozen=True)
class MemorySource:
    name: str
    path: Path
    source_class: str = "agent-runtime"
    agent: str | None = None
    machine: str | None = None
    source_category: str = "built-in-agent"
    resolution_status: str = "local"


@dataclass(frozen=True)
class KnowledgeRoot:
    name: str
    path: Path
    root_class: str
    enabled: bool = True
    index_enabled: bool = True
    hash_policy: str = "sha256"
    git_enabled: bool = False
    exclusions: tuple[str, ...] = ()
    source_class: str = "filesystem"
    agent: str | None = None
    authority: str = "current"
    sources: tuple[MemorySource, ...] = ()


@dataclass(frozen=True)
class Context:
    config: dict[str, Any]
    governance: dict[str, Any]
    roots: tuple[KnowledgeRoot, ...]

    @classmethod
    def load(cls) -> "Context":
        config = load_json(CONFIG_PATH)
        eyes_is_production_config = CONFIG_PATH.resolve() == (ROOT / "config" / "config.json").resolve()
        if eyes_is_production_config and os.environ.get("BIRDEYE_EYES_ACTIVE", "1").strip().lower() not in {"0", "false", "no"}:
            try:
                from source.indexing.eye import load_config as load_eye_config
                config = load_eye_config()
            except (ImportError, OSError, ValueError, RuntimeError):
                config = load_json(CONFIG_PATH)
        governance = load_json(GOVERNANCE_PATH)
        raw_roots = config.get("roots")
        if raw_roots is None:
            raw_roots = config.get("knowledge_roots")
        if not isinstance(raw_roots, list):
            raise GovernanceError("config.json roots or knowledge_roots must be a list")

        roots: list[KnowledgeRoot] = []
        names: set[str] = set()
        paths: set[str] = set()

        for item in raw_roots:
            if not isinstance(item, dict):
                raise GovernanceError("Each root entry must be an object")
            name = safe_root_name(str(item.get("id", item.get("name", ""))))
            root_class = str(item.get("root_class", item.get("class", "workspace")) or "workspace").strip().lower()
            if root_class not in _ALLOWED_ROOT_CLASSES:
                raise GovernanceError(
                    f"Knowledge root '{name}' has unsupported root_class '{root_class}' "
                    f"(allowed: {', '.join(sorted(_ALLOWED_ROOT_CLASSES))})"
                )

            raw_path = str(item.get("path", "")).strip()
            if not raw_path:
                raise GovernanceError(f"Knowledge root '{name}' has no path")
            path = configured_path(raw_path)
            if name in names:
                raise GovernanceError(f"Duplicate knowledge root name: {name}")
            key = str(path).casefold()
            if key in paths:
                raise GovernanceError(f"Duplicate knowledge root path: {path}")
            enabled = bool(item.get("enabled", True))
            index_enabled = bool(item.get("index", item.get("index_enabled", True)))
            hash_policy = str(item.get("hash", item.get("hash_policy", "sha256")) or "sha256").strip().lower()
            if hash_policy != "sha256":
                raise GovernanceError(f"Knowledge root '{name}' has unsupported hash policy '{hash_policy}'")
            git_enabled = bool(item.get("git", item.get("git_enabled", False)))
            exclusions = tuple(str(value).replace("\\", "/").strip("/") for value in item.get("exclusions", []) if str(value).strip())
            source_class = str(item.get("source_class", "filesystem") or "filesystem").strip().lower()
            agent = item.get("agent")
            if agent is not None:
                agent = str(agent).strip().lower() or None
            authority = str(item.get("authority", "current") or "current").strip().lower()
            if root_class == "memory" and authority != "historical":
                raise GovernanceError(f"Memory root '{name}' must use historical authority")
            sources: list[MemorySource] = []
            for source in item.get("sources", []):
                if not isinstance(source, dict):
                    raise GovernanceError(f"Memory root '{name}' sources must be objects")
                source_name = safe_root_name(str(source.get("id", source.get("name", ""))))
                # Remote MCP sources are resolved by EYES, never as filesystem paths.
                if str(source.get("kind") or "").strip().lower() == "remote-mcp-memory":
                    continue
                source_path_text = str(source.get("path", "")).strip()
                if not source_path_text:
                    raise GovernanceError(f"Memory source '{source_name}' has no path")
                source_machine = source.get("machine")
                if source_machine is not None:
                    source_machine = str(source_machine).strip() or None
                source_class_value = str(source.get("source_class", "agent-runtime") or "agent-runtime").strip().lower()
                source_category = str(source.get("source_category") or "").strip().lower()
                if source_category not in {"built-in-agent", "custom-user", "birdeye-operational"}:
                    if source_class_value in {"birdeye-operational", "decision-ledger"}:
                        source_category = "birdeye-operational"
                    elif source_class_value in {"user-path", "custom-user"}:
                        source_category = "custom-user"
                    else:
                        source_category = "built-in-agent"
                if source_machine:
                    from source.adapters.machine_ssh_target import resolve_machine_identity
                    identity = resolve_machine_identity(source_machine, config=config)
                    res_status = str(source.get("resolution_status") or identity["status"])
                    source_path = configured_path(source_path_text) if identity["status"] == "local" else Path(source_path_text)
                else:
                    res_status = "local"
                    source_path = configured_path(source_path_text)
                source_agent = source.get("agent")
                if source_agent is not None:
                    source_agent = str(source_agent).strip().lower() or None
                sources.append(MemorySource(
                    source_name, source_path, source_class_value, source_agent,
                    source_machine, source_category, res_status,
                ))
            roots.append(KnowledgeRoot(name, path, root_class, enabled, index_enabled, hash_policy, git_enabled, exclusions, source_class, agent, authority, tuple(sources)))
            names.add(name)
            paths.add(key)

        for index, left in enumerate(roots):
            for right in roots[index + 1:]:
                try:
                    left.path.relative_to(right.path)
                except ValueError:
                    pass
                else:
                    raise GovernanceError(f"Overlapping roots: {left.path} is inside {right.path}")
                try:
                    right.path.relative_to(left.path)
                except ValueError:
                    pass
                else:
                    raise GovernanceError(f"Overlapping roots: {right.path} is inside {left.path}")

        return cls(config, governance, tuple(roots))


def matches_any(path_text: str, patterns: list[str]) -> bool:
    normalized = path_text.replace("\\", "/")
    return any(fnmatch.fnmatch(normalized, str(pattern)) for pattern in patterns)


def path_allowed(path_text: str, allowed: list[str]) -> bool:
    normalized = path_text.replace("\\", "/").strip("/")
    for raw in allowed:
        entry = str(raw).replace("\\", "/").strip("/")
        if entry in {"", ".", "*", "**"}:
            return True
        if normalized == entry or normalized.startswith(entry + "/"):
            return True
    return False


def virtual_path(root: KnowledgeRoot, path: Path) -> str:
    try:
        relative = path.resolve().relative_to(root.path).as_posix()
    except (ValueError, OSError) as exc:
        raise GovernanceError(f"Path escapes knowledge root {root.name}: {path}") from exc
    return root.name if relative == "." else f"{root.name}/{relative}"


def split_virtual_path(ctx: Context, value: str) -> tuple[KnowledgeRoot, Path]:
    normalized = value.replace("\\", "/").strip("/")
    root_name, separator, relative = normalized.partition("/")
    if not normalized or not separator:
        raise GovernanceError("Path must begin with a root name and '/'")
    root = next((item for item in ctx.roots if item.name == root_name.lower()), None)
    if root is None:
        available = ", ".join(item.name for item in ctx.roots)
        raise GovernanceError(f"Path must begin with a root name ({available})")
    candidate = (root.path / relative).resolve()
    if root.root_class == "memory" and relative.startswith("sources/"):
        source_name, separator, source_relative = relative[len("sources/"):].partition("/")
        source = next((item for item in root.sources if item.name == source_name.lower()), None)
        if source is None or not separator:
            raise GovernanceError(f"Unknown memory source: {source_name}")
        candidate = (source.path / source_relative).resolve()
        boundary = source.path
    else:
        boundary = root.path
    try:
        candidate.relative_to(boundary)
    except ValueError as exc:
        raise GovernanceError("Path escapes configured knowledge root") from exc
    return root, candidate


def iter_files(ctx: Context, root: KnowledgeRoot) -> Iterable[tuple[Path, str]]:
    if not root.enabled or not root.index_enabled:
        return
    forbidden = list(ctx.governance.get("forbidden_globs", []))
    allowed = list(ctx.governance.get("allowed_read_paths", ["."]))
    scan_roots = [(root.path, "")]
    if root.root_class == "memory":
        scan_roots.extend(
            (source.path, f"sources/{source.name}")
            for source in root.sources
            if source.resolution_status == "local"
        )
    try:
        for scan_root, virtual_prefix in scan_roots:
            if not scan_root.is_dir():
                continue
            for path in scan_root.rglob("*"):
                try:
                    if not path.is_file():
                        continue
                    relative_path = path.relative_to(scan_root).as_posix()
                    relative = f"{virtual_prefix}/{relative_path}" if virtual_prefix else relative_path
                    virtual = f"{root.name}/{relative}"
                except (OSError, PermissionError, ValueError, GovernanceError):
                    continue
                if matches_any(virtual, forbidden) or matches_any(relative, forbidden) or matches_any(relative, list(root.exclusions)) or matches_any(relative, [f"{item}/**" for item in root.exclusions]):
                    continue
                if not path_allowed(relative, allowed):
                    continue
                yield path, virtual
    except (OSError, PermissionError):
        return


def open_database() -> sqlite3.Connection:
    if os.environ.get("BIRDEYE_EPHEMERAL_EXECUTION") == "1" or os.environ.get("BIRDEYE_EXECUTION_CLIENT") == "1":
        raise GovernanceError("execution clients cannot initialize local workspace.db")
    if legacy_storage_retired():
        raise GovernanceError(
            "legacy state\\workspace.db is retired; use the EYES query projection"
        )
    from source.adapters.machine_ssh_target import validate_persistent_storage_path
    raw_state = Path(os.environ.get("BIRDEYE_LOCAL_STATE_ROOT", str(STATE_DIR)))
    cfg_for_check: Path | None = CONFIG_PATH
    try:
        resolved_candidate = raw_state.expanduser().resolve()
        if not resolved_candidate.is_relative_to(ROOT.resolve()) and CONFIG_PATH == (ROOT / "config" / "config.json"):
            sibling_cfg = resolved_candidate.parent / "config" / "config.json"
            cfg_for_check = sibling_cfg if sibling_cfg.is_file() else None
    except (OSError, ValueError):
        pass
    resolved_state = validate_persistent_storage_path(raw_state, config_path=cfg_for_check)
    resolved_db = validate_persistent_storage_path(
        DATABASE_PATH if resolved_state == STATE_DIR.resolve() else resolved_state / "workspace.db",
        config_path=cfg_for_check,
    )
    resolved_state.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(resolved_db, timeout=60)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA temp_store=FILE")
    connection.execute("PRAGMA cache_size=-32768")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            status TEXT NOT NULL,
            resume_requested INTEGER NOT NULL DEFAULT 0,
            files_seen INTEGER NOT NULL DEFAULT 0,
            files_hashed INTEGER NOT NULL DEFAULT 0,
            files_cached INTEGER NOT NULL DEFAULT 0,
            files_large INTEGER NOT NULL DEFAULT 0,
            files_unreadable INTEGER NOT NULL DEFAULT 0,
            metadata_errors INTEGER NOT NULL DEFAULT 0,
            bytes_seen INTEGER NOT NULL DEFAULT 0,
            bytes_hashed INTEGER NOT NULL DEFAULT 0,
            current_root TEXT,
            current_file TEXT,
            error TEXT
        );

        CREATE TABLE IF NOT EXISTS files (
            root TEXT NOT NULL,
            path TEXT NOT NULL,
            physical_path TEXT NOT NULL,
            size INTEGER NOT NULL,
            modified_ns INTEGER NOT NULL,
            sha256 TEXT,
            content TEXT,
            hash_status TEXT NOT NULL,
            error TEXT,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            last_seen_run TEXT NOT NULL,
            PRIMARY KEY(root, path)
        );

        CREATE TABLE IF NOT EXISTS roots (
            root TEXT PRIMARY KEY,
            path TEXT NOT NULL,
            root_class TEXT NOT NULL,
            enabled INTEGER NOT NULL,
            index_enabled INTEGER NOT NULL,
            hash_policy TEXT NOT NULL,
            git_enabled INTEGER NOT NULL,
            exclusions_json TEXT NOT NULL,
            config_sha256 TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS root_runs (
            run_id TEXT NOT NULL,
            root TEXT NOT NULL,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            status TEXT NOT NULL,
            error TEXT,
            PRIMARY KEY(run_id, root)
        );

        CREATE INDEX IF NOT EXISTS idx_files_sha256 ON files(sha256);
        CREATE INDEX IF NOT EXISTS idx_files_run ON files(last_seen_run);
        CREATE INDEX IF NOT EXISTS idx_files_root ON files(root);
        CREATE INDEX IF NOT EXISTS idx_files_path ON files(path);
        """
    )
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(files)")}
    if "content" not in columns:
        connection.execute("ALTER TABLE files ADD COLUMN content TEXT")
    connection.commit()
    return connection


def sync_root_registry(connection: sqlite3.Connection, ctx: Context) -> None:
    """Persist the explicit root policies without making the DB authoritative."""
    raw_roots = ctx.config.get("roots")
    if raw_roots is None and "knowledge_roots" in ctx.config:
        raw_roots = ctx.config["knowledge_roots"]
    if isinstance(raw_roots, list):
        configured_names = {
            safe_root_name(str(item.get("id", item.get("name", ""))))
            for item in raw_roots
            if isinstance(item, dict) and (item.get("id") or item.get("name"))
        }
        if configured_names:
            placeholders = ",".join("?" for _ in configured_names)
            names = tuple(sorted(configured_names))
            connection.execute(
                f"DELETE FROM files WHERE root NOT IN ({placeholders})", names
            )
            connection.execute(
                f"DELETE FROM roots WHERE root NOT IN ({placeholders})", names
            )
            connection.execute(
                f"DELETE FROM root_runs WHERE root NOT IN ({placeholders})", names
            )
            connection.execute(
                f"UPDATE runs SET current_root=NULL,current_file=NULL,error=NULL "
                f"WHERE current_file IS NOT NULL AND "
                f"(current_root IS NULL OR current_root NOT IN ({placeholders}))",
                names,
            )
        else:
            connection.execute("DELETE FROM files")
            connection.execute("DELETE FROM roots")
            connection.execute("DELETE FROM root_runs")
            connection.execute(
                "UPDATE runs SET current_root=NULL,current_file=NULL,error=NULL "
                "WHERE current_root IS NOT NULL OR current_file IS NOT NULL"
            )

    now = utc_now()
    for root in ctx.roots:
        policy = {
            "id": root.name,
            "path": str(root.path),
            "root_class": root.root_class,
            "enabled": root.enabled,
            "index": root.index_enabled,
            "hash": root.hash_policy,
            "git": root.git_enabled,
            "exclusions": list(root.exclusions),
            "source_class": root.source_class,
            "agent": root.agent,
            "authority": root.authority,
            "sources": [
                {
                    "id": source.name,
                    "path": str(source.path),
                    "source_class": source.source_class,
                    "agent": source.agent,
                }
                for source in root.sources
            ],
        }
        config_hash = hashlib.sha256(
            json.dumps(policy, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        connection.execute(
            """
            INSERT INTO roots(root,path,root_class,enabled,index_enabled,hash_policy,
                              git_enabled,exclusions_json,config_sha256,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(root) DO UPDATE SET
                path=excluded.path,
                root_class=excluded.root_class,
                enabled=excluded.enabled,
                index_enabled=excluded.index_enabled,
                hash_policy=excluded.hash_policy,
                git_enabled=excluded.git_enabled,
                exclusions_json=excluded.exclusions_json,
                config_sha256=excluded.config_sha256,
                updated_at=excluded.updated_at
            """,
            (
                root.name, str(root.path), root.root_class, int(root.enabled),
                int(root.index_enabled), root.hash_policy, int(root.git_enabled),
                json.dumps(list(root.exclusions), separators=(",", ":")), config_hash, now,
            ),
        )
    connection.commit()


@dataclass
class TraceStats:
    started: float
    started_at: str
    current_root: str = ""
    current_file: str = ""
    files_seen: int = 0
    files_hashed: int = 0
    files_cached: int = 0
    files_large: int = 0
    files_unreadable: int = 0
    metadata_errors: int = 0
    bytes_seen: int = 0
    bytes_hashed: int = 0

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def rate(self) -> float:
        elapsed = self.elapsed()
        return self.files_seen / elapsed if elapsed else 0.0


def activity_bar(value: int, width: int = 28) -> str:
    chars = ["-"] * width
    chars[value % width] = "#"
    return "[" + "".join(chars) + "]"


def print_progress(stats: TraceStats, newline: bool = False) -> None:
    line1 = (
        f"{activity_bar(stats.files_seen)} Files: {stats.files_seen:,} | "
        f"Hashed: {stats.files_hashed:,} | Cache: {stats.files_cached:,} | "
        f"Large: {stats.files_large:,} | Unreadable: {stats.files_unreadable:,}"
    )
    line2 = (
        f"Root: {stats.current_root or '-'} | Data: {human_bytes(stats.bytes_seen)} | "
        f"Hashed data: {human_bytes(stats.bytes_hashed)} | "
        f"Elapsed: {human_duration(stats.elapsed())} | Rate: {stats.rate():.2f} files/s"
    )
    line3 = f"File: {shorten(stats.current_file or '-')}"
    if sys.stdout.isatty():
        print("\r\033[2K" + line1 + "\n\033[2K" + line2 + "\n\033[2K" + line3, end="", flush=True)
        if newline:
            print()
        else:
            print("\033[2A", end="", flush=True)
    else:
        print(line1)
        print(line2)
        print(line3)


def progress_payload(
    run_id: str,
    stats: TraceStats,
    status: str,
    reconciled: bool | None = None,
    reconciliation_blocked_reason: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "run_id": run_id,
        "status": status,
        "updated_at": utc_now(),
        "started_at": stats.started_at,
        "elapsed_seconds": round(stats.elapsed(), 3),
        "current_root": stats.current_root,
        "current_file": stats.current_file,
        "files_seen": stats.files_seen,
        "files_hashed": stats.files_hashed,
        "files_cached": stats.files_cached,
        "files_large": stats.files_large,
        "files_unreadable": stats.files_unreadable,
        "metadata_errors": stats.metadata_errors,
        "bytes_seen": stats.bytes_seen,
        "bytes_hashed": stats.bytes_hashed,
        "files_per_second": round(stats.rate(), 3),
        "database": str(DATABASE_PATH),
        "schema_version": STATE_FILE_SCHEMA_VERSION,
    }
    if reconciled is not None:
        payload["reconciled"] = reconciled
    if reconciliation_blocked_reason is not None:
        payload["reconciliation_blocked_reason"] = reconciliation_blocked_reason
    return payload


def _reconciliation_blocked_reason(stats: TraceStats) -> str | None:
    expected = (
        stats.files_hashed
        + stats.files_cached
        + stats.files_large
        + stats.files_unreadable
    )
    if expected != stats.files_seen:
        return (
            f"files_seen ({stats.files_seen}) does not equal "
            f"hashed ({stats.files_hashed}) + cached ({stats.files_cached}) + "
            f"large ({stats.files_large}) + unreadable ({stats.files_unreadable})"
        )
    return None


def update_run(
    connection: sqlite3.Connection,
    run_id: str,
    stats: TraceStats,
    status: str,
    completed_at: str | None = None,
    error: str | None = None,
) -> None:
    connection.execute(
        """
        UPDATE runs SET
            completed_at=?, status=?, files_seen=?, files_hashed=?,
            files_cached=?, files_large=?, files_unreadable=?,
            metadata_errors=?, bytes_seen=?, bytes_hashed=?,
            current_root=?, current_file=?, error=?
        WHERE run_id=?
        """,
        (
            completed_at, status, stats.files_seen, stats.files_hashed,
            stats.files_cached, stats.files_large, stats.files_unreadable,
            stats.metadata_errors, stats.bytes_seen, stats.bytes_hashed,
            stats.current_root, stats.current_file, error, run_id,
        ),
    )



def index_file_event(
    ctx: Context,
    root: KnowledgeRoot,
    physical_path: Path,
    virtual: str,
    *,
    run_id: str,
    deleted: bool = False,
) -> dict[str, Any]:
    """Incrementally update a single file row in the live SQLite index.

    The live filesystem watcher calls this so workspace.db stays current
    without a full re-scan. It reuses the same files table and write path as
    trace_workspace -- there is no second index and no second write authority.
    """
    if deleted:
        connection = open_database()
        try:
            connection.execute(
                "DELETE FROM files WHERE root=? AND path=?", (root.name, virtual)
            )
            connection.commit()
            return {"ok": True, "action": "deleted", "root": root.name, "path": virtual}
        finally:
            connection.close()

    max_bytes = int(ctx.config.get("max_file_bytes", 5_000_000))
    try:
        stat = physical_path.stat()
    except (OSError, PermissionError):
        return {"ok": False, "action": "unreadable", "root": root.name, "path": virtual}
    size = int(stat.st_size)
    modified_ns = int(stat.st_mtime_ns)
    file_hash: str | None = None
    file_content: str | None = None
    status = "unhashed"
    error: str | None = None
    if size > max_bytes:
        file_hash, status, error = bounded_large_file_sha256(
            physical_path, stat, int(ctx.config.get("max_large_hash_bytes", 512_000_000))
        )
    else:
        try:
            raw_data = physical_path.read_bytes()
            try:
                file_content = raw_data.decode("utf-8")
            except UnicodeDecodeError:
                file_content = None
            file_hash = sha256_file(physical_path)
            status = "hashed"
        except (OSError, PermissionError) as exc:
            status = "unreadable"
            error = f"{type(exc).__name__}: {exc}"

    now = utc_now()
    connection = open_database()
    try:
        connection.execute(
            """
            INSERT INTO files(
                root,path,physical_path,size,modified_ns,sha256,content,hash_status,error,
                first_seen_at,last_seen_at,last_seen_run
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(root,path) DO UPDATE SET
                physical_path=excluded.physical_path,
                size=excluded.size,
                modified_ns=excluded.modified_ns,
                sha256=excluded.sha256,
                content=excluded.content,
                hash_status=excluded.hash_status,
                error=excluded.error,
                last_seen_at=excluded.last_seen_at,
                last_seen_run=excluded.last_seen_run
            """,
            (
            root.name, virtual, str(physical_path), size, modified_ns, file_hash, file_content,
                status, error, now, now, run_id,
            ),
        )
        connection.commit()
        return {
            "ok": True, "action": "upserted", "root": root.name, "path": virtual,
            "hash_status": status,
        }
    finally:
        if connection is not None:
            connection.close()


def reconcile_roots(
    ctx: Context,
    roots: list[str] | tuple[str, ...] | set[str],
    *,
    progress_every: int | None = None,
    checkpoint_every: int | None = None,
) -> dict[str, Any]:
    requested = {safe_root_name(name) for name in roots}
    known = {root.name: root for root in ctx.roots}
    unknown = requested - set(known)
    if unknown:
        raise GovernanceError(f"Unknown roots: {sorted(unknown)}")

    selected = tuple(root for root in ctx.roots if root.name in requested)
    scoped = Context(
        config=ctx.config,
        governance=ctx.governance,
        roots=selected,
    )
    return trace_workspace(
        scoped,
        progress_every=progress_every,
        checkpoint_every=checkpoint_every,
    )

def trace_workspace(
    ctx: Context,
    *,
    resume: bool = False,
    progress_every: int | None = None,
    checkpoint_every: int | None = None,
) -> dict[str, Any]:
    # One canonical workspace.db writer per process/machine. The lock spans
    # scanning and final reconciliation; competing jobs never touch SQLite.
    import contextlib
    if os.name == "nt":
        import msvcrt
    else:
        import fcntl
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = STATE_DIR / "workspace-index.lock"
    with open(lock_path, "a+b") as lock:
        lock.seek(0, os.SEEK_END)
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("INDEX_ALREADY_RUNNING: another BirdEye indexing run owns the workspace database") from exc
        try:
            return _trace_workspace_unlocked(
                ctx, resume=resume,
                progress_every=progress_every, checkpoint_every=checkpoint_every)
        finally:
            lock.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _trace_workspace_unlocked(
    ctx: Context,
    *,
    resume: bool = False,
    progress_every: int | None = None,
    checkpoint_every: int | None = None,
) -> dict[str, Any]:
    max_bytes = int(ctx.config.get("max_file_bytes", 5_000_000))
    progress_every = max(1, int(progress_every or ctx.config.get("progress_every_files", 250)))
    checkpoint_every = max(1, int(checkpoint_every or ctx.config.get("checkpoint_every_files", 1000)))
    run_id = uuid.uuid4().hex
    stats = TraceStats(time.monotonic(), utc_now())
    connection = open_database()
    sync_root_registry(connection, ctx)
    connection.execute(
        "INSERT INTO runs(run_id, started_at, status, resume_requested) VALUES(?, ?, 'running', ?)",
        (run_id, stats.started_at, int(resume)),
    )
    connection.executemany(
        "INSERT INTO root_runs(run_id, root, started_at, status) VALUES(?, ?, ?, 'running')",
        [(run_id, root.name, stats.started_at) for root in ctx.roots],
    )
    connection.commit()
    write_json(PROGRESS_PATH, progress_payload(run_id, stats, "starting"))

    try:
        for root in ctx.roots:
            stats.current_root = root.name
            if not root.enabled or not root.index_enabled:
                connection.execute(
                    "UPDATE root_runs SET status='excluded', completed_at=? WHERE run_id=? AND root=?",
                    (utc_now(), run_id, root.name),
                )
                connection.commit()
                continue
            for path, virtual in iter_files(ctx, root):
                stats.current_file = virtual
                try:
                    stat = path.stat()
                except (OSError, PermissionError):
                    stats.metadata_errors += 1
                    continue

                size = int(stat.st_size)
                modified_ns = int(stat.st_mtime_ns)
                stats.files_seen += 1
                stats.bytes_seen += size

                existing = connection.execute(
                    "SELECT size, modified_ns, sha256, content, hash_status FROM files WHERE root=? AND path=?",
                    (root.name, virtual),
                ).fetchone()

                file_hash: str | None = None
                file_content: str | None = None
                status = "unhashed"
                error: str | None = None

                if size > max_bytes:
                    if size > int(ctx.config.get("max_large_hash_bytes", 512_000_000)):
                        status = "too_large"
                        stats.files_large += 1
                    elif (
                        existing is not None
                        and int(existing["size"]) == size
                        and int(existing["modified_ns"]) == modified_ns
                        and existing["sha256"]
                        and existing["hash_status"] in ("hashed_large", "cached_large")
                    ):
                        file_hash = str(existing["sha256"])
                        status = "cached_large"
                        stats.files_cached += 1
                    else:
                        file_hash, status, error = bounded_large_file_sha256(
                            path, stat, int(ctx.config.get("max_large_hash_bytes", 512_000_000))
                        )
                        if status == "hashed_large":
                            stats.files_hashed += 1
                            stats.bytes_hashed += size
                        elif status == "unreadable":
                            stats.files_unreadable += 1
                elif (
                    existing is not None
                    and int(existing["size"]) == size
                    and int(existing["modified_ns"]) == modified_ns
                    and existing["sha256"]
                    and existing["content"] is not None
                ):
                    file_hash = str(existing["sha256"])
                    file_content = existing["content"]
                    status = "cached"
                    stats.files_cached += 1
                else:
                    try:
                        raw_data = path.read_bytes()
                        try:
                            file_content = raw_data.decode("utf-8")
                        except UnicodeDecodeError:
                            file_content = None
                        file_hash = sha256_file(path)
                        status = "hashed"
                        stats.files_hashed += 1
                        stats.bytes_hashed += size
                    except (OSError, PermissionError) as exc:
                        status = "unreadable"
                        error = f"{type(exc).__name__}: {exc}"
                        stats.files_unreadable += 1

                now = utc_now()
                connection.execute(
                    """
                    INSERT INTO files(
                        root,path,physical_path,size,modified_ns,sha256,content,hash_status,error,
                        first_seen_at,last_seen_at,last_seen_run
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(root,path) DO UPDATE SET
                        physical_path=excluded.physical_path,
                        size=excluded.size,
                        modified_ns=excluded.modified_ns,
                        sha256=excluded.sha256,
                        content=excluded.content,
                        hash_status=excluded.hash_status,
                        error=excluded.error,
                        last_seen_at=excluded.last_seen_at,
                        last_seen_run=excluded.last_seen_run
                    """,
                    (
                        root.name, virtual, str(path), size, modified_ns, file_hash, file_content,
                        status, error, now, now, run_id,
                    ),
                )

                if stats.files_seen % progress_every == 0:
                    print_progress(stats)
                    update_run(connection, run_id, stats, "running")
                    write_json(PROGRESS_PATH, progress_payload(run_id, stats, "running"))

                if stats.files_seen % checkpoint_every == 0:
                    update_run(connection, run_id, stats, "checkpoint_saved")
                    connection.commit()
                    write_json(PROGRESS_PATH, progress_payload(run_id, stats, "checkpoint_saved"))

            print_progress(stats, newline=True)
            update_run(connection, run_id, stats, f"root_completed:{root.name}")
            connection.execute(
                "UPDATE root_runs SET status='completed', completed_at=? WHERE run_id=? AND root=?",
                (utc_now(), run_id, root.name),
            )
            connection.commit()

        root_names = [root.name for root in ctx.roots]
        if root_names:
            placeholders = ",".join("?" for _ in root_names)
            connection.execute(
                f"DELETE FROM files WHERE root IN ({placeholders}) AND last_seen_run<>?",
                (*root_names, run_id),
            )
        completed_at = utc_now()
        connection.commit()

        totals = connection.execute(
            """
            SELECT COUNT(*) AS count, COALESCE(SUM(size),0) AS bytes,
                   SUM(CASE WHEN sha256 IS NOT NULL THEN 1 ELSE 0 END) AS hashed
            FROM files
            """
        ).fetchone()

        reconciliation_blocked_reason = _reconciliation_blocked_reason(stats)
        reconciled = reconciliation_blocked_reason is None
        final_status = "completed" if reconciled else "finished_with_gaps"

        summary = {
            "run_id": run_id,
            "status": final_status,
            "started_at": stats.started_at,
            "completed_at": completed_at,
            "elapsed_seconds": round(stats.elapsed(), 3),
            "mode": "sqlite-read-only-knowledge-index",
            "database": str(DATABASE_PATH),
            "schema_version": STATE_FILE_SCHEMA_VERSION,
            "knowledge_roots": [
                {"name": root.name, "path": str(root.path), "root_class": root.root_class}
                for root in ctx.roots
            ],
            "statistics": {
                "files_seen_this_run": stats.files_seen,
                "files_hashed_this_run": stats.files_hashed,
                "files_cached_this_run": stats.files_cached,
                "files_large_this_run": stats.files_large,
                "files_unreadable_this_run": stats.files_unreadable,
                "metadata_errors_this_run": stats.metadata_errors,
                "bytes_seen_this_run": stats.bytes_seen,
                "bytes_hashed_this_run": stats.bytes_hashed,
                "files_per_second": round(stats.rate(), 3),
                "indexed_file_count": int(totals["count"]),
                "indexed_total_bytes": int(totals["bytes"]),
                "indexed_hashed_records": int(totals["hashed"] or 0),
                "reconciled": reconciled,
                "reconciliation_blocked_reason": reconciliation_blocked_reason,
            },
        }
        write_json(SUMMARY_PATH, summary)
        update_run(connection, run_id, stats, final_status, completed_at)
        connection.execute(
            "UPDATE root_runs SET status=?, completed_at=? WHERE run_id=? AND completed_at IS NULL",
            ("completed" if reconciled else "partial", completed_at, run_id),
        )
        connection.commit()
        write_json(PROGRESS_PATH, progress_payload(run_id, stats, final_status, reconciled, reconciliation_blocked_reason))
        print_progress(stats, newline=True)
        print("\nTrace completed successfully.")
        print(f"Database: {DATABASE_PATH}")
        print(f"Files: {stats.files_seen:,}")
        print(f"Data: {human_bytes(stats.bytes_seen)}")
        print(f"Elapsed: {human_duration(stats.elapsed())}")
        return summary

    except KeyboardInterrupt:
        update_run(connection, run_id, stats, "interrupted", utc_now(), "KeyboardInterrupt")
        connection.execute(
            "UPDATE root_runs SET status='failed', completed_at=?, error=? WHERE run_id=? AND completed_at IS NULL",
            (utc_now(), "KeyboardInterrupt", run_id),
        )
        connection.commit()
        write_json(PROGRESS_PATH, progress_payload(run_id, stats, "interrupted"))
        print_progress(stats, newline=True)
        print("\nTrace interrupted safely.")
        print("Resume with: python .\\agent.py trace --resume")
        raise
    except Exception as exc:
        update_run(connection, run_id, stats, "failed", utc_now(), f"{type(exc).__name__}: {exc}")
        error = f"{type(exc).__name__}: {exc}"
        connection.execute(
            "UPDATE root_runs SET status='failed', completed_at=?, error=? WHERE run_id=? AND completed_at IS NULL",
            (utc_now(), error, run_id),
        )
        connection.commit()
        write_json(PROGRESS_PATH, progress_payload(run_id, stats, "failed"))
        raise
    finally:
        if connection is not None:
            connection.close()


def inspect_file(ctx: Context, value: str, start_line: int | None = None, end_line: int | None = None) -> dict[str, Any]:
    for name, line in (("start_line", start_line), ("end_line", end_line)):
        if line is not None and (isinstance(line, bool) or not isinstance(line, int)):
            raise ValueError(f"{name} must be an integer or null")
    candidate_abs = Path(value).expanduser()
    if candidate_abs.is_absolute():
        path = candidate_abs.resolve()
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"File does not exist: {value}")
        matched_root = next(
            (r for r in ctx.roots if path.is_relative_to(r.path)),
            None,
        )
        forbidden = list(ctx.governance.get("forbidden_globs", []))
        if matched_root is not None:
            root = matched_root
            virtual = virtual_path(root, path)
            relative = virtual.split("/", 1)[1]
            if matches_any(virtual, forbidden) or matches_any(relative, forbidden):
                raise GovernanceError(f"Read blocked by forbidden pattern: {virtual}")
            if not path_allowed(relative, list(ctx.governance.get("allowed_read_paths", ["."]))):
                raise GovernanceError(f"Read path not allowlisted: {virtual}")
            root_label = root.name
        else:
            posix = path.as_posix()
            if matches_any(posix, forbidden) or matches_any(path.name, forbidden):
                raise GovernanceError(f"Read blocked by forbidden pattern: {posix}")
            virtual = str(path)
            root_label = "local"
    else:
        root, path = split_virtual_path(ctx, value)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"File does not exist: {value}")
        virtual = virtual_path(root, path)
        relative = virtual.split("/", 1)[1]
        forbidden = list(ctx.governance.get("forbidden_globs", []))
        if matches_any(virtual, forbidden) or matches_any(relative, forbidden):
            raise GovernanceError(f"Read blocked by forbidden pattern: {virtual}")
        if not path_allowed(relative, list(ctx.governance.get("allowed_read_paths", ["."]))):
            raise GovernanceError(f"Read path not allowlisted: {virtual}")
        root_label = root.name
    max_bytes = int(ctx.config.get("max_file_bytes", 5_000_000))
    data = path.read_bytes()
    if len(data) > max_bytes:
        raise GovernanceError(f"File exceeds max_file_bytes: {virtual}")
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GovernanceError(f"Only UTF-8 text files are supported: {virtual}") from exc
    # Compute SHA-256 of full file (preserved even when slicing)
    full_sha256 = hashlib.sha256(data).hexdigest()
    # Apply line range slicing if requested (1-based inclusive)
    returned_range: tuple[int, int] | None = None
    if start_line is not None or end_line is not None:
        lines = content.splitlines(keepends=True)
        total_lines = len(lines)
        # Convert 1-based to 0-based indices
        start_idx = (start_line - 1) if start_line is not None else 0
        end_idx = end_line if end_line is not None else total_lines
        # Validate range
        if start_line is not None and start_line < 1:
            raise ValueError("start_line must be >= 1")
        if end_line is not None and end_line < 1:
            raise ValueError("end_line must be >= 1")
        if start_line is not None and end_line is not None and start_line > end_line:
            raise ValueError(f"start_line ({start_line}) cannot exceed end_line ({end_line})")
        if start_idx >= total_lines and total_lines > 0:
            raise ValueError(f"start_line ({start_line}) exceeds file length ({total_lines} lines)")
        # Clamp to valid range
        start_idx = max(0, min(start_idx, total_lines))
        end_idx = max(start_idx, min(end_idx, total_lines))
        sliced = "".join(lines[start_idx:end_idx])
        content = sliced
        returned_range = (start_idx + 1, end_idx)  # Convert back to 1-based for response
    result = {
        "ok": True,
        "root": root_label,
        "path": virtual,
        "size": len(data),
        "sha256": full_sha256,
        "evidence_class": "LIVE_FILE_READ",
        "observed_at": utc_now(),
        "content": content,
    }
    if returned_range is not None:
        result["line_range"] = {"start": returned_range[0], "end": returned_range[1]}
    return result


def _classify_source(path: str) -> tuple[str, int]:
    """Return (classification, penalty_score) for retrieval-time noise deprioritization.

    Penalty is subtracted from the match score so authoritative source files
    outrank generated artifacts and dependency metadata.  Hidden configuration
    files (``.gitignore``, ``.github/``, ``.vscode/``, ``.npmrc``, etc.) are
    NOT penalized — only VCS internals are."""
    normalized = "/" + path.lower().replace("\\", "/").strip("/") + "/"

    # VCS internals — preserve .gitignore, .github/, .gitattributes
    if "/.git/" in normalized:
        return ("vcs_internal", 800)

    # Vendor / dependency trees
    if "/node_modules/" in normalized:
        return ("vendor", 700)

    # Package lockfiles
    for lock in ("/package-lock.json", "/yarn.lock", "/poetry.lock", "/pnpm-lock.yaml"):
        if lock in normalized or normalized.endswith(lock.strip("/") + "/"):
            return ("lockfile", 650)

    # Build / dist / generated output
    for noise_dir in ("/dist/", "/build/", "/out/", "/.next/", "/.nuxt/"):
        if noise_dir in normalized:
            return ("generated", 500)

    # Release proofs and internal state
    if "/release/" in normalized or "/release-public/" in normalized or "/release-exec/" in normalized:
        return ("release_proof", 550)

    # Archives
    for ext in (".zip", ".tar.gz", ".7z", ".rar", ".zxp"):
        if normalized.rstrip("/").endswith(ext):
            return ("archive", 700)

    # Backups
    if "/backup/" in normalized or "/backups/" in normalized or ".bak" in normalized:
        return ("backup", 700)

    # Temporary worktrees
    if "/worktree/" in normalized or "/_worktree/" in normalized:
        return ("worktree", 600)

    return ("source", 0)


_LIVE_SEARCH_SKIP_DIRS = frozenset({
    ".git", "node_modules", ".pnpm", ".venv", "__pycache__",
    ".pytest_cache", "dist", "build", "target", "coverage",
})


def _iter_live_search_files(
    ctx: Context,
    root: KnowledgeRoot,
    *,
    normalized_prefix: str,
    allowed_extensions: set[str],
) -> Iterable[tuple[Path, str, str]]:
    """Yield (physical_path, relative_path, virtual_path) for live workspace search."""
    if not root.enabled or not root.path.is_dir():
        return
    forbidden = list(ctx.governance.get("forbidden_globs", []))
    allowed = list(ctx.governance.get("allowed_read_paths", ["."]))
    exclusions = list(root.exclusions)
    exclusion_globs = [f"{item}/**" for item in exclusions]
    exclusion_names = {item.strip("/").lower() for item in exclusions if "/" not in item and "*" not in item}

    scan_roots: list[tuple[Path, str]] = [(root.path, "")]
    if root.root_class == "memory":
        scan_roots.extend(
            (source.path, f"sources/{source.name}")
            for source in root.sources
            if source.resolution_status == "local"
        )

    for scan_root, virtual_prefix in scan_roots:
        if not scan_root.is_dir():
            continue
        walk_root = scan_root
        if normalized_prefix and not virtual_prefix:
            candidate_dir = scan_root / normalized_prefix
            if candidate_dir.is_dir():
                walk_root = candidate_dir
        for parent, dirs, files in os.walk(walk_root):
            dirs[:] = sorted(
                d for d in dirs
                if d.lower() not in _LIVE_SEARCH_SKIP_DIRS and d.lower() not in exclusion_names
            )
            parent_path = Path(parent)
            for filename in sorted(files):
                path = parent_path / filename
                try:
                    if not path.is_file():
                        continue
                    relative_path = path.relative_to(scan_root).as_posix()
                except (OSError, PermissionError, ValueError):
                    continue
                if path.suffix.lower() not in allowed_extensions:
                    continue
                relative = f"{virtual_prefix}/{relative_path}" if virtual_prefix else relative_path
                virtual = f"{root.name}/{relative}"
                if normalized_prefix and f"/{normalized_prefix}/" not in f"/{virtual}/":
                    continue
                if (
                    matches_any(virtual, forbidden)
                    or matches_any(relative, forbidden)
                    or matches_any(relative, exclusions)
                    or matches_any(relative, exclusion_globs)
                ):
                    continue
                if not path_allowed(relative, allowed):
                    continue
                yield path, relative, virtual


def search_workspace(
    ctx: Context,
    query: str,
    *,
    max_results: int = 50,
    extensions: list[str] | None = None,
    roots: list[str] | None = None,
    path_prefix: str | None = None,
    verify_freshness: bool = False,
) -> dict[str, Any]:
    query = query.strip()
    if not query:
        raise GovernanceError("Search query cannot be empty")
    max_results = max(1, min(int(max_results), 200))
    default_extensions = [
        ".js",".jsx",".mjs",".cjs",".ts",".tsx",".py",".ps1",".json",".jsonl",
        ".md",".html",".htm",".xml",".css",".txt",".yml",".yaml",".toml",
        ".ini",".bat",".cmd",".sh",
    ]
    allowed_extensions = {
        item.lower() if item.startswith(".") else "." + item.lower()
        for item in (extensions or default_extensions)
    }
    known_roots = {root.name for root in ctx.roots}
    root_by_name = {root.name: root for root in ctx.roots}
    selected_roots = (
        {safe_root_name(item) for item in roots}
        if roots is not None else known_roots
    )
    normalized_prefix = (path_prefix or "").replace("\\", "/").strip("/")
    if normalized_prefix in {".", "./"}:
        normalized_prefix = ""
    if selected_roots - known_roots:
        raise GovernanceError(f"Unknown roots: {sorted(selected_roots - known_roots)}")

    stop_words = {
        "a","an","and","are","as","at","be","by","for","from","has","have",
        "in","is","it","of","on","or","return","returns","that","the","this",
        "to","was","were","with","after","before",
    }
    query_lower = query.lower()
    raw_terms = re.findall(r"[a-z0-9_.$/-]+", query_lower)
    terms = [term for term in raw_terms if term not in stop_words and len(term) > 2] or raw_terms
    required = 1 if len(terms) == 1 else 2
    max_bytes = int(ctx.config.get("max_file_bytes", 5_000_000))
    started = time.monotonic()
    connection = None
    try:
        db_available = False
        if legacy_storage_retired():
            query_path = Path(os.environ.get("BIRDEYE_EYE_DATA_DIR", str(STATE_DIR.parent / "eye_Databa"))) / "eye_workspace_query_01.db"
            if query_path.exists():
                from source.indexing.eye_query import connect_query, initialize_workspace_query
                connection = connect_query("workspace")
                initialize_workspace_query(connection)
                db_available = True
        else:
            connection = open_database()
            db_available = True

        scanned = skipped = serial = files_considered = 0
        candidates: list[tuple[int, int, dict[str, Any]]] = []
        snippet_contents: dict[tuple[str, str], str] = {}

        def consider_candidate(
            *,
            root_name: str,
            virtual: str,
            physical: Path,
            size: int,
            content: str,
            row_sha256: str | None,
            version_status: str,
            content_status: str,
            observed_at: str | None,
        ) -> None:
            nonlocal serial
            virtual_lower = virtual.lower()
            filename_matches = sum(term in virtual_lower for term in terms)
            exact_path = query_lower in virtual_lower
            content_lower = str(content).lower()
            exact_content = bool(content_lower) and query_lower in content_lower
            content_matches = sum(term in content_lower for term in terms)
            matched = max(filename_matches, content_matches)
            if not exact_path and not exact_content and matched < required:
                return

            score = (500 if exact_path else 0) + (400 if exact_content else 0)
            score += filename_matches * 60 + content_matches * 35
            if terms and matched == len(terms):
                score += 120
            for marker in ("/src/","/source/","/client/","/host/","/jsx/","/scripts/","/tests/","/tools/"):
                if marker in virtual_lower:
                    score += 12
            for marker in ("/dist/","/build/","/vendor/","/backup","/archive/","/old/","/node_modules/","/.cep-dev/"):
                if marker in virtual_lower:
                    score -= 25

            root = root_by_name.get(root_name)
            metadata_parse_status = "not_applicable"
            gallery_metadata: dict[str, Any] = {}

            classification, penalty = _classify_source(virtual)
            if root is not None and root.root_class == "knowledge":
                classification = "knowledge"
            elif root is not None and root.root_class == "reference":
                metadata_parse_status, gallery_metadata = reference_metadata(physical, content)
                if metadata_parse_status == "parsed" and not gallery_metadata.get("record_type"):
                    return
                declared_source_class = gallery_metadata.get("source_class")
                if isinstance(declared_source_class, str) and declared_source_class.strip():
                    classification = declared_source_class

            penalized_score = int(score) - penalty
            item = {
                "root": root_name,
                "path": virtual,
                "score": penalized_score,
                "size": size,
                "line": None,
                "snippet": "",
                "sha256": row_sha256,
                "version_status": version_status,
                "evidence_class": "LIVE_FILE_VERIFIED" if version_status in {"verified", "refreshed", "live"} else "INDEXED_SNAPSHOT",
                "observed_at": observed_at,
                "content_status": content_status,
                "matched_terms": matched,
                "exact_phrase": exact_path or exact_content,
                "source_class": classification,
                "root_class": root.root_class if root is not None else "workspace",
                "metadata_parse_status": metadata_parse_status,
                "gallery_metadata": gallery_metadata,
            }
            serial += 1
            entry = (penalized_score, serial, item)
            limit = max_results * 4
            if len(candidates) < limit:
                heapq.heappush(candidates, entry)
                snippet_contents[(root_name, virtual)] = content
            elif penalized_score > candidates[0][0]:
                evicted = heapq.heapreplace(candidates, entry)
                snippet_contents.pop((evicted[2]["root"], evicted[2]["path"]), None)
                snippet_contents[(root_name, virtual)] = content

        indexed_roots_with_rows: set[str] = set()
        if db_available and connection is not None and selected_roots:
            enabled_indexed_candidates = sorted(
                name for name in selected_roots
                if (root_by_name.get(name) is None or (root_by_name[name].enabled and root_by_name[name].index_enabled))
            )
            if enabled_indexed_candidates:
                marks = ",".join("?" for _ in enabled_indexed_candidates)
                indexed_roots_with_rows = {
                    str(r[0])
                    for r in connection.execute(
                        f"SELECT DISTINCT root FROM files WHERE root IN ({marks})",
                        enabled_indexed_candidates,
                    )
                }

        db_search_roots = sorted(indexed_roots_with_rows)
        live_search_roots = sorted(
            name for name in selected_roots
            if name not in indexed_roots_with_rows
            and (root_by_name.get(name) is None or root_by_name[name].enabled)
        )

        if db_available and connection is not None and db_search_roots:
            sql = "SELECT root,path,physical_path,size,modified_ns,sha256,content,hash_status,last_seen_at FROM files"
            parameters: list[Any] = []
            marks = ",".join("?" for _ in db_search_roots)
            conditions: list[str] = [f"root IN ({marks})"]
            parameters.extend(db_search_roots)
            if normalized_prefix:
                conditions.append("path LIKE ?")
                parameters.append(f"%/{normalized_prefix}/%")
            sql += " WHERE " + " AND ".join(conditions)

            count_sql = f"SELECT COUNT(*) FROM files WHERE {' AND '.join(conditions)}"
            files_considered += int(connection.execute(count_sql, parameters).fetchone()[0])

            for row in connection.execute(sql, parameters):
                virtual = str(row["path"])
                physical = Path(str(row["physical_path"]))
                size = int(row["size"])
                if Path(virtual).suffix.lower() not in allowed_extensions:
                    continue
                scanned += 1
                content = row["content"] or ""
                version_status = "indexed"
                observed_at = row["last_seen_at"]
                row_sha256 = row["sha256"]
                content_status = "cached" if row["content"] is not None else "not_cached"
                if verify_freshness and size <= max_bytes:
                    try:
                        stat = physical.stat()
                        if (
                            row["content"] is None
                            or int(stat.st_size) != size
                            or int(stat.st_mtime_ns) != int(row["modified_ns"])
                        ):
                            raw_data = physical.read_bytes()
                            content = raw_data.decode("utf-8", errors="ignore")
                            refreshed_hash = hashlib.sha256(raw_data).hexdigest()
                            connection.execute(
                                "UPDATE files SET size=?, modified_ns=?, sha256=?, content=?, hash_status=?, last_seen_at=? WHERE root=? AND path=?",
                                (len(raw_data), int(stat.st_mtime_ns), refreshed_hash, content, "refreshed", utc_now(), row["root"], virtual),
                            )
                            connection.commit()
                            size = len(raw_data)
                            row_sha256 = refreshed_hash
                            content_status = "cached"
                            version_status = "refreshed"
                            observed_at = utc_now()
                        else:
                            row_sha256 = row["sha256"]
                            version_status = "verified"
                            observed_at = utc_now()
                    except (OSError, PermissionError):
                        skipped += 1
                consider_candidate(
                    root_name=str(row["root"]),
                    virtual=virtual,
                    physical=physical,
                    size=size,
                    content=str(content),
                    row_sha256=row_sha256,
                    version_status=version_status,
                    content_status=content_status,
                    observed_at=observed_at,
                )

        # Unindexed or index-excluded roots must never block workspace search.
        live_searched_used: list[str] = []
        for root_name in live_search_roots:
            root_obj = root_by_name.get(root_name)
            if root_obj is None or not root_obj.enabled or not root_obj.path.is_dir():
                continue
            live_searched_used.append(root_name)
            for physical, _relative, virtual in _iter_live_search_files(
                ctx,
                root_obj,
                normalized_prefix=normalized_prefix,
                allowed_extensions=allowed_extensions,
            ):
                files_considered += 1
                try:
                    stat = physical.stat()
                    size = int(stat.st_size)
                except (OSError, PermissionError):
                    skipped += 1
                    continue
                scanned += 1
                content = ""
                file_sha256: str | None = None
                content_status = "not_cached"
                if size <= max_bytes:
                    try:
                        raw_data = physical.read_bytes()
                        content = raw_data.decode("utf-8", errors="ignore")
                        file_sha256 = hashlib.sha256(raw_data).hexdigest()
                        content_status = "live"
                    except (OSError, PermissionError):
                        skipped += 1
                        continue
                consider_candidate(
                    root_name=root_name,
                    virtual=virtual,
                    physical=physical,
                    size=size,
                    content=content,
                    row_sha256=file_sha256,
                    version_status="live",
                    content_status=content_status,
                    observed_at=utc_now(),
                )

        ordered = [
            entry[2] for entry in sorted(
                candidates, key=lambda item: (-item[0], item[2]["path"].lower())
            )
        ]
        results: list[dict[str, Any]] = []
        seen_hashes: set[str] = set()
        for item in ordered:
            file_hash = item.get("sha256")
            if file_hash and file_hash in seen_hashes:
                continue
            results.append(item)
            if file_hash:
                seen_hashes.add(str(file_hash))
            if len(results) >= max_results:
                break

        # Build snippets only for ranked, deduplicated results.
        for item in results:
            content = snippet_contents.get((item["root"], item["path"]), "")
            snippet = ""
            line_number = None
            if content:
                lines = content.splitlines()
                best_index = 0
                best_score = -1
                for index, line in enumerate(lines):
                    lower = line.lower()
                    line_score = (200 if query_lower in lower else 0) + sum(
                        20 for term in terms if term in lower
                    )
                    if line_score > best_score:
                        best_score = line_score
                        best_index = index
                snippet = "\n".join(lines[max(0,best_index-2):min(len(lines),best_index+3)])[:1200]
                line_number = best_index + 1

            item["snippet"] = snippet
            item["line"] = line_number

        if results:
            outcome = "matches_found"
            message = f"Found {len(results)} matching files."
        elif scanned == 0:
            outcome = "scope_empty"
            message = "No files matched the requested scope."
        else:
            outcome = "no_matches"
            message = "No content matched the query."

        # Compute classification statistics for transparency
        class_counts: dict[str, int] = {}
        for candidate in ordered:
            cls = candidate.get("source_class", "source")
            class_counts[cls] = class_counts.get(cls, 0) + 1

        if db_search_roots and live_searched_used:
            search_mode = "hybrid"
        elif live_searched_used:
            search_mode = "live"
        else:
            search_mode = "indexed"

        output = {
            "query": query,
            "search_completed": True,
            "search_mode": search_mode,
            "indexed_roots": db_search_roots,
            "live_fallback_roots": live_searched_used,
            "outcome": outcome,
            "message": message,
            "result_count": len(results),
            "results": results,
            "searched_roots": sorted(selected_roots) if selected_roots else sorted(known_roots),
            "meaningful_terms": terms,
            "minimum_required_matches": required,
            "scanned_files": scanned,
            "skipped_unreadable_files": skipped,
            "duplicate_hashes_collapsed": len(ordered) - len(results),
            "source_classifications": class_counts,
            "applied_filters": {
                "roots": sorted(selected_roots) if selected_roots else sorted(known_roots),
                "extensions": sorted(allowed_extensions),
                "path_prefix": normalized_prefix or None,
                "verify_freshness": bool(verify_freshness),
                "max_results": max_results,
            },
            "scope": {
                "roots_requested": sorted(selected_roots) if selected_roots else None,
                "roots_searched": sorted(selected_roots) if selected_roots else sorted(known_roots),
                "extensions": sorted(allowed_extensions),
                "path_prefix": normalized_prefix or None,
                "verify_freshness": bool(verify_freshness),
                "files_considered": files_considered,
                "search_mode": search_mode,
            },
            "execution": {
                "files_searched": scanned,
                "files_unreadable": skipped,
            },
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
        write_json(LAST_SEARCH_PATH, output)
        return output
    except (sqlite3.Error, OSError, IOError) as exc:
        return {
            "ok": False,
            "query": query,
            "search_completed": False,
            "outcome": "search_failed",
            "message": "Search could not be completed.",
            "error": f"{type(exc).__name__}: {exc}",
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
    finally:
        if connection is not None:
            connection.close()


def database_status(*, include_totals: bool = True) -> dict[str, Any]:
    # A status read must never compete for the single-writer SQLite lock.
    # open_database() executes schema DDL and registry UPSERTs; using it here
    # used to block live MCP root/status calls behind an active index trace.
    if legacy_storage_retired():
        raise GovernanceError("legacy state\\workspace.db is retired; use the EYES query projection")
    if not DATABASE_PATH.is_file():
        # Read-only status must never initialize a local workspace.db on execution clients.
        connection = None
    else:
        connection = sqlite3.connect(str(DATABASE_PATH), timeout=2.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
    try:
        ctx = Context.load()
        if connection is not None and include_totals:
            totals = connection.execute(
                """
                SELECT COUNT(*) AS file_count, COALESCE(SUM(size),0) AS total_bytes,
                       SUM(CASE WHEN sha256 IS NOT NULL THEN 1 ELSE 0 END) AS hashed_count,
                       SUM(CASE WHEN hash_status='too_large' THEN 1 ELSE 0 END) AS large_count,
                       SUM(CASE WHEN hash_status='unreadable' THEN 1 ELSE 0 END) AS unreadable_count
                FROM files
                """
            ).fetchone()
            last_run = connection.execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        elif connection is not None:
            totals = {
                "file_count": 0,
                "total_bytes": 0,
                "hashed_count": 0,
                "large_count": 0,
                "unreadable_count": 0,
            }
            last_run = connection.execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        else:
            totals = {
                "file_count": 0,
                "total_bytes": 0,
                "hashed_count": 0,
                "large_count": 0,
                "unreadable_count": 0,
            }
            last_run = None
        roots = []
        for root in ctx.roots:
            if connection is not None and include_totals:
                counts = connection.execute(
                    """
                    SELECT COUNT(*) AS indexed_files,
                           COALESCE(SUM(CASE WHEN sha256 IS NOT NULL THEN 1 ELSE 0 END), 0) AS hashed_files,
                           COALESCE(SUM(CASE WHEN hash_status='too_large' THEN 1 ELSE 0 END), 0) AS size_limited_files,
                           COALESCE(SUM(CASE WHEN hash_status='unreadable' THEN 1 ELSE 0 END), 0) AS unreadable_files,
                           COALESCE(SUM(CASE WHEN hash_status IN ('too_large', 'unreadable') THEN 1 ELSE 0 END), 0) AS unresolved_files
                    FROM files WHERE root=?
                    """,
                    (root.name,),
                ).fetchone()
                # A concurrent run can fail before an earlier run completes.
                # The effective root state is the most recently FINISHED observation,
                # not merely the last run to start.
                latest = connection.execute(
                    "SELECT * FROM root_runs WHERE root=? "
                    "ORDER BY COALESCE(completed_at, started_at) DESC, started_at DESC LIMIT 1",
                    (root.name,),
                ).fetchone()
                last_failure = connection.execute(
                    "SELECT completed_at, error FROM root_runs WHERE root=? AND status='failed' "
                    "ORDER BY completed_at DESC LIMIT 1",
                    (root.name,),
                ).fetchone()
                unresolved_examples = [dict(row) for row in connection.execute(
                    "SELECT path, size, hash_status, error FROM files "
                    "WHERE root=? AND hash_status IN ('too_large', 'unreadable') "
                    "ORDER BY hash_status, path LIMIT 10",
                    (root.name,),
                )]
            else:
                counts = {
                    "indexed_files": 0,
                    "hashed_files": 0,
                    "size_limited_files": 0,
                    "unreadable_files": 0,
                    "unresolved_files": 0,
                }
                latest = None
                last_failure = None
                unresolved_examples = []
            if not root.enabled or not root.index_enabled:
                root_status = "EXCLUDED"
            elif not root.path.exists() or not root.path.is_dir():
                root_status = "UNAVAILABLE"
            elif latest is None:
                root_status = "PARTIAL"
            elif latest["completed_at"] is None:
                root_status = "INDEXING"
            elif latest["status"] == "failed":
                root_status = "FAILED"
            elif latest["status"] != "completed":
                root_status = "PARTIAL"
            elif int(counts["unresolved_files"] or 0) > 0:
                root_status = "PARTIAL"
            else:
                root_status = "CURRENT"
            roots.append({
                "id": root.name,
                "name": root.name,
                "path": str(root.path),
                "root_class": root.root_class,
                "enabled": root.enabled,
                "index_enabled": root.index_enabled,
                "hash_policy": root.hash_policy,
                "git_enabled": root.git_enabled,
                "source_class": root.source_class,
                "agent": root.agent,
                "authority": root.authority,
                "indexed_files": int(counts["indexed_files"] or 0),
                "hashed_files": int(counts["hashed_files"] or 0),
                "unresolved_files": int(counts["unresolved_files"] or 0),
                "size_limited_files": int(counts["size_limited_files"] or 0),
                "unreadable_files": int(counts["unreadable_files"] or 0),
                "unresolved_examples": unresolved_examples,
                "next_action": (
                    "Check file access and rerun indexing" if counts["unreadable_files"]
                    else "Use birdeye_verify_hash with a known expected SHA-256, or review the index size limit" if counts["size_limited_files"]
                    else None
                ),
                "last_started_at": latest["started_at"] if latest else None,
                "last_completed_at": latest["completed_at"] if latest else None,
                "last_run_status": latest["status"] if latest else None,
                "last_error": latest["error"] if latest and latest["status"] == "failed" else None,
                "last_failure": dict(last_failure) if last_failure else None,
                "recovered_after_failure": bool(
                    latest and last_failure and latest["status"] == "completed"
                    and latest["completed_at"] and last_failure["completed_at"]
                    and latest["completed_at"] > last_failure["completed_at"]
                ),
                "status": root_status,
            })
        enabled_roots = [item for item in roots if item["enabled"] and item["index_enabled"]]
        global_status = "CURRENT" if enabled_roots and all(item["status"] == "CURRENT" for item in enabled_roots) else (
            "INDEXING" if any(item["status"] == "INDEXING" for item in enabled_roots) else "PARTIAL"
        )
        return {
            "database": str(DATABASE_PATH),
            "file_count": int(totals["file_count"]),
            "total_bytes": int(totals["total_bytes"]),
            "total_human": human_bytes(int(totals["total_bytes"])),
            "hashed_count": int(totals["hashed_count"] or 0),
            "large_count": int(totals["large_count"] or 0),
            "unreadable_count": int(totals["unreadable_count"] or 0),
            "last_run": dict(last_run) if last_run else None,
            "status": global_status,
            "roots": roots,
        }
    finally:
        if connection is not None:
            connection.close()


def _parse_bool_flag(raw: str) -> bool:
    val = str(raw).strip().lower()
    if val in ("true", "1", "yes", "on"):
        return True
    if val in ("false", "0", "no", "off"):
        return False
    raise argparse.ArgumentTypeError(f"Expected boolean value, got {raw!r}")


def _config_revision() -> str:
    from source.control import control_center_api as api
    return api.root_revision(CONFIG_PATH.read_bytes())


def _print_result(result: dict[str, Any]) -> None:
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if not result.get("ok", True):
        raise SystemExit(1)


def _run_config_command(args: argparse.Namespace) -> None:
    from source.adapters import linear_gateway as lg
    from source.control import control_center_api as api
    from source.control import control_center_modules as mod
    from source.core.project_ledger import ProjectLedger

    action = args.config_action
    if action == "show":
        cfg = api.read_config()
        gov = mod._read_governance_state()
        lin_status = lg.invoke("linear_status", {})
        lin_policy: dict[str, Any] = {"allow_write": False, "team_id": ""}
        if lg.POLICY.is_file():
            try:
                loaded = json.loads(lg._decode_text_bytes(lg.POLICY.read_bytes()))
                if isinstance(loaded, dict):
                    lin_policy = {"allow_write": bool(loaded.get("allow_write")), "team_id": str(loaded.get("team_id") or "")}
            except (OSError, ValueError):
                pass
        connections = [
            {
                "id": t.get("id"), "host": t.get("host"), "port": t.get("port"),
                "user": t.get("user"), "expected_hostname": t.get("expected_hostname"),
                "default_workspace": t.get("default_workspace"),
                "birdeye_root": t.get("birdeye_root"),
                "identity_configured": bool(t.get("identity_file")),
            }
            for t in cfg.get("ssh_targets", [])
        ]
        _print_result({
            "ok": True,
            "revision": _config_revision(),
            "roots": cfg.get("roots", []),
            "connections": connections,
            "governance": gov.get("governance", {}),
            "governance_revision": gov.get("revision"),
            "linear": {**lin_status, "policy": lin_policy, "policy_path": str(lg.POLICY)},
        })
        return

    if action == "add-root":
        payload: dict[str, Any] = {
            "action": "add_root", "id": args.id, "path": args.path,
            "class": args.root_class, "index": not args.no_index,
            "revision": _config_revision(),
        }
        if args.permission is not None:
            payload["permission"] = args.permission
        if args.git is not None:
            payload["git"] = args.git
        if args.machine is not None:
            payload["machine"] = args.machine
        res = api.update_registry(payload)
        if res.get("ok") and args.reindex:
            res["reindex"] = trace_workspace(Context.load())
        _print_result(res)
        return

    if action == "update-root":
        patch: dict[str, Any] = {}
        if args.path is not None:
            patch["path"] = args.path
        if args.enabled is not None:
            patch["enabled"] = args.enabled
        if args.index is not None:
            patch["index"] = args.index
        if args.git is not None:
            patch["git"] = args.git
        if args.clear_exclusions:
            patch["exclusions"] = []
        elif args.exclude is not None:
            patch["exclusions"] = list(args.exclude)
        if not patch:
            _print_result({"ok": False, "error": "Provide at least one field to update"})
            return
        res = api.update_root({"id": args.id, "patch": patch, "revision": _config_revision()})
        if res.get("ok") and args.reindex:
            res["reindex"] = trace_workspace(Context.load())
        _print_result(res)
        return

    if action == "remove-root":
        _print_result(api.update_registry({"action": "remove_root", "id": args.id, "revision": _config_revision()}))
        return

    if action == "add-connection":
        _print_result(api.update_registry({
            "action": "add_connection", "id": args.id, "host": args.host,
            "expected_hostname": args.expected_hostname, "user": args.user,
            "port": args.port, "identity_file": args.identity_file,
            "workspace": args.workspace,
            **({"birdeye_root": args.birdeye_root} if args.birdeye_root else {}),
            "revision": _config_revision(),
        }))
        return

    if action == "remove-connection":
        _print_result(api.update_registry({"action": "remove_connection", "id": args.id, "revision": _config_revision()}))
        return

    if action == "set-governance":
        gov = mod._read_governance_state()
        patch = {}
        if args.require_clean_base_hash is not None:
            patch["require_clean_base_hash"] = args.require_clean_base_hash
        if args.store_only_verified_repairs is not None:
            patch["store_only_verified_repairs"] = args.store_only_verified_repairs
        if args.allow_read_path is not None:
            patch["allowed_read_paths"] = list(args.allow_read_path)
        if args.allow_command_json is not None:
            try:
                patch["allowed_commands"] = json.loads(args.allow_command_json)
            except ValueError as exc:
                _print_result({"ok": False, "error": f"Invalid JSON for --allow-command-json: {exc}"})
                return
        if not patch:
            _print_result({"ok": False, "error": "Provide at least one governance field to update"})
            return
        _print_result(mod._validate_and_save_governance({"revision": gov["revision"], "patch": patch}))
        return

    if action == "linear-status":
        _print_result(lg.invoke("linear_status", {}))
        return

    if action == "linear-set-key":
        try:
            if args.stdin:
                lg.save_key_secret(sys.stdin.read())
            elif args.env:
                lg.save_key_secret(os.environ.get(args.env, ""))
            else:
                lg.save_key_interactive()
        except (ValueError, RuntimeError, OSError) as exc:
            _print_result({"ok": False, "error": str(exc)})
            return
        _print_result(lg.invoke("linear_status", {}))
        return

    if action == "linear-clear-key":
        _print_result(mod._mutate_integrations({"action": "clear_linear_key"}))
        return

    if action == "linear-policy":
        _print_result(mod._mutate_integrations({
            "action": "update_linear_policy",
            "allow_write": args.allow_write,
            "team_id": args.team_id,
        }))
        return

    ledger = ProjectLedger(STATE_DIR)
    if action == "ledger":
        _print_result(ledger.status(task_id=args.task_id))
        return
    if action == "ledger-record":
        _print_result(ledger.record_task(
            task_id=args.task_id, title=args.title, workspace=args.workspace,
            owner=args.owner, intent=args.intent, requirements=args.requirement or None,
        ))
        return
    if action == "ledger-owe":
        _print_result(ledger.owe(task_id=args.task_id, area=args.area, description=args.description))
        return
    if action == "ledger-resolve":
        evidence = None
        if args.evidence_json:
            try:
                evidence = json.loads(args.evidence_json)
            except ValueError as exc:
                _print_result({"ok": False, "error": f"Invalid JSON for --evidence-json: {exc}"})
                return
        _print_result(ledger.resolve_owed(owed_id=args.owed_id, evidence=evidence))
        return
    if action == "ledger-complete":
        _print_result(ledger.complete_task(task_id=args.task_id, summary=args.summary, target=args.target))
        return
    if action == "publication-gate":
        _print_result(ledger.publication_gate(target=args.target))
        return

    _print_result({"ok": False, "error": f"Unsupported config action: {action}"})


def _register_config_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    cfg_parser = sub.add_parser("config", help="Inspect and update BirdEye configuration, integrations, and project ledger")
    cfg_sub = cfg_parser.add_subparsers(dest="config_action", required=True)

    cfg_sub.add_parser("show", help="Show configured roots, SSH connections, governance, and Linear status")

    p_add_root = cfg_sub.add_parser("add-root", help="Register a workspace, reference, knowledge, memory, or data root")
    p_add_root.add_argument("--id", required=True)
    p_add_root.add_argument("--path", required=True)
    p_add_root.add_argument("--class", dest="root_class", required=True, choices=["workspace", "reference", "knowledge", "memory", "data"])
    p_add_root.add_argument("--permission", choices=["read_only", "write_allowed"])
    p_add_root.add_argument("--no-index", action="store_true")
    p_add_root.add_argument("--git", dest="git", action="store_true", default=None)
    p_add_root.add_argument("--no-git", dest="git", action="store_false")
    p_add_root.add_argument("--machine")
    p_add_root.add_argument("--reindex", action="store_true")

    p_upd_root = cfg_sub.add_parser("update-root", help="Update an existing root configuration")
    p_upd_root.add_argument("--id", required=True)
    p_upd_root.add_argument("--path")
    p_upd_root.add_argument("--enable", dest="enabled", action="store_true", default=None)
    p_upd_root.add_argument("--disable", dest="enabled", action="store_false")
    p_upd_root.add_argument("--index", dest="index", action="store_true", default=None)
    p_upd_root.add_argument("--no-index", dest="index", action="store_false")
    p_upd_root.add_argument("--git", dest="git", action="store_true", default=None)
    p_upd_root.add_argument("--no-git", dest="git", action="store_false")
    p_upd_root.add_argument("--exclude", action="append")
    p_upd_root.add_argument("--clear-exclusions", action="store_true")
    p_upd_root.add_argument("--reindex", action="store_true")

    p_rm_root = cfg_sub.add_parser("remove-root", help="Unregister a root (files on disk are untouched)")
    p_rm_root.add_argument("--id", required=True)

    p_add_conn = cfg_sub.add_parser("add-connection", help="Register an SSH target connection")
    p_add_conn.add_argument("--id", required=True)
    p_add_conn.add_argument("--host", required=True)
    p_add_conn.add_argument("--expected-hostname", required=True)
    p_add_conn.add_argument("--user", required=True)
    p_add_conn.add_argument("--port", type=int, default=22)
    p_add_conn.add_argument("--identity-file", required=True)
    p_add_conn.add_argument("--workspace", required=True)
    p_add_conn.add_argument("--birdeye-root")

    p_rm_conn = cfg_sub.add_parser("remove-connection", help="Remove a registered SSH target connection")
    p_rm_conn.add_argument("--id", required=True)

    p_gov = cfg_sub.add_parser("set-governance", help="Update BirdEye governance policy")
    p_gov.add_argument("--require-clean-base-hash", type=_parse_bool_flag)
    p_gov.add_argument("--store-only-verified-repairs", type=_parse_bool_flag)
    p_gov.add_argument("--allow-read-path", action="append")
    p_gov.add_argument("--allow-command-json")

    cfg_sub.add_parser("linear-status", help="Inspect shared Linear DPAPI connection status")

    p_lin_key = cfg_sub.add_parser("linear-set-key", help="Store Linear API key in Windows DPAPI (hidden prompt, --stdin, or --env)")
    src_group = p_lin_key.add_mutually_exclusive_group()
    src_group.add_argument("--stdin", action="store_true")
    src_group.add_argument("--env")

    cfg_sub.add_parser("linear-clear-key", help="Remove stored Linear DPAPI key")

    p_lin_pol = cfg_sub.add_parser("linear-policy", help="Update Linear write policy and team UUID")
    p_lin_pol.add_argument("--allow-write", type=_parse_bool_flag, required=True)
    p_lin_pol.add_argument("--team-id", default="")

    p_ledger = cfg_sub.add_parser("ledger", help="Inspect project ledger tasks, owed items, and publication gate")
    p_ledger.add_argument("--task-id")

    p_lrec = cfg_sub.add_parser("ledger-record", help="Register or update a task in ProjectLedger")
    p_lrec.add_argument("--task-id")
    p_lrec.add_argument("--title", required=True)
    p_lrec.add_argument("--workspace")
    p_lrec.add_argument("--owner")
    p_lrec.add_argument("--intent")
    p_lrec.add_argument("--requirement", action="append")

    p_lowe = cfg_sub.add_parser("ledger-owe", help="Record an owed verification/repair item on a task")
    p_lowe.add_argument("--task-id", required=True)
    p_lowe.add_argument("--area", required=True)
    p_lowe.add_argument("--description", required=True)

    p_lres = cfg_sub.add_parser("ledger-resolve", help="Resolve an open owed item")
    p_lres.add_argument("--owed-id", required=True)
    p_lres.add_argument("--evidence-json")

    p_lcomp = cfg_sub.add_parser("ledger-complete", help="Verify receipts and mark a task completed")
    p_lcomp.add_argument("--task-id", required=True)
    p_lcomp.add_argument("--summary")
    p_lcomp.add_argument("--target", default="workspace")

    p_gate = cfg_sub.add_parser("publication-gate", help="Evaluate ProjectLedger publication readiness")
    p_gate.add_argument("--target", default="release")

    cfg_parser.set_defaults(func=_run_config_command)


def main() -> None:
    parser = argparse.ArgumentParser(description="BirdEye workspace index and search tools")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("roots")
    p.set_defaults(func=lambda _: print(json.dumps(
        {"knowledge_roots": database_status().get("roots", [])},
        indent=2,
    )))

    p = sub.add_parser("trace")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--progress-every", type=int)
    p.add_argument("--checkpoint-every", type=int)
    p.set_defaults(func=lambda a: trace_workspace(
        Context.load(),
        resume=a.resume,
        progress_every=a.progress_every,
        checkpoint_every=a.checkpoint_every,
    ))

    p = sub.add_parser("status")
    p.set_defaults(func=lambda _: print(json.dumps(database_status(), indent=2)))

    p = sub.add_parser("inspect")
    p.add_argument("path")
    p.set_defaults(func=lambda a: print(json.dumps(
        inspect_file(Context.load(), a.path), indent=2, ensure_ascii=False
    )))

    p = sub.add_parser("search")
    p.add_argument("query")
    p.add_argument("--max-results", type=int, default=50)
    p.add_argument("--extensions")
    p.add_argument("--roots")
    p.add_argument("--path-prefix")
    p.add_argument("--verify-freshness", action="store_true")
    def run_search(a: argparse.Namespace) -> None:
        extensions = [x.strip() for x in a.extensions.split(",") if x.strip()] if a.extensions else None
        roots = [x.strip() for x in a.roots.split(",") if x.strip()] if a.roots else None
        print(json.dumps(search_workspace(
            Context.load(), a.query, max_results=a.max_results,
            extensions=extensions, roots=roots,
            path_prefix=a.path_prefix, verify_freshness=a.verify_freshness,
        ), indent=2, ensure_ascii=False))
    p.set_defaults(func=run_search)

    _register_config_parser(sub)

    args = parser.parse_args()
    try:
        args.func(args)
    except KeyboardInterrupt:
        raise SystemExit(130)


if __name__ == "__main__":
    main()
