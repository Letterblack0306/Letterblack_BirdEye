"""Local-first Markdown Plans, Issues, Solutions, and Comments store for BirdEye.

Stores all records in a single SQLite database under the deployment's state
directory (``state/plans.sqlite3``). Contains no environment-specific paths,
no SSH dependency, and no requirement for an external Linear account.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PLAN_STATUSES = ("draft", "active", "completed", "archived")
ISSUE_STATUSES = ("backlog", "todo", "in_progress", "blocked", "resolved", "closed")
ISSUE_PRIORITIES = ("urgent", "high", "medium", "low", "none")
SOLUTION_STATUSES = ("proposed", "verified", "applied", "rejected")
AUTHOR_ROLES = ("user", "agent")
AUDIT_LEVELS = ("", "P0", "P1", "P2", "P3")
ACCEPTANCE_STATUSES = ("unverified", "partial", "verified", "failed", "not_applicable")

_MENTION_RE = re.compile(r"(?<![A-Za-z0-9_])(@[a-zA-Z][a-zA-Z0-9._-]{0,48}|#[A-Z]{2,8}-\d+)")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{2,80}$")

_MAX_TITLE = 240
_MAX_MARKDOWN = 250_000
_MAX_BODY = 64_000
_MAX_SHORT = 240
_MAX_LABELS = 20

_STORE_LOCK = threading.RLock()
_STORES: dict[str, "PlansStore"] = {}


class RevisionConflictError(RuntimeError):
    """Raised when a plan update carries a stale revision hash."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def _clean_text(value: Any, field: str, *, max_len: int, required: bool = False) -> str:
    text = str(value if value is not None else "").replace("\r\n", "\n").strip()
    if required and not text:
        raise ValueError(f"{field} is required")
    if len(text) > max_len:
        raise ValueError(f"{field} exceeds maximum length ({max_len})")
    return text


def _clean_enum(value: Any, allowed: tuple[str, ...], field: str, default: str) -> str:
    raw = str(value if value is not None else default).strip().lower() or default
    if raw not in allowed:
        raise ValueError(f"{field} must be one of: {', '.join(allowed)}")
    return raw


def _clean_labels(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",")]
    elif isinstance(value, list):
        items = [str(part).strip() for part in value]
    else:
        raise ValueError("labels must be a list of strings or comma-separated string")
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not item:
            continue
        if len(item) > 48:
            raise ValueError("each label must be 48 characters or fewer")
        low = item.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(item)
        if len(out) > _MAX_LABELS:
            raise ValueError(f"maximum {_MAX_LABELS} labels allowed")
    return out


def _clean_audit_level(value: Any) -> str:
    raw = str(value if value is not None else "").strip().upper()
    if raw not in AUDIT_LEVELS:
        raise ValueError("audit_level must be one of: P0, P1, P2, P3, or empty")
    return raw


def _clean_str_list(value: Any, field: str, *, upper: bool = False, max_items: int = 30, max_len: int = 240) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        raw_items = [x.strip() for x in re.split(r"[,\n]", value)]
    elif isinstance(value, (list, tuple)):
        raw_items = [str(x).strip() for x in value]
    else:
        raise ValueError(f"{field} must be a list or comma/newline-separated string")
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if not item:
            continue
        cleaned = item[:max_len].upper() if upper else item[:max_len]
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            out.append(cleaned)
        if len(out) > max_items:
            raise ValueError(f"maximum {max_items} entries allowed for {field}")
    return out


