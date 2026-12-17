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
        self.config_path = cfg_path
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
        evidence = dict(evidence or {})
        task_mode = (
            "contract"
            if requirements or "acceptance" in evidence or owner or evidence.get("task_mode") == "contract"
            else "execution_tracking"
        )
        with self._lock, self._connect() as db:
            existing = db.execute(
                "SELECT owner, requirements_json, evidence_json FROM tasks WHERE task_id=?",
                (task_id,),
            ).fetchone()
            if existing is not None:
                try:
                    prior_requirements = json.loads(str(existing["requirements_json"] or "[]"))
                    prior_evidence = json.loads(str(existing["evidence_json"] or "{}"))
                    prior_contract = (
                        bool(existing["owner"])
                        or bool(prior_requirements)
                        or "acceptance" in prior_evidence
                        or prior_evidence.get("task_mode") == "contract"
                    )
                except (TypeError, ValueError, AttributeError):
                    prior_contract = True
                if prior_contract:
                    task_mode = "contract"
            evidence["task_mode"] = task_mode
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
        return {
            "ok": True,
            "task_id": task_id,
            "status": "in_progress",
            "task_mode": task_mode,
            "event": event,
        }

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
        """Return an existing task ID or create execution tracking, not an acceptance contract."""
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
            evidence={
                "auto_initiated": not bool(cleaned),
                "task_mode": "execution_tracking",
            },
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
        requirement_evaluation: dict[str, Any] | None = None,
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
            "requirement_evaluation": requirement_evaluation,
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
                else f"evaluation={evaluation_status}"
            )
            self.owe(
                task_id=bound_task_id,
                area="execution-verification",
                description=f"Execution {execution_id} failed verification ({reason})",
                evidence={
                    "execution_id": execution_id,
                    "receipt_sha256": receipt_sha256,
                    "reason": reason,
                    "requirement_evaluation": requirement_evaluation,
                },
            )
        elif requirement_status == "NOT WORKING":
            self.owe(
                task_id=bound_task_id,
                area="contract-verification",
                description=f"Execution {execution_id} did not satisfy Oracle task requirements",
                evidence={
                    "execution_id": execution_id,
                    "receipt_sha256": receipt_sha256,
                    "status": "NOT WORKING",
                    "requirement_evaluation": requirement_evaluation,
                },
            )
        elif requirement_status == "UNVERIFIED":
            self.owe(
                task_id=bound_task_id,
                area="contract-verification",
                description=f"Execution {execution_id} awaits Oracle requirement verification",
                evidence={
                    "execution_id": execution_id,
                    "receipt_sha256": receipt_sha256,
                    "status": "UNVERIFIED",
                    "requirement_evaluation": requirement_evaluation,
                },
            )
        elif verified_execution:
            with self._lock, self._connect() as db:
                open_exec_owed = [
                    str(row["owed_id"])
                    for row in db.execute(
                        """
                        SELECT owed_id FROM owed_items
                        WHERE task_id=?
                          AND area IN ('execution-verification', 'contract-verification')
                          AND status='open'
                        """,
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
    def _receipt_verified(
        payload: dict[str, Any], *, allow_deferred_execution_tracking: bool = False
    ) -> tuple[bool, str | None]:
        if payload.get("timed_out"):
            return False, "execution timed out"
        if payload.get("exit_code") != 0:
            return False, f"nonzero exit code {payload.get('exit_code')}"
        if payload.get("overall_evidence") not in {"PROVEN", "REVIEW"}:
            return False, f"overall_evidence is {payload.get('overall_evidence')}"
        receipt_path = payload.get("receipt_path")
        if not receipt_path:
            return False, "persisted receipt path is missing"
        path = Path(str(receipt_path))
        if not path.is_file():
            return False, "persisted receipt file is missing"
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False, "persisted receipt file is unreadable"
        if not isinstance(saved, dict):
            return False, "persisted receipt is invalid"
        digest = saved.pop("receipt_sha256", None)
        if digest != _canonical_sha256(saved) or digest != payload.get("receipt_sha256"):
            return False, "persisted receipt hash mismatch"
        if (
            saved.get("execution_id") != payload.get("execution_id")
            or saved.get("task_id") != payload.get("task_id")
            or saved.get("workspace") != payload.get("workspace")
            or saved.get("exit_code") != payload.get("exit_code")
            or bool(saved.get("timed_out", False)) != bool(payload.get("timed_out", False))
            or saved.get("overall_evidence") != payload.get("overall_evidence")
            or saved.get("event_history_sha256") != payload.get("event_history_sha256")
        ):
            return False, "persisted receipt identity or execution evidence mismatch"
        event_history_path = path.parent / "events.jsonl"
        try:
            event_history_hash = hashlib.sha256(event_history_path.read_bytes()).hexdigest()
        except OSError:
            return False, "persisted event history is missing or unreadable"
        if event_history_hash != payload.get("event_history_sha256"):
            return False, "persisted event history hash mismatch"
        req_status = payload.get("requirement_status")
        if req_status is not None and req_status != "WORKING":
            deferred = saved.get("requirement_evaluation") or {}
            if not isinstance(deferred, dict):
                deferred = {}
            is_execution_only_defer = (
                allow_deferred_execution_tracking
                and req_status in {"NOT WORKING", "UNVERIFIED"}
                and deferred.get("reason")
                == "Execution client defers ledger contract verification to Oracle"
                and not deferred.get("requirements")
                and saved.get("execution_id") == payload.get("execution_id")
                and saved.get("task_id") == payload.get("task_id")
            )
            if not is_execution_only_defer:
                return False, f"requirement_status is {req_status}"
        return True, None

    def _contract_acceptance_error(
        self,
        *,
        task_id: str,
        workspace: str,
        requirements: list[str],
        execution: dict[str, Any],
    ) -> str | None:
        if self.config_path is None:
            return "Owner approval policy is unavailable"
        try:
            policy = json.loads(
                self.config_path.with_name("governance.json").read_text(encoding="utf-8-sig")
            )
            signatures = policy.get("task_owner_signatures") if isinstance(policy, dict) else None
            signature = signatures.get(task_id) if isinstance(signatures, dict) else None
            if not isinstance(signature, str) or len(signature) != 128:
                return "Owner approval is missing or invalid"
            approved = self.approved_task(self.state_dir, task_id, workspace, signature)
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
            return "Owner approval is invalid or no longer matches the task contract"
        if approved.get("requirements") != requirements:
            return "Approved requirements do not match the task contract"

        acceptance = approved.get("acceptance")
        if (
            not isinstance(acceptance, dict)
            or set(acceptance) != {"root", "source_revision", "artifacts"}
            or not isinstance(acceptance.get("root"), str)
            or not isinstance(acceptance.get("source_revision"), str)
            or not isinstance(acceptance.get("artifacts"), dict)
            or set(acceptance["artifacts"]) != set(requirements)
        ):
            return "Approved acceptance criteria are incomplete"

        try:
            receipt = json.loads(Path(str(execution.get("receipt_path"))).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return "Acceptance receipt is unreadable"
        evaluation = receipt.get("requirement_evaluation") if isinstance(receipt, dict) else None
        execution_id = execution.get("execution_id")
        if (
            not isinstance(evaluation, dict)
            or evaluation.get("scope") != "task_acceptance"
            or evaluation.get("status") != "WORKING"
            or evaluation.get("task_id") != task_id
            or evaluation.get("execution_id") != execution_id
            or evaluation.get("ledger_event_id") != approved.get("event_id")
            or evaluation.get("task_closed") is not False
        ):
            return "LBE requirement evaluation is stale or mismatched"

        gate = evaluation.get("completion_gate")
        if (
            not isinstance(gate, dict)
            or gate.get("status") != "WORKING"
            or gate.get("claimed_complete") is not False
            or gate.get("satisfied_requirement_ids") != requirements
            or gate.get("missing_requirement_ids") != []
            or gate.get("failed_requirement_ids") != []
        ):
            return "LBE completion evidence does not satisfy the approved requirements"
        expected_outcomes = {f"requirement:{item}": "WORKING" for item in requirements}
        if evaluation.get("outcomes") != expected_outcomes:
            return "LBE requirement outcomes do not match the approved requirements"

        records = evaluation.get("requirements")
        if not isinstance(records, list) or len(records) != len(requirements):
            return "LBE requirement evidence is incomplete"
        by_id = {
            record.get("requirement_id"): record
            for record in records
            if isinstance(record, dict) and isinstance(record.get("requirement_id"), str)
        }
        if len(by_id) != len(requirements) or set(by_id) != set(requirements):
            return "LBE requirement evidence does not match the approved requirements"
        for requirement_id in requirements:
            record = by_id[requirement_id]
            if (
                record.get("status") != "WORKING"
                or record.get("audit_finding") != "PASS"
                or record.get("acceptance_satisfied") is not True
                or record.get("criterion") != acceptance["artifacts"][requirement_id]
                or record.get("source_revision") != acceptance["source_revision"]
                or not isinstance(record.get("evidence"), list)
                or not any(
                    item.get("kind") == "task_contract"
                    and item.get("reference") == approved.get("payload_sha256")
                    for item in record["evidence"]
                    if isinstance(item, dict)
                )
                or not any(
                    item.get("kind") == "execution"
                    and item.get("reference") == execution_id
                    for item in record["evidence"]
                    if isinstance(item, dict)
                )
            ):
                return f"LBE evidence for requirement {requirement_id} is invalid"

        from source.evidence.execution_evidence import task_snapshot

        snapshot = task_snapshot(
            self.config_path,
            self.state_dir,
            Path(acceptance["root"]),
            workspace,
            task_id,
            None,
        )
        if not isinstance(snapshot, dict):
            return "Current independent observation is unavailable"
        snapshot_contract = snapshot.get("contract")
        snapshot_files = snapshot.get("files")
        if (
            not isinstance(snapshot_contract, dict)
            or snapshot_contract.get("event_id") != approved.get("event_id")
            or not isinstance(snapshot_files, dict)
        ):
            reason = snapshot.get("reason")
            return reason if isinstance(reason, str) else "Current independent observation is unavailable"
        for requirement_id in requirements:
            criterion = acceptance["artifacts"][requirement_id]
            if not isinstance(criterion, dict):
                return f"Approved artifact criterion for requirement {requirement_id} is invalid"
            if set(criterion) == {"path", "absent"} and criterion.get("absent") is True:
                expected_hash = "missing"
            elif (
                set(criterion) == {"path", "sha256"}
                and isinstance(criterion.get("sha256"), str)
                and len(criterion["sha256"]) == 64
                and all(character in "0123456789abcdef" for character in criterion["sha256"])
            ):
                expected_hash = criterion["sha256"]
            else:
                return f"Approved artifact criterion for requirement {requirement_id} is invalid"
            observed_hash = snapshot_files.get(requirement_id)
            if observed_hash != expected_hash:
                return f"Current observation does not satisfy requirement {requirement_id}"
            if by_id[requirement_id].get("after") != observed_hash:
                return f"LBE evidence for requirement {requirement_id} is stale"
        return None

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
            if task["status"] != "in_progress":
                return {
                    "ok": False,
                    "status": "NOT WORKING",
                    "error": "task_not_in_progress",
                    "task_id": cleaned,
                }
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
        try:
            task_evidence = json.loads(str(task["evidence_json"] or "{}"))
            task_requirements = json.loads(str(task["requirements_json"] or "[]"))
        except (TypeError, ValueError):
            task_evidence = {}
            task_requirements = ["invalid-contract"]
        if not isinstance(task_evidence, dict) or not isinstance(task_requirements, list):
            return {
                "ok": False,
                "status": "NOT WORKING",
                "error": "invalid_task_contract",
                "reason": "Task contract data is not valid JSON object/list data",
                "task_id": cleaned,
            }
        task_mode = task_evidence.get("task_mode")
        if task_mode in {"execution_tracking", "contract"}:
            execution_tracking = task_mode == "execution_tracking"
        else:
            execution_tracking = (
                not task_requirements
                and not task["owner"]
                and "acceptance" not in task_evidence
            )
        if not execution_tracking and not task_requirements:
            return {
                "ok": False,
                "status": "NOT WORKING",
                "error": "invalid_task_contract",
                "reason": "A contract task must have at least one requirement",
                "task_id": cleaned,
            }
        if not execution_tracking and task_requirements and exec_rows:
            latest_requirements = exec_rows[-1].get("requirement_status")
            if latest_requirements != "WORKING":
                return {
                    "ok": False,
                    "status": "NOT WORKING",
                    "error": "contract_requirements_unverified",
                    "reason": f"Contract requirements are {latest_requirements or 'unverified'}",
                    "task_id": cleaned,
                }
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
        ok_receipt, reason = self._receipt_verified(
            latest,
            allow_deferred_execution_tracking=execution_tracking,
        )
        if not ok_receipt:
            return {
                "ok": False,
                "status": "NOT WORKING",
                "error": "unverified_execution_receipt",
                "reason": reason,
                "task_id": cleaned,
                "execution_id": latest.get("execution_id"),
            }
        if not execution_tracking:
            acceptance_error = self._contract_acceptance_error(
                task_id=cleaned,
                workspace=str(task["workspace"] or ""),
                requirements=task_requirements,
                execution=latest,
            )
            if acceptance_error:
                return {
                    "ok": False,
                    "status": "NOT WORKING",
                    "error": "invalid_task_acceptance_evidence",
                    "reason": acceptance_error,
                    "task_id": cleaned,
                    "execution_id": latest.get("execution_id"),
                }
        now = utc_now()
        execution_ids = [row.get("execution_id") for row in exec_rows if row.get("execution_id")]
        receipt_sha256s = [row.get("receipt_sha256") for row in exec_rows if row.get("receipt_sha256")]
        payload = {
            "task_id": cleaned,
            "workspace": task["workspace"],
            "completion_scope": "execution_tracking" if execution_tracking else "contract",
            "acceptance_status": "NOT_APPLICABLE" if execution_tracking else "WORKING",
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
            "completion_scope": payload["completion_scope"],
            "acceptance_status": payload["acceptance_status"],
            "execution_ids": execution_ids,
            "receipt_sha256s": receipt_sha256s,
            "event": event,
            "publication": publication,
        }
