from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ProjectLedger:
    def __init__(self, state_dir: Path):
        self.state_dir = state_dir
        self.db_path = state_dir / "project_ledger.sqlite3"
        self.jsonl_path = state_dir / "project_ledger.jsonl"
        self._lock = threading.RLock()
        state_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    workspace TEXT,
                    status TEXT NOT NULL,
                    owner TEXT,
                    intent TEXT,
                    requirements_json TEXT NOT NULL DEFAULT '[]',
                    evidence_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS owed_items (
                    owed_id TEXT PRIMARY KEY,
                    task_id TEXT,
                    area TEXT NOT NULL,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL,
                    evidence_sha256 TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );
                CREATE TABLE IF NOT EXISTS ledger_events (
                    event_id TEXT PRIMARY KEY,
                    task_id TEXT,
                    kind TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS publication_receipts (
                    publication_id TEXT PRIMARY KEY,
                    target TEXT NOT NULL,
                    status TEXT NOT NULL,
                    evidence_sha256 TEXT,
                    reason TEXT,
                    observed_at TEXT NOT NULL
                );
                """
            )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def _append_event(self, event: dict[str, Any]) -> None:
        with self.jsonl_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n")

    def record_task(
        self,
        *,
        task_id: str | None = None,
        title: str,
        workspace: str | None = None,
        owner: str | None = None,
        intent: str | None = None,
        requirements: list[str] | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not title.strip():
            return {"ok": False, "error": "title is required"}
        task_id = task_id or str(uuid.uuid4())
        now = utc_now()
        requirements = requirements or []
        evidence = evidence or {}
        with self._lock, self._connect() as db:
            db.execute(
                """
                INSERT INTO tasks (
                    task_id,title,workspace,status,owner,intent,requirements_json,evidence_json,created_at,updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(task_id) DO UPDATE SET
                    title=excluded.title,
                    workspace=excluded.workspace,
                    owner=excluded.owner,
                    intent=excluded.intent,
                    requirements_json=excluded.requirements_json,
                    evidence_json=excluded.evidence_json,
                    updated_at=excluded.updated_at
                """,
                (
                    task_id,
                    title,
                    workspace,
                    "in_progress",
                    owner,
                    intent,
                    json.dumps(requirements, sort_keys=True),
                    json.dumps(evidence, sort_keys=True),
                    now,
                    now,
                ),
            )
            payload = {
                "task_id": task_id,
                "title": title,
                "workspace": workspace,
                "owner": owner,
                "intent": intent,
                "requirements": requirements,
                "evidence": evidence,
            }
            event = {
                "event_id": str(uuid.uuid4()),
                "task_id": task_id,
                "kind": "task.recorded",
                "payload": payload,
                "payload_sha256": _canonical_sha256(payload),
                "created_at": now,
            }
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (
                    event["event_id"],
                    task_id,
                    event["kind"],
                    json.dumps(payload, sort_keys=True),
                    event["payload_sha256"],
                    now,
                ),
            )
        self._append_event(event)
        return {"ok": True, "task_id": task_id, "status": "in_progress", "event": event}

    def owe(
        self,
        *,
        task_id: str,
        area: str,
        description: str,
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not task_id.strip() or not area.strip() or not description.strip():
            return {"ok": False, "error": "task_id, area and description are required"}
        owed_id = str(uuid.uuid4())
        now = utc_now()
        evidence_sha = _canonical_sha256(evidence or {})
        payload = {
            "owed_id": owed_id,
            "task_id": task_id,
            "area": area,
            "description": description,
            "evidence": evidence or {},
        }
        with self._lock, self._connect() as db:
            db.execute(
                "INSERT INTO owed_items VALUES (?,?,?,?,?,?,?,?)",
                (owed_id, task_id, area, description, "open", evidence_sha, now, None),
            )
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (str(uuid.uuid4()), task_id, "owed.opened", json.dumps(payload, sort_keys=True), evidence_sha, now),
            )
        self._append_event(
            {"event_id": str(uuid.uuid4()), "task_id": task_id, "kind": "owed.opened", "payload": payload,
             "payload_sha256": evidence_sha, "created_at": now}
        )
        return {"ok": True, "owed_id": owed_id, "status": "open"}

    def resolve_owed(self, *, owed_id: str, evidence: dict[str, Any] | None = None) -> dict[str, Any]:
        now = utc_now()
        evidence_sha = _canonical_sha256(evidence or {})
        with self._lock, self._connect() as db:
            row = db.execute("SELECT task_id FROM owed_items WHERE owed_id=?", (owed_id,)).fetchone()
            if row is None:
                return {"ok": False, "error": "owed item not found"}
            db.execute(
                "UPDATE owed_items SET status='resolved', evidence_sha256=?, resolved_at=? WHERE owed_id=?",
                (evidence_sha, now, owed_id),
            )
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (str(uuid.uuid4()), row["task_id"], "owed.resolved", json.dumps(evidence or {}, sort_keys=True),
                 evidence_sha, now),
            )
        self._append_event(
            {"event_id": str(uuid.uuid4()), "task_id": row["task_id"], "kind": "owed.resolved",
             "payload": evidence or {}, "payload_sha256": evidence_sha, "created_at": now}
        )
        return {"ok": True, "owed_id": owed_id, "status": "resolved"}

    def status(self, *, task_id: str | None = None) -> dict[str, Any]:
        with self._lock, self._connect() as db:
            if task_id:
                tasks = [dict(row) for row in db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,))]
                owed = [dict(row) for row in db.execute("SELECT * FROM owed_items WHERE task_id=? ORDER BY created_at", (task_id,))]
                events = [dict(row) for row in db.execute("SELECT * FROM ledger_events WHERE task_id=? ORDER BY created_at", (task_id,))]
            else:
                tasks = [dict(row) for row in db.execute("SELECT * FROM tasks ORDER BY updated_at DESC")]
                owed = [dict(row) for row in db.execute("SELECT * FROM owed_items ORDER BY created_at DESC")]
                events = [dict(row) for row in db.execute("SELECT * FROM ledger_events ORDER BY created_at DESC LIMIT 100")]
            publication = [dict(row) for row in db.execute("SELECT * FROM publication_receipts ORDER BY observed_at DESC")]
        open_items = [item for item in owed if item["status"] == "open"]
        return {
            "ok": True,
            "task_count": len(tasks),
            "open_owed_count": len(open_items),
            "tasks": tasks,
            "owed_items": owed,
            "events": events,
            "publication_receipts": publication,
            "publication_ready": len(open_items) == 0,
            "observed_at": utc_now(),
        }

    def publication_gate(self, *, target: str, evidence: dict[str, Any] | None = None) -> dict[str, Any]:
        evidence = evidence or {}
        evidence_sha = _canonical_sha256(evidence)
        state = self.status()
        ready = state["publication_ready"] and not any(
            row["status"] == "failed" for row in state["publication_receipts"]
        )
        reason = "all owed items resolved" if ready else "open owed items remain"
        status = "ready" if ready else "blocked"
        with self._lock, self._connect() as db:
            db.execute(
                "INSERT INTO publication_receipts VALUES (?,?,?,?,?,?)",
                (str(uuid.uuid4()), target, status, evidence_sha, reason, utc_now()),
            )
        return {
            "ok": True,
            "target": target,
            "status": status,
            "ready": ready,
            "reason": reason,
            "evidence_sha256": evidence_sha,
            "open_owed_count": state["open_owed_count"],
            "observed_at": utc_now(),
        }
