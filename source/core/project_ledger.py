from __future__ import annotations

import hashlib
from contextlib import contextmanager
import os
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_VAGUE_PLACEHOLDER_VALUES = frozenset({
    "unknown", "n/a", "na", "none", "null", "tbd", "todo", "pending",
    "unverified", "not verified", "partially verified", "partial", "partially working",
    "untested", "incomplete", "needs verification",
    "blocked", "unable", "can't proceed", "cannot proceed",
    "stuck", "failed", "denied", "timeout", "error", "looks fine",
})

_EVIDENCE_EVENT_KINDS = {
    "test": "test.evidence",
    "test.evidence": "test.evidence",
    "integration": "integration.evidence",
    "integration.evidence": "integration.evidence",
    "runtime": "runtime.evidence",
    "runtime.evidence": "runtime.evidence",
    "consumer": "consumer.acceptance",
    "consumer.acceptance": "consumer.acceptance",
}


def _is_vague_placeholder(value: Any) -> bool:
    return isinstance(value, str) and value.strip().lower() in _VAGUE_PLACEHOLDER_VALUES


def _normalize_evidence_kind(kind: Any) -> str | None:
    if not isinstance(kind, str):
        return None
    return _EVIDENCE_EVENT_KINDS.get(kind.strip().lower())


def project_ledger_state_dir(config_path: Path) -> Path:
    """The ledger has one owner; honor BIRDEYE_LOCAL_STATE_ROOT then BIRDEYE_STATE_ROOT."""
    override = os.environ.get("BIRDEYE_LOCAL_STATE_ROOT") or os.environ.get("BIRDEYE_STATE_ROOT")
    if override:
        return Path(override)
    config_dir = config_path.resolve().parent
    root = config_dir.parent if config_dir.name == "config" else config_dir
    return root / "state"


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


