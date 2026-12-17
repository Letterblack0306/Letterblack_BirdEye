from __future__ import annotations

import hashlib
import os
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


def _owner_public_key() -> bytes:
    """Machine provisioned public key. Never take a key from a run, ledger or host JSON."""
    if os.name == "nt":
        import winreg

        name = r"SOFTWARE\BirdEye"
        # Standard Windows rights DELETE, WRITE_DAC, WRITE_OWNER.
        for access in (winreg.KEY_SET_VALUE, 0x10000, 0x40000, 0x80000):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, name, 0, access | winreg.KEY_WOW64_64KEY):
                    raise ValueError("Runtime may modify its own trust anchor")
            except PermissionError:
                continue
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, name, 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            data, kind = winreg.QueryValueEx(key, "TaskOwnerEd25519")
            if kind != winreg.REG_BINARY:
                raise ValueError("Expected raw Ed25519 public key")
            return data
    public = Path("/etc/birdeye/task-owner.ed25519")
    for entry in (public, *public.parents):
        info = entry.lstat()
        if entry.is_symlink() or info.st_uid != 0 or info.st_mode & 0o022 or os.access(entry, os.W_OK):
            raise ValueError("Unprotected task approval key")
    return public.read_bytes()


def _verify_approval(event_id: str, digest: str, signature: str) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    key = Ed25519PublicKey.from_public_bytes(_owner_public_key())
    message = json.dumps(["BirdEye/task-approval/v1", event_id, digest],
                         separators=(",", ":")).encode("ascii")
    try:
        key.verify(bytes.fromhex(signature), message)
    except InvalidSignature as exc:
        raise ValueError("Invalid owner signature") from exc


