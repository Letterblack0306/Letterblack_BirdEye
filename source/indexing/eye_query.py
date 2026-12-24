"""EYES domain-separated query database paths and migration helpers."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_STATE_DIR = Path(os.environ.get("BIRDEYE_LOCAL_STATE_ROOT", str(ROOT / "state")))
EYE_DATABASE_DIR = Path(os.environ.get("BIRDEYE_EYE_DATA_DIR", str(_DEFAULT_STATE_DIR.parent / "eye_Databa")))


def path(domain: str, kind: str = "query", number: int = 1) -> Path:
    if domain not in {"workspace", "memory", "skills"}:
        raise ValueError(f"invalid EYES domain: {domain}")
    if kind not in {"data", "query"}:
        raise ValueError(f"invalid EYES database kind: {kind}")
    return EYE_DATABASE_DIR / f"eye_{domain}_{kind}_{number:02d}.db"


def backup_database(source: Path, destination: Path) -> None:
    """Copy a SQLite database consistently, including committed WAL content, and verify integrity."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        destination.unlink()
    source_conn = sqlite3.connect(str(source), uri=False, timeout=10)
    try:
        destination_conn = sqlite3.connect(str(destination), uri=False, timeout=10)
        try:
            source_conn.backup(destination_conn)
            destination_conn.commit()
            check = destination_conn.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                raise RuntimeError(f"SQLite backup integrity_check failed for {destination}: {check}")
        finally:
            destination_conn.close()
    finally:
        source_conn.close()