_LEDGER_LOCKS: dict[Path, Any] = {}
_LEDGER_LOCKS_GUARD = threading.Lock()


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
        with _LEDGER_LOCKS_GUARD:
            self._lock = _LEDGER_LOCKS.setdefault(self.db_path.resolve(), threading.RLock())
        validated_dir.mkdir(parents=True, exist_ok=True)
        with self._lock, self._connect() as db:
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
            # Add columns in place; legacy receipts retain their unknown scope.
            # Serialize schema inspection and ALTER for concurrent ledger clients.
            db.execute("BEGIN IMMEDIATE")
            existing = {row["name"] for row in db.execute("PRAGMA table_info(publication_receipts)")}
            for column in ("task_id", "publication_scope", "completion_scope",
                           "acceptance_status", "completion_event_id",
                           "latest_execution_id", "latest_receipt_sha256"):
                if column not in existing:
                    db.execute(f"ALTER TABLE publication_receipts ADD COLUMN {column} TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS publication_task_idx ON publication_receipts(task_id, observed_at)")
            db.commit()

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA busy_timeout=5000")
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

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
        if requirements is not None and (
            not isinstance(requirements, list) or any(
                not isinstance(item, str) or not item.strip() for item in requirements
            )
        ):
            return {"ok": False, "error": "invalid_requirements"}
        requirements = list(dict.fromkeys(requirements or []))
        evidence = dict(evidence or {})
        task_mode = (
            "contract"
            if requirements or "acceptance" in evidence or owner or evidence.get("task_mode") == "contract"
            else "execution_tracking"
        )
        with self._lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM tasks WHERE task_id=?",
                (task_id,),
            ).fetchone()
            if existing is not None:
                try:
                    prior_requirements = json.loads(str(existing["requirements_json"] or "[]"))
                    prior_evidence = json.loads(str(existing["evidence_json"] or "{}"))
                    if not isinstance(prior_requirements, list) or not isinstance(prior_evidence, dict):
                        raise ValueError("Invalid prior task contract")
                    # Ordinary record/upsert is not authority to remove requirements.
                    # Keep prior order and append genuinely new IDs only.
                    requirements = list(dict.fromkeys([*prior_requirements, *requirements]))
                    evidence = {**prior_evidence, **evidence}
                    workspace = workspace if workspace is not None else existing["workspace"]
                    owner = owner if owner is not None else existing["owner"]
                    intent = intent if intent is not None else existing["intent"]
                    prior_contract = (
                        bool(existing["owner"])
                        or bool(prior_requirements)
                        or "acceptance" in prior_evidence
                        or prior_evidence.get("task_mode") == "contract"
                    )
                except (TypeError, ValueError, AttributeError):
                    return {"ok": False, "error": "invalid_existing_task_contract", "task_id": task_id}
                if prior_contract:
                    task_mode = "contract"
            evidence["task_mode"] = task_mode
            if existing is not None and (
                title == existing["title"] and workspace == existing["workspace"]
                and owner == existing["owner"] and intent == existing["intent"]
                and requirements == prior_requirements and evidence == prior_evidence
            ):
                prior = db.execute(
                    "SELECT * FROM ledger_events WHERE task_id=? AND kind='task.recorded' ORDER BY rowid DESC LIMIT 1",
                    (task_id,),
                ).fetchone()
                if prior:
                    return {"ok": True, "task_id": task_id, "status": existing["status"],
                            "task_mode": task_mode, "replayed": True,
                            "event": {"event_id": prior["event_id"], "task_id": task_id,
                                      "kind": prior["kind"], "payload": json.loads(prior["payload_json"]),
                                      "payload_sha256": prior["payload_sha256"], "created_at": prior["created_at"]}}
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
                    status=excluded.status,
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
        evidence_obj = dict(evidence or {})
        exec_id = str(evidence_obj.get("execution_id") or "").strip()
        dedupe_reason = str(
            evidence_obj.get("dedupe_key")
            or evidence_obj.get("reason")
            or evidence_obj.get("status")
            or ""
        ).strip()
        owed_id = str(uuid.uuid4())
        now = utc_now()
        evidence_sha = _canonical_sha256(evidence_obj)
        payload = {
            "owed_id": owed_id,
            "task_id": task_id,
            "area": area,
            "description": description,
            "evidence": evidence_obj,
        }
        with self._lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if exec_id:
                existing_open = db.execute(
                    """
                    SELECT o.owed_id, e.payload_json
                    FROM owed_items o
                    LEFT JOIN ledger_events e
                      ON e.task_id = o.task_id AND e.kind = 'owed.opened'
                    WHERE o.task_id=? AND o.area=? AND o.status='open'
                    """,
                    (task_id, area),
                ).fetchall()
                for row in existing_open:
                    existing_oid = str(row["owed_id"])
                    raw_ev = row["payload_json"]
                    if not raw_ev:
                        continue
                    try:
                        ev_payload = json.loads(str(raw_ev))
                    except (TypeError, ValueError):
                        continue
                    if ev_payload.get("owed_id") != existing_oid:
                        continue
                    prior_ev = ev_payload.get("evidence") or {}
                    prior_exec = str(prior_ev.get("execution_id") or "").strip()
                    prior_reason = str(
                        prior_ev.get("dedupe_key")
                        or prior_ev.get("reason")
                        or prior_ev.get("status")
                        or ""
                    ).strip()
                    if prior_exec == exec_id and (not dedupe_reason or prior_reason == dedupe_reason):
                        db.commit()
                        return {"ok": True, "owed_id": existing_oid, "status": "open", "replayed": True}
            db.execute(
                "INSERT INTO owed_items VALUES (?,?,?,?,?,?,?,?)",
                (owed_id, task_id, area, description, "open", evidence_sha, now, None),
            )
            event_id = str(uuid.uuid4())
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (event_id, task_id, "owed.opened", json.dumps(payload, sort_keys=True), evidence_sha, now),
            )
            db.commit()
        self._append_event(
            {"event_id": event_id, "task_id": task_id, "kind": "owed.opened", "payload": payload,
             "payload_sha256": evidence_sha, "created_at": now}
        )
        return {"ok": True, "owed_id": owed_id, "status": "open"}

    def resolve_owed(
        self,
        *,
        owed_id: str,
        evidence: dict[str, Any] | None = None,
        _internal: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(evidence, dict) or not evidence:
            return {
                "ok": False,
                "status": "OPEN",
                "task_status": "in_progress",
                "error": "missing_receipt_evidence",
                "needs": [
                    "non-empty verification evidence",
                    "for execution/contract owed items: execution_id and receipt_sha256 from a passing workspace_run",
                ],
                "reason": "Owed item remains open — needs non-empty verification evidence (and a verified execution receipt for execution/contract obligations).",
                "owed_id": owed_id,
            }
        if not _internal and all(
            v is None or (isinstance(v, str) and (not v.strip() or _is_vague_placeholder(v)))
            for v in evidence.values()
        ):
            return {
                "ok": False,
                "status": "OPEN",
                "task_status": "in_progress",
                "error": "vague_receipt_evidence",
                "needs": [
                    "concrete verification evidence describing what passed (not placeholder words like 'unknown', 'n/a', or 'unverified')",
                ],
                "reason": "Owed item remains open — needs concrete verification evidence instead of placeholder words.",
                "owed_id": owed_id,
            }
        now = utc_now()
        evidence_sha = _canonical_sha256(evidence)
        with self._lock, self._connect() as db:
            row = db.execute("SELECT task_id, area, status FROM owed_items WHERE owed_id=?", (owed_id,)).fetchone()
            if row is None:
                return {"ok": False, "error": "owed item not found"}
            area = str(row["area"] or "").strip().lower()
            if not _internal and area in {"execution-verification", "contract-verification"}:
                cited_exec = str(evidence.get("execution_id") or "").strip()
                cited_sha = str(evidence.get("receipt_sha256") or "").strip()
                if not cited_exec or not cited_sha:
                    return {
                        "ok": False,
                        "status": "OPEN",
                        "task_status": "in_progress",
                        "error": "missing_execution_receipt",
                        "needs": [
                            "evidence.execution_id (from execution_history.execution_id of a passing workspace_run)",
                            "evidence.receipt_sha256 (from execution_history.receipt_sha256 of that run)",
                        ],
                        "reason": f"Owed item remains open — resolving '{area}' needs both evidence.execution_id and evidence.receipt_sha256.",
                        "owed_id": owed_id,
                        "task_id": row["task_id"],
                    }
                matched_payload = None
                for ev_row in db.execute(
                    "SELECT payload_json FROM ledger_events WHERE task_id=? AND kind='execution.recorded' ORDER BY rowid DESC",
                    (row["task_id"],),
                ):
                    try:
                        p = json.loads(ev_row["payload_json"])
                    except (TypeError, ValueError):
                        continue
                    if (
                        str(p.get("execution_id") or "").strip() == cited_exec
                        and str(p.get("receipt_sha256") or "").strip() == cited_sha
                    ):
                        matched_payload = p
                        break
                if matched_payload is None:
                    return {
                        "ok": False,
                        "status": "OPEN",
                        "task_status": "in_progress",
                        "error": "unverified_receipt_evidence",
                        "needs": [
                            f"a passing workspace_run receipt recorded on task {row['task_id']!r} with matching execution_id and receipt_sha256",
                        ],
                        "reason": f"Owed item remains open — needs a recorded passing execution receipt on task {row['task_id']!r} (no match for execution_id={cited_exec!r}).",
                        "owed_id": owed_id,
                        "task_id": row["task_id"],
                    }
                ok_rec, rec_reason = self._receipt_verified(matched_payload)
                if not ok_rec:
                    return {
                        "ok": False,
                        "status": "OPEN",
                        "task_status": "in_progress",
                        "error": "unverified_receipt_evidence",
                        "needs": [
                            "a new passing workspace_run (exit_code=0, not timed out) with an intact on-disk receipt.json",
                        ],
                        "reason": f"Owed item remains open — needs a verified passing receipt ({rec_reason}).",
                        "owed_id": owed_id,
                        "task_id": row["task_id"],
                    }
            db.execute(
                "UPDATE owed_items SET status='resolved', evidence_sha256=?, resolved_at=? WHERE owed_id=?",
                (evidence_sha, now, owed_id),
            )
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (str(uuid.uuid4()), row["task_id"], "owed.resolved", json.dumps(evidence, sort_keys=True),
                 evidence_sha, now),
            )
        self._append_event(
            {"event_id": str(uuid.uuid4()), "task_id": row["task_id"], "kind": "owed.resolved",
             "payload": evidence, "payload_sha256": evidence_sha, "created_at": now}
        )
        return {"ok": True, "owed_id": owed_id, "status": "resolved"}

    def record_evidence(
        self,
        *,
        task_id: str,
        kind: str,
        summary: str,
        execution_id: str,
        receipt_sha256: str,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a typed verification evidence event correlated to a verified execution receipt.

        Supports 'test.evidence', 'integration.evidence', and 'runtime.evidence'
        inside the existing ProjectLedger without introducing a separate receipt engine.
        """
        cleaned_task = str(task_id or "").strip()
        if not cleaned_task:
            return {
                "ok": False,
                "status": "OPEN",
                "error": "task_id is required",
                "needs": ["existing task_id from ledger_record or ledger_status"],
            }
        normalized_kind = _normalize_evidence_kind(kind)
        if not normalized_kind:
            return {
                "ok": False,
                "status": "OPEN",
                "task_status": "in_progress",
                "error": "invalid_evidence_kind",
                "needs": ["evidence_kind set to 'test.evidence', 'integration.evidence', 'runtime.evidence', or 'consumer.acceptance'"],
                "reason": "Task remains open — evidence_kind needs to be one of: test.evidence, integration.evidence, runtime.evidence, consumer.acceptance.",
                "task_id": cleaned_task,
            }
        cleaned_summary = str(summary or "").strip()
        if not cleaned_summary or _is_vague_placeholder(cleaned_summary):
            return {
                "ok": False,
                "status": "OPEN",
                "task_status": "in_progress",
                "error": "vague_receipt_evidence",
                "needs": ["concrete summary describing what was tested or verified (not a placeholder word)"],
                "reason": "Task remains open — typed evidence needs a concrete summary instead of a placeholder word.",
                "task_id": cleaned_task,
            }
        cited_exec = str(execution_id or "").strip()
        cited_sha = str(receipt_sha256 or "").strip()
        if not cited_exec or not cited_sha:
            return {
                "ok": False,
                "status": "OPEN",
                "task_status": "in_progress",
                "error": "missing_execution_receipt",
                "needs": [
                    "evidence.execution_id (from execution_history.execution_id)",
                    "evidence.receipt_sha256 (from execution_history.receipt_sha256)",
                ],
                "reason": f"Task remains open — recording '{normalized_kind}' needs both execution_id and receipt_sha256.",
                "task_id": cleaned_task,
            }
        details_obj = dict(details or {}) if isinstance(details, dict) else {}
        if normalized_kind == "consumer.acceptance":
            consumer_name = str(details_obj.get("consumer") or "").strip()
            if not consumer_name or _is_vague_placeholder(consumer_name):
                return {
                    "ok": False,
                    "status": "OPEN",
                    "task_status": "in_progress",
                    "error": "missing_consumer_identity",
                    "needs": ["evidence.consumer naming the consuming product or independent verifier accepting this delivery"],
                    "reason": "Task remains open — consumer.acceptance needs evidence.consumer identifying who independently verified the delivered artifact.",
                    "task_id": cleaned_task,
                }
        now = utc_now()
        with self._lock, self._connect() as db:
            task = db.execute("SELECT task_id, workspace FROM tasks WHERE task_id=?", (cleaned_task,)).fetchone()
            if task is None:
                return {
                    "ok": False,
                    "status": "OPEN",
                    "error": "task not found",
                    "needs": ["create or look up the task_id via ledger_record or ledger_status first"],
                    "task_id": cleaned_task,
                }
            matched_payload = None
            for ev_row in db.execute(
                "SELECT payload_json FROM ledger_events WHERE task_id=? AND kind='execution.recorded' ORDER BY rowid DESC",
                (cleaned_task,),
            ):
                try:
                    p = json.loads(ev_row["payload_json"])
                except (TypeError, ValueError):
                    continue
                if (
                    str(p.get("execution_id") or "").strip() == cited_exec
                    and str(p.get("receipt_sha256") or "").strip() == cited_sha
                ):
                    matched_payload = p
                    break
            if matched_payload is None:
                return {
                    "ok": False,
                    "status": "OPEN",
                    "task_status": "in_progress",
                    "error": "unverified_receipt_evidence",
                    "needs": [
                        f"a passing workspace_run receipt recorded on task {cleaned_task!r} matching execution_id and receipt_sha256",
                    ],
                    "reason": f"Task remains open — needs a recorded passing execution receipt on task {cleaned_task!r} (no match for execution_id={cited_exec!r}).",
                    "task_id": cleaned_task,
                }
            ok_rec, rec_reason = self._receipt_verified(matched_payload)
            if not ok_rec:
                return {
                    "ok": False,
                    "status": "OPEN",
                    "task_status": "in_progress",
                    "error": "unverified_receipt_evidence",
                    "needs": ["a passing workspace_run receipt (exit_code=0, not timed out) with intact on-disk receipt.json"],
                    "reason": f"Task remains open — needs a verified passing receipt ({rec_reason}).",
                    "task_id": cleaned_task,
                }
            payload = {
                "task_id": cleaned_task,
                "workspace": task["workspace"],
                "kind": normalized_kind,
                "summary": cleaned_summary,
                "execution_id": cited_exec,
                "receipt_sha256": cited_sha,
                "details": details_obj,
            }
            payload_sha = _canonical_sha256(payload)
            event = {
                "event_id": str(uuid.uuid4()),
                "task_id": cleaned_task,
                "kind": normalized_kind,
                "payload": payload,
                "payload_sha256": payload_sha,
                "created_at": now,
            }
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (event["event_id"], cleaned_task, normalized_kind, json.dumps(payload, sort_keys=True), payload_sha, now),
            )
            db.execute("UPDATE tasks SET updated_at=? WHERE task_id=?", (now, cleaned_task))
        self._append_event(event)
        return {
            "ok": True,
            "task_id": cleaned_task,
            "kind": normalized_kind,
            "execution_id": cited_exec,
            "receipt_sha256": cited_sha,
            "event": event,
        }

    @staticmethod
    def approved_task(state_dir: Path, task_id: str, workspace: str, signature: str, *,
                      allow_completed: bool = False) -> dict[str, Any]:
        """Read an already approved task without creating or updating ledger state."""
        from contextlib import closing

        uri = (state_dir / "project_ledger.sqlite3").resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("""
                SELECT t.*, e.payload_json, e.payload_sha256, e.event_id FROM tasks t
                JOIN ledger_events e ON t.task_id=e.task_id AND e.kind='task.recorded'
                WHERE t.task_id=? AND t.workspace=? AND (t.status='in_progress' OR (? AND t.status='completed'))
                ORDER BY e.rowid DESC LIMIT 1
            """, (task_id, workspace, int(allow_completed))).fetchone()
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

    @staticmethod
    def _compact_execution(payload: dict[str, Any], created_at: str) -> dict[str, Any]:
        argv = payload.get("argv") or []
        argv_preview = " ".join(str(part) for part in argv[:6])
        if len(argv_preview) > 140:
            argv_preview = argv_preview[:137] + "..."
        req_eval = payload.get("requirement_evaluation") if isinstance(payload.get("requirement_evaluation"), dict) else {}
        return {
            "execution_id": payload.get("execution_id"),
            "created_at": created_at,
            "workspace": payload.get("workspace"),
            "argv_preview": argv_preview,
            "exit_code": payload.get("exit_code"),
            "timed_out": bool(payload.get("timed_out", False)),
            "overall_evidence": payload.get("overall_evidence"),
            "evaluation_status": payload.get("evaluation_status"),
            "requirement_status": payload.get("requirement_status"),
            "investigative_step": bool(req_eval.get("investigative_step")),
            "receipt_sha256": payload.get("receipt_sha256"),
            "receipt_path": payload.get("receipt_path"),
        }

    @staticmethod
    def _owed_signature(item: dict[str, Any]) -> str:
        desc = str(item.get("description") or "").strip()
        if "failed verification (" in desc and desc.endswith(")"):
            return desc.split("failed verification (", 1)[1][:-1]
        if "did not satisfy Oracle task requirements" in desc:
            return "contract_requirements_unsatisfied"
        if "awaits Oracle requirement verification" in desc:
            return "contract_requirements_unverified"
        return desc[:120]

    def task_continuity_digest(self, task_id: str, *, max_executions: int = 8) -> dict[str, Any]:
        """Derive a read-only, task-aware continuity digest from existing ledger records."""
        cleaned = str(task_id or "").strip()
        if not cleaned:
            return {"ok": False, "error": "task_id is required"}
        with self._lock, self._connect() as db:
            task_row = db.execute("SELECT * FROM tasks WHERE task_id=?", (cleaned,)).fetchone()
            if task_row is None:
                return {"ok": False, "error": "task_not_found", "task_id": cleaned}
            task = dict(task_row)
            owed_rows = [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM owed_items WHERE task_id=? ORDER BY created_at ASC",
                    (cleaned,),
                )
            ]
            event_rows = [
                dict(row)
                for row in db.execute(
                    "SELECT event_id, kind, payload_json, created_at FROM ledger_events "
                    "WHERE task_id=? ORDER BY created_at ASC",
                    (cleaned,),
                )
            ]
        try:
            requirements = json.loads(str(task.get("requirements_json") or "[]"))
            task_evidence = json.loads(str(task.get("evidence_json") or "{}"))
        except (TypeError, ValueError):
            requirements = []
            task_evidence = {}
        if not isinstance(requirements, list):
            requirements = []
        if not isinstance(task_evidence, dict):
            task_evidence = {}

        executions: list[dict[str, Any]] = []
        req_states: dict[str, dict[str, Any]] = {
            str(req): {"requirement_id": str(req), "status": "UNVERIFIED", "verified_by": None}
            for req in requirements
            if isinstance(req, str) and req.strip()
        }
        seen_exec_ids: set[str] = set()
        evidence_receipts: dict[str, list[dict[str, Any]]] = {
            "test.evidence": [],
            "integration.evidence": [],
            "runtime.evidence": [],
            "consumer.acceptance": [],
        }
        for row in event_rows:
            if row["kind"] in evidence_receipts:
                try:
                    ev_p = json.loads(str(row["payload_json"]))
                    if isinstance(ev_p, dict):
                        evidence_receipts[row["kind"]].append({
                            "event_id": row["event_id"],
                            "execution_id": ev_p.get("execution_id"),
                            "receipt_sha256": ev_p.get("receipt_sha256"),
                            "summary": ev_p.get("summary"),
                            "created_at": str(row["created_at"]),
                        })
                except (TypeError, ValueError):
                    pass
                continue
            if row["kind"] != "execution.recorded":
                continue
            try:
                payload = json.loads(str(row["payload_json"]))
            except (TypeError, ValueError):
                continue
            eid = str(payload.get("execution_id") or "")
            if eid and eid in seen_exec_ids:
                continue
            if eid:
                seen_exec_ids.add(eid)
            executions.append(self._compact_execution(payload, str(row["created_at"])))
            req_eval = payload.get("requirement_evaluation")
            if isinstance(req_eval, dict):
                for rec in req_eval.get("requirements") or []:
                    if not isinstance(rec, dict):
                        continue
                    rid = str(rec.get("requirement_id") or "").strip()
                    if not rid:
                        continue
                    # The registered task contract is authoritative. A
                    # caller-supplied or stale requirement ID must not become
                    # a new task obligation merely because it appears in an
                    # execution evaluation.
                    if rid not in req_states:
                        continue
                    if rec.get("acceptance_satisfied") is True and rec.get("status") == "WORKING":
                        req_states[rid]["status"] = "VERIFIED"
                        req_states[rid]["verified_by"] = eid or None
                    elif rec.get("audit_finding") == "FAIL":
                        req_states[rid]["status"] = "FAILED"
                        req_states[rid]["last_reason"] = rec.get("reason")
                    elif req_states[rid]["status"] != "VERIFIED":
                        req_states[rid]["status"] = str(rec.get("status") or "UNVERIFIED")
                        if rec.get("reason"):
                            req_states[rid]["last_reason"] = rec.get("reason")

        open_owed = [item for item in owed_rows if item["status"] == "open"]
        resolved_owed_count = len(owed_rows) - len(open_owed)
        grouped_owed: dict[tuple[str, str], dict[str, Any]] = {}
        for item in open_owed:
            area = str(item.get("area") or "unknown")
            sig = self._owed_signature(item)
            key = (area, sig)
            bucket = grouped_owed.setdefault(
                key,
                {
                    "area": area,
                    "signature": sig,
                    "count": 0,
                    "sample_owed_id": item["owed_id"],
                    "latest_created_at": item["created_at"],
                },
            )
            bucket["count"] += 1
            bucket["latest_created_at"] = item["created_at"]

        last_verified = None
        last_unverified = None
        prior_failures_map: dict[str, dict[str, Any]] = {}
        for ex in executions:
            is_failed = (
                ex["timed_out"]
                or (ex["exit_code"] is not None and ex["exit_code"] != 0)
                or ex["evaluation_status"] == "FAIL"
            )
            is_verified = (
                not is_failed
                and ex["exit_code"] == 0
                and ex["overall_evidence"] == "PROVEN"
            )
            if is_verified:
                last_verified = ex
            else:
                last_unverified = ex
            if is_failed:
                sig = (
                    "timeout" if ex["timed_out"]
                    else f"exit_code={ex['exit_code']}" if ex["exit_code"] not in (0, None)
                    else f"evaluation={ex['evaluation_status']}"
                )
                entry = prior_failures_map.setdefault(
                    sig,
                    {
                        "signature": sig,
                        "count": 0,
                        "latest_execution_id": ex["execution_id"],
                        "latest_at": ex["created_at"],
                        "latest_argv_preview": ex["argv_preview"],
                    },
                )
                entry["count"] += 1
                entry["latest_execution_id"] = ex["execution_id"]
                entry["latest_at"] = ex["created_at"]
                entry["latest_argv_preview"] = ex["argv_preview"]

        if executions and last_verified and executions[-1]["execution_id"] == last_verified["execution_id"]:
            trailing_unverified = None
        else:
            trailing_unverified = executions[-1] if executions else None

        unverified_reqs = [
            rid for rid, state in req_states.items() if state.get("status") != "VERIFIED"
        ]
        with self._lock, self._connect() as db:
            readiness = self._task_publication_state(db, cleaned)
            comp_row = db.execute(
                "SELECT payload_json FROM ledger_events WHERE task_id=? AND kind='task.completed' ORDER BY rowid DESC LIMIT 1",
                (cleaned,),
            ).fetchone()
        completion_summary = None
        if comp_row is not None:
            try:
                comp_payload = json.loads(comp_row["payload_json"])
                if isinstance(comp_payload, dict) and isinstance(comp_payload.get("summary"), str):
                    completion_summary = comp_payload["summary"]
            except (TypeError, ValueError):
                completion_summary = None
        if task["status"] == "completed" and readiness["ready"]:
            lifecycle_state = "completed"
        elif task["status"] == "completed":
            lifecycle_state = "needs_verification_or_recovery"
            unverified_reqs = list(requirements)
        elif open_owed:
            lifecycle_state = "blocked_on_owed_items"
        elif trailing_unverified is not None:
            lifecycle_state = "needs_verification_or_recovery"
        elif executions:
            lifecycle_state = "active_with_verified_progress"
        else:
            lifecycle_state = "registered_no_executions"

        return {
            "ok": True,
            "task": {
                "task_id": task["task_id"],
                "title": task["title"],
                "workspace": task["workspace"],
                "status": task["status"],
                "task_mode": task_evidence.get("task_mode")
                or ("contract" if (requirements or task.get("owner") or "acceptance" in task_evidence) else "execution_tracking"),
                "owner": task["owner"],
                "intent": task["intent"],
                "updated_at": task["updated_at"],
            },
            "lifecycle_state": lifecycle_state,
            "completion_summary": completion_summary,
            "publication": readiness,
            "outcome_accepted": readiness["outcome_accepted"],
            "requirements": list(req_states.values()),
            "unverified_requirements": unverified_reqs,
            "execution_count": len(executions),
            "last_verified_execution": last_verified,
            "last_unverified_execution": trailing_unverified or last_unverified,
            "recent_executions": executions[-max_executions:],
            "open_owed_count": len(open_owed),
            "resolved_owed_count": resolved_owed_count,
            "open_owed_summary": list(grouped_owed.values()),
            "prior_failures": list(prior_failures_map.values()),
            "evidence_receipts": {k: v[-5:] for k, v in evidence_receipts.items()},
            "full_evidence_note": "Full canonical receipts remain stored at receipt_path; call ledger_status(task_id=..., view='full') for raw events.",
        }

    def _task_publication_state(self, db: sqlite3.Connection, task_id: Any) -> dict[str, Any]:
        """One read-only decision for all reporting surfaces; never authorizes execution."""
        cleaned = task_id.strip() if isinstance(task_id, str) else ""
        result = {"publication_scope": "task", "task_id": cleaned or None,
                  "ready": False, "outcome_accepted": False, "open_owed_count": 0,
                  "acceptance_status": "UNVERIFIED", "completion_scope": None,
                  "completion_event_id": None, "latest_execution_id": None,
                  "latest_receipt_sha256": None, "reason": "task_id is required"}
        if not cleaned:
            return result
        task = db.execute("SELECT * FROM tasks WHERE task_id=?", (cleaned,)).fetchone()
        result["open_owed_count"] = db.execute(
            "SELECT count(*) FROM owed_items WHERE task_id=? AND status='open'", (cleaned,)
        ).fetchone()[0]
        if task is None:
            return dict(result, reason="unknown task")
        if result["open_owed_count"]:
            return dict(result, reason="open owed items remain")
        if task["status"] != "completed":
            return dict(result, reason="task completion not verified")
        try:
            rows = {kind: db.execute(
                "SELECT rowid, * FROM ledger_events WHERE task_id=? AND kind=? ORDER BY rowid DESC LIMIT 1",
                (cleaned, kind),
            ).fetchone() for kind in ("task.completed", "execution.recorded", "task.recorded")}
            completion, execution, recorded = (rows[k] for k in ("task.completed", "execution.recorded", "task.recorded"))
            if not all((completion, execution, recorded)):
                return dict(result, reason="missing completion, execution or contract event")
            if max(execution["rowid"], recorded["rowid"]) >= completion["rowid"]:
                return dict(result, reason="task or execution changed after completion")
            def checked(row):
                payload = json.loads(row["payload_json"])
                if not isinstance(payload, dict) or _canonical_sha256(payload) != row["payload_sha256"]:
                    raise ValueError("ledger event hash mismatch")
                return payload
            closed, latest, contract = map(checked, (completion, execution, recorded))
            requirements = json.loads(task["requirements_json"])
            evidence = json.loads(task["evidence_json"])
            current = {key: task[key] for key in ("task_id", "title", "workspace", "owner", "intent")}
            current.update(requirements=requirements, evidence=evidence)
            if contract != current or not isinstance(requirements, list) or not isinstance(evidence, dict):
                return dict(result, reason="current task differs from recorded contract")
            is_contract = bool(requirements or task["owner"] or "acceptance" in evidence or evidence.get("task_mode") == "contract")
            scope = "contract" if is_contract else "execution_tracking"
            expected = "WORKING" if is_contract else "NOT_APPLICABLE"
            if (
                closed.get("task_id") != cleaned or latest.get("task_id") != cleaned
                or closed.get("workspace") != task["workspace"]
                or latest.get("workspace") != task["workspace"]
                or closed.get("completion_scope") != scope
                or closed.get("acceptance_status") != expected
                or closed.get("latest_execution_id") != latest.get("execution_id")
                or closed.get("latest_receipt_sha256") != latest.get("receipt_sha256")
            ):
                return dict(result, reason="completion and execution binding mismatch")
            verified, reason = self._receipt_verified(latest, allow_deferred_execution_tracking=not is_contract)
            if not verified:
                return dict(result, reason=reason or "receipt not verified")
            if is_contract:
                if not requirements or latest.get("requirement_status") != "WORKING":
                    return dict(result, reason="contract requirements unverified")
                error = self._contract_acceptance_error(task_id=cleaned, workspace=str(task["workspace"]),
                            requirements=requirements, execution=latest, allow_completed=True)
                if error:
                    return dict(result, reason=error)
            return dict(result, ready=True, outcome_accepted=is_contract,
                        acceptance_status=expected, completion_scope=scope,
                        completion_event_id=completion["event_id"],
                        latest_execution_id=latest["execution_id"],
                        latest_receipt_sha256=latest["receipt_sha256"],
                        reason="task acceptance recorded and currently verified" if is_contract else
                               "execution tracking closed; outcome acceptance not applicable")
        except (OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error) as exc:
            return dict(result, reason="invalid or unavailable completion evidence: " + type(exc).__name__)

    def status(self, *, task_id: str | None = None, view: str = "full") -> dict[str, Any]:
        view_norm = str(view or "full").strip().lower()
        if view_norm == "summary":
            if task_id is not None:
                digest = self.task_continuity_digest(task_id)
                with self._lock, self._connect() as db:
                    readiness = digest["publication"] if digest.get("ok") else self._task_publication_state(db, task_id)
                    scoped_pub = [dict(row) for row in db.execute(
                        "SELECT * FROM publication_receipts WHERE task_id=? ORDER BY observed_at DESC LIMIT 3",
                        (readiness["task_id"],),
                    )] if readiness["task_id"] else []
                return {
                    "ok": True, "view": "summary", "task_count": int(bool(digest.get("ok"))),
                    "open_owed_count": readiness["open_owed_count"],
                    "tasks": [digest["task"]] if digest.get("ok") else [],
                    "continuity": digest,
                    "publication_receipts": scoped_pub, "publication_ready": readiness["ready"],
                    "publication": readiness, "outcome_accepted": readiness["outcome_accepted"],
                    "publication_scope": "task", "observed_at": utc_now(),
                }
            with self._lock, self._connect() as db:
                raw_tasks = [dict(row) for row in db.execute("SELECT task_id, title, workspace, status, owner, intent, evidence_json, updated_at FROM tasks ORDER BY updated_at DESC")]
                open_owed = [dict(row) for row in db.execute("SELECT owed_id, task_id, area, description, created_at FROM owed_items WHERE status='open' ORDER BY created_at DESC")]
                pub_rows = [dict(row) for row in db.execute("SELECT * FROM publication_receipts ORDER BY observed_at DESC LIMIT 5")]
            tasks: list[dict[str, Any]] = []
            project_tasks: list[dict[str, Any]] = []
            auto_execution_task_count = 0
            status_counts: dict[str, int] = {}
            project_status_counts: dict[str, int] = {}
            for row in raw_tasks:
                ev_raw = row.pop("evidence_json", None)
                try:
                    ev = json.loads(ev_raw) if isinstance(ev_raw, str) and ev_raw else {}
                except Exception:
                    ev = {}
                is_auto_tracking = (
                    isinstance(ev, dict)
                    and ev.get("auto_initiated") is True
                    and ev.get("task_mode") == "execution_tracking"
                    and not row.get("owner")
                )
                tasks.append(row)
                st = str(row.get("status") or "unknown")
                status_counts[st] = status_counts.get(st, 0) + 1
                if is_auto_tracking:
                    auto_execution_task_count += 1
                else:
                    project_tasks.append(row)
                    project_status_counts[st] = project_status_counts.get(st, 0) + 1
            owed_by_task: dict[str, dict[str, Any]] = {}
            for item in open_owed:
                tid = str(item.get("task_id") or "")
                bucket = owed_by_task.setdefault(tid, {"task_id": tid, "open_count": 0, "areas": set()})
                bucket["open_count"] += 1
                bucket["areas"].add(str(item.get("area") or "unknown"))
            owed_summary = [
                {"task_id": b["task_id"], "open_count": b["open_count"], "areas": sorted(b["areas"])}
                for b in sorted(owed_by_task.values(), key=lambda x: x["open_count"], reverse=True)[:25]
            ]
            return {
                "ok": True,
                "view": "summary",
                "task_count": len(tasks),
                "tasks_by_status": status_counts,
                "project_task_count": len(project_tasks),
                "project_tasks_by_status": project_status_counts,
                "auto_execution_task_count": auto_execution_task_count,
                "open_owed_count": len(open_owed),
                "recent_tasks": tasks[:20],
                "recent_project_tasks": project_tasks[:20],
                "open_owed_by_task": owed_summary,
                "publication_receipts": pub_rows,
                "publication_ready": len(open_owed) == 0,
                "publication_scope": "global",
                "outcome_accepted": False,
                "observed_at": utc_now(),
                "full_evidence_note": "Pass task_id for a task continuity digest, or view='full' for raw ledger records.",
            }

        with self._lock, self._connect() as db:
            if task_id is not None:
                readiness = self._task_publication_state(db, task_id)
                task_id = readiness["task_id"] or ""
                tasks = [dict(row) for row in db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,))]
                owed = [dict(row) for row in db.execute("SELECT * FROM owed_items WHERE task_id=? ORDER BY created_at", (task_id,))]
                events = [dict(row) for row in db.execute("SELECT * FROM ledger_events WHERE task_id=? ORDER BY created_at", (task_id,))]
            else:
                tasks = [dict(row) for row in db.execute("SELECT * FROM tasks ORDER BY updated_at DESC")]
                owed = [dict(row) for row in db.execute("SELECT * FROM owed_items ORDER BY created_at DESC")]
                events = [dict(row) for row in db.execute("SELECT * FROM ledger_events ORDER BY created_at DESC LIMIT 100")]
            if task_id is not None:
                publication = [dict(row) for row in db.execute(
                    "SELECT * FROM publication_receipts WHERE task_id=? ORDER BY observed_at DESC", (task_id,))]
            else:
                publication = [dict(row) for row in db.execute("SELECT * FROM publication_receipts ORDER BY observed_at DESC")]
                readiness = None
        open_items = [item for item in owed if item["status"] == "open"]
        return {
            "ok": True,
            "task_count": len(tasks),
            "open_owed_count": len(open_items),
            "tasks": tasks,
            "owed_items": owed,
            "events": events,
            "publication_receipts": publication,
            "publication_ready": readiness["ready"] if readiness is not None else len(open_items) == 0,
            "publication_scope": "task" if readiness is not None else "global",
            "publication": readiness,
            "outcome_accepted": bool(readiness and readiness["outcome_accepted"]),
            "observed_at": utc_now(),
        }

    def publication_gate(self, *, target: str, evidence: dict[str, Any] | None = None) -> dict[str, Any]:
        evidence = evidence or {}
        evidence_sha = _canonical_sha256(evidence)
        target_norm = str(target or "").strip().lower()
        with self._lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if "task_id" in evidence:
                decision = self._task_publication_state(db, evidence["task_id"])
            else:
                ids = [row["task_id"] for row in db.execute(
                    "SELECT task_id FROM tasks WHERE lower(trim(coalesce(workspace,'')))=?", (target_norm,))]
                scope = "workspace" if ids else "global"
                if ids:
                    open_count = db.execute(
                        "SELECT count(*) FROM owed_items o JOIN tasks t ON o.task_id=t.task_id "
                        "WHERE o.status='open' AND lower(trim(coalesce(t.workspace,'')))=? "
                        "AND NOT (coalesce(json_extract(t.evidence_json, '$.auto_initiated'), 0)=1 "
                        "AND coalesce(json_extract(t.evidence_json, '$.task_mode'), '')='execution_tracking')",
                        (target_norm,),
                    ).fetchone()[0]
                    failed = db.execute(
                        "SELECT 1 FROM publication_receipts WHERE status='failed' AND "
                        "lower(trim(target))=? AND coalesce(publication_scope,'legacy')!='task' LIMIT 1",
                        (target_norm,),
                    ).fetchone()
                else:
                    open_count = db.execute(
                        "SELECT count(*) FROM owed_items o LEFT JOIN tasks t ON o.task_id=t.task_id "
                        "WHERE o.status='open' "
                        "AND NOT (coalesce(json_extract(t.evidence_json, '$.auto_initiated'), 0)=1 "
                        "AND coalesce(json_extract(t.evidence_json, '$.task_mode'), '')='execution_tracking')"
                    ).fetchone()[0]
                    failed = db.execute(
                        "SELECT 1 FROM publication_receipts WHERE status='failed' AND "
                        "coalesce(publication_scope,'legacy')!='task' LIMIT 1"
                    ).fetchone()
                ready = not open_count and not failed
                decision = {"publication_scope": scope, "task_id": None, "acceptance_status": None,
                            "completion_scope": None, "completion_event_id": None,
                            "latest_execution_id": None, "latest_receipt_sha256": None,
                            "outcome_accepted": False, "open_owed_count": open_count,
                            "ready": ready, "reason": "all owed items resolved" if ready else (
                                "open owed items remain" if open_count else "prior publication failure remains")}
            receipt_id, observed_at = str(uuid.uuid4()), utc_now()
            status = "ready" if decision["ready"] else "blocked"
            db.execute(
                """INSERT INTO publication_receipts
                   (publication_id,target,status,evidence_sha256,reason,observed_at,task_id,
                    publication_scope,completion_scope,acceptance_status,completion_event_id,
                    latest_execution_id,latest_receipt_sha256) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (receipt_id, target, status, evidence_sha, decision["reason"], observed_at,
                 *(decision[k] for k in ("task_id","publication_scope","completion_scope",
                     "acceptance_status","completion_event_id","latest_execution_id","latest_receipt_sha256"))),
            )
        return {"ok": True, "target": target, **decision, "status": status,
                "publication_id": receipt_id, "evidence_sha256": evidence_sha, "observed_at": observed_at}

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
                # Workspace identity is not task identity. Never attach an unrelated
                # operation to a prior objective without an explicit task ID.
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

    @staticmethod
    def _satisfied_requirement_ids(
        requirement_evaluation: dict[str, Any] | None,
        *,
        task_id: str,
        execution_id: str,
    ) -> set[str]:
        """Return only requirement IDs proven by this exact task/execution evaluation."""
        if not isinstance(requirement_evaluation, dict):
            return set()
        evaluation = requirement_evaluation
        if (
            evaluation.get("scope") != "task_acceptance"
            or evaluation.get("task_id") != task_id
            or evaluation.get("execution_id") != execution_id
            or evaluation.get("status") not in {"WORKING", "UNVERIFIED", "NOT WORKING"}
        ):
            return set()
        gate = evaluation.get("completion_gate")
        if (
            not isinstance(gate, dict)
            or not isinstance(gate.get("satisfied_requirement_ids"), list)
        ):
            return set()
        gate_ids = {
            str(value).strip()
            for value in gate["satisfied_requirement_ids"]
            if isinstance(value, str) and value.strip()
        }
        records = evaluation.get("requirements")
        if not isinstance(records, list):
            return set()
        satisfied = {
            str(record.get("requirement_id")).strip()
            for record in records
            if isinstance(record, dict)
            and isinstance(record.get("requirement_id"), str)
            and record.get("status") == "WORKING"
            and record.get("acceptance_satisfied") is True
        }
        return satisfied & gate_ids

    @staticmethod
    def _evaluated_requirement_ids(requirement_evaluation: dict[str, Any] | None) -> set[str]:
        """Extract requirement identities associated with one recorded execution."""
        if not isinstance(requirement_evaluation, dict):
            return set()
        result: set[str] = set()
        records = requirement_evaluation.get("requirements")
        if isinstance(records, list):
            for record in records:
                if isinstance(record, dict):
                    value = record.get("requirement_id")
                    if isinstance(value, str) and value.strip():
                        result.add(value.strip())
        gate = requirement_evaluation.get("completion_gate")
        if isinstance(gate, dict):
            for key in ("satisfied_requirement_ids", "missing_requirement_ids", "failed_requirement_ids"):
                values = gate.get(key)
                if isinstance(values, list):
                    result.update(value.strip() for value in values if isinstance(value, str) and value.strip())
        return result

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
        cleaned_task_id = str(task_id or "").strip()
        bound_task_id = cleaned_task_id or f"job-{execution_id}"
        task_event = None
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
        event = {
            "event_id": str(uuid.uuid4()),
            "task_id": bound_task_id,
            "kind": "execution.recorded",
            "payload": payload,
            "payload_sha256": payload_sha,
            "created_at": now,
        }
        with self._lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            replay_rows = db.execute(
                "SELECT event_id, task_id, payload_json FROM ledger_events WHERE kind='execution.recorded' AND (task_id=? OR payload_json LIKE ?)",
                (bound_task_id, f'%"{execution_id}"%'),
            ).fetchall()
            for replay_row in replay_rows:
                try:
                    replay_payload = json.loads(str(replay_row["payload_json"]))
                except (TypeError, ValueError):
                    continue
                same_execution = (
                    bool(execution_id) and replay_payload.get("execution_id") == execution_id
                )
                same_receipt = (
                    bool(receipt_sha256)
                    and replay_payload.get("receipt_sha256") == receipt_sha256
                    and replay_payload.get("task_id") == bound_task_id
                )
                if same_execution or same_receipt:
                    if replay_payload != payload:
                        db.rollback()
                        return {
                            "ok": False,
                            "error": "EXECUTION_ID_COLLISION",
                            "task_id": bound_task_id,
                            "execution_id": execution_id,
                        }
                    db.commit()
                    return {
                        "ok": True,
                        "task_id": str(replay_row["task_id"] or bound_task_id),
                        "execution_id": execution_id,
                        "event_id": str(replay_row["event_id"]),
                        "replayed": True,
                    }
            task_row = db.execute(
                "SELECT status, evidence_json, requirements_json, owner FROM tasks WHERE task_id=?",
                (bound_task_id,),
            ).fetchone()
            if task_row is None:
                # Create tracking state only after collision validation, in the
                # same write transaction as the execution identity.
                task_title = (title or f"Execution in {workspace}: {' '.join(argv_list[:4])}")[:240]
                task_intent = intent or "governed-execution"
                tracking_evidence = {"auto_initiated": not bool(cleaned_task_id), "task_mode": "execution_tracking"}
                task_payload = {
                    "task_id": bound_task_id, "title": task_title, "workspace": workspace,
                    "owner": None, "intent": task_intent, "requirements": [],
                    "evidence": tracking_evidence,
                }
                task_event = {
                    "event_id": str(uuid.uuid4()), "task_id": bound_task_id,
                    "kind": "task.recorded", "payload": task_payload,
                    "payload_sha256": _canonical_sha256(task_payload), "created_at": now,
                }
                db.execute(
                    "INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (bound_task_id, task_title, workspace, "in_progress", None, task_intent,
                     "[]", json.dumps(tracking_evidence, sort_keys=True), now, now),
                )
                db.execute(
                    "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                    (task_event["event_id"], bound_task_id, task_event["kind"],
                     json.dumps(task_payload, sort_keys=True), task_event["payload_sha256"], now),
                )
                task_row = db.execute(
                    "SELECT status, evidence_json, requirements_json, owner FROM tasks WHERE task_id=?",
                    (bound_task_id,),
                ).fetchone()
            prev_status = str(task_row["status"]) if task_row is not None else "in_progress"
            try:
                task_evidence = json.loads(str(task_row["evidence_json"] or "{}")) if task_row is not None else {}
                task_requirements = json.loads(str(task_row["requirements_json"] or "[]")) if task_row is not None else []
            except (TypeError, ValueError):
                task_evidence = {}
                task_requirements = []
            is_contract_task = bool(
                task_requirements
                or (task_row is not None and task_row["owner"])
                or "acceptance" in task_evidence
                or task_evidence.get("task_mode") == "contract"
            )
            is_auto_tracking = (
                bool(task_evidence.get("auto_initiated"))
                and task_evidence.get("task_mode") == "execution_tracking"
            )
            if prev_status != "completed":
                db.execute("UPDATE tasks SET status='in_progress', updated_at=? WHERE task_id=?", (now, bound_task_id))
            else:
                db.execute("UPDATE tasks SET updated_at=? WHERE task_id=?", (now, bound_task_id))
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (event["event_id"], bound_task_id, event["kind"], json.dumps(payload, sort_keys=True), payload_sha, now),
            )
            db.commit()
        if task_event is not None:
            self._append_event(task_event)
        self._append_event(event)

        investigative_step = isinstance(requirement_evaluation, dict) and requirement_evaluation.get("investigative_step") is True
        effective_req_status = None if requirement_status == "NOT_APPLICABLE" else requirement_status
        failed_execution = (
            bool(timed_out)
            or (exit_code is not None and exit_code != 0)
            or evaluation_status == "FAIL"
        )
        verified_execution = (
            not timed_out
            and exit_code == 0
            and overall_evidence in {"PROVEN", "REVIEW"}
            and effective_req_status in (None, "WORKING")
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
        elif effective_req_status in {"NOT WORKING", "UNVERIFIED"} and not investigative_step:
            records = (
                requirement_evaluation.get("requirements")
                if isinstance(requirement_evaluation, dict)
                else None
            )
            associated = []
            if isinstance(records, list):
                for record in records:
                    if not isinstance(record, dict):
                        continue
                    requirement_id = record.get("requirement_id")
                    if not isinstance(requirement_id, str) or not requirement_id.strip():
                        continue
                    if record.get("status") == "WORKING" and record.get("acceptance_satisfied") is True:
                        continue
                    associated.append((requirement_id.strip(), record.get("status") or effective_req_status))
            if associated:
                for requirement_id, status in associated:
                    self.owe(
                        task_id=bound_task_id,
                        area="contract-verification",
                        description=(
                            f"Execution {execution_id} awaits verification for requirement {requirement_id}"
                        ),
                        evidence={
                            "execution_id": execution_id,
                            "receipt_sha256": receipt_sha256,
                            "requirement_id": requirement_id,
                            "dedupe_key": f"{status}:{requirement_id}",
                            "status": status,
                            "requirement_evaluation": requirement_evaluation,
                        },
                    )
            else:
                self.owe(
                    task_id=bound_task_id,
                    area="contract-verification",
                    description=f"Execution {execution_id} did not satisfy Oracle task requirements",
                    evidence={
                        "execution_id": execution_id,
                        "receipt_sha256": receipt_sha256,
                        "status": effective_req_status,
                        "requirement_evaluation": requirement_evaluation,
                    },
                )
        successful_execution = (
            not failed_execution
            and exit_code == 0
            and overall_evidence in {"PROVEN", "REVIEW"}
        )
        satisfied_ids = self._satisfied_requirement_ids(
            requirement_evaluation,
            task_id=bound_task_id,
            execution_id=execution_id,
        ) if effective_req_status in {"WORKING", "UNVERIFIED", "NOT WORKING"} else set()
        if successful_execution and not is_contract_task:
            # Tracking is not an acceptance contract. Only a verified rerun
            # of the same command on the same target establishes recovery
            # automatically; unrelated diagnostics or edits do not.
            with self._lock, self._connect() as db:
                rows = db.execute(
                    """
                    SELECT o.owed_id, opened.payload_json AS opened_payload,
                           prior.payload_json AS execution_payload
                    FROM owed_items o
                    JOIN ledger_events opened ON opened.task_id=o.task_id
                        AND opened.kind='owed.opened'
                        AND json_extract(opened.payload_json, '$.owed_id')=o.owed_id
                    JOIN ledger_events prior ON prior.task_id=o.task_id
                        AND prior.kind='execution.recorded'
                        AND json_extract(prior.payload_json, '$.execution_id')
                            =json_extract(opened.payload_json, '$.evidence.execution_id')
                    WHERE o.task_id=? AND o.area='execution-verification' AND o.status='open'
                    """, (bound_task_id,),
                ).fetchall()
            receipt_valid, _ = self._receipt_verified(
                payload, allow_deferred_execution_tracking=True
            )
            if evaluation_status == "PASS" and receipt_valid:
                for row in rows:
                    prior = json.loads(row["execution_payload"])
                    if prior.get("workspace") != workspace or prior.get("argv") != argv_list:
                        continue
                    self.resolve_owed(
                        owed_id=row["owed_id"],
                        evidence={
                            "resolved_by_execution_id": execution_id,
                            "receipt_sha256": receipt_sha256,
                            "task_mode": "execution_tracking",
                            "matched_failed_execution_id": prior["execution_id"],
                        },
                        _internal=True,
                    )

        elif successful_execution and satisfied_ids:
            # Contract tasks must not treat an unrelated success as repair.
            # Resolve only an obligation whose original execution explicitly
            # concerned requirements all proven by this exact task/execution
            # evaluation. Unbound failures remain outstanding.
            with self._lock, self._connect() as db:
                open_execution_owed = [
                    dict(row)
                    for row in db.execute(
                        """
                        SELECT owed_id FROM owed_items
                        WHERE task_id=? AND area='execution-verification' AND status='open'
                        """,
                        (bound_task_id,),
                    )
                ]
                opened_events = {}
                for event_row in db.execute(
                    """
                    SELECT payload_json FROM ledger_events
                    WHERE task_id=? AND kind='owed.opened'
                    """,
                    (bound_task_id,),
                ):
                    try:
                        opened = json.loads(event_row["payload_json"])
                    except (TypeError, ValueError):
                        continue
                    if isinstance(opened, dict) and opened.get("owed_id"):
                        opened_events[str(opened["owed_id"])] = opened
            for owed in open_execution_owed:
                owed_id = str(owed["owed_id"])
                opened = opened_events.get(owed_id) or {}
                evidence = opened.get("evidence") or {}
                prior_ids = self._evaluated_requirement_ids(evidence.get("requirement_evaluation"))
                if prior_ids and prior_ids.issubset(satisfied_ids):
                    self.resolve_owed(
                        owed_id=owed_id,
                        evidence={
                            "resolved_by_execution_id": execution_id,
                            "receipt_sha256": receipt_sha256,
                            "verified_requirement_ids": sorted(prior_ids),
                        },
                        _internal=True,
                    )

        if successful_execution and satisfied_ids:
                with self._lock, self._connect() as db:
                    open_contract_owed = list(db.execute(
                        """
                        SELECT owed_id FROM owed_items
                        WHERE task_id=? AND area='contract-verification' AND status='open'
                        """,
                        (bound_task_id,),
                    ))
                    opened_events = {}
                    for event_row in db.execute(
                        """
                        SELECT payload_json FROM ledger_events
                        WHERE task_id=? AND kind='owed.opened'
                        """,
                        (bound_task_id,),
                    ):
                        try:
                            opened = json.loads(event_row["payload_json"])
                        except (TypeError, ValueError):
                            continue
                        if isinstance(opened, dict) and opened.get("owed_id"):
                            opened_events[str(opened["owed_id"])] = opened
                for owed in open_contract_owed:
                    owed_id = str(owed["owed_id"])
                    opened = opened_events.get(owed_id) or {}
                    evidence = opened.get("evidence") or {}
                    requirement_id = evidence.get("requirement_id")
                    if isinstance(requirement_id, str) and requirement_id in satisfied_ids:
                        self.resolve_owed(
                            owed_id=owed_id,
                            evidence={
                                "resolved_by_execution_id": execution_id,
                                "receipt_sha256": receipt_sha256,
                                "verified_requirement_id": requirement_id,
                            },
                            _internal=True,
                        )
        if (
            is_auto_tracking
            and prev_status != "completed"
            and not failed_execution
            and overall_evidence in {"PROVEN", "REVIEW", None}
            and effective_req_status in (None, "WORKING")
        ):
            completed_event: dict[str, Any] | None = None
            with self._lock, self._connect() as db:
                open_owed = db.execute(
                    "SELECT COUNT(*) AS c FROM owed_items WHERE task_id=? AND status!='resolved'",
                    (bound_task_id,),
                ).fetchone()["c"]
                if open_owed == 0:
                    done_at = utc_now()
                    comp_payload = {
                        "task_id": bound_task_id,
                        "workspace": workspace,
                        "completion_scope": "execution_tracking",
                        "acceptance_status": "NOT_APPLICABLE",
                        "summary": None,
                        "auto_completed": True,
                        "execution_ids": [execution_id],
                        "receipt_sha256s": [receipt_sha256] if receipt_sha256 else [],
                        "latest_execution_id": execution_id,
                        "latest_receipt_sha256": receipt_sha256,
                        "evidence": {},
                    }
                    comp_sha = _canonical_sha256(comp_payload)
                    completed_event = {
                        "event_id": str(uuid.uuid4()),
                        "task_id": bound_task_id,
                        "kind": "task.completed",
                        "payload": comp_payload,
                        "payload_sha256": comp_sha,
                        "created_at": done_at,
                    }
                    db.execute("UPDATE tasks SET status='completed', updated_at=? WHERE task_id=?", (done_at, bound_task_id))
                    db.execute(
                        "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                        (
                            completed_event["event_id"],
                            bound_task_id,
                            completed_event["kind"],
                            json.dumps(comp_payload, sort_keys=True),
                            comp_sha,
                            done_at,
                        ),
                    )
                    db.commit()
            if completed_event is not None:
                self._append_event(completed_event)
        return {"ok": True, "task_id": bound_task_id, "execution_id": execution_id, "event_id": event["event_id"]}

    @staticmethod
    def _receipt_verified(
        payload: dict[str, Any], *, allow_deferred_execution_tracking: bool = False
    ) -> tuple[bool, str | None]:
        if payload.get("timed_out"):
            return False, "execution timed out"
        if payload.get("evaluation_status") == "FAIL":
            return False, "execution evaluation failed"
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
            is_not_applicable_tracking = (
                allow_deferred_execution_tracking
                and req_status == "NOT_APPLICABLE"
                and deferred.get("contract_applicable") is False
                and not deferred.get("requirements")
            )
            is_execution_only_defer = (
                allow_deferred_execution_tracking
                and req_status in {"NOT WORKING", "UNVERIFIED"}
                and deferred.get("reason")
                == "Execution client defers ledger contract verification to Oracle"
                and not deferred.get("requirements")
                and saved.get("execution_id") == payload.get("execution_id")
                and saved.get("task_id") == payload.get("task_id")
            )
            if not (is_execution_only_defer or is_not_applicable_tracking):
                return False, f"requirement_status is {req_status}"
        return True, None

    def _contract_acceptance_error(
        self,
        *,
        task_id: str,
        workspace: str,
        requirements: list[str],
        execution: dict[str, Any],
        allow_completed: bool = False,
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
            approved = self.approved_task(self.state_dir, task_id, workspace, signature, allow_completed=allow_completed)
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
            allow_completed=allow_completed,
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
            event_rows = list(db.execute(
                "SELECT event_id, payload_json, payload_sha256 FROM ledger_events "
                "WHERE task_id=? AND kind='execution.recorded' ORDER BY rowid ASC", (cleaned,)))
            try:
                exec_rows = [json.loads(row["payload_json"]) for row in event_rows]
                if any(_canonical_sha256(payload) != row["payload_sha256"]
                       for row, payload in zip(event_rows, exec_rows)):
                    raise ValueError("Execution event hash mismatch")
            except (TypeError, ValueError):
                return {"ok": False, "status": "NOT WORKING", "error": "invalid_execution_event", "task_id": cleaned}
            current_record = db.execute(
                "SELECT event_id FROM ledger_events WHERE task_id=? AND kind='task.recorded' ORDER BY rowid DESC LIMIT 1",
                (cleaned,)).fetchone()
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
                "task_status": "in_progress",
                "error": "open_owed_items_remain",
                "needs": [
                    f"resolve {len(open_owed)} open owed item(s) with verified evidence via ledger_owed(action='resolve')",
                ],
                "reason": f"Task remains open — {len(open_owed)} open owed item(s) still need verified resolution.",
                "task_id": cleaned,
                "open_owed_count": len(open_owed),
                "owed_items": open_owed,
            }
        if not exec_rows:
            return {
                "ok": False,
                "status": "NOT WORKING",
                "task_status": "in_progress",
                "error": "missing_execution_receipt",
                "needs": ["at least one passing workspace_run execution bound to this task_id"],
                "reason": "Task remains open — needs at least one verified execution receipt bound to this task.",
                "task_id": cleaned,
            }
        if summary is not None and _is_vague_placeholder(summary):
            return {
                "ok": False,
                "status": "OPEN",
                "task_status": "in_progress",
                "error": "vague_completion_summary",
                "needs": ["concrete completion summary describing what was completed and verified (not a placeholder word)"],
                "reason": "Task remains open — needs a concrete completion summary instead of a placeholder word.",
                "task_id": cleaned,
            }
        latest = exec_rows[-1]
        if latest.get("task_id") != cleaned or latest.get("workspace") != task["workspace"]:
            return {"ok": False, "status": "NOT WORKING", "error": "receipt_task_scope_mismatch", "task_id": cleaned}
        if isinstance(evidence, dict):
            cited_exec = str(evidence.get("execution_id") or "").strip()
            cited_sha = str(evidence.get("receipt_sha256") or "").strip()
            if cited_exec and cited_exec != str(latest.get("execution_id") or "").strip():
                return {
                    "ok": False,
                    "status": "OPEN",
                    "task_status": "in_progress",
                    "error": "cited_receipt_mismatch",
                    "needs": [f"matching latest verified execution_id ({latest.get('execution_id')!r}) and receipt_sha256"],
                    "reason": f"Task remains open — cited execution_id {cited_exec!r} does not match latest verified receipt {latest.get('execution_id')!r}.",
                    "task_id": cleaned,
                }
            if cited_sha and cited_sha != str(latest.get("receipt_sha256") or "").strip():
                return {
                    "ok": False,
                    "status": "OPEN",
                    "task_status": "in_progress",
                    "error": "cited_receipt_mismatch",
                    "needs": [f"matching latest verified receipt_sha256 for {latest.get('execution_id')!r}"],
                    "reason": "Task remains open — cited receipt_sha256 does not match latest verified receipt.",
                    "task_id": cleaned,
                }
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
        required_consumer = str(task_evidence.get("required_consumer") or "").strip()
        needs_consumer = bool(required_consumer or task_evidence.get("consumer_acceptance_required") is True)
        if needs_consumer:
            with self._lock, self._connect() as db:
                consumer_rows = list(
                    db.execute(
                        "SELECT payload_json FROM ledger_events WHERE task_id=? AND kind='consumer.acceptance' ORDER BY rowid DESC",
                        (cleaned,),
                    )
                )
            matched_consumer = False
            for crow in consumer_rows:
                try:
                    cp = json.loads(crow["payload_json"])
                except (TypeError, ValueError):
                    continue
                if (
                    str(cp.get("execution_id") or "").strip() == str(latest.get("execution_id") or "").strip()
                    and str(cp.get("receipt_sha256") or "").strip() == str(latest.get("receipt_sha256") or "").strip()
                ):
                    c_name = str((cp.get("details") or {}).get("consumer") or "").strip()
                    if not required_consumer or c_name.lower() == required_consumer.lower():
                        matched_consumer = True
                        break
            if not matched_consumer:
                who = required_consumer or "an independent consumer/verifier"
                return {
                    "ok": False,
                    "status": "OPEN",
                    "task_status": "in_progress",
                    "error": "missing_consumer_acceptance",
                    "needs": [
                        f"record consumer.acceptance from {who} via ledger_record(task_id={cleaned!r}, evidence_kind='consumer.acceptance', summary=..., evidence={{'consumer': {required_consumer or 'verifier'!r}, 'execution_id': {latest.get('execution_id')!r}, 'receipt_sha256': {latest.get('receipt_sha256')!r}}})"
                    ],
                    "reason": f"Task remains open — producer execution is verified, but bidirectional consumer.acceptance from {who} is still needed.",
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
        pub_target = str(target or task["workspace"] or cleaned)
        pub_evidence = {
            "task_id": cleaned,
            "completion_event_id": event["event_id"],
            "completion_sha256": payload_sha,
            "latest_execution_id": latest.get("execution_id"),
            "latest_receipt_sha256": latest.get("receipt_sha256"),
        }
        pub_evidence_sha = _canonical_sha256(pub_evidence)
        with self._lock, self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current_task = db.execute("SELECT * FROM tasks WHERE task_id=?", (cleaned,)).fetchone()
            latest_event = db.execute(
                "SELECT event_id FROM ledger_events WHERE task_id=? AND kind='execution.recorded' ORDER BY rowid DESC LIMIT 1",
                (cleaned,)).fetchone()
            latest_record = db.execute(
                "SELECT event_id FROM ledger_events WHERE task_id=? AND kind='task.recorded' ORDER BY rowid DESC LIMIT 1",
                (cleaned,)).fetchone()
            if (current_task is None or dict(current_task) != dict(task) or not latest_event
                or latest_event["event_id"] != event_rows[-1]["event_id"]
                or not current_record or not latest_record or latest_record["event_id"] != current_record["event_id"]
                or db.execute("SELECT 1 FROM owed_items WHERE task_id=? AND status='open' LIMIT 1", (cleaned,)).fetchone()):
                db.rollback()
                return {"ok": False, "status": "UNVERIFIED", "error": "task_changed_during_completion", "task_id": cleaned}
            db.execute("UPDATE tasks SET status='completed', updated_at=? WHERE task_id=?", (now, cleaned))
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (event["event_id"], cleaned, event["kind"], json.dumps(payload, sort_keys=True), payload_sha, now),
            )
            decision = self._task_publication_state(db, cleaned)
            receipt_id, observed_at = str(uuid.uuid4()), utc_now()
            pub_status = "ready" if decision["ready"] else "blocked"
            publication = {
                "ok": True,
                "target": pub_target,
                **decision,
                "status": pub_status,
                "publication_id": receipt_id,
                "evidence_sha256": pub_evidence_sha,
                "observed_at": observed_at,
            }
            if not decision["ready"]:
                db.rollback()
                return {"ok": False, "task_id": cleaned, "status": "UNVERIFIED",
                        "acceptance_status": "UNVERIFIED", "error": "completion_evidence_changed",
                        "event": event, "publication": publication}
            db.execute(
                """INSERT INTO publication_receipts
                   (publication_id,target,status,evidence_sha256,reason,observed_at,task_id,
                    publication_scope,completion_scope,acceptance_status,completion_event_id,
                    latest_execution_id,latest_receipt_sha256) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (receipt_id, pub_target, pub_status, pub_evidence_sha, decision["reason"], observed_at,
                 *(decision[k] for k in ("task_id","publication_scope","completion_scope",
                     "acceptance_status","completion_event_id","latest_execution_id","latest_receipt_sha256"))),
            )
        self._append_event(event)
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

    def block_task(
        self,
        *,
        task_id: str,
        quoted_reason: str,
        needed_from_owner: str,
    ) -> dict[str, Any]:
        """Mark a task blocked only when earned by multi-route Command Runner receipts (LET-74).

        Requires:
        - Actual runner receipts (execution_id, launch timestamp, exact argv, exit_code/error)
        - At least 2 distinct routes tried (distinct workspace + argv pairs)
        - A specific quoted_reason grounded in observed receipt output/error (no vague escape words)
        - An explicit needed_from_owner statement (LBE decides what requires owner approval)
        If unmet, the task remains in_progress.
        """
        cleaned = str(task_id or "").strip()
        q_reason = str(quoted_reason or "").strip()
        needed = str(needed_from_owner or "").strip()
        if not cleaned:
            return {"ok": False, "status": "FAILED", "error": "task_id is required"}
        if not q_reason or _is_vague_placeholder(q_reason) or len(q_reason) < 8:
            return {
                "ok": False,
                "status": "DENIED",
                "task_id": cleaned,
                "task_status": "in_progress",
                "error": "vague_blocked_reason",
                "reason": "Blocked claim rejected: quote the exact observed error or LBE reason from runner receipts instead of vague escape words.",
            }
        if not needed or _is_vague_placeholder(needed) or len(needed) < 6:
            return {
                "ok": False,
                "status": "DENIED",
                "task_id": cleaned,
                "task_status": "in_progress",
                "error": "missing_owner_requirement",
                "reason": "Blocked claim rejected: state specifically what action or approval is needed from the owner.",
            }

        with self._lock, self._connect() as db:
            task = db.execute("SELECT * FROM tasks WHERE task_id=?", (cleaned,)).fetchone()
            if task is None:
                return {"ok": False, "status": "FAILED", "error": "task not found", "task_id": cleaned}
            if task["status"] != "in_progress":
                return {
                    "ok": False,
                    "status": "FAILED",
                    "error": "task_not_in_progress",
                    "task_id": cleaned,
                    "task_status": task["status"],
                }
            event_rows = list(
                db.execute(
                    "SELECT event_id, payload_json, payload_sha256, created_at FROM ledger_events "
                    "WHERE task_id=? AND kind='execution.recorded' ORDER BY rowid ASC",
                    (cleaned,),
                )
            )
            receipts: list[dict[str, Any]] = []
            distinct_routes: set[tuple[str, tuple[str, ...]]] = set()
            observed_corpus: list[str] = []
            for row in event_rows:
                try:
                    ev_payload = json.loads(row["payload_json"])
                    if _canonical_sha256(ev_payload) != row["payload_sha256"]:
                        return {"ok": False, "status": "NOT WORKING", "error": "invalid_execution_event", "task_id": cleaned}
                except (TypeError, ValueError):
                    return {"ok": False, "status": "NOT WORKING", "error": "invalid_execution_event", "task_id": cleaned}

                exec_id = str(ev_payload.get("execution_id") or "").strip()
                argv = ev_payload.get("argv")
                ws = str(ev_payload.get("workspace") or "").strip()
                launched_at = str(ev_payload.get("started_at") or ev_payload.get("completed_at") or row["created_at"] or "").strip()
                exit_code = ev_payload.get("exit_code")
                if not exec_id or not isinstance(argv, list) or not argv or not launched_at:
                    continue
                route_key = (ws, tuple(str(a) for a in argv))
                distinct_routes.add(route_key)
                err_bits = [
                    str(ev_payload.get(k) or "")
                    for k in ("stderr", "error", "message", "reason", "classification", "stdout", "evaluation_status")
                ]
                auth = ev_payload.get("authority")
                if isinstance(auth, dict):
                    err_bits.append(str(auth.get("reason") or ""))
                req_eval = ev_payload.get("requirement_evaluation")
                if isinstance(req_eval, dict):
                    err_bits.append(str(req_eval.get("reason") or ""))
                rpath = ev_payload.get("receipt_path")
                if isinstance(rpath, str) and rpath and Path(rpath).is_file():
                    try:
                        rdata = json.loads(Path(rpath).read_text(encoding="utf-8", errors="replace"))
                        if isinstance(rdata, dict):
                            for rk in ("stderr", "error", "message", "reason", "stdout"):
                                if rdata.get(rk):
                                    err_bits.append(str(rdata[rk]))
                    except (OSError, ValueError):
                        pass
                joined = " ".join(b for b in err_bits if b).strip()
                if joined:
                    observed_corpus.append(joined)
                receipts.append({
                    "execution_id": exec_id,
                    "launched_at": launched_at,
                    "workspace": ws,
                    "argv": [str(a) for a in argv],
                    "exit_code": exit_code,
                    "receipt_sha256": ev_payload.get("receipt_sha256"),
                })

            if len(receipts) == 0:
                return {
                    "ok": False,
                    "status": "DENIED",
                    "task_id": cleaned,
                    "task_status": "in_progress",
                    "error": "no_runner_receipts",
                    "reason": "Blocked claim rejected: no Command Runner receipts recorded for this task. Run live verification commands before claiming blocked.",
                }
            if len(distinct_routes) < 2:
                return {
                    "ok": False,
                    "status": "DENIED",
                    "task_id": cleaned,
                    "task_status": "in_progress",
                    "error": "insufficient_routes_tried",
                    "routes_tried": len(distinct_routes),
                    "reason": f"Blocked claim rejected: runner receipts cover only {len(distinct_routes)} route (minimum 2 distinct routes required). Revise your plan and try an alternative permitted route.",
                }

            corpus_low = "\n".join(observed_corpus).lower()
            if q_reason.lower() not in corpus_low:
                return {
                    "ok": False,
                    "status": "DENIED",
                    "task_id": cleaned,
                    "task_status": "in_progress",
                    "error": "unquoted_blocked_reason",
                    "reason": "Blocked claim rejected: quoted_reason must quote observed error or LBE output from the recorded runner receipts, not paraphrase.",
                }

            now = utc_now()
            payload = {
                "task_id": cleaned,
                "verdict": "NOT WORKING",
                "quoted_reason": q_reason,
                "needed_from_owner": needed,
                "routes_tried": len(distinct_routes),
                "runner_receipts": receipts,
                "blocked_at": now,
            }
            payload_sha = _canonical_sha256(payload)
            event = {
                "event_id": str(uuid.uuid4()),
                "task_id": cleaned,
                "kind": "task.blocked",
                "payload": payload,
                "payload_sha256": payload_sha,
                "created_at": now,
            }
            db.execute("UPDATE tasks SET status='blocked', updated_at=? WHERE task_id=?", (now, cleaned))
            db.execute(
                "INSERT INTO ledger_events VALUES (?,?,?,?,?,?)",
                (event["event_id"], cleaned, event["kind"], json.dumps(payload, sort_keys=True), payload_sha, now),
            )
        self._append_event(event)
        return {
            "ok": True,
            "task_id": cleaned,
            "status": "blocked",
            "verdict": "NOT WORKING",
            "routes_tried": len(distinct_routes),
            "runner_receipts": receipts,
            "quoted_reason": q_reason,
            "needed_from_owner": needed,
            "event": event,
        }
