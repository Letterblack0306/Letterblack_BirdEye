"""Durable EYES hash/index storage.

EYES keeps one append-safe SQLite database family per domain. Source files are
never copied or moved. Each record stores identity metadata and SHA-256 only;
the source path remains canonical. Database rotation is automatic when the
active database reaches ``EYE_DATABASE_MAX_BYTES`` (default: 1 GiB).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from source.indexing import eye
from source.indexing.eye import load_config

_DEFAULT_LOAD_CONFIG = load_config
_DEFAULT_EYE_LOAD_CONFIG = eye.load_config


EYE_DATA_DIR = Path(os.environ.get("BIRDEYE_EYE_DATA_DIR", str(Path(os.environ.get("BIRDEYE_LOCAL_STATE_ROOT", str(Path(__file__).resolve().parents[2] / "state"))).parent / "eye_Databa")))
DEFAULT_MAX_BYTES = 1024 * 1024 * 1024
_DOMAINS = ("workspace", "memory", "skills")
GENERATED_DIRS = frozenset({
    "node_modules", ".pnpm", ".git", ".venv", "__pycache__",
    ".pytest_cache", "dist", "build", "target", "coverage",
})


def is_generated_workspace_path(relative: Path) -> bool:
    """Exclude derivative directories, never canonical source files."""
    return any(part.lower() in GENERATED_DIRS for part in relative.parts)


def _max_database_bytes() -> int:
    raw = os.environ.get("EYE_DATABASE_MAX_BYTES", str(DEFAULT_MAX_BYTES))
    try:
        return max(1024 * 1024, int(raw))
    except ValueError:
        return DEFAULT_MAX_BYTES


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _database_path(domain: str, number: int) -> Path:
    return EYE_DATA_DIR / f"eye_{domain}_data_{number:02d}.db"


def _active_eye_config(root: Path | None = None, storage_path: Path | None = None) -> dict[str, Any]:
    if load_config is not _DEFAULT_LOAD_CONFIG:
        return load_config()
    if eye.load_config is not _DEFAULT_EYE_LOAD_CONFIG:
        return eye.load_config()
    candidates = []
    if root is not None:
        candidates.append(root / "config" / "config.json")
    if storage_path is not None:
        candidates.append(storage_path.parent / "config" / "config.json")
        candidates.append(storage_path.parent.parent / "config" / "config.json")
    candidates.append(Path(__file__).resolve().parents[2] / "config" / "config.json")
    for cfg_path in candidates:
        if cfg_path.is_file():
            return json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    return eye.load_config()


def _next_database(domain: str) -> tuple[Path, int]:
    from source.adapters.machine_ssh_target import validate_persistent_storage_path
    validated_dir = validate_persistent_storage_path(
        EYE_DATA_DIR,
        config=_active_eye_config(storage_path=EYE_DATA_DIR),
    )
    validated_dir.mkdir(parents=True, exist_ok=True)
    numbers = []
    for path in validated_dir.glob(f"eye_{domain}_data_*.db"):
        try:
            numbers.append(int(path.stem.rsplit("_", 1)[1]))
        except (ValueError, IndexError):
            continue
    number = max(numbers, default=0)
    if number == 0:
        number = 1
    path = _database_path(domain, number)
    if path.exists() and path.stat().st_size >= _max_database_bytes():
        number += 1
        path = _database_path(domain, number)
    return path, number


def _connect(path: Path) -> sqlite3.Connection:
    from source.adapters.machine_ssh_target import validate_persistent_storage_path
    validated_path = validate_persistent_storage_path(
        path,
        config=_active_eye_config(storage_path=path),
    )
    conn = sqlite3.connect(validated_path, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS files (
            domain TEXT NOT NULL,
            source_id TEXT NOT NULL,
            agent TEXT,
            relative_path TEXT NOT NULL,
            physical_path TEXT NOT NULL,
            size INTEGER NOT NULL,
            modified_ns INTEGER NOT NULL,
            ctime_ns INTEGER NOT NULL DEFAULT 0,
            sha256 TEXT,
            hash_status TEXT NOT NULL,
            error TEXT,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            last_event TEXT NOT NULL,
            extension TEXT,
            file_type TEXT,
            line_count INTEGER,
            token_count INTEGER,
            feature_terms TEXT,
            last_generation INTEGER,
            PRIMARY KEY(domain, source_id, relative_path)
        );
        CREATE TABLE IF NOT EXISTS changes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            generation INTEGER,
            domain TEXT NOT NULL,
            source_id TEXT NOT NULL,
            agent TEXT,
            relative_path TEXT NOT NULL,
            event TEXT NOT NULL,
            old_sha256 TEXT,
            new_sha256 TEXT,
            observed_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    columns = {row[1] for row in conn.execute("PRAGMA table_info(files)")}
    for name, definition in (
        ("agent", "TEXT"),
        ("physical_path", "TEXT"),
        ("size", "INTEGER"),
        ("modified_ns", "INTEGER"),
        ("ctime_ns", "INTEGER NOT NULL DEFAULT 0"),
        ("sha256", "TEXT"),
        ("hash_status", "TEXT"),
        ("error", "TEXT"),
        ("first_seen_at", "TEXT"),
        ("last_seen_at", "TEXT"),
        ("last_event", "TEXT"),
        ("extension", "TEXT"),
        ("file_type", "TEXT"),
        ("line_count", "INTEGER"),
        ("token_count", "INTEGER"),
        ("feature_terms", "TEXT"),
        ("last_generation", "INTEGER"),
    ):
        if name not in columns:
            conn.execute(f"ALTER TABLE files ADD COLUMN {name} {definition}")
    change_columns = {row[1] for row in conn.execute("PRAGMA table_info(changes)")}
    for name, definition in (("generation", "INTEGER"), ("agent", "TEXT")):
        if name not in change_columns:
            conn.execute(f"ALTER TABLE changes ADD COLUMN {name} {definition}")
    conn.execute(
        "INSERT OR IGNORE INTO meta(key,value) VALUES('canonical_generation','0')"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_changes_generation ON changes(generation) WHERE generation IS NOT NULL"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_files_sha256 ON files(sha256)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_files_path ON files(relative_path)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_changes_time ON changes(observed_at)")
    conn.commit()
    return conn


def _source_for(path: Path) -> tuple[str, str, str | None, Path] | None:
    """Resolve a physical path to (domain, source_id, agent, source_root)."""
    config = load_config()
    resolved = path.resolve()
    for root in config["roots"]:
        if not root.get("enabled", True) or not root.get("index", True):
            continue
        root_id = str(root.get("id", ""))
        domain = "memory" if root_id == "memory" else "skills" if root_id == "skills" else "workspace"
        sources = [
            source for source in root.get("sources", [])
            if isinstance(source, dict) and source.get("id") and source.get("path")
        ]
        # Explicit sources are more specific than their containing root.
        for source in sources:
            source_path = Path(str(source["path"])).resolve()
            if resolved == source_path and not source_path.is_dir():
                # A file-valued source is indexed relative to its parent so its
                # stable relative path is the filename, not ".".
                return domain, str(source["id"]), source.get("agent", root.get("agent")), source_path.parent
            try:
                resolved.relative_to(source_path)
            except ValueError:
                continue
            return domain, str(source["id"]), source.get("agent", root.get("agent")), source_path
        # A root with explicit sources indexes those sources, not the container.
        if sources:
            continue
        root_path = Path(str(root.get("path", ""))).resolve()
        try:
            resolved.relative_to(root_path)
        except ValueError:
            continue
        return domain, root_id, root.get("agent"), root_path
    return None



def _hash_file(path: Path, max_bytes: int = 5_000_000) -> tuple[str | None, str, str | None]:
    try:
        size = path.stat().st_size
        if size > max_bytes:
            return None, "too_large", None
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest(), "hashed", None
    except (OSError, PermissionError) as exc:
        return None, "unreadable", f"{type(exc).__name__}: {exc}"


def _file_features(path: Path, max_bytes: int = 5_000_000) -> tuple[str, str, int | None, int | None, str]:
    extension = path.suffix.lower()
    file_type = {
        ".py": "python", ".json": "json", ".md": "markdown", ".ps1": "powershell",
        ".js": "javascript", ".ts": "typescript", ".tsx": "typescript-react",
        ".jsx": "javascript-react", ".yaml": "yaml", ".yml": "yaml",
    }.get(extension, extension.lstrip(".") or "file")
    try:
        if path.stat().st_size > max_bytes:
            return extension, file_type, None, None, ""
        text = path.read_text(encoding="utf-8", errors="ignore")
        terms = sorted({term.lower() for term in __import__("re").findall(r"[A-Za-z_][A-Za-z0-9_/-]{2,}", text)})
        return extension, file_type, text.count("\n") + (1 if text else 0), len(terms), json.dumps(terms[:500], ensure_ascii=False)
    except (OSError, UnicodeError):
        return extension, file_type, None, None, ""


def record_file_event(
    path: str | Path,
    event: str = "modified",
    max_bytes: int = 5_000_000,
    *,
    force_change: bool = False,
    force_rehash: bool = False,
) -> dict[str, Any]:
    """Persist one EYES file event. Reuses verified SHA-256 when stat metadata is unchanged."""
    physical = Path(path).resolve()
    source = _source_for(physical)
    if source is None:
        return {"ok": False, "action": "ignored", "path": str(physical), "reason": "unconfigured"}
    domain, source_id, agent, source_root = source
    relative = physical.relative_to(source_root).as_posix()
    # Generated dependency/build trees are not canonical workspace knowledge.
    # Skip before opening SQLite to avoid repeated ingestion and shard growth.
    if domain == "workspace" and is_generated_workspace_path(physical.relative_to(source_root)):
        return {"ok": True, "action": "ignored_generated", "domain": domain,
                "source_id": source_id, "path": relative}
    db_path, number = _next_database(domain)
    conn = _connect(db_path)
    try:
        previous = conn.execute(
            "SELECT sha256,size,modified_ns,ctime_ns,hash_status,error,first_seen_at,last_generation FROM files "
            "WHERE domain=? AND source_id=? AND relative_path=?",
            (domain, source_id, relative),
        ).fetchone()
        old_sha = previous["sha256"] if previous else None
        now = _now()
        mutation = event == "deleted" or not physical.is_file()
        hash_reused = False
        if not mutation:
            stat = physical.stat()
            stat_unchanged = (
                previous is not None
                and not force_rehash
                and not force_change
                and int(previous["size"] if previous["size"] is not None else -1) == int(stat.st_size)
                and int(previous["modified_ns"] if previous["modified_ns"] is not None else -1) == int(stat.st_mtime_ns)
                and int(previous["ctime_ns"] if previous["ctime_ns"] is not None else -1) == int(stat.st_ctime_ns)
                and (
                    (previous["hash_status"] in {"hashed", "ok"} and bool(previous["sha256"]))
                    or (previous["hash_status"] == "too_large" and int(stat.st_size) > max_bytes)
                )
            )
            if stat_unchanged:
                hash_reused = True
                conn.execute(
                    "UPDATE files SET last_seen_at=?, last_event=? "
                    "WHERE domain=? AND source_id=? AND relative_path=?",
                    (now, event, domain, source_id, relative),
                )
                conn.commit()
                return {
                    "ok": True,
                    "action": "indexed",
                    "hash_reused": True,
                    "domain": domain,
                    "source_id": source_id,
                    "path": relative,
                    "hash_status": previous["hash_status"],
                    "sha256": previous["sha256"],
                    "database": str(db_path),
                    "database_number": number,
                }
            new_sha, status, error = _hash_file(physical, max_bytes)
            metadata_changed = (
                previous is None
                or int(previous["size"] or 0) != int(stat.st_size)
                or int(previous["modified_ns"] or 0) != int(stat.st_mtime_ns)
                or int(previous["ctime_ns"] or 0) != int(stat.st_ctime_ns)
                or previous["hash_status"] != status
                or previous["error"] != error
            )
            # Preserve the configured hash cutoff while detecting large-file changes.
            mutation = (
                old_sha != new_sha
                or previous is None
                or force_change
                or (status in {"too_large", "unreadable"} and metadata_changed)
            )
        else:
            stat = None
            new_sha, status, error = None, "deleted", None

        generation = None
        if mutation:
            conn.execute("BEGIN IMMEDIATE")
            generation = int(
                conn.execute(
                    "SELECT value FROM meta WHERE key='canonical_generation'"
                ).fetchone()[0]
            ) + 1
            conn.execute(
                "UPDATE meta SET value=? WHERE key='canonical_generation'",
                (str(generation),),
            )
        if event == "deleted" or not physical.is_file():
            conn.execute(
                "DELETE FROM files WHERE domain=? AND source_id=? AND relative_path=?",
                (domain, source_id, relative),
            )
            conn.execute(
                "INSERT INTO changes(generation,domain,source_id,agent,relative_path,event,old_sha256,new_sha256,observed_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (generation, domain, source_id, agent, relative, "deleted", old_sha, None, now),
            )
            conn.commit()
            return {"ok": True, "action": "deleted", "domain": domain, "source_id": source_id, "path": relative, "database": str(db_path)}
        extension, file_type, line_count, token_count, feature_terms = _file_features(physical, max_bytes)
        values = (
            domain, source_id, agent, relative, str(physical), stat.st_size,
            stat.st_mtime_ns, stat.st_ctime_ns, new_sha, status, error, now, now, event,
            extension, file_type, line_count, token_count, feature_terms,
            generation if generation is not None else (previous["last_generation"] if previous else None),
        )
        columns = (
            "domain", "source_id", "agent", "relative_path", "physical_path",
            "size", "modified_ns", "ctime_ns", "sha256", "hash_status", "error",
            "first_seen_at", "last_seen_at", "last_event", "extension",
            "file_type", "line_count", "token_count", "feature_terms", "last_generation",
        )
        placeholders = ",".join("?" for _ in values)
        assignments = ",".join(
            f"{column}=excluded.{column}"
            for column in columns
            if column not in {"domain", "source_id", "relative_path", "first_seen_at"}
        )
        conn.execute(
            f"INSERT INTO files({','.join(columns)}) VALUES({placeholders}) "
            f"ON CONFLICT(domain,source_id,relative_path) DO UPDATE SET {assignments}",
            values,
        )
        if mutation:
            conn.execute(
                "INSERT INTO changes(generation,domain,source_id,agent,relative_path,event,old_sha256,new_sha256,observed_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (generation, domain, source_id, agent, relative, event, old_sha, new_sha, now),
            )
        conn.commit()
        return {"ok": True, "action": "indexed", "hash_reused": hash_reused, "domain": domain, "source_id": source_id, "path": relative, "hash_status": status, "sha256": new_sha, "database": str(db_path), "database_number": number}
    finally:
        conn.close()



def verify_live_hash(path: str | Path, claimed_sha256: str) -> dict[str, Any]:
    """Compare a configured file's live SHA-256 without mutating EYES state."""
    physical = Path(path).resolve()
    source = _source_for(physical)
    if source is None:
        return {"ok": False, "error": "unconfigured_path", "path": str(physical)}

    claimed = str(claimed_sha256 or "").strip().lower()
    if len(claimed) != 64 or any(ch not in "0123456789abcdef" for ch in claimed):
        return {
            "ok": False,
            "error": "invalid_sha256",
            "path": str(physical),
            "claimed_sha256": claimed,
        }

    domain, source_id, _agent, source_root = source
    relative = physical.relative_to(source_root).as_posix()
    db_path, _number = _next_database(domain)
    conn = _connect(db_path)
    try:
        current = conn.execute(
            "SELECT sha256,hash_status,last_seen_at,last_generation FROM files "
            "WHERE domain=? AND source_id=? AND relative_path=?",
            (domain, source_id, relative),
        ).fetchone()
        latest_change = conn.execute(
            "SELECT generation,event,old_sha256,new_sha256,observed_at "
            "FROM changes WHERE domain=? AND source_id=? AND relative_path=? "
            "ORDER BY id DESC LIMIT 1",
            (domain, source_id, relative),
        ).fetchone()
        generation_row = conn.execute(
            "SELECT value FROM meta WHERE key='canonical_generation'"
        ).fetchone()
    finally:
        conn.close()

    if not physical.is_file():
        return {
            "ok": True,
            "match": False,
            "freshness": "live_verified",
            "domain": domain,
            "source_id": source_id,
            "path": relative,
            "physical_path": str(physical),
            "exists": False,
            "indexed": current is not None,
            "claimed_sha256": claimed,
            "actual_sha256": None,
            "hash_status": "missing",
            "generation": int(generation_row[0]) if generation_row else 0,
            "latest_change": dict(latest_change) if latest_change else None,
        }

    digest = hashlib.sha256()
    try:
        with physical.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except (OSError, PermissionError) as exc:
        return {
            "ok": False,
            "error": "unreadable",
            "message": f"{type(exc).__name__}: {exc}",
            "path": str(physical),
        }

    actual = digest.hexdigest()
    return {
        "ok": True,
        "match": claimed == actual,
        "freshness": "live_verified",
        "domain": domain,
        "source_id": source_id,
        "path": relative,
        "physical_path": str(physical),
        "exists": True,
        "indexed": current is not None,
        "claimed_sha256": claimed,
        "actual_sha256": actual,
        "hash_status": "hashed_live",
        "indexed_sha256": current["sha256"] if current else None,
        "indexed_hash_status": current["hash_status"] if current else None,
        "indexed_last_seen_at": current["last_seen_at"] if current else None,
        "generation": int(generation_row[0]) if generation_row else 0,
        "latest_change": dict(latest_change) if latest_change else None,
    }