class ProjectLedger:
    def __init__(self, state_dir: Path, *, config_path: Path | None = None):
        from source.adapters.machine_ssh_target import validate_persistent_storage_path

        repo_root = Path(__file__).resolve().parents[2]
        default_cfg = repo_root / "config" / "config.json"
        if config_path is not None:
            cfg_path: Path | None = config_path
        elif (state_dir.parent / "config" / "config.json").is_file():
            cfg_path = state_dir.parent / "config" / "config.json"
        elif (state_dir.parent / "config.json").is_file():
            cfg_path = state_dir.parent / "config.json"
        else:
            try:
                in_repo = state_dir.expanduser().resolve().is_relative_to(repo_root.resolve())
            except (OSError, ValueError):
                in_repo = False
            cfg_path = default_cfg if in_repo else None
        validated_dir = validate_persistent_storage_path(state_dir, config_path=cfg_path)
        self.state_dir = validated_dir
        self.db_path = validated_dir / "project_ledger.sqlite3"
        self.jsonl_path = validated_dir / "project_ledger.jsonl"
        self._lock = threading.RLock()
        validated_dir.mkdir(parents=True, exist_ok=True)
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

    @staticmethod
    def approved_task(state_dir: Path, task_id: str, workspace: str, signature: str) -> dict[str, Any]:
        """Read an already approved task without creating or updating ledger state."""
        from contextlib import closing

        uri = (state_dir / "project_ledger.sqlite3").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("""
                SELECT t.*, e.payload_json, e.payload_sha256, e.event_id FROM tasks t
                JOIN ledger_events e ON t.task_id=e.task_id AND e.kind='task.recorded'
                WHERE t.task_id=? AND t.workspace=? AND t.status='in_progress'
                ORDER BY e.rowid DESC LIMIT 1
            """, (task_id, workspace)).fetchone()
        if not row:
            raise ValueError("No active task for this workspace")
        payload = {key: row[key] for key in ("task_id", "workspace", "title", "owner", "intent")}
        payload.update(requirements=json.loads(row["requirements_json"]),
                       evidence=json.loads(row["evidence_json"]))
        pin = _canonical_sha256(payload)
        if not (pin == row["payload_sha256"]
                and payload == json.loads(row["payload_json"])):
            raise ValueError("Task and approved ledger event disagree")
        _verify_approval(row["event_id"], pin, signature)
        return {"requirements": payload["requirements"], "event_id": row["event_id"],
                "payload_sha256": pin, "acceptance": payload["evidence"]["acceptance"]}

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

    def resolve_task_id(
        self,
        *,
        task_id: str | None,
        workspace: str,
        fallback_id: str,
        title: str,
        intent: str | None = None,
    ) -> str:
        """Return an existing task_id or initiate a tracked in_progress task."""
        cleaned = str(task_id or "").strip()
        with self._lock, self._connect() as db:
            if cleaned:
                existing = db.execute("SELECT task_id FROM tasks WHERE task_id=?", (cleaned,)).fetchone()
                if existing is not None:
                    return cleaned
                target_id = cleaned
            else:
                active = db.execute(
                    "SELECT task_id FROM tasks WHERE workspace=? AND status='in_progress' "
                    "ORDER BY updated_at DESC LIMIT 1",
                    (workspace,),
                ).fetchone()
                if active is not None:
                    return str(active["task_id"])
                target_id = fallback_id
        self.record_task(
            task_id=target_id,
            title=title[:240] or f"Task in {workspace}",
            workspace=workspace,
            intent=intent or "governed-execution",
            evidence={"auto_initiated": not bool(cleaned)},
        )
        return target_id

    def record_execution(
        self,
        *,
        task_id: str | None,
        workspace: str,
        execution_id: str,
        argv: list[str] | tuple[str, ...],
        exit_code: int | None,
        timed_out: bool,
        overall_evidence: str | None,
        evaluation_status: str | None,
        requirement_status: str | None,
        receipt_path: str | None,
        receipt_sha256: str | None,
        event_history_sha256: str | None,
        title: str | None = None,
        intent: str | None = None,
    ) -> dict[str, Any]:
        """Bind an execution receipt to a ledger task and track verification obligations."""
        argv_list = [str(item) for item in argv]
        bound_task_id = self.resolve_task_id(
            task_id=task_id,
            workspace=workspace,
            fallback_id=f"job-{execution_id}",
            title=title or f"Execution in {workspace}: {' '.join(argv_list[:4])}",
            intent=intent,
        )
        now = utc_now()
        payload = {
            "execution_id": execution_id,
            "task_id": bound_task_id,
            "workspace": workspace,
            "argv": argv_list,
            "exit_code": exit_code,
            "timed_out": bool(timed_out),
            "overall_evidence": overall_evidence,
            "evaluation_status": evaluation_status,
            "requirement_status": requirement_status,
            "receipt_path": receipt_path,
            "receipt_sha256": receipt_sha256,
            "event_history_sha256": event_history_sha256,
        }
        payload_sha = _canonical_sha256(payload)
        with self._lock, self._connect() as db:
            replay_rows = db.execute(
                "SELECT event_id, payload_json FROM ledger_events WHERE task_id=? AND kind='execution.recorded'",
                (bound_task_id,),
            ).fetchall()
            for replay_row in replay_rows:
                try:
                    replay_payload = json.loads(str(replay_row["payload_json"]))
                except (TypeError, ValueError):
                    continue
                if replay_payload.get("execution_id") == execution_id:
                    return {
                        "ok": True,
                        "task_id": bound_task_id,
                        "execution_id": execution_id,
                        "event_id": str(replay_row["event_id"]),
                        "replayed": True,
                    }
        event = {
            "event_id": str(uuid.uuid4()),
            "task_id": bound_task_id,
            "kind": "execution.recorded",
            "payload": payload,
            "payload_sha256": payload_sha,
            "created_at": now,
        }
        with self._lock, self._connect() as db:
            db.execute("UPDATE tasks SET updated_at=? WHERE task_id=?", (now, bound_task_id))
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (event["event_id"], bound_task_id, event["kind"], json.dumps(payload, sort_keys=True), payload_sha, now),
            )
        self._append_event(event)

        failed_execution = (
            bool(timed_out)
            or (exit_code is not None and exit_code != 0)
            or evaluation_status == "FAIL"
            or requirement_status == "NOT WORKING"
        )
        verified_execution = (
            not timed_out
            and exit_code == 0
            and overall_evidence in {"PROVEN", "REVIEW"}
            and requirement_status in (None, "WORKING")
        )
        if failed_execution:
            reason = (
                "timeout" if timed_out
                else f"exit_code={exit_code}" if exit_code not in (0, None)
                else f"requirement={requirement_status}" if requirement_status == "NOT WORKING"
                else f"evaluation={evaluation_status}"
            )
            self.owe(
                task_id=bound_task_id,
                area="execution-verification",
                description=f"Execution {execution_id} failed verification ({reason})",
                evidence={"execution_id": execution_id, "receipt_sha256": receipt_sha256, "reason": reason},
            )
        elif requirement_status == "UNVERIFIED":
            self.owe(
                task_id=bound_task_id,
                area="lbe-acceptance",
                description=f"Execution {execution_id} awaits LBE requirement acceptance",
                evidence={
                    "execution_id": execution_id,
                    "receipt_sha256": receipt_sha256,
                    "status": "UNVERIFIED",
                    "acceptance_authority": "LBE",
                },
            )
        elif verified_execution:
            with self._lock, self._connect() as db:
                open_exec_owed = [
                    str(row["owed_id"])
                    for row in db.execute(
                        "SELECT owed_id FROM owed_items WHERE task_id=? AND area='execution-verification' AND status='open'",
                        (bound_task_id,),
                    )
                ]
            for oid in open_exec_owed:
                self.resolve_owed(
                    owed_id=oid,
                    evidence={"resolved_by_execution_id": execution_id, "receipt_sha256": receipt_sha256},
                )
        return {"ok": True, "task_id": bound_task_id, "execution_id": execution_id, "event_id": event["event_id"]}

    @staticmethod
    def _receipt_verified(payload: dict[str, Any]) -> tuple[bool, str | None]:
        if payload.get("timed_out"):
            return False, "execution timed out"
        if payload.get("exit_code") != 0:
            return False, f"nonzero exit code {payload.get('exit_code')}"
        if payload.get("overall_evidence") not in {"PROVEN", "REVIEW"}:
            return False, f"overall_evidence is {payload.get('overall_evidence')}"
        req_status = payload.get("requirement_status")
        if req_status is not None and req_status != "WORKING":
            return False, f"requirement_status is {req_status}"
        receipt_path = payload.get("receipt_path")
        if receipt_path:
            path = Path(str(receipt_path))
            if not path.is_file():
                return False, "persisted receipt file is missing"
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return False, "persisted receipt file is unreadable"
            digest = saved.pop("receipt_sha256", None)
            if digest != _canonical_sha256(saved) or digest != payload.get("receipt_sha256"):
                return False, "persisted receipt hash mismatch"
        return True, None

    def complete_task(
        self,
        *,
        task_id: str,
        summary: str | None = None,
        target: str | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Verify bound execution receipts and obligations before closing a task."""
        cleaned = str(task_id or "").strip()
        if not cleaned:
            return {"ok": False, "status": "NOT WORKING", "error": "task_id is required"}
        with self._lock, self._connect() as db:
            task = db.execute("SELECT * FROM tasks WHERE task_id=?", (cleaned,)).fetchone()
            if task is None:
                return {"ok": False, "status": "NOT WORKING", "error": "task not found", "task_id": cleaned}
            open_owed = [
                dict(row)
                for row in db.execute(
                    "SELECT owed_id, area, description FROM owed_items WHERE task_id=? AND status='open'",
                    (cleaned,),
                )
            ]
            exec_rows = [
                json.loads(row["payload_json"])
                for row in db.execute(
                    "SELECT payload_json FROM ledger_events WHERE task_id=? AND kind='execution.recorded' ORDER BY created_at ASC",
                    (cleaned,),
                )
            ]
        if open_owed:
            return {
                "ok": False,
                "status": "BLOCKED",
                "error": "open_owed_items_remain",
                "task_id": cleaned,
                "open_owed_count": len(open_owed),
                "owed_items": open_owed,
            }
        if not exec_rows:
            return {
                "ok": False,
                "status": "NOT WORKING",
                "error": "missing_execution_receipt",
                "reason": "No execution receipt is bound to this task",
                "task_id": cleaned,
            }
        latest = exec_rows[-1]
        ok_receipt, reason = self._receipt_verified(latest)
        if not ok_receipt:
            return {
                "ok": False,
                "status": "NOT WORKING",
                "error": "unverified_execution_receipt",
                "reason": reason,
                "task_id": cleaned,
                "execution_id": latest.get("execution_id"),
            }
        now = utc_now()
        execution_ids = [row.get("execution_id") for row in exec_rows if row.get("execution_id")]
        receipt_sha256s = [row.get("receipt_sha256") for row in exec_rows if row.get("receipt_sha256")]
        payload = {
            "task_id": cleaned,
            "workspace": task["workspace"],
            "summary": (summary or "").strip() or None,
            "execution_ids": execution_ids,
            "receipt_sha256s": receipt_sha256s,
            "latest_execution_id": latest.get("execution_id"),
            "latest_receipt_sha256": latest.get("receipt_sha256"),
            "evidence": evidence or {},
        }
        payload_sha = _canonical_sha256(payload)
        event = {
            "event_id": str(uuid.uuid4()),
            "task_id": cleaned,
            "kind": "task.completed",
            "payload": payload,
            "payload_sha256": payload_sha,
            "created_at": now,
        }
        with self._lock, self._connect() as db:
            db.execute("UPDATE tasks SET status='completed', updated_at=? WHERE task_id=?", (now, cleaned))
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (event["event_id"], cleaned, event["kind"], json.dumps(payload, sort_keys=True), payload_sha, now),
            )
        self._append_event(event)
        publication = self.publication_gate(
            target=str(target or task["workspace"] or cleaned),
            evidence={
                "task_id": cleaned,
                "completion_event_id": event["event_id"],
                "completion_sha256": payload_sha,
                "latest_execution_id": latest.get("execution_id"),
                "latest_receipt_sha256": latest.get("receipt_sha256"),
            },
        )
        return {
            "ok": True,
            "task_id": cleaned,
            "status": "completed",
            "execution_ids": execution_ids,
            "receipt_sha256s": receipt_sha256s,
            "event": event,
            "publication": publication,
        }
