from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from .compaction import persist_compaction_checkpoint
from .context import inspect_git_state, rehydrate_context
from .models import MemoryType, SessionState, SourceType, ValidationStatus, canonical_root
from .promoter import CandidateClaim, MemoryPromoter
from .store import WorkspaceMemoryStore


class SessionMemoryAdapter:
    """Narrow runtime adapter between session/tool events and validated memory.

    The adapter accepts structured, deterministic evidence only. It never parses
    assistant prose, compaction summaries, or natural-language conclusions into
    verified workspace facts.
    """

    def __init__(
        self,
        *,
        store: WorkspaceMemoryStore,
        project_workspace_id: str,
        workspace_root: str | Path,
    ) -> None:
        self.store = store
        self.project_workspace_id = project_workspace_id.strip()
        self.workspace_root = Path(workspace_root).expanduser().resolve()
        if not self.project_workspace_id:
            raise ValueError("project_workspace_id must not be empty")
        if not self.workspace_root.exists() or not self.workspace_root.is_dir():
            raise FileNotFoundError(
                f"Workspace root does not exist or is not a directory: {self.workspace_root}"
            )
        self.promoter = MemoryPromoter(store)

    def save_session_state(self, state: SessionState) -> SessionState:
        if state.project_workspace_id != self.project_workspace_id:
            raise ValueError("session state workspace identity does not match adapter")
        if state.canonical_workspace_root != canonical_root(self.workspace_root):
            raise ValueError("session state workspace root does not match adapter")
        return self.store.save_session_state(state)

    def record_git_state(
        self,
        *,
        source_message_id: str | None = None,
        task_id: str | None = None,
    ) -> list[str]:
        state = inspect_git_state(self.workspace_root)
        records = []
        for predicate, value in (
            ("git_branch", state.get("branch")),
            ("git_head", state.get("head")),
            ("changed_files", list(state.get("status_short") or [])),
        ):
            records.append(
                self.promoter.promote(
                    CandidateClaim(
                        project_workspace_id=self.project_workspace_id,
                        canonical_workspace_root=str(self.workspace_root),
                        task_id=task_id,
                        memory_type=MemoryType.WORKSPACE_FACT,
                        subject="repository",
                        predicate=predicate,
                        value=value,
                        source_type=SourceType.GIT,
                        source_commit=state.get("head"),
                        source_message_id=source_message_id,
                        authority=10,
                    )
                )
            )
        return [record.memory_id for record in records]

    def record_command_result(
        self,
        *,
        command: str,
        cwd: str | Path,
        exit_code: int,
        source_message_id: str | None = None,
        task_id: str | None = None,
        stdout: str = "",
        stderr: str = "",
    ) -> str:
        value = {
            "command": command,
            "cwd": canonical_root(cwd),
            "exit_code": int(exit_code),
            "stdout": stdout,
            "stderr": stderr,
        }
        record = self.promoter.promote(
            CandidateClaim(
                project_workspace_id=self.project_workspace_id,
                canonical_workspace_root=str(self.workspace_root),
                task_id=task_id,
                memory_type=MemoryType.VALIDATION_RESULT,
                subject=command,
                predicate="command_exit_code",
                value=value,
                source_type=SourceType.COMMAND_RESULT,
                source_message_id=source_message_id,
                authority=9,
                validation_method="process-exit-code",
            )
        )
        return record.memory_id

    def record_file_hash(
        self,
        *,
        relative_path: str,
        source_message_id: str | None = None,
        task_id: str | None = None,
    ) -> str:
        relative = Path(relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("relative_path must remain inside the workspace")
        candidate = (self.workspace_root / relative).resolve()
        try:
            candidate.relative_to(self.workspace_root)
        except ValueError as exc:
            raise ValueError("relative_path escapes the workspace") from exc
        if not candidate.is_file():
            raise FileNotFoundError(f"Workspace file does not exist: {candidate}")
        digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
        normalized = candidate.relative_to(self.workspace_root).as_posix()
        record = self.promoter.promote(
            CandidateClaim(
                project_workspace_id=self.project_workspace_id,
                canonical_workspace_root=str(self.workspace_root),
                task_id=task_id,
                memory_type=MemoryType.WORKSPACE_FACT,
                subject=normalized,
                predicate="file_sha256",
                value=digest,
                source_type=SourceType.LIVE_WORKSPACE,
                source_path=normalized,
                source_hash=digest,
                source_message_id=source_message_id,
                authority=10,
                validation_method="sha256",
            )
        )
        return record.memory_id

    def record_birdeye_evidence(
        self,
        evidence: dict[str, Any],
        *,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        """Keep BirdEye's indexed snapshot as history; promote only a live hash.

        The caller supplies an existing read-only BirdEye indexed-search result.
        This adapter neither queries BirdEye nor treats its cache or reported
        live_hash_verified flag as sufficient verification. Workspace identity,
        containment and SHA-256 are checked against actual local bytes.
        """
        source_root = evidence.get("source_root")
        source_path = evidence.get("source_physical_path")
        indexed_hash = evidence.get("sha256")
        reference = evidence.get("ref") or (
            str(evidence.get("root", "")) + ":" + str(evidence.get("path", ""))
        )
        if not source_root or not source_path or not indexed_hash:
            raise ValueError("BirdEye evidence requires source_root, source_physical_path and sha256")
        if Path(str(source_root)).resolve() != self.workspace_root:
            raise ValueError("BirdEye evidence source root does not match workspace")
        source = Path(str(source_path)).resolve()
        try:
            relative = source.relative_to(self.workspace_root).as_posix()
        except ValueError as exc:
            raise ValueError("BirdEye evidence source escapes workspace") from exc

        reference_record = self.promoter.promote(
            CandidateClaim(
                project_workspace_id=self.project_workspace_id,
                canonical_workspace_root=str(self.workspace_root),
                task_id=task_id,
                memory_type=MemoryType.HISTORICAL_OBSERVATION,
                subject=relative,
                predicate="indexed_evidence",
                value={
                    "index_owner": evidence.get("index_owner"),
                    "machine": evidence.get("machine"),
                    "root": evidence.get("root"),
                    "path": evidence.get("path"),
                    "observed_at": evidence.get("observed_at"),
                    "sha256": str(indexed_hash),
                    "ref": reference,
                },
                source_type=SourceType.BIRDEYE_INDEX,
                source_path=relative,
                source_hash=str(indexed_hash),
                # Preserve distinct versions of the same indexed reference:
                # a later changed index hash must not erase historical evidence.
                source_message_id=f"{reference}#sha256:{indexed_hash}",
                authority=2,
            )
        )

        current_hash = hashlib.sha256(source.read_bytes()).hexdigest() if source.is_file() else None
        current_id = None
        if current_hash == str(indexed_hash):
            current_id = self.record_file_hash(
                relative_path=relative,
                source_message_id=reference,
                task_id=task_id,
            )
        return {
            "indexed_memory_id": reference_record.memory_id,
            "validated_memory_id": current_id,
            "freshness": "current" if current_id else "stale",
            "current_sha256": current_hash,
        }

    def record_assistant_observation(
        self,
        *,
        subject: str,
        predicate: str,
        value: Any,
        source_message_id: str | None = None,
        task_id: str | None = None,
    ) -> str:
        record = self.promoter.promote(
            CandidateClaim(
                project_workspace_id=self.project_workspace_id,
                canonical_workspace_root=str(self.workspace_root),
                task_id=task_id,
                memory_type=MemoryType.HISTORICAL_OBSERVATION,
                subject=subject,
                predicate=predicate,
                value=value,
                source_type=SourceType.ASSISTANT_REASONING,
                source_message_id=source_message_id,
                authority=1,
            )
        )
        if record.validation_status is not ValidationStatus.UNVERIFIED:
            raise RuntimeError("assistant observation was promoted unexpectedly")
        return record.memory_id

    def checkpoint_compaction(
        self,
        *,
        session_id: str,
        compaction: str | Path | dict[str, Any],
        active_constraints: list[str] | tuple[str, ...] = (),
    ) -> str:
        verified = self.store.query(
            project_workspace_id=self.project_workspace_id,
            statuses=(ValidationStatus.VERIFIED,),
            limit=500,
        )
        git_state = inspect_git_state(self.workspace_root)
        checkpoint = persist_compaction_checkpoint(
            self.store,
            session_id=session_id,
            project_workspace_id=self.project_workspace_id,
            workspace_root=self.workspace_root,
            compaction=compaction,
            verified_memory_ids=[record.memory_id for record in verified],
            active_constraints=active_constraints,
            branch=git_state.get("branch"),
            head=git_state.get("head"),
        )
        session = self.store.load_session_state(session_id=session_id)
        if session is not None:
            session.checkpoint_id = checkpoint.checkpoint_id
            self.save_session_state(session)
        return checkpoint.checkpoint_id

    def rehydrate(
        self,
        *,
        session_id: str | None = None,
        task_id: str | None = None,
        recent_messages: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        return rehydrate_context(
            store=self.store,
            project_workspace_id=self.project_workspace_id,
            workspace_root=self.workspace_root,
            task_id=task_id,
            recent_messages=recent_messages,
            session_id=session_id,
        )