def sync_all(
    max_bytes: int = 5_000_000,
    roots: set[str] | None = None,
    source_ids: set[str] | None = None,
    *,
    force_rehash: bool = False,
) -> dict[str, Any]:
    """Synchronize all roots, or only the selected root/source IDs."""
    config = load_config()
    counts = {domain: 0 for domain in _DOMAINS}
    pruned = {domain: 0 for domain in _DOMAINS}
    reused_hashes = {domain: 0 for domain in _DOMAINS}
    rehashed = {domain: 0 for domain in _DOMAINS}

    configured_ids = {domain: set() for domain in _DOMAINS}
    for root in config["roots"]:
        if not root.get("enabled", True) or not root.get("index", True):
            continue
        root_id = str(root.get("id", ""))
        domain = "memory" if root_id == "memory" else "skills" if root_id == "skills" else "workspace"
        sources = [
            source for source in root.get("sources", [])
            if isinstance(source, dict) and source.get("id") and source.get("path")
        ]
        if sources:
            configured_ids[domain].update(str(source["id"]) for source in sources)
        else:
            configured_ids[domain].add(root_id)

    # Prune records whose root/source is no longer enabled for indexing.
    for domain in _DOMAINS:
        db_path, _number = _next_database(domain)
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                "SELECT DISTINCT source_id FROM files WHERE domain=?", (domain,)
            ).fetchall()
            stale = [str(row["source_id"]) for row in rows if row["source_id"] not in configured_ids[domain]]
        finally:
            conn.close()
        for source_id in stale:
            db_path, _number = _next_database(domain)
            conn = _connect(db_path)
            try:
                physical = conn.execute(
                    "SELECT physical_path FROM files WHERE domain=? AND source_id=?",
                    (domain, source_id),
                ).fetchall()
            finally:
                conn.close()
            for row in physical:
                result = record_file_event(Path(row["physical_path"]), "deleted", max_bytes)
                if result.get("ok") and result.get("action") == "deleted":
                    pruned[domain] += 1

    scanned_sources: list[dict[str, str]] = []
    scanned_roots: set[str] = set()
    for root in config["roots"]:
        domain = "memory" if root.get("id") == "memory" else "skills" if root.get("id") == "skills" else "workspace"
        if not root.get("enabled", True) or not root.get("index", True):
            continue
        root_id = str(root.get("id", ""))
        if roots is not None and root_id not in roots:
            continue

        sources = [
            source for source in root.get("sources", [])
            if isinstance(source, dict) and source.get("id") and source.get("path")
        ]
        candidates = (
            [(str(source["path"]), str(source["id"])) for source in sources]
            if sources else [(str(root.get("path", "")), root_id)]
        )
        if source_ids is not None:
            candidates = [
                (source_path, source_id)
                for source_path, source_id in candidates
                if source_id in source_ids
            ]

        for source_path, source_id in candidates:
            source_root = Path(source_path)
            scanned_roots.add(root_id)
            scanned_sources.append({
                "domain": domain,
                "root_id": root_id,
                "source_id": source_id,
                "path": str(source_root),
            })
            seen: set[str] = set()
            if source_root.is_file():
                seen.add(".")
                result = record_file_event(source_root, "initial", max_bytes, force_rehash=force_rehash)
                if result.get("ok") and result.get("action") == "indexed":
                    counts[domain] += 1
                    if result.get("hash_reused"):
                        reused_hashes[domain] += 1
                    else:
                        rehashed[domain] += 1
            elif source_root.is_dir():
                for parent, dirs, files in os.walk(source_root):
                    if domain == "workspace":
                        dirs[:] = [name for name in dirs if name.lower() not in GENERATED_DIRS]
                    for filename in files:
                        path = Path(parent) / filename
                        if path.is_file():
                            seen.add(path.resolve().relative_to(source_root.resolve()).as_posix())
                            result = record_file_event(path, "initial", max_bytes, force_rehash=force_rehash)
                            if result.get("ok") and result.get("action") == "indexed":
                                counts[domain] += 1
                                if result.get("hash_reused"):
                                    reused_hashes[domain] += 1
                                else:
                                    rehashed[domain] += 1

            db_path, _number = _next_database(domain)
            conn = _connect(db_path)
            try:
                indexed = conn.execute(
                    "SELECT relative_path, physical_path FROM files "
                    "WHERE domain=? AND source_id=?",
                    (domain, source_id),
                ).fetchall()
            finally:
                conn.close()
            for row in indexed:
                relative = str(row["relative_path"]).replace("\\", "/")
                if relative not in seen:
                    if domain == "workspace" and is_generated_workspace_path(Path(relative)):
                        continue
                    result = record_file_event(Path(row["physical_path"]), "deleted", max_bytes)
                    if result.get("ok") and result.get("action") == "deleted":
                        counts[domain] += 1

    return {
        "ok": True,
        "indexed": counts,
        "pruned": pruned,
        "reused_hashes": reused_hashes,
        "rehashed": rehashed,
        "force_rehash": force_rehash,
        "scanned_roots": sorted(scanned_roots),
        "scanned_sources": scanned_sources,
        "database_dir": str(EYE_DATA_DIR),
    }



def main() -> int:
    parser = argparse.ArgumentParser(description="Persist EYES hashes and file indexes.")
    parser.add_argument("command", choices=("status", "sync", "record"))
    parser.add_argument("path", nargs="?")
    parser.add_argument("--event", default="modified")
    args = parser.parse_args()
    if args.command == "status":
        files = sorted(EYE_DATA_DIR.glob("eye_*_data_*.db")) if EYE_DATA_DIR.is_dir() else []
        print(json.dumps({"ok": True, "database_dir": str(EYE_DATA_DIR), "databases": [str(p) for p in files]}, indent=2))
        return 0
    if args.command == "sync":
        print(json.dumps(sync_all(), indent=2))
        return 0
    if not args.path:
        parser.error("record requires a file path")
    print(json.dumps(record_file_event(args.path, args.event), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())