def backup_file(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def connect_query(domain: str, number: int = 1) -> sqlite3.Connection:
    """Open a domain query database using SQLite WAL and full sync."""
    from source.adapters.machine_ssh_target import validate_persistent_storage_path
    from source.indexing import eye as _eye
    from source.indexing.eye_database import _active_eye_config
    qpath = path(domain, "query", number)
    target = validate_persistent_storage_path(
        qpath,
        config=_active_eye_config(root=_eye.EYE_ROOT, storage_path=qpath),
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA cache_size=-4000")
    return conn


def initialize_workspace_query(conn: sqlite3.Connection) -> None:
    """Create the workspace query schema used by search_workspace()."""
    conn.executescript(
        """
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
            extension TEXT,
            file_type TEXT,
            line_count INTEGER,
            token_count INTEGER,
            feature_terms TEXT,
            PRIMARY KEY(root, path)
        );
        CREATE INDEX IF NOT EXISTS idx_workspace_query_sha256 ON files(sha256);
        CREATE INDEX IF NOT EXISTS idx_workspace_query_path ON files(path);
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    columns = {row[1] for row in conn.execute("PRAGMA table_info(files)")}
    for name, definition in (("extension", "TEXT"), ("file_type", "TEXT"), ("line_count", "INTEGER"), ("token_count", "INTEGER"), ("feature_terms", "TEXT")):
        if name not in columns:
            conn.execute(f"ALTER TABLE files ADD COLUMN {name} {definition}")
    conn.execute(
        "INSERT OR IGNORE INTO meta(key,value) VALUES('applied_generation','0')"
    )
    conn.commit()


def initialize_vector_query(conn: sqlite3.Connection) -> None:
    """Create the isolated Memory/Skills vector query schema."""
    existing_tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    existing_triggers = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()
    }
    has_all_tables = {"meta", "idf", "embeddings", "skill_files", "embeddings_fts"} <= existing_tables
    has_all_triggers = {"embeddings_ai", "embeddings_ad", "embeddings_au"} <= existing_triggers
    if has_all_tables and has_all_triggers:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(embeddings)").fetchall()}
        if "session_context" in cols:
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_embeddings_ns_source_path "
                "ON embeddings(namespace, source_path)"
            )
            return

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS idf(feature TEXT PRIMARY KEY, idf REAL);
        CREATE TABLE IF NOT EXISTS embeddings(
            namespace TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            source_path TEXT,
            title TEXT,
            role TEXT,
            content_type TEXT,
            content_text TEXT,
            create_time_iso TEXT,
            is_reasoning INTEGER DEFAULT 0,
            source_shard TEXT,
            content_hash TEXT,
            vec BLOB NOT NULL,
            PRIMARY KEY(namespace, conversation_id, node_id)
        );
        CREATE TABLE IF NOT EXISTS skill_files(
            namespace TEXT NOT NULL DEFAULT 'skills',
            rel_path TEXT NOT NULL,
            size INTEGER NOT NULL,
            mtime_ns INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            indexed_at TEXT NOT NULL,
            PRIMARY KEY(namespace, rel_path)
        );
        """
    )
    conn.execute(
        "INSERT OR IGNORE INTO meta(key,value) VALUES('applied_generation','0')"
    )
    conn.execute(
        "INSERT OR IGNORE INTO meta(key,value) VALUES('projection_contract','UNPROVEN')"
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(embeddings)").fetchall()}
    if "session_context" not in cols:
        conn.execute("ALTER TABLE embeddings ADD COLUMN session_context TEXT")
    conn.executescript(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS embeddings_fts USING fts5(
            conversation_id,
            node_id,
            title,
            content_text,
            session_context,
            content='embeddings',
            content_rowid='rowid',
            tokenize="unicode61 tokenchars '_'"
        );
        """
    )
    _sync_memory_fts_triggers(conn, create=True)
    conn.commit()


def _sync_memory_fts_triggers(conn: sqlite3.Connection, *, create: bool = True) -> None:
    """Manage external-content FTS5 triggers so incremental updates stay fast."""
    for name in ("embeddings_ai", "embeddings_ad", "embeddings_au"):
        conn.execute(f"DROP TRIGGER IF EXISTS {name}")
    if not create:
        return
    conn.executescript(
        """
        CREATE TRIGGER IF NOT EXISTS embeddings_ai AFTER INSERT ON embeddings BEGIN
            INSERT INTO embeddings_fts(rowid, conversation_id, node_id, title, content_text, session_context)
            VALUES (new.rowid, new.conversation_id, new.node_id, new.title, new.content_text, new.session_context);
        END;
        CREATE TRIGGER IF NOT EXISTS embeddings_ad AFTER DELETE ON embeddings BEGIN
            INSERT INTO embeddings_fts(embeddings_fts, rowid, conversation_id, node_id, title, content_text, session_context)
            VALUES ('delete', old.rowid, old.conversation_id, old.node_id, old.title, old.content_text, old.session_context);
        END;
        CREATE TRIGGER IF NOT EXISTS embeddings_au AFTER UPDATE ON embeddings BEGIN
            INSERT INTO embeddings_fts(embeddings_fts, rowid, conversation_id, node_id, title, content_text, session_context)
            VALUES ('delete', old.rowid, old.conversation_id, old.node_id, old.title, old.content_text, old.session_context);
            INSERT INTO embeddings_fts(rowid, conversation_id, node_id, title, content_text, session_context)
            VALUES (new.rowid, new.conversation_id, new.node_id, new.title, new.content_text, new.session_context);
        END;
        """
    )


def _memory_generation(number: int = 1) -> int:
    return _read_canonical_generation("memory", number)


import base64 as _b64
import gzip as _gzip

_SHARED_LOG_EXTRACTOR_PY = r'''
import datetime, glob, hashlib, json, os, re, sqlite3
from pathlib import Path

MAX_TEXT_CHARS = 2400
_SECRET_RE = re.compile(
    r"(lin_api_[A-Za-z0-9]{10,}|gh[pousr]_[A-Za-z0-9_]{12,}|sk-[A-Za-z0-9_-]{16,}|"
    r"AIza[A-Za-z0-9_-]{20,}|Bearer\s+[A-Za-z0-9._\-]{16,}|"
    r"(?:api[_-]?key|secret|token|password)\s*[=:]\s*['\"]?[A-Za-z0-9._\-]{12,}['\"]?)",
    re.IGNORECASE,
)


def redact_and_clip(text: str, limit: int = MAX_TEXT_CHARS) -> str:
    cleaned = _SECRET_RE.sub("[REDACTED]", str(text or "").strip())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit] + "\n...[truncated]"


def _iso_ts(val) -> str | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        try:
            ts = float(val) / 1000.0 if float(val) > 1e12 else float(val)
            return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).isoformat()
        except Exception:
            return None
    s = str(val).strip()
    return s or None


def _extract_blocks(content) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = []
    for item in content:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict):
            itype = str(item.get("type") or "")
            if itype in ("text", "input_text", "output_text", "") and isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif itype == "tool_use":
                name = item.get("name", "tool")
                inp = json.dumps(item.get("input", {}), ensure_ascii=False)[:320]
                parts.append(f"[tool_use:{name}] {inp}")
    return "\n".join(p for p in parts if p)


_PATH_REF_RE = re.compile(
    r"(?:[A-Za-z]:\\[^\s\"'<>|]{2,140}|/(?:srv|home|opt|etc|var|Users)/[^\s\"'<>|]{2,140})"
)


def _referenced_paths(text: str) -> list[str]:
    seen = []
    for m in _PATH_REF_RE.findall(str(text or "")):
        cleaned = m.rstrip(".,;:)]}\"'")
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
        if len(seen) >= 8:
            break
    return seen


_HOME_ROOT_RE = re.compile(
    r"^(?:[a-z]:/users/[^/]+|/home/[^/]+|/Users/[^/]+|/root|[a-z]:|/)$", re.IGNORECASE
)
_PROJECT_MARKERS = (
    "/source/", "/tests/", "/src/", "/ui/", "/docs/", "/config/",
    "/lbe_guard_inspector/", "/scripts/", "/plans/", "/plan/",
)


def _is_home_like(norm_path: str) -> bool:
    clean = str(norm_path or "").replace("\\", "/").rstrip("/")
    return not clean or bool(_HOME_ROOT_RE.match(clean))


def _infer_project_path(launch_cwd: str | None, active_cwd: str | None) -> str | None:
    candidate = (active_cwd or launch_cwd or "").strip()
    if not candidate or _is_home_like(candidate):
        return None
    return candidate


def _extract_project_from_text(text: str, known_roots: list[str] | None = None) -> str | None:
    raw = str(text or "")
    for pat in (
        r"Command Working Directory:\s*([^\r\n<]+)",
        r"Active Workspaces:\s*\r?\n\s*-\s*([^\r\n<]+)",
    ):
        m = re.search(pat, raw)
        if m:
            found = _infer_project_path(None, m.group(1).strip())
            if found:
                return found
    for ref in _referenced_paths(raw):
        norm = ref.replace("\\", "/")
        low = norm.lower()
        if any(skip in low for skip in ("/.gemini/", "/appdata/local/temp", "/windows/", "/program files", "/.vscode")):
            continue
        for root in known_roots or ():
            rnorm = str(root).replace("\\", "/").rstrip("/")
            if rnorm and (low == rnorm.lower() or low.startswith(rnorm.lower() + "/")):
                return str(root)
        for marker in _PROJECT_MARKERS:
            idx = low.find(marker)
            if idx > 0:
                candidate = norm[:idx]
                if not _is_home_like(candidate):
                    return ref[:idx]
    return None


def _rec(cid, nid, title, role, ts, text, meta, default_agent, session_ctx=None):
    body = redact_and_clip(text)
    if not body or not cid or not nid:
        return None
    machine = meta.get("machine") or "local"
    cat = meta.get("source_category") or "built-in-agent"
    agent = meta.get("agent") or default_agent
    prefix = f"[{machine}/{cat}/{agent}]"
    t_str = str(title or cid)
    full_title = t_str if t_str.startswith("[") else f"{prefix} {t_str}"
    ctx = dict(session_ctx or {})
    launch_cwd = ctx.get("launch_cwd")
    active_cwd = ctx.get("active_cwd")
    proj = ctx.get("project_path") if "project_path" in ctx else _infer_project_path(launch_cwd, active_cwd)
    refs = list(dict.fromkeys([*(ctx.get("referenced_paths") or []), *_referenced_paths(body)]))[:8]
    structured_ctx = {
        k: v for k, v in {
            "machine_id": machine,
            "user_id": ctx.get("user_id") or meta.get("user"),
            "agent_id": agent,
            "session_id": str(ctx.get("session_id") or cid),
            "launch_cwd": launch_cwd,
            "project_path": proj,
            "project_association": "RESOLVED" if proj else "UNRESOLVED",
            "referenced_paths": refs,
            "timestamp": _iso_ts(ts),
        }.items()
        if v is not None and v != []
    }
    if "project_path" not in structured_ctx:
        structured_ctx["project_path"] = None
    return {
        "conversation_id": str(cid),
        "node_id": str(nid),
        "title": full_title[:140],
        "role": str(role or "assistant"),
        "create_time_iso": _iso_ts(ts),
        "content_text": body,
        "is_reasoning": 0,
        "session_context": structured_ctx,
        "source_path_override": meta.get("source_path_label"),
    }


def _eligible_files_under(base_path: Path) -> list[Path]:
    if base_path.is_file():
        return [base_path]
    if not base_path.is_dir():
        return []
    found = []
    skip_dirs = {".git", "__pycache__", "node_modules", ".venv", "cache", "code cache", "gpucache", "blob_storage"}
    skip_files = {"transcript_full.jsonl", "transcript.jsonl.tmp", "sessions.db", "session-search.db"}
    for parent, dirs, files in os.walk(base_path):
        dirs[:] = sorted(d for d in dirs if d.lower() not in skip_dirs)
        p_dir = Path(parent)
        for fn in sorted(files):
            low = fn.lower()
            if low in skip_files or low.endswith((".db-wal", ".db-shm")):
                continue
            fp = p_dir / fn
            suf = fp.suffix.lower()
            if suf in {".jsonl", ".db", ".sqlite", ".sqlite3"}:
                found.append(fp)
            elif suf == ".json" and (low.endswith(".messages.json") or low == "receipt.json"):
                found.append(fp)
            elif suf in {".log", ".txt", ".md"} and fp.stat().st_size <= 2_000_000:
                found.append(fp)
    return found


def extract_records_for_file(file: Path, meta: dict):
    suffix = file.suffix.lower()
    machine = meta.get("machine") or "local"
    if suffix in {".db", ".sqlite", ".sqlite3"}:
        uri_ro = file.as_uri() + "?mode=ro"
        try:
            conn = sqlite3.connect(uri_ro, uri=True, timeout=5)
            conn.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
        except sqlite3.Error:
            conn = sqlite3.connect(file.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA trusted_schema=OFF")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "messages" in tables:
                for row in conn.execute("SELECT * FROM messages"):
                    yield dict(row)
            elif "workspace_memory" in tables:
                for row in conn.execute("SELECT * FROM workspace_memory"):
                    item = dict(row)
                    yield dict(
                        conversation_id=item.get("project_workspace_id") or "workspace",
                        node_id=item["memory_id"],
                        title=item.get("subject"),
                        content_text=" ".join(str(item.get(k) or "") for k in ("subject", "predicate", "value_json")),
                        create_time_iso=item.get("updated_at"),
                    )
            elif "tasks" in tables and "ledger_events" in tables:
                for row in conn.execute("SELECT * FROM tasks ORDER BY created_at"):
                    d = dict(row)
                    r = _rec(
                        f"ledger-task-{d['task_id']}", "task-contract",
                        f"Task: {d.get('title') or d['task_id']}", "assistant",
                        d.get("updated_at") or d.get("created_at"),
                        f"Task {d['task_id']} ({d.get('workspace')}, status={d.get('status')}, owner={d.get('owner')})\n"
                        f"Intent: {d.get('intent')}\nRequirements: {d.get('requirements_json')}\nEvidence: {d.get('evidence_json')}",
                        meta, "project-ledger",
                    )
                    if r:
                        yield r
                if "owed_items" in tables:
                    for row in conn.execute("SELECT * FROM owed_items ORDER BY created_at"):
                        d = dict(row)
                        r = _rec(
                            f"ledger-task-{d['task_id']}", f"owed-{d['owed_id']}",
                            f"Obligation for {d['task_id']}", "assistant",
                            d.get("resolved_at") or d.get("created_at"),
                            f"Owed item {d['owed_id']} (area={d.get('area')}, status={d.get('status')}): {d.get('description')}",
                            meta, "project-ledger",
                        )
                        if r:
                            yield r
                for row in conn.execute("SELECT * FROM ledger_events ORDER BY created_at"):
                    d = dict(row)
                    eid = str(d.get("event_id") or hashlib.sha1(json.dumps(d, sort_keys=True, default=str).encode()).hexdigest()[:12])
                    task_id = str(d["task_id"])
                    kind = str(d.get("kind") or d.get("event_type") or "event")
                    payload_raw = d.get("payload_json")
                    try:
                        payload_obj = json.loads(payload_raw) if isinstance(payload_raw, str) else payload_raw
                        payload_text = json.dumps(payload_obj, ensure_ascii=False, sort_keys=True)
                    except (TypeError, ValueError):
                        payload_text = str(payload_raw or "")
                    payload_hash = str(d.get("payload_sha256") or "")
                    event_text = f"Ledger event {kind}: {payload_text}"
                    if payload_hash:
                        event_text += f" (payload_sha256={payload_hash})"
                    sctx = {
                        "session_id": task_id, "task_id": task_id, "event_id": eid,
                        "machine_id": machine, "agent_id": meta.get("agent") or "birdeye",
                    }
                    r = _rec(
                        f"ledger-task-{task_id}", f"event-{eid}",
                        f"Event {kind} on {task_id}", "assistant",
                        d.get("created_at"), event_text, meta, "project-ledger", sctx,
                    )
                    if r:
                        yield r
        finally:
            conn.close()
        return

    if suffix == ".json":
        try:
            data = json.loads(file.read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict) and isinstance(data.get("messages"), list):
            sid = str(data.get("sessionId") or data.get("conversation_id") or file.stem)
            cid = f"cline-{machine}-{sid}" if "sessionId" in data else sid
            title = str(data.get("title") or sid)
            ts_default = data.get("updated_at") or data.get("captured_at")
            for idx, msg in enumerate(data["messages"]):
                if not isinstance(msg, dict):
                    continue
                role = str(msg.get("role") or "assistant")
                if role not in ("user", "assistant"):
                    role = "assistant"
                txt = _extract_blocks(msg.get("content")) or str(msg.get("text") or "")
                if role == "user" and title == sid and txt.strip():
                    title = " ".join(txt.strip().splitlines()[:2])[:90]
                r = _rec(cid, str(msg.get("id") or msg.get("turn_key") or f"m-{idx}"), title, role, msg.get("timestamp") or ts_default, txt, meta, "cline")
                if r:
                    yield r
        elif isinstance(data, dict) and (data.get("execution_id") or file.name == "receipt.json"):
            eid = str(data.get("execution_id") or file.parent.name)
            tid = str(data.get("task_id") or eid)
            r = _rec(f"execution-{tid}", f"receipt-{eid}", f"Receipt: {data.get('command') or data.get('argv') or eid}",
                     "assistant", data.get("finished_at") or data.get("started_at"), json.dumps(data, ensure_ascii=False), meta, "execution-receipt")
            if r:
                yield r
        return

    if suffix in {".txt", ".log"}:
        try:
            lines = [ln.rstrip() for ln in file.read_text(encoding="utf-8-sig", errors="replace").splitlines() if ln.strip()]
        except OSError:
            return
        cid = f"log-{machine}-{hashlib.sha1(str(file).encode()).hexdigest()[:12]}"
        for start in range(0, min(len(lines), 1000), 25):
            r = _rec(cid, f"ln-{start}", f"Log: {file.name}", "user" if "history" in file.name.lower() else "assistant",
                     None, "\n".join(lines[start : start + 25]), meta, "terminal")
            if r:
                yield r
        return

    # .jsonl
    codex_sid = file.stem
    codex_title = file.name
    codex_launch_cwd = None
    codex_active_cwd = None
    has_codex_msg = False
    agy_sid = file.parts[-4] if len(file.parts) >= 4 and file.name == "transcript.jsonl" else file.stem
    agy_cid = f"agy-{machine}-{agy_sid}"
    agy_title = file.stem
    agy_project_path = None
    claude_cid = f"claude-{machine}-{file.stem}"
    claude_title = file.parent.name
    claude_cwd = None
    execution_receipt = None
    if file.name.lower() == "events.jsonl" and (file.parent / "receipt.json").is_file():
        try:
            execution_receipt = json.loads(
                (file.parent / "receipt.json").read_text(encoding="utf-8-sig", errors="replace")
            )
        except (OSError, ValueError):
            execution_receipt = {}
    try:
        with file.open(encoding="utf-8-sig", errors="replace") as stream:
            for idx, line in enumerate(stream):
                raw_line = line.strip()
                if not raw_line:
                    continue
                try:
                    d = json.loads(raw_line)
                except ValueError:
                    continue
                if not isinstance(d, dict):
                    continue
                # Execution event history is a first-class record stream. Keep its
                # own source_path (events.jsonl) and bind it to the receipt's task.
                if execution_receipt is not None:
                    eid = str(d.get("execution_id") or execution_receipt.get("execution_id") or file.parent.name)
                    tid = str(execution_receipt.get("task_id") or d.get("task_id") or eid)
                    seq = str(d.get("sequence") or idx)
                    event_name = str(d.get("event") or d.get("type") or "event")
                    sctx = {
                        "session_id": tid, "task_id": tid, "execution_id": eid,
                        "machine_id": machine, "agent_id": meta.get("agent") or "birdeye",
                        "project_path": execution_receipt.get("workspace"),
                    }
                    r = _rec(
                        f"execution-{tid}", f"event-{eid}-{seq}",
                        f"Execution event {event_name} ({seq})", "assistant",
                        d.get("timestamp"), json.dumps(d, ensure_ascii=False),
                        meta, "execution-event", sctx,
                    )
                    if r:
                        yield r
                    continue
                # Append-only Project Ledger JSONL events share the SQLite event
                # identity, allowing INSERT OR REPLACE to deduplicate overlapping
                # records while retaining events unique to either representation.
                if (
                    file.name.lower() == "project_ledger.jsonl"
                    and d.get("event_id") is not None
                    and d.get("task_id") is not None
                    and d.get("kind") is not None
                    and "payload" in d
                ):
                    eid = str(d.get("event_id") or hashlib.sha1(raw_line.encode()).hexdigest()[:12])
                    task_id = str(d.get("task_id"))
                    kind = str(d.get("kind") or "event")
                    payload_text = json.dumps(d.get("payload"), ensure_ascii=False, sort_keys=True)
                    payload_hash = str(d.get("payload_sha256") or "")
                    event_text = f"Ledger event {kind}: {payload_text}"
                    if payload_hash:
                        event_text += f" (payload_sha256={payload_hash})"
                    sctx = {
                        "session_id": task_id, "task_id": task_id, "event_id": eid,
                        "machine_id": machine, "agent_id": meta.get("agent") or "birdeye",
                    }
                    r = _rec(
                        f"ledger-task-{task_id}", f"event-{eid}",
                        f"Event {kind} on {task_id}", "assistant",
                        d.get("created_at"), event_text, meta, "project-ledger", sctx,
                    )
                    if r:
                        yield r
                    continue
                # 1. Native BirdEye Memory record
                if ("conversation_id" in d or "node_id" in d) and ("content_text" in d or "content" in d):
                    yield d
                    continue
                # 2. Antigravity CLI transcript
                if "step_index" in d and "type" in d:
                    stype = str(d.get("type") or "")
                    ts = d.get("created_at")
                    nid = f"step-{d.get('step_index', idx)}-{idx}"
                    explicit_ws = d.get("workspace") or d.get("cwd") or d.get("project_path")
                    if isinstance(explicit_ws, str):
                        agy_project_path = _infer_project_path(None, explicit_ws) or agy_project_path
                    if stype == "USER_INPUT":
                        txt = str(d.get("content") or "")
                        agy_project_path = _extract_project_from_text(txt) or agy_project_path
                        m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", txt, re.S)
                        if m:
                            txt = m.group(1)
                        if agy_title == file.stem and txt.strip():
                            agy_title = " ".join(txt.strip().splitlines()[:2])[:90]
                        sctx = {"session_id": agy_sid}
                        if agy_project_path:
                            sctx["project_path"] = agy_project_path
                        r = _rec(agy_cid, nid, agy_title, "user", ts, txt, meta, "antigravity-cli", sctx)
                        if r:
                            yield r
                    elif stype == "PLANNER_RESPONSE":
                        chunks = []
                        resp = d.get("response") or d.get("content") or ""
                        if isinstance(resp, str) and resp.strip():
                            chunks.append(resp.strip())
                        for tc in d.get("tool_calls") or []:
                            if isinstance(tc, dict):
                                name = tc.get("name") or tc.get("tool_name") or "tool"
                                args = tc.get("arguments") or tc.get("args") or ""
                                if not isinstance(args, str):
                                    args = json.dumps(args, ensure_ascii=False)
                                chunks.append(f"[tool:{name}] {args[:320]}")
                        joined_chunks = "\n".join(chunks)
                        if joined_chunks:
                            agy_project_path = _extract_project_from_text(joined_chunks) or agy_project_path
                            sctx = {"session_id": agy_sid}
                            if agy_project_path:
                                sctx["project_path"] = agy_project_path
                            r = _rec(agy_cid, nid, agy_title, "assistant", ts, joined_chunks, meta, "antigravity-cli", sctx)
                            if r:
                                yield r
                    elif stype in ("ERROR", "TASK_BOUNDARY", "CHECKPOINT"):
                        content_txt = f"[{stype}] {d.get('content') or ''}"
                        agy_project_path = _extract_project_from_text(content_txt) or agy_project_path
                        sctx = {"session_id": agy_sid}
                        if agy_project_path:
                            sctx["project_path"] = agy_project_path
                        r = _rec(agy_cid, nid, agy_title, "assistant", ts, content_txt, meta, "antigravity-cli", sctx)
                        if r:
                            yield r
                    continue
                # 3. Codex CLI rollout / turn_context / event logs
                etype = d.get("type")
                payload = d.get("payload") if isinstance(d.get("payload"), dict) else None
                if etype == "turn_context" and isinstance(d.get("cwd"), str):
                    codex_active_cwd = d["cwd"]
                    if codex_launch_cwd is None:
                        codex_launch_cwd = codex_active_cwd
                    continue
                if payload is not None and etype in ("session_meta", "turn_context", "response_item", "event_msg"):
                    ptype = payload.get("type")
                    ts = d.get("timestamp")
                    sctx = {"session_id": codex_sid, "launch_cwd": codex_launch_cwd, "active_cwd": codex_active_cwd}
                    if etype == "session_meta":
                        codex_sid = str(payload.get("session_id") or payload.get("id") or codex_sid)
                        cwd_label = str(payload.get("cwd") or "")
                        if cwd_label:
                            codex_launch_cwd = cwd_label
                            codex_active_cwd = cwd_label
                            codex_title = f"{Path(cwd_label).name or cwd_label} ({codex_sid[:8]})"
                    elif etype == "turn_context" and isinstance(payload.get("cwd"), str):
                        codex_active_cwd = payload["cwd"]
                        if codex_launch_cwd is None:
                            codex_launch_cwd = codex_active_cwd
                    elif etype == "response_item" and ptype == "message":
                        role = str(payload.get("role") or "")
                        if role in ("user", "assistant"):
                            txt = _extract_blocks(payload.get("content"))
                            if "<INSTRUCTIONS>" not in txt and "# AGENTS.md instructions" not in txt and txt.strip():
                                has_codex_msg = True
                                if role == "user" and (codex_title == file.name or codex_title.endswith(f"({codex_sid[:8]})")):
                                    codex_title = " ".join(txt.strip().splitlines()[:2])[:90] or codex_title
                                r = _rec(f"codex-{machine}-{codex_sid}", f"msg-{idx}", codex_title, role, ts, txt, meta, "codex", sctx)
                                if r:
                                    yield r
                    elif etype == "response_item" and ptype in ("function_call", "custom_tool_call"):
                        name = str(payload.get("name") or "tool")
                        args = payload.get("arguments") or payload.get("input") or ""
                        if not isinstance(args, str):
                            args = json.dumps(args, ensure_ascii=False)
                        r = _rec(f"codex-{machine}-{codex_sid}", f"tool-{idx}", codex_title, "assistant", ts, f"[tool:{name}] {args[:360]}", meta, "codex", sctx)
                        if r:
                            yield r
                    elif etype == "event_msg" and ptype in ("user_message", "agent_message", "turn_aborted"):
                        if not (ptype in ("user_message", "agent_message") and has_codex_msg):
                            role = "user" if ptype == "user_message" else "assistant"
                            txt = str(payload.get("message") or payload.get("reason") or payload.get("text") or "")
                            r = _rec(f"codex-{machine}-{codex_sid}", f"evt-{idx}", codex_title, role, ts, txt, meta, "codex", sctx)
                            if r:
                                yield r
                    continue
                # 4. Codex history.jsonl
                if "session_id" in d and "ts" in d and "text" in d:
                    r = _rec(f"codex-hist-{machine}-{d['session_id']}", f"h-{idx}", str(d["text"])[:80], "user", d.get("ts"), d["text"], meta, "codex", {"session_id": str(d["session_id"])})
                    if r:
                        yield r
                    continue
                # 5. Claude CLI
                if etype in ("user", "assistant") and isinstance(d.get("message"), dict):
                    if isinstance(d.get("cwd"), str):
                        claude_cwd = d["cwd"]
                    msg = d["message"]
                    role = str(msg.get("role") or etype)
                    if role in ("user", "assistant"):
                        txt = _extract_blocks(msg.get("content"))
                        if txt.strip():
                            if role == "user" and claude_title == file.parent.name:
                                claude_title = " ".join(txt.strip().splitlines()[:2])[:90]
                            sctx = {"session_id": str(d.get("sessionId") or file.stem), "launch_cwd": claude_cwd, "active_cwd": d.get("cwd") or claude_cwd}
                            r = _rec(claude_cid, str(d.get("uuid") or f"c-{idx}"), claude_title, role, d.get("timestamp"), txt, meta, "claude", sctx)
                            if r:
                                yield r
                    continue
                # 6. BirdEye operational journals (workspace_journal.jsonl / config_changes.jsonl)
                if ("classification" in d or "decision" in d) and ("argv" in d or "command" in d or "workspace" in d):
                    rid = str(d.get("receipt_id") or f"j-{idx}")
                    tid = str(d.get("task_id") or rid)
                    label = d.get("classification") or d.get("decision") or "EVENT"
                    sctx = {"session_id": tid, "project_path": d.get("workspace") if isinstance(d.get("workspace"), str) else None}
                    r = _rec(f"journal-{tid}", f"{rid}-{idx}", f"{label} in {d.get('workspace')}",
                             "assistant", d.get("timestamp") or d.get("recorded_at"), json.dumps(d, ensure_ascii=False), meta, "workspace-journal", sctx)
                    if r:
                        yield r
                    continue
                if "sha256_after" in d or "root_id" in d or "action" in d:
                    r = _rec("oracle-config-changes", f"cfg-{idx}", f"Config change on {d.get('root_id') or d.get('id') or 'config'}",
                             "assistant", d.get("timestamp"), json.dumps(d, ensure_ascii=False), meta, "config-audit")
                    if r:
                        yield r
                    continue
    except OSError:
        return
'''

_LOCAL_EXTRACTOR_NS: dict[str, Any] = {}
exec(_SHARED_LOG_EXTRACTOR_PY, _LOCAL_EXTRACTOR_NS)


def _memory_root():
    from source.indexing.eye import load_config
    return next((r for r in load_config()["roots"] if r.get("id") == "memory"
                 and r.get("enabled", True) and r.get("index", True)), None)


def _memory_state_dir() -> Path:
    explicit = os.environ.get("BIRDEYE_LOCAL_STATE_ROOT") or os.environ.get("BIRDEYE_STATE_ROOT")
    if explicit:
        return Path(explicit)
    installed_state = ROOT.parent / "state"
    if (ROOT.parent / "INSTALLATION_MANIFEST.json").is_file() and installed_state.is_dir():
        return installed_state
    return _DEFAULT_STATE_DIR


def _remote_mcp_memory_sources() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Resolve enabled remote-mcp-memory plan sources without exposing credentials."""
    from source.adapters.shared_memory_plans import resolve_remote_memory_source

    root = _memory_root()
    if not root:
        return [], []
    state_dir = _memory_state_dir()
    resolved_list: list[dict[str, Any]] = []
    statuses: list[dict[str, Any]] = []
    for raw_source in root.get("sources", []):
        if not isinstance(raw_source, dict) or not raw_source.get("enabled", True):
            continue
        if str(raw_source.get("kind") or "").strip().lower() != "remote-mcp-memory":
            continue
        resolved = resolve_remote_memory_source(raw_source, state_dir=state_dir)
        resolved_list.append(resolved)
        statuses.append({
            "id": resolved["id"],
            "kind": "remote-mcp-memory",
            "machine": "remote-mcp",
            "source_category": resolved["source_category"],
            "source_class": resolved["source_class"],
            "endpoint": resolved.get("url"),
            "status": resolved["status"],
        })
    return resolved_list, statuses


def _memory_canonical_db() -> Path | None:
    root = _memory_root()
    return Path(root["path"]) / "memory.db" if root else None


def _memory_source_plan() -> tuple[list[tuple[Path, str, dict[str, Any]]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Partition configured Memory root into local files, remote SSH sources, and status entries."""
    from source.indexing.eye import classify_memory_source, resolve_memory_source, _load_registry_config

    root = _memory_root()
    if not root:
        return [], [], []
    base = Path(root["path"]).resolve(strict=True)
    local_files: list[tuple[Path, str, dict[str, Any]]] = []
    seen_files: set[Path] = set()
    db = base / "memory.db"
    if db.is_file() and db.resolve().is_relative_to(base):
        resolved = db.resolve()
        seen_files.add(resolved)
        local_files.append((resolved, "memory", {"source_category": "built-in-agent", "machine": "local", "agent": "memory"}))

    registry_cfg, _ = _load_registry_config()
    remote_sources: list[dict[str, Any]] = []
    statuses: list[dict[str, Any]] = []

    resolved_mcp_list, mcp_statuses = _remote_mcp_memory_sources()
    mcp_by_id = {entry["id"]: entry for entry in mcp_statuses}

    for raw_source in root.get("sources", []):
        if not isinstance(raw_source, dict) or not raw_source.get("enabled", True):
            continue
        source = resolve_memory_source(raw_source, registry_config=registry_cfg)
        sid = str(source.get("id") or "")
        cat = classify_memory_source(source)
        res_status = str(source.get("resolution_status") or "local")
        if res_status == "remote-mcp":
            if sid in mcp_by_id:
                statuses.append(mcp_by_id[sid])
            continue
        meta = {
            "id": sid,
            "machine": source.get("machine") or "local",
            "agent": source.get("agent"),
            "source_category": cat,
            "raw_path": str(source.get("path") or ""),
        }
        if res_status == "unresolved":
            statuses.append({
                "id": sid, "source_category": cat, "machine": source.get("machine"),
                "path": source.get("path"), "status": "UNRESOLVED",
                "error": source.get("resolution_error") or "Unregistered machine identity",
            })
            continue
        if res_status == "remote-mcp":
            # Non-filesystem sources are queried through their MCP adapter.
            statuses.append({**meta, "status": "REMOTE_MCP", "machine": "remote-mcp"})
            continue
        if res_status == "remote":
            remote_sources.append({**source, **meta})
            continue
        path = Path(str(source["path"]))
        if not path.exists():
            statuses.append({
                "id": sid, "source_category": cat, "machine": source.get("machine") or "local",
                "path": str(path), "status": "NOT FOUND", "error": "Configured path does not exist",
            })
            continue
        resolved_base = path.resolve(strict=True)
        eligible = _LOCAL_EXTRACTOR_NS["_eligible_files_under"](resolved_base)
        for file in eligible:
            rfile = file.resolve(strict=True)
            if resolved_base.is_dir() and not rfile.is_relative_to(resolved_base):
                raise ValueError("Memory source escapes its registered directory")
            if rfile not in seen_files:
                seen_files.add(rfile)
                local_files.append((rfile, sid, meta))
        statuses.append({
            "id": sid, "source_category": cat, "machine": source.get("machine") or "local",
            "path": str(resolved_base), "status": "FOUND" if eligible else "EMPTY", "files": len(eligible),
        })
    return local_files, remote_sources, statuses


def _memory_inputs():
    local_files, remote_sources, _ = _memory_source_plan()
    inputs: list[tuple[Path, str]] = [(f, sid) for f, sid, _ in local_files]
    for src in remote_sources:
        inputs.append((Path(f"remote://{src.get('machine')}/{src['id']}"), src["id"]))
    return inputs


def _memory_stamp(inputs):
    records = []
    for file, source_id in inputs:
        raw_str = str(file)
        if raw_str.startswith("remote://") or raw_str.startswith("remote:\\"):
            records.append((source_id, raw_str.replace("\\", "/"), "remote"))
            continue
        if not file.exists():
            records.append((source_id, raw_str, "missing"))
            continue
        for part in (file, Path(str(file) + "-wal")):
            if part != file and not part.exists():
                continue
            stat = part.stat()
            records.append((source_id, str(part), stat.st_size, stat.st_mtime_ns, stat.st_ino))
    return hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()


def _memory_records(file, meta: dict[str, Any] | None = None):
    yield from _LOCAL_EXTRACTOR_NS["extract_records_for_file"](Path(file), meta or {"source_category": "built-in-agent"})


def _collect_remote_source_records(
    remote_sources: list[dict[str, Any]],
) -> tuple[Any, list[dict[str, Any]]]:
    """Stream normalized records one remote machine at a time through machine_ssh_target."""
    if not remote_sources:
        return iter(()), []
    from source.adapters.machine_ssh_target import resolve_machine_identity, run_ssh_program
    from source.indexing.eye import _load_registry_config

    cfg, cfg_err = _load_registry_config()
    if cfg is None:
        return iter(()), [
            {"id": s["id"], "source_category": s["source_category"], "machine": s.get("machine"),
             "path": s["raw_path"], "status": "UNRESOLVED", "error": cfg_err}
            for s in remote_sources
        ]

    by_target_key: dict[str, tuple[dict[str, Any], list[dict[str, Any]]]] = {}
    statuses: list[dict[str, Any]] = []
    for s in remote_sources:
        identity = resolve_machine_identity(s.get("machine"), config=cfg)
        if identity["status"] != "remote":
            statuses.append({
                "id": s["id"], "source_category": s["source_category"], "machine": s.get("machine"),
                "path": s["raw_path"], "status": "UNRESOLVED", "error": identity.get("message"),
            })
            continue
        tgt = identity["target"]
        tid = str(tgt.get("id") or tgt.get("expected_hostname"))
        by_target_key.setdefault(tid, (tgt, []))[1].append(s)

    def _stream():
        import gc, io
        for tid, (target, batch) in by_target_key.items():
            spec_list = [
                {"id": s["id"], "path": s["raw_path"], "machine": s.get("machine"),
                 "agent": s.get("agent"), "source_category": s["source_category"], "user": s.get("user")}
                for s in batch
            ]
            inner = (
                "import base64, gzip\n"
                + _SHARED_LOG_EXTRACTOR_PY
                + f"\nspecs = {spec_list!r}\n"
                "out_lines = []\n"
                "src_statuses = []\n"
                "for sp in specs:\n"
                "    p = Path(sp['path'])\n"
                "    if not p.exists():\n"
                "        src_statuses.append({'id': sp['id'], 'source_category': sp['source_category'], 'machine': sp['machine'], 'path': sp['path'], 'status': 'NOT FOUND', 'error': 'Configured path does not exist'})\n"
                "        continue\n"
                "    files = _eligible_files_under(p)\n"
                "    count = 0\n"
                "    for f in files:\n"
                "        meta = dict(sp, source_path_label=f\"remote://{sp['machine']}/{f}\")\n"
                "        for rec in extract_records_for_file(f, meta):\n"
                "            rec['_sid'] = sp['id']\n"
                "            rec['_spath'] = meta['source_path_label']\n"
                "            out_lines.append(json.dumps(rec, ensure_ascii=False))\n"
                "            count += 1\n"
                "    src_statuses.append({'id': sp['id'], 'source_category': sp['source_category'], 'machine': sp['machine'], 'path': sp['path'], 'status': 'FOUND' if files else 'EMPTY', 'files': len(files), 'records': count})\n"
                "blob = gzip.compress(('\\n'.join(out_lines)).encode('utf-8'))\n"
                "return {'ok': True, 'statuses': src_statuses, 'payload_b64': base64.b64encode(blob).decode('ascii')}\n"
            )
            run_res = run_ssh_program(target, inner, timeout=180)
            if not run_res.get("ok"):
                err_code = str(run_res.get("error") or "SSH_TRANSPORT_UNAVAILABLE")
                for s in batch:
                    statuses.append({
                        "id": s["id"], "source_category": s["source_category"], "machine": s.get("machine"),
                        "path": s["raw_path"], "status": err_code, "error": run_res.get("message"),
                    })
                continue
            res_payload = run_res["result"]
            statuses.extend(res_payload.get("statuses") or [])
            b64 = res_payload.pop("payload_b64", "")
            if b64:
                compressed = _b64.b64decode(b64)
                del b64
                with _gzip.GzipFile(fileobj=io.BytesIO(compressed), mode="rb") as gz:
                    for raw_ln in gz:
                        line = raw_ln.decode("utf-8", errors="replace").strip()
                        if not line:
                            continue
                        rec = json.loads(line)
                        sid = str(rec.pop("_sid", tid))
                        spath = str(rec.pop("_spath", f"remote://{tid}"))
                        yield (rec, sid, spath)
                del compressed
            del run_res, res_payload
            gc.collect()

    return _stream(), statuses


def _terms(text):
    return set(re.findall(r"\w+", text.casefold()))


def _insert_memory_record(
    query_conn: sqlite3.Connection,
    record: dict[str, Any],
    source_id: str,
    source_path: str,
    *,
    existing_hashes: dict[tuple[str, str], str] | None = None,
) -> int:
    if not isinstance(record, dict):
        raise ValueError("Invalid Memory record")
    if record.get("is_reasoning") or record.get("role") in ("reasoning", "system", "developer"):
        return 0
    cid, nid = record.get("conversation_id"), record.get("node_id")
    text = record.get("content_text", record.get("content"))
    if not cid or not nid or not isinstance(text, str):
        raise ValueError("Memory records require conversation_id, node_id and text")
    clean_text = _LOCAL_EXTRACTOR_NS["redact_and_clip"](text) if "[REDACTED]" not in text and len(text) > 2400 else _LOCAL_EXTRACTOR_NS["redact_and_clip"](text, limit=max(len(text), 2400))
    digest = hashlib.sha256(clean_text.encode()).hexdigest()
    if existing_hashes is not None and existing_hashes.get((str(cid), str(nid))) == digest:
        return 0
    sctx = record.get("session_context")
    sctx_json = json.dumps(sctx, ensure_ascii=False) if isinstance(sctx, dict) else None
    extra_ctx = " ".join(
        str(v) for v in (
            (sctx or {}).get("machine_id"),
            (sctx or {}).get("user_id"),
            (sctx or {}).get("agent_id"),
            (sctx or {}).get("session_id"),
            (sctx or {}).get("launch_cwd"),
            (sctx or {}).get("project_path"),
            " ".join((sctx or {}).get("referenced_paths") or []),
        ) if v
    ) if isinstance(sctx, dict) else ""
    terms = sorted(_terms(f"{clean_text} {extra_ctx}"))
    query_conn.execute(
        "INSERT OR REPLACE INTO embeddings(namespace,conversation_id,node_id,content_text,title,role,"
        "create_time_iso,source_shard,source_path,content_hash,session_context,vec) VALUES('memory',?,?,?,?,?,?,?,?,?,?,?)",
        (str(cid), str(nid), clean_text, record.get("title"), record.get("role"),
         record.get("create_time_iso"), source_id, str(source_path), digest,
         sctx_json, json.dumps(terms).encode()),
    )
    return 1


def _ensure_memory_fts(conn: sqlite3.Connection, *, force: bool = False) -> bool:
    """Ensure the external-content FTS5 index matches embeddings without extra RAM."""
    if not force:
        row = conn.execute("SELECT value FROM meta WHERE key='fts_ready'").fetchone()
        if row and row[0] == "1":
            return True
    conn.execute("INSERT INTO embeddings_fts(embeddings_fts) VALUES('rebuild')")
    conn.execute(
        "INSERT INTO meta(key,value) VALUES('fts_ready','1') "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
    )
    return True


def _fts_candidate_rowids(conn: sqlite3.Connection, terms: set[str], limit: int = 450) -> list[int]:
    """Select high-value candidate rowids via FTS5 BM25 without full-table JSON parsing."""
    tokens = sorted((t for t in terms if t), key=lambda t: (-len(t), t))[:24]
    if not tokens:
        return []
    rowids: list[int] = []
    seen: set[int] = set()
    queries: list[tuple[str, int]] = []
    if len(tokens) <= 12:
        queries.append((" AND ".join(f'"{t}"' for t in tokens), min(150, limit)))
    queries.append((" OR ".join(f'"{t}"' for t in tokens), limit))
    for match_expr, q_limit in queries:
        try:
            rows = conn.execute(
                "SELECT rowid FROM embeddings_fts WHERE embeddings_fts MATCH ? ORDER BY bm25(embeddings_fts) LIMIT ?",
                (match_expr, int(q_limit)),
            ).fetchall()
        except sqlite3.Error:
            continue
        for r in rows:
            rid = int(r[0])
            if rid not in seen:
                seen.add(rid)
                rowids.append(rid)
                if len(rowids) >= limit:
                    return rowids
    return rowids


def _rebuild_memory_namespace(query_conn: sqlite3.Connection) -> int:
    """Refresh the existing EYES projection from local and remote configured sources."""
    import gc

    query_conn.execute("PRAGMA cache_size=-4000")
    local_files, remote_sources, source_statuses = _memory_source_plan()
    inputs = _memory_inputs()
    stamp = _memory_stamp(inputs)
    _sync_memory_fts_triggers(query_conn, create=False)
    query_conn.execute("DELETE FROM embeddings WHERE namespace='memory'")
    query_conn.execute("DELETE FROM idf")
    query_conn.execute("DELETE FROM meta WHERE key IN ('dim','n_docs','include_reasoning','fts_ready')")
    count = 0
    for file, source_id, meta in local_files:
        for record in _memory_records(file, meta):
            count += _insert_memory_record(query_conn, record, source_id, str(file))
    gc.collect()

    remote_stream, remote_statuses = _collect_remote_source_records(remote_sources)
    for rec, sid, spath in remote_stream:
        count += _insert_memory_record(query_conn, rec, sid, spath)
    source_statuses.extend(remote_statuses)

    query_conn.executemany(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        [
            ("source_stamp", stamp),
            ("n_docs", str(count)),
            ("include_reasoning", "False"),
            ("memory_sources_status", json.dumps(source_statuses, ensure_ascii=False)),
        ],
    )
    _ensure_memory_fts(query_conn, force=True)
    _sync_memory_fts_triggers(query_conn, create=True)
    return count


def _runtime_project_roots() -> list[str]:
    """Return concrete workspace/project root hints without mutating config."""
    try:
        from source.indexing.eye import load_config
        roots = load_config().get("roots") or []
    except Exception:
        roots = []
    hints: list[str] = []
    for root in roots:
        if not isinstance(root, dict):
            continue
        for key in ("path", "raw_path"):
            val = str(root.get(key) or "").strip()
            if val and not val.lower().endswith(("chat_&_session", "/docs", "\\docs")):
                hints.append(val)
    return list(dict.fromkeys(hints))


def _correlate_session_context(
    row: dict[str, Any],
    *,
    known_roots: list[str],
    conv_cache: dict[str, str | None],
    conn: sqlite3.Connection,
) -> dict[str, Any] | None:
    """Resolve session project_association using captured metadata and text provenance."""
    sctx = row.get("session_context")
    if isinstance(sctx, str):
        try:
            sctx = json.loads(sctx)
        except ValueError:
            sctx = None
    if not isinstance(sctx, dict):
        return None
    ctx = dict(sctx)
    if not ctx.get("project_path"):
        cid = str(row.get("conversation_id") or "")
        inferred = _LOCAL_EXTRACTOR_NS["_infer_project_path"](
            ctx.get("launch_cwd"), ctx.get("active_cwd")
        )
        if not inferred:
            for ref in ctx.get("referenced_paths") or []:
                inferred = _LOCAL_EXTRACTOR_NS["_extract_project_from_text"](str(ref), known_roots)
                if inferred:
                    break
        if not inferred:
            inferred = _LOCAL_EXTRACTOR_NS["_extract_project_from_text"](str(row.get("content_text") or ""), known_roots)
        if not inferred and cid:
            if cid not in conv_cache:
                sibling = None
                for sib in conn.execute(
                    "SELECT session_context, content_text FROM embeddings "
                    "WHERE namespace='memory' AND conversation_id=? LIMIT 25",
                    (cid,),
                ).fetchall():
                    sib_ctx_raw = sib[0]
                    if isinstance(sib_ctx_raw, str):
                        try:
                            sib_ctx = json.loads(sib_ctx_raw)
                            if isinstance(sib_ctx, dict) and sib_ctx.get("project_path"):
                                sibling = str(sib_ctx["project_path"])
                                break
                        except ValueError:
                            pass
                    sibling = _LOCAL_EXTRACTOR_NS["_extract_project_from_text"](str(sib[1] or ""), known_roots)
                    if sibling:
                        break
                conv_cache[cid] = sibling
            inferred = conv_cache[cid]
        if inferred:
            ctx["project_path"] = inferred
            ctx["project_association"] = "RESOLVED"
        elif "project_association" not in ctx:
            ctx["project_association"] = "UNRESOLVED"
    else:
        ctx.setdefault("project_association", "RESOLVED")
    return ctx


def _compact_memory_hit(
    r: dict[str, Any],
    *,
    terms: set[str],
    query_text: str,
    max_chars: int = 480,
    compact: bool = True,
) -> dict[str, Any]:
    """Bound raw message payloads and keep provenance concise for agent callers."""
    body = str(r.get("content_text") or "")
    sctx = r.get("session_context")
    if isinstance(sctx, dict) and compact:
        compact_ctx = {
            k: v for k, v in sctx.items()
            if k in (
                "machine_id", "user_id", "agent_id", "session_id",
                "launch_cwd", "project_path", "project_association", "timestamp",
            ) and (v is not None or k == "project_path")
        }
        refs = sctx.get("referenced_paths")
        if isinstance(refs, list) and refs:
            compact_ctx["referenced_paths"] = refs[:3]
        r["session_context"] = compact_ctx
    if compact and max_chars > 0 and len(body) > max_chars:
        low = body.casefold()
        anchor = low.find(query_text) if query_text else -1
        if anchor < 0 and terms:
            for tok in sorted(terms, key=lambda t: (-len(t), t)):
                anchor = low.find(tok)
                if anchor >= 0:
                    break
        if anchor < 0:
            excerpt = body[:max_chars].rstrip() + "..."
        else:
            start = max(0, anchor - max_chars // 3)
            end = min(len(body), start + max_chars)
            if end - start < max_chars and start > 0:
                start = max(0, end - max_chars)
            prefix = "..." if start > 0 else ""
            suffix = "..." if end < len(body) else ""
            excerpt = prefix + body[start:end].strip() + suffix
        r["content_chars"] = len(body)
        r["truncated"] = True
        r["content_text"] = excerpt
    if compact:
        r.pop("namespace", None)
        if not r.get("is_reasoning"):
            r.pop("is_reasoning", None)
        if r.get("content_type") is None:
            r.pop("content_type", None)
    return r


def _apply_incremental_memory_changes(
    query_conn: sqlite3.Connection,
    canonical: int,
    applied: int,
    number: int = 1,
) -> dict[str, int]:
    """Incrementally project changed local Memory sources from canonical data DB."""
    from source.indexing.eye import classify_memory_source, resolve_memory_source, _load_registry_config

    data_path = path("memory", "data", number)
    if not data_path.is_file():
        return {"replayed": 0, "documents": query_conn.execute("SELECT COUNT(*) FROM embeddings WHERE namespace='memory'").fetchone()[0]}

    root = _memory_root()
    cfg, _ = _load_registry_config()
    sources_by_id: dict[str, dict[str, Any]] = {}
    if root:
        for src in root.get("sources") or []:
            if isinstance(src, dict) and src.get("id"):
                resolved = resolve_memory_source(src, registry_config=cfg)
                if resolved.get("resolution_status") == "local" and resolved.get("path"):
                    sources_by_id[str(src["id"])] = {
                        "id": str(src["id"]),
                        "base": Path(str(resolved["path"])),
                        "meta": {
                            "source_category": classify_memory_source(src),
                            "machine": resolved.get("machine") or "local",
                            "agent": src.get("agent"),
                            "user": src.get("user"),
                        },
                    }

    dconn = sqlite3.connect(data_path.as_uri() + "?mode=ro", uri=True, timeout=15)
    try:
        rows = dconn.execute(
            "SELECT source_id, relative_path, event FROM changes WHERE generation > ? ORDER BY id",
            (int(applied),),
        ).fetchall()
    finally:
        dconn.close()

    pending_targets: dict[tuple[str, str], str] = {}
    for src_id, rel_path, ev in rows:
        sid = str(src_id or "")
        if sid.startswith("memory/sources/"):
            sid = sid[len("memory/sources/"):]
        pending_targets[(sid, str(rel_path or "."))] = str(ev or "modified")

    replayed = 0
    for (sid, rel), ev in pending_targets.items():
        if rel == "memory.db":
            continue
        info = sources_by_id.get(sid)
        if not info:
            continue
        base: Path = info["base"]
        target = base if rel == "." else (base / rel)
        if ev == "deleted" or not target.exists():
            query_conn.execute(
                "DELETE FROM embeddings WHERE namespace='memory' AND source_path=?",
                (str(target),),
            )
            replayed += 1
            continue
        if target.is_file() and target in _LOCAL_EXTRACTOR_NS["_eligible_files_under"](target):
            target_str = str(target)
            existing = {
                (str(r[0]), str(r[1])): str(r[2] or "")
                for r in query_conn.execute(
                    "SELECT conversation_id, node_id, content_hash FROM embeddings "
                    "WHERE namespace='memory' AND source_path=?",
                    (target_str,),
                ).fetchall()
            }
            seen: set[tuple[str, str]] = set()
            for rec in _memory_records(target, info["meta"]):
                if not isinstance(rec, dict):
                    continue
                if rec.get("is_reasoning") or rec.get("role") in ("reasoning", "system", "developer"):
                    continue
                cid, nid = rec.get("conversation_id"), rec.get("node_id")
                if cid and nid:
                    seen.add((str(cid), str(nid)))
                _insert_memory_record(query_conn, rec, sid, target_str, existing_hashes=existing)
            stale = set(existing.keys()) - seen
            if stale:
                query_conn.executemany(
                    "DELETE FROM embeddings WHERE namespace='memory' AND conversation_id=? AND node_id=?",
                    list(stale),
                )
            replayed += 1

    n_docs = query_conn.execute("SELECT COUNT(*) FROM embeddings WHERE namespace='memory'").fetchone()[0]
    query_conn.executemany(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        [
            ("n_docs", str(n_docs)),
            ("applied_generation", str(canonical)),
            ("projection_contract", "PASS"),
        ],
    )
    return {"replayed": replayed, "documents": n_docs}


def memory_query(method, **params):
    import heapq

    if not _memory_root():
        raise ValueError("Memory is not configured")
    local_files, remote_sources, _ = _memory_source_plan()
    inputs = _memory_inputs()
    if not inputs:
        raise ValueError("No Memory database or message source is registered")

    cid, nid = params.get("conversation_id"), params.get("node_id") or params.get("memory_id")
    conn = connect_query("memory")
    try:
        has_schema = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN ('embeddings','embeddings_fts','meta')"
        ).fetchone()[0] == 3
        if not has_schema:
            initialize_vector_query(conn)
        row_count = conn.execute("SELECT COUNT(*) FROM embeddings WHERE namespace='memory'").fetchone()[0]
        prior = conn.execute("SELECT value FROM meta WHERE key='source_stamp'").fetchone()
        # Only auto-rebuild inline when empty or local-only sources changed; never block live
        # queries for cross-machine SSH rebuilds when an active Memory projection exists.
        if row_count == 0 or (not remote_sources and (not prior or prior[0] != _memory_stamp(inputs))):
            if not has_schema:
                initialize_vector_query(conn)
            conn.execute("BEGIN IMMEDIATE")
            _rebuild_memory_namespace(conn)
            conn.execute("INSERT OR REPLACE INTO meta VALUES('applied_generation',?)",
                         (str(_memory_generation()),))
            conn.commit()
            row_count = conn.execute("SELECT COUNT(*) FROM embeddings WHERE namespace='memory'").fetchone()[0]

        conn.row_factory = sqlite3.Row
        where = ["namespace='memory'"]
        sql_params: list[Any] = []
        if cid:
            where.append("conversation_id=?")
            sql_params.append(cid)
        if nid:
            where.append("node_id=?")
            sql_params.append(nid)
        remote_warnings: list[str] = []

        if method in ("search", "recall", "related"):
            q = params.get("query", "").strip().casefold()
            mode = params.get("mode", "hybrid")
            if method == "related":
                seed_rows = conn.execute(
                    "SELECT content_text FROM embeddings WHERE " + " AND ".join(where), sql_params
                ).fetchall()
                q = " ".join(r["content_text"] or "" for r in seed_rows).casefold()
                where = ["namespace='memory'"]
                sql_params = []
                if cid and nid:
                    where.append("NOT (conversation_id=? AND node_id=?)")
                    sql_params = [cid, nid]
            elif not q:
                raise ValueError("Memory query cannot be empty")

            sql_where = " AND ".join(where)
            terms = _terms(q)
            k = max(1, int(params.get("k", 10)))
            use_prefilter = row_count > 2000 and not ((cid or nid) and method != "related")
            if use_prefilter:
                fts_row = conn.execute("SELECT value FROM meta WHERE key='fts_ready'").fetchone()
                if not fts_row or fts_row[0] != "1":
                    conn.execute("BEGIN IMMEDIATE")
                    _ensure_memory_fts(conn, force=True)
                    conn.commit()

            rows_iter: Any
            if not use_prefilter:
                rows_iter = conn.execute(f"SELECT * FROM embeddings WHERE {sql_where}", sql_params)
            elif mode == "identifier":
                rows_iter = conn.execute(
                    f"SELECT * FROM embeddings WHERE {sql_where} AND (LOWER(conversation_id)=? OR LOWER(node_id)=?)",
                    [*sql_params, q, q],
                )
            elif mode == "title":
                cand_ids = _fts_candidate_rowids(conn, terms, limit=1000)
                if cand_ids:
                    ph = ",".join("?" for _ in cand_ids)
                    rows_iter = conn.execute(
                        f"SELECT * FROM embeddings WHERE rowid IN ({ph}) AND {sql_where} AND LOWER(COALESCE(title,'')) LIKE ?",
                        [*cand_ids, *sql_params, f"%{q}%"],
                    ).fetchall()
                else:
                    rows_iter = []
                if not rows_iter:
                    rows_iter = conn.execute(
                        f"SELECT * FROM embeddings WHERE {sql_where} AND LOWER(COALESCE(title,'')) LIKE ? LIMIT ?",
                        [*sql_params, f"%{q}%", max(k * 20, 200)],
                    )
            elif mode in ("text", "phrase"):
                cand_ids = _fts_candidate_rowids(conn, terms, limit=1000)
                if cand_ids:
                    ph = ",".join("?" for _ in cand_ids)
                    rows_iter = conn.execute(
                        f"SELECT * FROM embeddings WHERE rowid IN ({ph}) AND {sql_where} "
                        "AND (LOWER(COALESCE(content_text,'')) LIKE ? OR LOWER(COALESCE(session_context,'')) LIKE ?)",
                        [*cand_ids, *sql_params, f"%{q}%", f"%{q}%"],
                    ).fetchall()
                else:
                    rows_iter = []
                if not rows_iter:
                    rows_iter = conn.execute(
                        f"SELECT * FROM embeddings WHERE {sql_where} "
                        "AND (LOWER(COALESCE(content_text,'')) LIKE ? OR LOWER(COALESCE(session_context,'')) LIKE ?) LIMIT ?",
                        [*sql_params, f"%{q}%", f"%{q}%", max(k * 20, 200)],
                    )
            else:
                cand_ids = _fts_candidate_rowids(conn, terms, limit=max(450, k * 25))
                if cand_ids:
                    ph = ",".join("?" for _ in cand_ids)
                    rows_iter = conn.execute(
                        f"SELECT * FROM embeddings WHERE rowid IN ({ph}) AND {sql_where}",
                        [*cand_ids, *sql_params],
                    )
                else:
                    rows_iter = conn.execute(
                        f"SELECT * FROM embeddings WHERE {sql_where} "
                        "AND (LOWER(COALESCE(content_text,'')) LIKE ? OR LOWER(COALESCE(session_context,'')) LIKE ?) LIMIT ?",
                        [*sql_params, f"%{q}%", f"%{q}%", max(k * 20, 200)],
                    )

            dedup = bool(params.get("deduplicate", True))
            compact = not bool(params.get("full", False))
            max_chars = int(params.get("max_chars", 480))
            known_roots = _runtime_project_roots()
            conv_cache: dict[str, str | None] = {}
            best_unique: dict[str, tuple[float, int, int, dict[str, Any]]] = {}
            top_heap: list[tuple[float, int, dict[str, Any]]] = []
            serial = 0
            need_vec = mode in ("semantic", "hybrid")
            for row in rows_iter:
                r = dict(row)
                body = (r.get("content_text") or "").casefold()
                title = (r.get("title") or "").casefold()
                ctx_str = (r.get("session_context") or "").casefold()
                raw_vec = r.pop("vec", None)
                if need_vec and raw_vec:
                    words = set(json.loads(raw_vec))
                    similarity = len(words & terms) / max(1, len(words) * len(terms)) ** 0.5
                else:
                    similarity = 0.0
                exact = int(bool(q) and (q in body or q in ctx_str))
                score = {
                    "identifier": int(q in (r["conversation_id"].casefold(), r["node_id"].casefold())),
                    "title": int(bool(q) and q in title),
                    "text": exact,
                    "phrase": exact,
                    "semantic": similarity,
                    "hybrid": exact + similarity + int(bool(q) and q in title),
                }[mode]
                if not score:
                    continue
                correlated = _correlate_session_context(
                    r, known_roots=known_roots, conv_cache=conv_cache, conn=conn
                )
                if correlated is not None:
                    r["session_context"] = correlated
                r["score"] = score
                serial += 1
                if dedup:
                    dedup_key = str(r.get("content_hash") or hashlib.sha256(body.encode()).hexdigest())
                    resolved_rank = 1 if isinstance(correlated, dict) and correlated.get("project_association") == "RESOLVED" else 0
                    candidate = (float(score), resolved_rank, -serial, r)
                    prev = best_unique.get(dedup_key)
                    if prev is None or (candidate[0], candidate[1], candidate[2]) > (prev[0], prev[1], prev[2]):
                        best_unique[dedup_key] = candidate
                else:
                    item = (float(score), -serial, r)
                    if len(top_heap) < k:
                        heapq.heappush(top_heap, item)
                    elif item > top_heap[0]:
                        heapq.heapreplace(top_heap, item)
            if dedup:
                selected = [
                    item[3]
                    for item in sorted(best_unique.values(), key=lambda x: (-x[0], -x[1], -x[2]))[:k]
                ]
            else:
                selected = [item[2] for item in sorted(top_heap, key=lambda x: (-x[0], -x[1]))]

            if method in ("recall", "search") and mode != "identifier" and (not cid or str(cid).startswith("project-memory-")) and not nid:
                remote_cfg_list, _ = _remote_mcp_memory_sources()
                configured_mcp = [s for s in remote_cfg_list if s.get("configured")]
                if configured_mcp:
                    from source.adapters.shared_memory_plans import search_shared_memory_plans
                    plan_hits: list[dict[str, Any]] = []
                    for src_cfg in configured_mcp:
                        res = search_shared_memory_plans(src_cfg, params.get("query", ""), limit=k)
                        if not res.get("ok"):
                            remote_warnings.append(f"{src_cfg['id']}: {res.get('error') or 'unavailable'}")
                            continue
                        plan_hits.extend(res.get("hits") or [])
                    if plan_hits:
                        seen_hashes = {
                            str(hit.get("content_hash") or hashlib.sha256(str(hit.get("content_text") or "").casefold().encode()).hexdigest())
                            for hit in selected
                        } if dedup else set()
                        unique_plans: list[dict[str, Any]] = []
                        for phit in plan_hits:
                            phash = str(phit.get("content_hash") or "")
                            if dedup and phash and phash in seen_hashes:
                                continue
                            if dedup and phash:
                                seen_hashes.add(phash)
                            unique_plans.append(phit)
                        if unique_plans:
                            plan_quota = min(len(unique_plans), max(2, k // 3))
                            reserved_plans = unique_plans[:plan_quota]
                            local_quota = max(0, k - len(reserved_plans))
                            selected = (selected[:local_quota] + reserved_plans)
                            selected.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
                            selected = selected[:k]

            hits = [
                _compact_memory_hit(hit, terms=terms, query_text=q, max_chars=max_chars, compact=compact)
                for hit in selected
            ]
        elif method == "sources" and not cid and not nid:
            status_row = conn.execute(
                "SELECT value FROM meta WHERE key='memory_sources_status'"
            ).fetchone()
            configured_sources: list[dict[str, Any]] = []
            if status_row and status_row[0]:
                try:
                    parsed_statuses = json.loads(status_row[0])
                    if isinstance(parsed_statuses, list):
                        configured_sources = parsed_statuses
                except ValueError:
                    pass
            _, live_mcp_statuses = _remote_mcp_memory_sources()
            if live_mcp_statuses:
                live_by_id = {entry["id"]: entry for entry in live_mcp_statuses}
                configured_sources = [
                    live_by_id.pop(str(item.get("id")), item)
                    if isinstance(item, dict)
                    else item
                    for item in configured_sources
                ]
                configured_sources.extend(live_by_id.values())
            by_id = {
                str(item.get("id")): item
                for item in configured_sources
                if isinstance(item, dict) and item.get("id")
            }
            agg_rows = conn.execute(
                "SELECT source_shard, COUNT(*) AS rows, "
                "MIN(create_time_iso) AS earliest, MAX(create_time_iso) AS latest "
                "FROM embeddings WHERE namespace='memory' "
                "GROUP BY source_shard ORDER BY rows DESC"
            ).fetchall()
            hits = []
            for row in agg_rows:
                shard = str(row["source_shard"] or "")
                cfg_meta = by_id.get(shard, {})
                hits.append({
                    "source_shard": shard,
                    "rows": int(row["rows"]),
                    "earliest": row["earliest"],
                    "latest": row["latest"],
                    "machine": cfg_meta.get("machine"),
                    "source_category": cfg_meta.get("source_category"),
                    "path": cfg_meta.get("path"),
                    "status": cfg_meta.get("status") or "INDEXED",
                })
            for live_entry in live_mcp_statuses:
                hits.append({
                    "source_shard": live_entry["id"],
                    "rows": None,
                    "earliest": None,
                    "latest": None,
                    "machine": "remote-mcp",
                    "source_category": live_entry.get("source_category"),
                    "path": live_entry.get("endpoint"),
                    "status": live_entry.get("status"),
                })
            return {
                "ok": True,
                "authority": "historical",
                "scope": "summary",
                "total_rows": int(row_count),
                "count": len(hits),
                "results": hits,
                "configured_sources": configured_sources,
                "ranking": None,
            }
        else:
            limit = max(1, min(int(params.get("limit") or 500), 2000))
            cols = (
                "namespace,conversation_id,node_id,source_path,title,role,content_type,"
                "create_time_iso,is_reasoning,source_shard,content_hash,session_context"
                if method == "sources"
                else "namespace,conversation_id,node_id,source_path,title,role,content_type,"
                "content_text,create_time_iso,is_reasoning,source_shard,content_hash,session_context"
            )
            cursor = conn.execute(
                f"SELECT {cols} FROM embeddings WHERE " + " AND ".join(where)
                + " ORDER BY create_time_iso,conversation_id,node_id LIMIT ?",
                [*sql_params, limit + 1],
            )
            hits = []
            truncated = False
            for row in cursor:
                if len(hits) >= limit:
                    truncated = True
                    break
                r = dict(row)
                if isinstance(r.get("session_context"), str):
                    try:
                        r["session_context"] = json.loads(r["session_context"])
                    except ValueError:
                        pass
                hits.append(r)
            if not hits and method == "message" and nid:
                remote_cfg_list, _ = _remote_mcp_memory_sources()
                for src_cfg in remote_cfg_list:
                    if not src_cfg.get("configured"):
                        continue
                    if cid and not str(cid).startswith("project-memory-") and cid != src_cfg["id"]:
                        continue
                    from source.adapters.shared_memory_plans import fetch_shared_memory_plan
                    fetched = fetch_shared_memory_plan(src_cfg, str(nid))
                    if fetched.get("ok") and isinstance(fetched.get("record"), dict):
                        hits.append(fetched["record"])
                        break
            return {
                "ok": True,
                "authority": "historical",
                "count": len(hits),
                "truncated": truncated,
                "limit": limit,
                "results": hits,
                "ranking": None,
            }
    finally:
        conn.close()

    out = {
        "ok": True,
        "authority": "historical",
        "count": len(hits),
        "results": hits,
        "ranking": "lexical token overlap and exact match" if method in ("recall", "search", "related") else None,
    }
    if remote_warnings:
        out["warnings"] = remote_warnings
    return out


def read_applied_generation(conn: sqlite3.Connection) -> int:
    """Return the highest generation fully reflected in the query projection."""
    row = conn.execute("SELECT value FROM meta WHERE key='applied_generation'").fetchone()
    return int(row[0]) if row else 0


def _project_remote_metadata(conn, row, root_name, projection_path, now, generation):
    conn.execute(
      "INSERT INTO files(root,path,physical_path,size,modified_ns,sha256,content,hash_status,error,first_seen_at,last_seen_at,last_seen_run,extension,file_type,line_count,token_count,feature_terms) "
      "VALUES(?,?,?,?,?,NULL,NULL,?,?,?,?,?,?,?,0,0,'[]') "
      "ON CONFLICT(root,path) DO UPDATE SET physical_path=excluded.physical_path,size=excluded.size,modified_ns=excluded.modified_ns,sha256=NULL,content=NULL,hash_status=excluded.hash_status,error=excluded.error,last_seen_at=excluded.last_seen_at,last_seen_run=excluded.last_seen_run",
      (root_name,projection_path,row["physical_path"],row["size"],row["modified_ns"],row["hash_status"],row["error"],now,now,"remote-metadata:"+str(generation),Path(projection_path).suffix.lower(),"file"))


def _canonical_features(row, content, extension):
    if str(row["source_id"]).startswith(("main--","mini--")):
        return (row["file_type"] or extension.lstrip("."),row["line_count"] or 0,row["token_count"] or 0,row["feature_terms"] or "[]")
    return _query_text_features(content,extension)


def _project_current_files(
    query_conn: sqlite3.Connection,
    data_conn: sqlite3.Connection,
    domain: str,
    canonical_generation: int,
) -> int:
    """Bootstrap an empty projection from the current canonical file state.

    Initial migration rows may predate generation numbering.  When the query
    projection is empty at generation zero, the canonical ``files`` table is
    the complete current-state baseline; using it also makes replay complete
    without rewriting historical NULL-generation ledger rows.
    """
    from agent import safe_root_name, utc_now

    now = utc_now()
    projected = 0
    rows = data_conn.execute(
        "SELECT * FROM files WHERE domain=? "
        "ORDER BY source_id, relative_path",
        (domain,),
    ).fetchall()
    for row in rows:
        if str(row["physical_path"]).startswith("remote://"):
            root_name=safe_root_name(row["source_id"])
            relative=str(row["relative_path"]).replace("\\","/")
            _project_remote_metadata(query_conn,row,root_name,root_name+"/"+relative,now,canonical_generation)
            projected+=1
            continue
        physical = Path(row["physical_path"]) if row["physical_path"] else None
        if physical is None or not physical.is_file():
            continue
        try:
            stat = physical.stat()
            size = int(stat.st_size)
        except (OSError, PermissionError) as exc:
            size = int(row["size"] or 0)
            stat_mtime_ns = int(row["modified_ns"] or 0)
            content = None
            digest = row["sha256"]
            hash_status = "unreadable"
            error = f"{type(exc).__name__}: {exc}"
            stat = None
        else:
            stat_mtime_ns = int(stat.st_mtime_ns)
            content = None
            digest = row["sha256"]
            hash_status = row["hash_status"] or "unhashed"
            error = row["error"]
            if size <= 5_000_000:
                try:
                    raw = physical.read_bytes()
                except (OSError, PermissionError) as exc:
                    hash_status = "unreadable"
                    error = f"{type(exc).__name__}: {exc}"
                else:
                    content = raw.decode("utf-8", errors="ignore")
                    digest = hashlib.sha256(raw).hexdigest()
                    hash_status = "hashed"
                    error = None
            elif not digest:
                hash_status = "too_large"

        root_name = safe_root_name(row["source_id"])
        relative = str(row["relative_path"]).replace("\\", "/")
        projection_path = root_name if relative == "." else f"{root_name}/{relative}"
        file_type, line_count, token_count, feature_terms = _canonical_features(row,
            content or "", Path(relative).suffix.lower()
        )
        query_conn.execute(
            "INSERT INTO files(root,path,physical_path,size,modified_ns,sha256,content,"
            "hash_status,error,first_seen_at,last_seen_at,last_seen_run,extension,file_type,"
            "line_count,token_count,feature_terms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(root,path) DO UPDATE SET physical_path=excluded.physical_path,"
            "size=excluded.size,modified_ns=excluded.modified_ns,sha256=excluded.sha256,"
            "content=excluded.content,hash_status=excluded.hash_status,error=excluded.error,"
            "last_seen_at=excluded.last_seen_at,last_seen_run=excluded.last_seen_run,"
            "extension=excluded.extension,file_type=excluded.file_type,line_count=excluded.line_count,"
            "token_count=excluded.token_count,feature_terms=excluded.feature_terms",
            (
                root_name, projection_path, str(physical), size, stat_mtime_ns,
                digest, content, hash_status, error, now, now,
                f"bootstrap:{canonical_generation}", physical.suffix.lower(), file_type,
                line_count, token_count, feature_terms,
            ),
        )
        projected += 1
    return projected


def _query_text_features(content: str, extension: str) -> tuple[str, int, int, str]:
    """Derive projection feature columns from content (mirrors watcher behavior)."""
    file_type = {
        ".py": "python",
        ".json": "json",
        ".md": "markdown",
        ".ps1": "powershell",
        ".js": "javascript",
        ".ts": "typescript",
        ".tsx": "typescript-react",
        ".jsx": "javascript-react",
        ".yaml": "yaml",
        ".yml": "yaml",
    }.get(extension, extension.lstrip(".") or "file")
    line_count = content.count("\n") + (1 if content else 0)
    terms = sorted({term.lower() for term in re.findall(r"[A-Za-z_][A-Za-z0-9_/-]{2,}", content)})
    return file_type, line_count, len(terms), json.dumps(terms[:500], ensure_ascii=False)
def project_pending_changes(domain: str, number: int = 1) -> dict[str, Any]:
    """Replay canonical changes into the query projection and advance the watermark.

    Contract: ``docs/EYES_REPLAY_PROJECTION_CONTRACT.md``

    Reads ``changes WHERE generation > applied_generation ORDER BY generation``
    from the canonical data DB, applies each change idempotently to the query
    ``files`` projection, then advances ``meta.applied_generation`` to
    ``canonical_generation`` in the SAME query-DB transaction.

    Replaying is safe to repeat: re-walks of already-applied generations are
    no-ops (upserts reflect current canonical state; deletes are idempotent),
    and the watermark advances only when that generation batch is committed.
    """
    if domain not in {"workspace", "memory", "skills"}:
        raise ValueError(f"invalid EYES domain: {domain}")
    if domain == "memory":
        data_path = path(domain, "data", number)
        query_path = path(domain, "query", number)
        memory_db = _memory_canonical_db()
        if memory_db is None and not query_path.exists():
            canonical = _memory_generation(number)
            return {
                "ok": True, "status": "UNCONFIGURED", "domain": domain,
                "canonical_generation": canonical,
                "applied_generation": canonical, "lag": 0,
                "replayed": 0, "documents": 0,
            }
        query_conn = connect_query(domain, number)
        try:
            initialize_vector_query(query_conn)
            canonical = _memory_generation(number)
            applied = read_applied_generation(query_conn)
            if memory_db is None:
                query_conn.execute("BEGIN IMMEDIATE")
                document_count = _rebuild_memory_namespace(query_conn)
                query_conn.execute(
                    "INSERT INTO meta(key,value) VALUES('applied_generation',?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (str(canonical),),
                )
                query_conn.execute(
                    "INSERT INTO meta(key,value) VALUES('projection_contract','UNCONFIGURED') "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
                )
                query_conn.commit()
                return {
                    "ok": True, "status": "UNCONFIGURED", "domain": domain,
                    "canonical_generation": canonical,
                    "applied_generation": canonical, "lag": 0,
                    "replayed": int(canonical > applied),
                    "documents": document_count,
                }
            row_count = query_conn.execute("SELECT COUNT(*) FROM embeddings WHERE namespace='memory'").fetchone()[0]
            stamp = query_conn.execute("SELECT value FROM meta WHERE key='source_stamp'").fetchone()
            _, remote_sources, _ = _memory_source_plan()
            if row_count > 0 and canonical <= applied and (
                (stamp and stamp[0] == _memory_stamp(_memory_inputs()))
                or bool(remote_sources)
            ):
                return {
                    "ok": True, "domain": domain,
                    "canonical_generation": canonical,
                    "applied_generation": applied,
                    "lag": canonical - applied, "replayed": 0,
                    "documents": row_count,
                }
            if row_count > 0 and canonical > applied:
                query_conn.execute("BEGIN IMMEDIATE")
                inc = _apply_incremental_memory_changes(query_conn, canonical, applied, number)
                query_conn.commit()
                return {
                    "ok": True, "domain": domain,
                    "canonical_generation": canonical,
                    "applied_generation": canonical,
                    "lag": 0,
                    "replayed": inc["replayed"],
                    "documents": inc["documents"],
                }
            document_count = _rebuild_memory_namespace(query_conn)
            query_conn.execute(
                "INSERT INTO meta(key,value) VALUES('applied_generation',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(canonical),),
            )
            query_conn.execute(
                "INSERT INTO meta(key,value) VALUES('projection_contract','PASS') "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
            )
            query_conn.commit()
            return {
                "ok": True, "domain": domain,
                "canonical_generation": canonical,
                "applied_generation": canonical,
                "lag": 0, "replayed": 1,
                "documents": document_count,
            }
        finally:
            query_conn.close()
    else:
        from source.indexing.eye import load_config

        configured = any(
            root.get("enabled", True)
            and root.get("index", True)
            and (
                root.get("id") == "skills"
                if domain == "skills"
                else root.get("id") not in {"memory", "skills"}
            )
            for root in load_config()["roots"]
        )
        query_path = path(domain, "query", number)
        if not configured:
            canonical = _read_canonical_generation(domain, number)
            if not query_path.exists():
                return {
                    "ok": True, "status": "UNCONFIGURED", "domain": domain,
                    "canonical_generation": canonical,
                    "applied_generation": canonical, "lag": 0, "replayed": 0,
                }
            query_conn = connect_query(domain, number)
            try:
                if domain == "skills":
                    initialize_vector_query(query_conn)
                else:
                    initialize_workspace_query(query_conn)
                query_conn.execute("BEGIN IMMEDIATE")
                tables = {
                    row[0] for row in query_conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                removed = 0
                if "files" in tables:
                    removed += query_conn.execute("DELETE FROM files").rowcount
                if "skill_files" in tables:
                    removed += query_conn.execute(
                        "DELETE FROM skill_files WHERE namespace='skills'"
                    ).rowcount
                if "embeddings" in tables:
                    removed += query_conn.execute(
                        "DELETE FROM embeddings WHERE namespace='skills'"
                    ).rowcount
                if "idf" in tables:
                    query_conn.execute("DELETE FROM idf")
                query_conn.execute(
                    "INSERT INTO meta(key,value) VALUES('applied_generation',?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (str(canonical),),
                )
                query_conn.execute(
                    "INSERT INTO meta(key,value) VALUES('projection_contract','UNCONFIGURED') "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
                )
                query_conn.commit()
                return {
                    "ok": True, "status": "UNCONFIGURED", "domain": domain,
                    "canonical_generation": canonical,
                    "applied_generation": canonical, "lag": 0,
                    "replayed": removed, "documents": 0,
                }
            except Exception:
                query_conn.rollback()
                raise
            finally:
                query_conn.close()
    data_path = path(domain, "data", number)
    if not data_path.exists():
        return {
            "ok": True,
            "domain": domain,
            "canonical_generation": 0,
            "applied_generation": 0,
            "lag": 0,
            "replayed": 0,
        }
    data_conn = sqlite3.connect(str(data_path), timeout=60)
    data_conn.row_factory = sqlite3.Row
    query_conn = connect_query(domain, number)
    try:
        initialize_workspace_query(query_conn)
        canonical_row = data_conn.execute(
            "SELECT value FROM meta WHERE key='canonical_generation'"
        ).fetchone()
        canonical = int(canonical_row[0]) if canonical_row else 0
        applied = read_applied_generation(query_conn)
        query_count = query_conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        if canonical <= applied:
            return {
                "ok": True,
                "domain": domain,
                "canonical_generation": canonical,
                "applied_generation": applied,
                "lag": canonical - applied,
                "replayed": 0,
            }

        if applied == 0 and query_count == 0:
            projected = _project_current_files(
                query_conn, data_conn, domain, canonical
            )
            query_conn.execute(
                "INSERT INTO meta(key,value) VALUES('applied_generation',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(canonical),),
            )
            query_conn.commit()
            return {
                "ok": True,
                "domain": domain,
                "canonical_generation": canonical,
                "applied_generation": canonical,
                "lag": 0,
                "replayed": projected,
                "bootstrap": True,
            }

        # Ledger-driven and ordered. Coalesce per key to the latest generation
        # so replay is idempotent: the projected state is determined solely by
        # each key's most recent change.
        changes = data_conn.execute(
            "SELECT generation, source_id, relative_path, event "
            "FROM changes WHERE generation > ? AND generation <= ? "
            "ORDER BY generation",
            (applied, canonical),
        ).fetchall()
        coalesced: dict[tuple[str, str], sqlite3.Row] = {}
        for row in changes:
            coalesced[(row["source_id"], row["relative_path"])] = row

        from agent import safe_root_name, utc_now  # lazy: avoid import cycle
        now = utc_now()
        replayed = 0
        for (source_id, relative), row in coalesced.items():
            root_name = safe_root_name(source_id)
            rel_posix = relative.replace("\\", "/")
            proj_path = root_name if rel_posix == "." else f"{root_name}/{rel_posix}"
            if row["event"] == "deleted":
                query_conn.execute(
                    "DELETE FROM files WHERE root=? AND path=?", (root_name, proj_path)
                )
                replayed += 1
                continue
            file_row = data_conn.execute(
                "SELECT * FROM files "
                "WHERE domain=? AND source_id=? AND relative_path=?",
                (domain, source_id, relative),
            ).fetchone()
            if file_row and str(file_row["physical_path"]).startswith("remote://"):
                _project_remote_metadata(query_conn,file_row,root_name,proj_path,now,canonical)
                replayed+=1
                continue
            physical = Path(file_row["physical_path"]) if file_row else None
            if physical is None or not physical.is_file():
                query_conn.execute(
                    "DELETE FROM files WHERE root=? AND path=?", (root_name, proj_path)
                )
                replayed += 1
                continue
            stat = physical.stat()
            raw = physical.read_bytes()
            content = raw.decode("utf-8", errors="ignore")
            digest = hashlib.sha256(raw).hexdigest()
            extension = physical.suffix.lower()
            file_type, line_count, token_count, feature_terms = _canonical_features(file_row,content, extension)
            existing = query_conn.execute(
                "SELECT first_seen_at FROM files WHERE root=? AND path=?",
                (root_name, proj_path),
            ).fetchone()
            first_seen = existing[0] if existing else now
            query_conn.execute(
                "INSERT INTO files(root,path,physical_path,size,modified_ns,sha256,content,"
                "hash_status,error,first_seen_at,last_seen_at,last_seen_run,extension,file_type,"
                "line_count,token_count,feature_terms) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(root,path) DO UPDATE SET "
                "physical_path=excluded.physical_path,size=excluded.size,modified_ns=excluded.modified_ns,"
                "sha256=excluded.sha256,content=excluded.content,hash_status=excluded.hash_status,"
                "error=excluded.error,first_seen_at=excluded.first_seen_at,last_seen_at=excluded.last_seen_at,"
                "last_seen_run=excluded.last_seen_run,extension=excluded.extension,file_type=excluded.file_type,"
                "line_count=excluded.line_count,token_count=excluded.token_count,feature_terms=excluded.feature_terms",
                (
                    root_name, proj_path, str(physical), stat.st_size, stat.st_mtime_ns,
                    digest, content, "hashed", None, first_seen, now, f"replay:{canonical}",
                    extension, file_type, line_count, token_count, feature_terms,
                ),
            )
            replayed += 1

        # Watermark advances only after all pending changes are applied, in the
        # same query transaction as the projection mutations.
        query_conn.execute(
            "INSERT INTO meta(key,value) VALUES('applied_generation',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(canonical),),
        )
        query_conn.commit()
        return {
            "ok": True,
            "domain": domain,
            "canonical_generation": canonical,
            "applied_generation": canonical,
            "lag": 0,
            "replayed": replayed,
        }
    finally:
        data_conn.close()
        query_conn.close()


_WORKSPACE_STYLE_DOMAINS = ("workspace", "skills")


def _read_canonical_generation(domain: str, number: int = 1) -> int:
    data_path = path(domain, "data", number)
    if not data_path.exists():
        return 0
    conn = sqlite3.connect(str(data_path), timeout=60)
    try:
        row = conn.execute("SELECT value FROM meta WHERE key='canonical_generation'").fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def _read_applied_generation(domain: str, number: int = 1) -> int:
    query_path = path(domain, "query", number)
    if not query_path.exists():
        return 0
    conn = sqlite3.connect(str(query_path), timeout=60)
    try:
        try:
            row = conn.execute(
                "SELECT value FROM meta WHERE key='applied_generation'"
            ).fetchone()
        except sqlite3.OperationalError:
            return 0
        return int(row[0]) if row else 0
    finally:
        conn.close()


def _query_projection_contract(domain: str, number: int = 1) -> str:
    query_path = path(domain, "query", number)
    if not query_path.exists():
        return "UNPROVEN"
    conn = sqlite3.connect(str(query_path), timeout=60)
    try:
        row = conn.execute("SELECT value FROM meta WHERE key='projection_contract'").fetchone()
        return str(row[0]) if row else "UNPROVEN"
    finally:
        conn.close()
def rebuild_query_projection(domain: str, number: int = 1) -> dict[str, Any]:
    """Deterministically rebuild a workspace-style query projection from EYES only.

    Contract: ``docs/EYES_REPLAY_PROJECTION_CONTRACT.md`` section 4.

    Drops the projection rows and resets ``applied_generation`` to 0, then
    replays the entire canonical ledger so the projection converges to
    ``canonical_generation`` (lag 0). Reads ONLY ``eye_<domain>_data_01.db``
    plus source files; it never depends on legacy ``state\\workspace.db``.

    Distinct from replay: replay is incremental; rebuild starts fresh.
    """
    if domain == "memory":
        canonical = _memory_generation(number)
        configured = _memory_canonical_db() is not None
        query_conn = connect_query(domain, number)
        try:
            initialize_vector_query(query_conn)
            query_conn.execute("BEGIN IMMEDIATE")
            document_count = _rebuild_memory_namespace(query_conn)
            query_conn.execute(
                "INSERT INTO meta(key,value) VALUES('applied_generation',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(canonical),),
            )
            query_conn.execute(
                "INSERT INTO meta(key,value) VALUES('projection_contract',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("PASS" if configured else "UNCONFIGURED",),
            )
            query_conn.commit()
            return {
                "ok": True,
                "domain": domain,
                "canonical_generation": canonical,
                "applied_generation": canonical,
                "lag": 0,
                "replayed": 1,
                "documents": document_count,
                "rebuild": True,
                "status": "READY" if configured else "UNCONFIGURED",
                "source": "EYES canonical Memory store only (no legacy dependency)",
            }
        except Exception:
            query_conn.rollback()
            raise
        finally:
            query_conn.close()
    if domain not in _WORKSPACE_STYLE_DOMAINS:
        return {"ok": False, "domain": domain, "error": f"unsupported EYES domain: {domain}"}
    data_path = path(domain, "data", number)
    if not data_path.exists():
        return {"ok": False, "domain": domain, "error": f"missing canonical data DB: {data_path}"}
    query_conn = connect_query(domain, number)
    try:
        initialize_workspace_query(query_conn)
        query_conn.execute("DELETE FROM files")
        query_conn.execute(
            "INSERT INTO meta(key,value) VALUES('applied_generation','0') "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value"
        )
        query_conn.commit()
    finally:
        query_conn.close()
    result = project_pending_changes(domain, number)
    result["rebuild"] = True
    result["source"] = "EYES canonical data/files only (no legacy dependency)"
    return result
def journal_replayable(domain: str, number: int = 1) -> dict[str, Any]:
    """Return whether an interrupted projector can resume and converge to canonical.

    Contract: ``docs/EYES_REPLAY_PROJECTION_CONTRACT.md`` section 6.

    Performs the actual replay over the canonical ledger (read-only w.r.t.
    legacy); the projection is replayable when the run completes and converges
    to ``lag == 0`` using only EYES canonical data/source.
    """
    if domain == "memory":
        try:
            result = project_pending_changes(domain, number)
        except Exception as exc:  # noqa: BLE001 - report replay failures for the gate
            return {"ok": False, "domain": domain, "journal_replayable": False, "reason": f"{type(exc).__name__}: {exc}"}
        query_conn = connect_query(domain, number)
        try:
            initialize_vector_query(query_conn)
            contract = query_conn.execute(
                "SELECT value FROM meta WHERE key='projection_contract'"
            ).fetchone()
            contract_pass = bool(contract and contract[0] == "PASS")
        finally:
            query_conn.close()
        replayable = bool(result.get("ok")) and int(result.get("lag", -1)) == 0 and contract_pass
        return {
            "ok": True,
            "domain": domain,
            "journal_replayable": replayable,
            "canonical_generation": result.get("canonical_generation", 0),
            "applied_generation": result.get("applied_generation", 0),
            "lag": result.get("lag", -1),
            "replayed": result.get("replayed", 0),
            "projection_contract": "PASS" if contract_pass else "UNPROVEN",
        }
    if domain not in _WORKSPACE_STYLE_DOMAINS:
        return {"ok": False, "domain": domain, "journal_replayable": False, "reason": "unsupported EYES domain"}
    data_path = path(domain, "data", number)
    if not data_path.exists():
        return {"ok": False, "domain": domain, "journal_replayable": False, "reason": "no canonical data DB"}
    try:
        result = project_pending_changes(domain, number)
    except Exception as exc:  # noqa: BLE001 - report any replay failure for the gate
        return {"ok": False, "domain": domain, "journal_replayable": False, "reason": f"{type(exc).__name__}: {exc}"}
    replayable = bool(result.get("ok")) and int(result.get("lag", -1)) == 0
    return {
        "ok": True,
        "domain": domain,
        "journal_replayable": replayable,
        "canonical_generation": result.get("canonical_generation", 0),
        "applied_generation": result.get("applied_generation", 0),
        "lag": result.get("lag", -1),
        "replayed": result.get("replayed", 0),
    }


def health() -> dict[str, Any]:
    """Unified EYES divergence / replayability health across all domains.

    Reads generation metadata from the canonical data DBs and query projections
    without creating or rebuilding any database. ``generation_lag_zero`` is true
    only when EVERY domain reports ``lag == 0``.
    """
    domains = ("workspace", "memory", "skills")
    report: dict[str, Any] = {}
    active_domains: list[str] = []
    delegated_domains: list[str] = []
    try:
        from source.indexing import eye
        config = eye.load_config()
    except (ImportError, OSError, ValueError, json.JSONDecodeError):
        config = {"roots": []}

    enabled_ids = {
        str(root.get("id"))
        for root in config.get("roots", [])
        if isinstance(root, dict)
        and root.get("enabled", True)
        and root.get("index", True)
    }
    all_active = True
    for domain in domains:
        if domain == "workspace":
            local_projection_enabled = any(
                root.get("id") not in {"memory", "skills"}
                and root.get("enabled", True)
                and root.get("index", True)
                for root in config.get("roots", [])
                if isinstance(root, dict)
            )
        elif domain == "memory":
            local_projection_enabled = any(
                root.get("id") == "memory"
                and root.get("enabled", True)
                and root.get("index", True)
                and (bool(root.get("sources")) or (Path(root["path"]) / "memory.db").is_file())
                for root in config.get("roots", [])
                if isinstance(root, dict)
            )
        else:
            local_projection_enabled = "skills" in enabled_ids
        if not local_projection_enabled:
            delegated_domains = []
            report[domain] = {
                "local_projection_enabled": False,
                "authority": "oracle",
                "canonical_authority": "oracle",
                "local_role": "observation-ledger",
                "lag": None,
                "schema_valid": True,
                "journal_replayable": False,
                "rebuildable": False,
                "status": "UNCONFIGURED",
                "reason": "No active local root is configured",
            }
            continue

        active_domains.append(domain)
        canonical = _read_canonical_generation(domain)
        query_path = path(domain, "query")
        schema_valid = True
        schema_error: str | None = None
        applied = 0
        if query_path.exists():
            conn = sqlite3.connect(str(query_path), timeout=60)
            try:
                try:
                    row = conn.execute(
                        "SELECT value FROM meta WHERE key='applied_generation'"
                    ).fetchone()
                    applied = int(row[0]) if row else 0
                except sqlite3.OperationalError as exc:
                    schema_valid = False
                    schema_error = str(exc)
            finally:
                conn.close()
        else:
            schema_valid = False
            schema_error = "query projection is missing"

        lag = canonical - applied
        replayable = bool(
            schema_valid
            and lag == 0
            and path(domain, "data").exists()
        )
        if not schema_valid:
            all_active = False
        report[domain] = {
            "canonical_generation": canonical,
            "applied_generation": applied,
            "lag": max(lag, 0),
            "schema_valid": schema_valid,
            "local_projection_enabled": True,
            "authority": "oracle",
            "canonical_authority": "oracle",
            "local_role": "observation-ledger",
            "journal_replayable": replayable,
            "rebuildable": True,
            "projection_owner": "Memory deterministic vector projector" if domain == "memory" else "EYES query projector",
            "reason": schema_error if schema_error else (
                None if lag == 0 else "projection is behind canonical generation"
            ),
            "status": "CURRENT" if schema_valid and lag == 0 else "DEGRADED",
        }

    generation_lag_zero = all(
        entry.get("lag") == 0
        for domain, entry in report.items()
        if entry.get("local_projection_enabled")
    )
    ok = all_active and generation_lag_zero
    return {
        "ok": ok,
        "domains": report,
        "active_domains": active_domains,
        "delegated_domains": [],
        "generation_lag_zero": generation_lag_zero,
    }


def probe_memory_sources(config: dict, *, timeout: int = 6) -> list[dict]:
    """Probe configured memory sources on their owning machine without mutating enabled flags."""
    import subprocess as _sp
    roots = config.get("roots") or []
    mem_root = next((r for r in roots if isinstance(r, dict) and r.get("id") == "memory"), {})
    sources = [s for s in (mem_root.get("sources") or []) if isinstance(s, dict)]
    targets = [t for t in (config.get("ssh_targets") or []) if isinstance(t, dict)]

    # Rank routes per machine by priority ascending (1 = primary, 2 = fallback)
    by_machine: dict[str, list[dict]] = {}
    for t in sorted(targets, key=lambda x: int(x.get("priority") or 99)):
        host_id = str(t.get("default_workspace_id") or t.get("id") or "").split("-")[0].lower()
        if host_id in ("main", "mini"):
            by_machine.setdefault(host_id, []).append(t)

    results: list[dict] = []
    for s in sources:
        sid = s.get("id")
        machine = (s.get("machine") or "oracle").lower()
        enabled = bool(s.get("enabled", True))
        raw_path = str(s.get("path") or "")
        if machine in ("", "oracle", "none"):
            repo_root = Path(__file__).resolve().parents[2]
            resolved = Path(raw_path) if Path(raw_path).is_absolute() else (repo_root / raw_path)
            exists = resolved.exists()
            results.append({
                "id": sid,
                "machine": "oracle",
                "enabled": enabled,
                "route": "local",
                "availability": "ready" if exists else "unavailable",
                "path": str(resolved),
            })
            continue

        chosen_route = None
        last_err = None
        exists = False
        for t in by_machine.get(machine, []):
            key = str(Path(str(t.get("identity_file") or "~/.ssh/id_rsa")).expanduser())
            cmd = [
                "ssh", "-o", "BatchMode=yes", f"-o", f"ConnectTimeout={timeout}",
                "-i", key, "-p", str(t.get("port") or 22),
                f"{t.get('user')}@{t.get('host')}",
                f"powershell -NoProfile -Command \"if (Test-Path -LiteralPath '{raw_path}') {{ 'OK' }} else {{ 'MISS' }}\"",
            ]
            try:
                r = _sp.run(cmd, capture_output=True, text=True, timeout=timeout + 4)
                out = (r.stdout or "").strip()
                if r.returncode == 0 and out in ("OK", "MISS"):
                    chosen_route = t.get("id")
                    exists = (out == "OK")
                    break
                last_err = (r.stderr or out or f"rc={r.returncode}").strip()[:160]
            except Exception as exc:
                last_err = str(exc)[:160]

        results.append({
            "id": sid,
            "machine": machine,
            "enabled": enabled,
            "route": chosen_route,
            "availability": "ready" if (chosen_route and exists) else ("missing" if chosen_route else "unreachable"),
            "error": None if chosen_route else last_err,
            "path": raw_path,
        })
    return results


WINDOWS_MEMORY_CANDIDATE_TEMPLATES: tuple[tuple[str, str], ...] = (
    ("antigravity-cli", r".gemini\antigravity-cli\brain"),
    ("codex-sessions", r".codex\sessions"),
    ("codex-logs", r"Documents\Codex"),
    ("claude-sessions", r".claude\projects"),
    ("cline-sessions", r".cline\data"),
    ("terminal-history", r"AppData\Roaming\Microsoft\Windows\PowerShell\PSReadLine\ConsoleHost_history.txt"),
)


def _windows_memory_candidates_for_config(config: dict) -> dict[str, list[tuple[str, str]]]:
    """Derive Windows memory source candidates dynamically from configured machines/ssh_targets."""
    user_by_machine: dict[str, str] = {}
    for m in (config.get("machines") or []):
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "").strip().lower()
        os_name = str(m.get("os") or "").strip().lower()
        users = [str(u).strip() for u in (m.get("users") or []) if str(u).strip()]
        if mid and users and (not os_name or "win" in os_name):
            user_by_machine[mid] = users[0]
    for t in sorted(
        [x for x in (config.get("ssh_targets") or []) if isinstance(x, dict)],
        key=lambda x: int(x.get("priority") or 99),
    ):
        mid = str(t.get("canonical_machine_id") or t.get("default_workspace_id") or t.get("id") or "").split("-")[0].lower()
        user = str(t.get("user") or "").strip()
        if mid and user and mid not in user_by_machine:
            user_by_machine[mid] = user
    out: dict[str, list[tuple[str, str]]] = {}
    for mid, user in user_by_machine.items():
        out[mid] = [
            (f"{mid}-{suffix}", f"C:\\Users\\{user}\\{rel_path}")
            for suffix, rel_path in WINDOWS_MEMORY_CANDIDATE_TEMPLATES
        ]
    return out


def discover_memory_sources(config: dict, *, timeout: int = 6) -> list[dict]:
    """Discover existing memory sources on owning machines via priority-ranked SSH routes."""
    import subprocess as _sp
    roots = config.get("roots") or []
    mem_root = next((r for r in roots if isinstance(r, dict) and r.get("id") == "memory"), {})
    configured = {
        str(s.get("id")): s
        for s in (mem_root.get("sources") or [])
        if isinstance(s, dict) and s.get("id")
    }
    targets = [t for t in (config.get("ssh_targets") or []) if isinstance(t, dict)]
    by_machine: dict[str, list[dict]] = {}
    for t in sorted(targets, key=lambda x: int(x.get("priority") or 99)):
        host_id = str(t.get("canonical_machine_id") or t.get("default_workspace_id") or t.get("id") or "").split("-")[0].lower()
        if host_id:
            by_machine.setdefault(host_id, []).append(t)

    discovered: list[dict] = []
    for machine, candidates in _windows_memory_candidates_for_config(config).items():
        for sid, raw_path in candidates:
            route = None
            exists = False
            last_err = None
            for t in by_machine.get(machine, []):
                key = str(Path(str(t.get("identity_file") or "~/.ssh/id_rsa")).expanduser())
                cmd = [
                    "ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={timeout}",
                    "-i", key, "-p", str(t.get("port") or 22),
                    f"{t.get('user')}@{t.get('host')}",
                    f"powershell -NoProfile -Command \"if (Test-Path -LiteralPath '{raw_path}') {{ 'OK' }} else {{ 'MISS' }}\"",
                ]
                try:
                    r = _sp.run(cmd, capture_output=True, text=True, timeout=timeout + 4)
                    out = (r.stdout or "").strip()
                    if r.returncode == 0 and out in ("OK", "MISS"):
                        route = t.get("id")
                        exists = (out == "OK")
                        break
                    last_err = (r.stderr or out or f"rc={r.returncode}").strip()[:160]
                except Exception as exc:
                    last_err = str(exc)[:160]
            existing_cfg = configured.get(sid)
            discovered.append({
                "id": sid,
                "machine": machine,
                "path": raw_path,
                "configured": existing_cfg is not None,
                "enabled": bool(existing_cfg.get("enabled", True)) if existing_cfg else True,
                "route": route,
                "availability": "ready" if (route and exists) else ("missing" if route else "unreachable"),
                "error": None if route else last_err,
            })
    return discovered