def _plan_revision(title: str, markdown: str, workspace: str, status: str, labels: list[str]) -> str:
    payload = json.dumps(
        {"title": title, "markdown": markdown, "workspace": workspace, "status": status, "labels": labels},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _extract_mentions(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in _MENTION_RE.findall(text or ""):
        key = match.lower()
        if key not in seen:
            seen.add(key)
            found.append(match)
        if len(found) >= 30:
            break
    return found


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:64] or "section"


def extract_headings(markdown: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for level_str, raw_title in _HEADING_RE.findall(markdown or ""):
        title = raw_title.strip().rstrip("#").strip()
        if not title:
            continue
        base = _slugify(title)
        idx = seen.get(base, 0)
        seen[base] = idx + 1
        anchor = base if idx == 0 else f"{base}-{idx}"
        out.append({"level": len(level_str), "title": title, "anchor": anchor})
    return out


class PlansStore:
    """Thread-safe SQLite store for BirdEye plans, issues, solutions, and comments."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = Path(state_dir)
        self.db_path = self.state_dir / "plans.sqlite3"
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:
            pass
        return conn

    def _init_schema(self) -> None:
        with self._lock, contextlib.closing(self._connect()) as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS plans (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    markdown TEXT NOT NULL DEFAULT '',
                    workspace TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    labels_json TEXT NOT NULL DEFAULT '[]',
                    owner TEXT NOT NULL DEFAULT 'owner',
                    next_issue_num INTEGER NOT NULL DEFAULT 1,
                    revision TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plan_issues (
                    id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
                    issue_num INTEGER NOT NULL,
                    issue_key TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description_md TEXT NOT NULL DEFAULT '',
                    section_anchor TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'todo',
                    priority TEXT NOT NULL DEFAULT 'medium',
                    labels_json TEXT NOT NULL DEFAULT '[]',
                    assignee TEXT NOT NULL DEFAULT '',
                    author TEXT NOT NULL DEFAULT 'user',
                    author_role TEXT NOT NULL DEFAULT 'user',
                    linked_task_id TEXT NOT NULL DEFAULT '',
                    linked_receipt_id TEXT NOT NULL DEFAULT '',
                    linear_ref TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_plan_issues_plan ON plan_issues(plan_id, issue_num);
                CREATE TABLE IF NOT EXISTS plan_solutions (
                    id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
                    issue_id TEXT NOT NULL REFERENCES plan_issues(id) ON DELETE CASCADE,
                    summary TEXT NOT NULL,
                    markdown TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'proposed',
                    evidence_ref TEXT NOT NULL DEFAULT '',
                    author TEXT NOT NULL DEFAULT 'agent',
                    author_role TEXT NOT NULL DEFAULT 'agent',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_plan_solutions_issue ON plan_solutions(issue_id);
                CREATE TABLE IF NOT EXISTS plan_comments (
                    id TEXT PRIMARY KEY,
                    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
                    issue_id TEXT REFERENCES plan_issues(id) ON DELETE CASCADE,
                    body_md TEXT NOT NULL,
                    author TEXT NOT NULL DEFAULT 'user',
                    author_role TEXT NOT NULL DEFAULT 'user',
                    mentions_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_plan_comments_plan ON plan_comments(plan_id, created_at);
                """
            )
            existing_cols = {str(r[1]) for r in db.execute("PRAGMA table_info(plan_issues)").fetchall()}
            migrations = (
                ("audit_level", "TEXT NOT NULL DEFAULT ''"),
                ("plan_phases_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("disposition", "TEXT NOT NULL DEFAULT ''"),
                ("source_changes_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("acceptance_status", "TEXT NOT NULL DEFAULT 'unverified'"),
            )
            for col_name, col_def in migrations:
                if col_name not in existing_cols:
                    db.execute(f"ALTER TABLE plan_issues ADD COLUMN {col_name} {col_def}")
            db.commit()

    @staticmethod
    def _validate_id(value: Any, name: str) -> str:
        raw = str(value or "").strip()
        if not _ID_RE.match(raw):
            raise ValueError(f"Invalid {name}")
        return raw

    @staticmethod
    def _plan_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "title": str(row["title"]),
            "markdown": str(row["markdown"]),
            "workspace": str(row["workspace"]),
            "status": str(row["status"]),
            "labels": json.loads(str(row["labels_json"] or "[]")),
            "owner": str(row["owner"]),
            "revision": str(row["revision"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _issue_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "plan_id": str(row["plan_id"]),
            "issue_num": int(row["issue_num"]),
            "issue_key": str(row["issue_key"]),
            "title": str(row["title"]),
            "description_md": str(row["description_md"]),
            "section_anchor": str(row["section_anchor"]),
            "status": str(row["status"]),
            "priority": str(row["priority"]),
            "labels": json.loads(str(row["labels_json"] or "[]")),
            "assignee": str(row["assignee"]),
            "author": str(row["author"]),
            "author_role": str(row["author_role"]),
            "linked_task_id": str(row["linked_task_id"]),
            "linked_receipt_id": str(row["linked_receipt_id"]),
            "linear_ref": str(row["linear_ref"]),
            "audit_level": str(row["audit_level"] or ""),
            "plan_phases": json.loads(str(row["plan_phases_json"] or "[]")),
            "disposition": str(row["disposition"] or ""),
            "source_changes": json.loads(str(row["source_changes_json"] or "[]")),
            "acceptance_status": str(row["acceptance_status"] or "unverified"),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _solution_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "plan_id": str(row["plan_id"]),
            "issue_id": str(row["issue_id"]),
            "summary": str(row["summary"]),
            "markdown": str(row["markdown"]),
            "status": str(row["status"]),
            "evidence_ref": str(row["evidence_ref"]),
            "author": str(row["author"]),
            "author_role": str(row["author_role"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _comment_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "plan_id": str(row["plan_id"]),
            "issue_id": str(row["issue_id"]) if row["issue_id"] else None,
            "body_md": str(row["body_md"]),
            "author": str(row["author"]),
            "author_role": str(row["author_role"]),
            "mentions": json.loads(str(row["mentions_json"] or "[]")),
            "created_at": str(row["created_at"]),
        }

    def list_plans(self, *, workspace: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if workspace:
            clauses.append("p.workspace = ?")
            params.append(str(workspace).strip())
        if status:
            clauses.append("p.status = ?")
            params.append(_clean_enum(status, PLAN_STATUSES, "status", "active"))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT p.*,
                (SELECT COUNT(*) FROM plan_issues i WHERE i.plan_id = p.id) AS issue_count,
                (SELECT COUNT(*) FROM plan_issues i WHERE i.plan_id = p.id AND i.status IN ('backlog','todo','in_progress','blocked')) AS open_issue_count,
                (SELECT COUNT(*) FROM plan_issues i WHERE i.plan_id = p.id AND i.status = 'blocked') AS blocked_issue_count,
                (SELECT COUNT(*) FROM plan_solutions s WHERE s.plan_id = p.id) AS solution_count,
                (SELECT COUNT(*) FROM plan_comments c WHERE c.plan_id = p.id) AS comment_count
            FROM plans p
            {where}
            ORDER BY p.updated_at DESC
        """
        with self._lock, contextlib.closing(self._connect()) as db:
            rows = db.execute(sql, params).fetchall()
            audit_rows = db.execute(
                "SELECT plan_id, audit_level, COUNT(*) AS cnt FROM plan_issues WHERE audit_level != '' GROUP BY plan_id, audit_level"
            ).fetchall()
        audit_by_plan: dict[str, dict[str, int]] = {}
        for ar in audit_rows:
            bucket = audit_by_plan.setdefault(str(ar["plan_id"]), {"P0": 0, "P1": 0, "P2": 0, "P3": 0})
            lvl = str(ar["audit_level"]).upper()
            if lvl in bucket:
                bucket[lvl] = int(ar["cnt"])
        out: list[dict[str, Any]] = []
        for row in rows:
            item = self._plan_row(row)
            item.pop("markdown", None)
            item["counts"] = {
                "issues": int(row["issue_count"]),
                "open": int(row["open_issue_count"]),
                "blocked": int(row["blocked_issue_count"]),
                "solutions": int(row["solution_count"]),
                "comments": int(row["comment_count"]),
                "audit_counts": audit_by_plan.get(item["id"], {"P0": 0, "P1": 0, "P2": 0, "P3": 0}),
            }
            out.append(item)
        return out

    def get_plan(self, plan_id: str) -> dict[str, Any]:
        pid = self._validate_id(plan_id, "plan_id")
        with self._lock, contextlib.closing(self._connect()) as db:
            prow = db.execute("SELECT * FROM plans WHERE id = ?", (pid,)).fetchone()
            if prow is None:
                raise LookupError(f"Plan not found: {pid}")
            issues_rows = db.execute(
                "SELECT * FROM plan_issues WHERE plan_id = ? ORDER BY issue_num ASC", (pid,)
            ).fetchall()
            sol_rows = db.execute(
                "SELECT * FROM plan_solutions WHERE plan_id = ? ORDER BY created_at ASC", (pid,)
            ).fetchall()
            com_rows = db.execute(
                "SELECT * FROM plan_comments WHERE plan_id = ? ORDER BY created_at ASC", (pid,)
            ).fetchall()
        plan = self._plan_row(prow)
        plan["headings"] = extract_headings(plan["markdown"])
        sols_by_issue: dict[str, list[dict[str, Any]]] = {}
        for srow in sol_rows:
            s = self._solution_row(srow)
            sols_by_issue.setdefault(s["issue_id"], []).append(s)
        coms_by_issue: dict[str, list[dict[str, Any]]] = {}
        plan_comments: list[dict[str, Any]] = []
        for crow in com_rows:
            c = self._comment_row(crow)
            if c["issue_id"]:
                coms_by_issue.setdefault(c["issue_id"], []).append(c)
            else:
                plan_comments.append(c)
        issues: list[dict[str, Any]] = []
        for irow in issues_rows:
            issue = self._issue_row(irow)
            issue["solutions"] = sols_by_issue.get(issue["id"], [])
            issue["comments"] = coms_by_issue.get(issue["id"], [])
            issues.append(issue)
        plan["issues"] = issues
        plan["comments"] = plan_comments
        audit_counts = {"P0": 0, "P1": 0, "P2": 0, "P3": 0}
        acceptance_counts = {k: 0 for k in ACCEPTANCE_STATUSES}
        for i in issues:
            lvl = str(i.get("audit_level") or "").upper()
            if lvl in audit_counts:
                audit_counts[lvl] += 1
            acc = str(i.get("acceptance_status") or "unverified").lower()
            if acc in acceptance_counts:
                acceptance_counts[acc] += 1
        plan["counts"] = {
            "issues": len(issues),
            "open": sum(1 for i in issues if i["status"] in ("backlog", "todo", "in_progress", "blocked")),
            "in_progress": sum(1 for i in issues if i["status"] == "in_progress"),
            "blocked": sum(1 for i in issues if i["status"] == "blocked"),
            "resolved": sum(1 for i in issues if i["status"] in ("resolved", "closed")),
            "solutions": len(sol_rows),
            "comments": len(com_rows),
            "audit_counts": audit_counts,
            "acceptance_counts": acceptance_counts,
            "assigned_count": sum(1 for i in issues if i.get("assignee")),
            "receipted_count": sum(1 for i in issues if i.get("linked_receipt_id")),
        }
        return plan

    def create_plan(self, payload: dict[str, Any], *, actor: str = "owner") -> dict[str, Any]:
        title = _clean_text(payload.get("title"), "title", max_len=_MAX_TITLE, required=True)
        markdown = _clean_text(payload.get("markdown", ""), "markdown", max_len=_MAX_MARKDOWN)
        workspace = _clean_text(payload.get("workspace", ""), "workspace", max_len=_MAX_SHORT)
        status = _clean_enum(payload.get("status"), PLAN_STATUSES, "status", "active")
        labels = _clean_labels(payload.get("labels"))
        owner = _clean_text(payload.get("owner") or actor, "owner", max_len=120) or "owner"
        pid = _new_id("plan")
        rev = _plan_revision(title, markdown, workspace, status, labels)
        now = _utc_now()
        with self._lock, contextlib.closing(self._connect()) as db:
            db.execute(
                """INSERT INTO plans (id,title,markdown,workspace,status,labels_json,owner,next_issue_num,revision,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (pid, title, markdown, workspace, status, json.dumps(labels), owner, 1, rev, now, now),
            )
            db.commit()
        return self.get_plan(pid)

    def update_plan(self, plan_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        pid = self._validate_id(plan_id, "plan_id")
        with self._lock, contextlib.closing(self._connect()) as db:
            row = db.execute("SELECT * FROM plans WHERE id = ?", (pid,)).fetchone()
            if row is None:
                raise LookupError(f"Plan not found: {pid}")
            expected_rev = payload.get("revision")
            if expected_rev is not None and str(expected_rev).strip() != str(row["revision"]):
                raise RevisionConflictError("Plan was modified by another session or agent. Reload before saving.")
            title = _clean_text(payload["title"], "title", max_len=_MAX_TITLE, required=True) if "title" in payload else str(row["title"])
            markdown = _clean_text(payload["markdown"], "markdown", max_len=_MAX_MARKDOWN) if "markdown" in payload else str(row["markdown"])
            workspace = _clean_text(payload["workspace"], "workspace", max_len=_MAX_SHORT) if "workspace" in payload else str(row["workspace"])
            status = _clean_enum(payload["status"], PLAN_STATUSES, "status", str(row["status"])) if "status" in payload else str(row["status"])
            labels = _clean_labels(payload["labels"]) if "labels" in payload else json.loads(str(row["labels_json"] or "[]"))
            rev = _plan_revision(title, markdown, workspace, status, labels)
            now = _utc_now()
            db.execute(
                "UPDATE plans SET title=?, markdown=?, workspace=?, status=?, labels_json=?, revision=?, updated_at=? WHERE id=?",
                (title, markdown, workspace, status, json.dumps(labels), rev, now, pid),
            )
            db.commit()
        return self.get_plan(pid)

    def delete_plan(self, plan_id: str) -> bool:
        pid = self._validate_id(plan_id, "plan_id")
        with self._lock, contextlib.closing(self._connect()) as db:
            cur = db.execute("DELETE FROM plans WHERE id = ?", (pid,))
            db.commit()
            return cur.rowcount > 0

    def create_issue(self, plan_id: str, payload: dict[str, Any], *, actor: str = "user") -> dict[str, Any]:
        pid = self._validate_id(plan_id, "plan_id")
        title = _clean_text(payload.get("title"), "title", max_len=_MAX_TITLE, required=True)
        description = _clean_text(payload.get("description_md") or payload.get("description") or "", "description", max_len=_MAX_BODY)
        section = _clean_text(payload.get("section_anchor") or "", "section_anchor", max_len=120)
        status = _clean_enum(payload.get("status"), ISSUE_STATUSES, "status", "todo")
        priority = _clean_enum(payload.get("priority"), ISSUE_PRIORITIES, "priority", "medium")
        labels = _clean_labels(payload.get("labels"))
        assignee = _clean_text(payload.get("assignee") or "", "assignee", max_len=120)
        author_role = _clean_enum(payload.get("author_role"), AUTHOR_ROLES, "author_role", "user")
        author = _clean_text(payload.get("author") or actor or author_role, "author", max_len=120)
        linked_task = _clean_text(payload.get("linked_task_id") or "", "linked_task_id", max_len=120)
        linked_receipt = _clean_text(payload.get("linked_receipt_id") or "", "linked_receipt_id", max_len=120)
        linear_ref = _clean_text(payload.get("linear_ref") or "", "linear_ref", max_len=120)
        audit_level = _clean_audit_level(payload.get("audit_level"))
        plan_phases = _clean_str_list(payload.get("plan_phases"), "plan_phases", upper=True, max_items=12, max_len=16)
        disposition = _clean_text(payload.get("disposition") or "", "disposition", max_len=120)
        source_changes = _clean_str_list(payload.get("source_changes"), "source_changes", upper=False, max_items=40, max_len=240)
        acceptance_status = _clean_enum(payload.get("acceptance_status"), ACCEPTANCE_STATUSES, "acceptance_status", "unverified")
        iid = _new_id("iss")
        now = _utc_now()
        with self._lock, contextlib.closing(self._connect()) as db:
            prow = db.execute("SELECT next_issue_num FROM plans WHERE id = ?", (pid,)).fetchone()
            if prow is None:
                raise LookupError(f"Plan not found: {pid}")
            num = int(prow["next_issue_num"] or 1)
            key = f"PLN-{num}"
            db.execute("UPDATE plans SET next_issue_num=?, updated_at=? WHERE id=?", (num + 1, now, pid))
            db.execute(
                """INSERT INTO plan_issues
                   (id,plan_id,issue_num,issue_key,title,description_md,section_anchor,status,priority,labels_json,
                    assignee,author,author_role,linked_task_id,linked_receipt_id,linear_ref,
                    audit_level,plan_phases_json,disposition,source_changes_json,acceptance_status,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (iid, pid, num, key, title, description, section, status, priority, json.dumps(labels),
                 assignee, author, author_role, linked_task, linked_receipt, linear_ref,
                 audit_level, json.dumps(plan_phases), disposition, json.dumps(source_changes), acceptance_status, now, now),
            )
            db.commit()
        return self.get_plan(pid)

    def update_issue(self, issue_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        iid = self._validate_id(issue_id, "issue_id")
        with self._lock, contextlib.closing(self._connect()) as db:
            row = db.execute("SELECT * FROM plan_issues WHERE id = ?", (iid,)).fetchone()
            if row is None:
                raise LookupError(f"Issue not found: {iid}")
            pid = str(row["plan_id"])
            title = _clean_text(payload["title"], "title", max_len=_MAX_TITLE, required=True) if "title" in payload else str(row["title"])
            desc_key = "description_md" if "description_md" in payload else ("description" if "description" in payload else None)
            description = _clean_text(payload[desc_key], "description", max_len=_MAX_BODY) if desc_key else str(row["description_md"])
            section = _clean_text(payload["section_anchor"], "section_anchor", max_len=120) if "section_anchor" in payload else str(row["section_anchor"])
            status = _clean_enum(payload["status"], ISSUE_STATUSES, "status", str(row["status"])) if "status" in payload else str(row["status"])
            priority = _clean_enum(payload["priority"], ISSUE_PRIORITIES, "priority", str(row["priority"])) if "priority" in payload else str(row["priority"])
            labels = _clean_labels(payload["labels"]) if "labels" in payload else json.loads(str(row["labels_json"] or "[]"))
            assignee = _clean_text(payload["assignee"], "assignee", max_len=120) if "assignee" in payload else str(row["assignee"])
            linked_task = _clean_text(payload["linked_task_id"], "linked_task_id", max_len=120) if "linked_task_id" in payload else str(row["linked_task_id"])
            linked_receipt = _clean_text(payload["linked_receipt_id"], "linked_receipt_id", max_len=120) if "linked_receipt_id" in payload else str(row["linked_receipt_id"])
            linear_ref = _clean_text(payload["linear_ref"], "linear_ref", max_len=120) if "linear_ref" in payload else str(row["linear_ref"])
            audit_level = _clean_audit_level(payload["audit_level"]) if "audit_level" in payload else str(row["audit_level"] or "")
            plan_phases = _clean_str_list(payload["plan_phases"], "plan_phases", upper=True, max_items=12, max_len=16) if "plan_phases" in payload else json.loads(str(row["plan_phases_json"] or "[]"))
            disposition = _clean_text(payload["disposition"], "disposition", max_len=120) if "disposition" in payload else str(row["disposition"] or "")
            source_changes = _clean_str_list(payload["source_changes"], "source_changes", upper=False, max_items=40, max_len=240) if "source_changes" in payload else json.loads(str(row["source_changes_json"] or "[]"))
            acceptance_status = _clean_enum(payload["acceptance_status"], ACCEPTANCE_STATUSES, "acceptance_status", str(row["acceptance_status"] or "unverified")) if "acceptance_status" in payload else str(row["acceptance_status"] or "unverified")
            now = _utc_now()
            db.execute(
                """UPDATE plan_issues
                   SET title=?, description_md=?, section_anchor=?, status=?, priority=?, labels_json=?,
                       assignee=?, linked_task_id=?, linked_receipt_id=?, linear_ref=?,
                       audit_level=?, plan_phases_json=?, disposition=?, source_changes_json=?, acceptance_status=?, updated_at=?
                   WHERE id=?""",
                (title, description, section, status, priority, json.dumps(labels),
                 assignee, linked_task, linked_receipt, linear_ref,
                 audit_level, json.dumps(plan_phases), disposition, json.dumps(source_changes), acceptance_status, now, iid),
            )
            db.execute("UPDATE plans SET updated_at=? WHERE id=?", (now, pid))
            db.commit()
        return self.get_plan(pid)

    def delete_issue(self, issue_id: str) -> dict[str, Any]:
        iid = self._validate_id(issue_id, "issue_id")
        with self._lock, contextlib.closing(self._connect()) as db:
            row = db.execute("SELECT plan_id FROM plan_issues WHERE id = ?", (iid,)).fetchone()
            if row is None:
                raise LookupError(f"Issue not found: {iid}")
            pid = str(row["plan_id"])
            db.execute("DELETE FROM plan_issues WHERE id = ?", (iid,))
            db.execute("UPDATE plans SET updated_at=? WHERE id=?", (_utc_now(), pid))
            db.commit()
        return self.get_plan(pid)

    def create_solution(self, issue_id: str, payload: dict[str, Any], *, actor: str = "agent") -> dict[str, Any]:
        iid = self._validate_id(issue_id, "issue_id")
        summary = _clean_text(payload.get("summary"), "summary", max_len=_MAX_TITLE, required=True)
        markdown = _clean_text(payload.get("markdown") or "", "markdown", max_len=_MAX_BODY)
        status = _clean_enum(payload.get("status"), SOLUTION_STATUSES, "status", "proposed")
        evidence_ref = _clean_text(payload.get("evidence_ref") or "", "evidence_ref", max_len=240)
        author_role = _clean_enum(payload.get("author_role"), AUTHOR_ROLES, "author_role", "agent")
        author = _clean_text(payload.get("author") or actor or author_role, "author", max_len=120)
        sid = _new_id("sol")
        now = _utc_now()
        with self._lock, contextlib.closing(self._connect()) as db:
            row = db.execute("SELECT plan_id FROM plan_issues WHERE id = ?", (iid,)).fetchone()
            if row is None:
                raise LookupError(f"Issue not found: {iid}")
            pid = str(row["plan_id"])
            db.execute(
                """INSERT INTO plan_solutions (id,plan_id,issue_id,summary,markdown,status,evidence_ref,author,author_role,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (sid, pid, iid, summary, markdown, status, evidence_ref, author, author_role, now, now),
            )
            db.execute("UPDATE plan_issues SET updated_at=? WHERE id=?", (now, iid))
            db.execute("UPDATE plans SET updated_at=? WHERE id=?", (now, pid))
            db.commit()
        return self.get_plan(pid)

    def update_solution(self, solution_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        sid = self._validate_id(solution_id, "solution_id")
        with self._lock, contextlib.closing(self._connect()) as db:
            row = db.execute("SELECT * FROM plan_solutions WHERE id = ?", (sid,)).fetchone()
            if row is None:
                raise LookupError(f"Solution not found: {sid}")
            pid = str(row["plan_id"])
            summary = _clean_text(payload["summary"], "summary", max_len=_MAX_TITLE, required=True) if "summary" in payload else str(row["summary"])
            markdown = _clean_text(payload["markdown"], "markdown", max_len=_MAX_BODY) if "markdown" in payload else str(row["markdown"])
            status = _clean_enum(payload["status"], SOLUTION_STATUSES, "status", str(row["status"])) if "status" in payload else str(row["status"])
            evidence_ref = _clean_text(payload["evidence_ref"], "evidence_ref", max_len=240) if "evidence_ref" in payload else str(row["evidence_ref"])
            now = _utc_now()
            db.execute(
                "UPDATE plan_solutions SET summary=?, markdown=?, status=?, evidence_ref=?, updated_at=? WHERE id=?",
                (summary, markdown, status, evidence_ref, now, sid),
            )
            db.execute("UPDATE plans SET updated_at=? WHERE id=?", (now, pid))
            db.commit()
        return self.get_plan(pid)

    def delete_solution(self, solution_id: str) -> dict[str, Any]:
        sid = self._validate_id(solution_id, "solution_id")
        with self._lock, contextlib.closing(self._connect()) as db:
            row = db.execute("SELECT plan_id FROM plan_solutions WHERE id = ?", (sid,)).fetchone()
            if row is None:
                raise LookupError(f"Solution not found: {sid}")
            pid = str(row["plan_id"])
            db.execute("DELETE FROM plan_solutions WHERE id = ?", (sid,))
            db.execute("UPDATE plans SET updated_at=? WHERE id=?", (_utc_now(), pid))
            db.commit()
        return self.get_plan(pid)

    def add_comment(self, plan_id: str, payload: dict[str, Any], *, actor: str = "user") -> dict[str, Any]:
        pid = self._validate_id(plan_id, "plan_id")
        issue_raw = payload.get("issue_id")
        iid = self._validate_id(issue_raw, "issue_id") if issue_raw else None
        body = _clean_text(payload.get("body_md") or payload.get("body"), "body", max_len=_MAX_BODY, required=True)
        author_role = _clean_enum(payload.get("author_role"), AUTHOR_ROLES, "author_role", "user")
        author = _clean_text(payload.get("author") or actor or author_role, "author", max_len=120)
        mentions = _extract_mentions(body)
        cid = _new_id("cmt")
        now = _utc_now()
        with self._lock, contextlib.closing(self._connect()) as db:
            if db.execute("SELECT 1 FROM plans WHERE id = ?", (pid,)).fetchone() is None:
                raise LookupError(f"Plan not found: {pid}")
            if iid and db.execute("SELECT 1 FROM plan_issues WHERE id = ? AND plan_id = ?", (iid, pid)).fetchone() is None:
                raise LookupError(f"Issue not found in plan: {iid}")
            db.execute(
                "INSERT INTO plan_comments (id,plan_id,issue_id,body_md,author,author_role,mentions_json,created_at) VALUES (?,?,?,?,?,?,?,?)",
                (cid, pid, iid, body, author, author_role, json.dumps(mentions), now),
            )
            db.execute("UPDATE plans SET updated_at=? WHERE id=?", (now, pid))
            db.commit()
        return self.get_plan(pid)

    def delete_comment(self, comment_id: str) -> dict[str, Any]:
        cid = self._validate_id(comment_id, "comment_id")
        with self._lock, contextlib.closing(self._connect()) as db:
            row = db.execute("SELECT plan_id FROM plan_comments WHERE id = ?", (cid,)).fetchone()
            if row is None:
                raise LookupError(f"Comment not found: {cid}")
            pid = str(row["plan_id"])
            db.execute("DELETE FROM plan_comments WHERE id = ?", (cid,))
            db.execute("UPDATE plans SET updated_at=? WHERE id=?", (_utc_now(), pid))
            db.commit()
        return self.get_plan(pid)

    def export_plan_markdown(self, plan_id: str) -> str:
        plan = self.get_plan(plan_id)
        parts = [
            "---",
            f"id: {plan['id']}",
            f"title: {json.dumps(plan['title'])}",
            f"status: {plan['status']}",
            f"workspace: {json.dumps(plan['workspace'])}",
            f"labels: {json.dumps(plan['labels'])}",
            f"revision: {plan['revision']}",
            f"updated_at: {plan['updated_at']}",
            "---",
            "",
            f"# {plan['title']}",
            "",
            plan["markdown"].strip(),
            "",
        ]
        if plan["issues"]:
            parts += ["---", "", "## Issues", ""]
            for iss in plan["issues"]:
                meta = [f"status: `{iss['status']}`", f"priority: `{iss['priority']}`", f"by: `{iss['author']} ({iss['author_role']})`"]
                if iss["section_anchor"]:
                    meta.append(f"section: `#{iss['section_anchor']}`")
                if iss["assignee"]:
                    meta.append(f"assignee: `{iss['assignee']}`")
                if iss["linear_ref"]:
                    meta.append(f"linear: `{iss['linear_ref']}`")
                if iss["audit_level"]:
                    meta.append(f"level: `{iss['audit_level']}`")
                if iss["plan_phases"]:
                    meta.append(f"phases: `{', '.join(iss['plan_phases'])}`")
                if iss["disposition"]:
                    meta.append(f"disposition: `{iss['disposition']}`")
                if iss["acceptance_status"]:
                    meta.append(f"acceptance: `{iss['acceptance_status']}`")
                if iss["linked_receipt_id"]:
                    meta.append(f"receipt: `{iss['linked_receipt_id']}`")
                parts.append(f"### {iss['issue_key']} — {iss['title']}")
                if iss["source_changes"]:
                    parts.append(f"Source refs: {', '.join(f'`{s}`' for s in iss['source_changes'])}")
                parts.append(" · ".join(meta))
                parts.append("")
                if iss["description_md"]:
                    parts.append(iss["description_md"])
                    parts.append("")
                if iss["solutions"]:
                    parts.append("#### Solutions")
                    for sol in iss["solutions"]:
                        ev = f" (evidence: `{sol['evidence_ref']}`)" if sol["evidence_ref"] else ""
                        parts.append(f"- **[{sol['status']}] {sol['summary']}** — {sol['author']} ({sol['author_role']}){ev}")
                        if sol["markdown"]:
                            parts.append(f"  {sol['markdown'].replace(chr(10), chr(10) + '  ')}")
                    parts.append("")
                if iss["comments"]:
                    parts.append("#### Comments")
                    for c in iss["comments"]:
                        parts.append(f"- **{c['author']} ({c['author_role']})** · {c['created_at']}")
                        parts.append(f"  {c['body_md'].replace(chr(10), chr(10) + '  ')}")
                    parts.append("")
        if plan["comments"]:
            parts += ["---", "", "## Plan Comments", ""]
            for c in plan["comments"]:
                parts.append(f"- **{c['author']} ({c['author_role']})** · {c['created_at']}")
                parts.append(f"  {c['body_md'].replace(chr(10), chr(10) + '  ')}")
            parts.append("")
        return "\n".join(parts)


def get_plans_store(state_dir: Path) -> PlansStore:
    key = str(Path(state_dir).resolve())
    with _STORE_LOCK:
        store = _STORES.get(key)
        if store is None:
            store = PlansStore(Path(key))
            _STORES[key] = store
        return store
