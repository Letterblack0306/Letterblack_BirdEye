"""Runner-owned Workspace Snapshot and Session Evidence layer over EYES.

Design invariants:
- NO competing file-indexing database: reuses ``eye_database`` as the single
  canonical file inventory and SHA-256 hash source.
- Scoped strictly to registered / LBE-enabled workspaces (never scans
  unregistered paths or global trees).
- Large files (> 5 MB, ``hash_status == 'too_large'``) are fingerprinted via
  fast 3-window sampled SHA-256 (or full streaming SHA-256 up to 100 MB on
  ``force_rehash=True``) AND compared on ``modified_ns`` + ``ctime_ns``, so
  same-size rewrites (even with restored timestamps) cannot slip through.
- Automatic periodic full verification (``force_rehash=True``) triggers every
  ``PERIODIC_FULL_VERIFY_EVERY`` snapshots or after
  ``PERIODIC_FULL_VERIFY_SECONDS``.
- Retains the last 5 snapshots per registered workspace in runner-owned state
  (outside agent-writable workspace directories) with read-only ``0o444`` file
  permissions and atomic writes.
- Records explicit ``phase`` (``session_start``, ``pre_run``, ``session_end``)
  so handovers distinguish in-session work from between-session changes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import stat as stat_mod
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from source.indexing import eye_database

MAX_SNAPSHOTS_PER_WORKSPACE = 5
PERIODIC_FULL_VERIFY_EVERY = 5
PERIODIC_FULL_VERIFY_SECONDS = int(os.environ.get("BIRDEYE_SNAPSHOT_FULL_VERIFY_SECONDS", "86400") or "86400")
FULL_REHASH_LARGE_CAP_BYTES = 100_000_000
_SAMPLE_WINDOW_BYTES = 65_536
_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(ts: str | None) -> float | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _safe_workspace_dir_name(workspace_id: str) -> str:
    cleaned = _SAFE_ID_RE.sub("_", str(workspace_id or "").strip()).strip("._-")
    return cleaned[:80] or "workspace"


def default_snapshots_dir(state_root: Path | None = None) -> Path:
    """Return the runner-owned snapshot history directory (outside workspaces)."""
    if state_root is not None:
        return Path(state_root).resolve() / "snapshots"
    env_state = os.environ.get("BIRDEYE_STATE_ROOT", "").strip()
    if env_state:
        return Path(env_state).expanduser().resolve() / "snapshots"
    repo_root = Path(__file__).resolve().parents[2]
    install_state = repo_root.parent / "state"
    base = install_state if install_state.is_dir() else (repo_root / "state")
    return base.resolve() / "snapshots"


def is_protected_snapshot_path(candidate: str | Path, state_root: Path | None = None) -> bool:
    """Return True if ``candidate`` points inside the runner-owned snapshots directory."""
    try:
        snap_root = default_snapshots_dir(state_root).resolve()
        resolved = Path(candidate).expanduser().resolve()
        return resolved == snap_root or snap_root in resolved.parents
    except OSError:
        return False


def default_ensure_watcher(workspace_id: str) -> dict[str, Any]:
    """Inspect live EYES watcher status without fabricating running state."""
    try:
        from source.indexing import birdeye_watcher
        active = getattr(birdeye_watcher, "_ACTIVE_OBSERVER", None)
        if active is not None and getattr(active, "is_alive", lambda: False)():
            return {"status": "running", "workspace_id": workspace_id}
        return {"status": "inactive_reconciled_directly", "workspace_id": workspace_id}
    except Exception as exc:
        return {"status": "check_failed", "workspace_id": workspace_id, "error": str(exc)}


def _fingerprint_large_file(path: Path, size: int, *, full_verify: bool = False) -> str | None:
    """Compute a content fingerprint for files exceeding EYES's 5 MB inline hash cutoff."""
    try:
        if not path.is_file():
            return None
        digest = hashlib.sha256()
        if full_verify and size <= FULL_REHASH_LARGE_CAP_BYTES:
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            return f"full:{digest.hexdigest()}"
        # Fast 3-window sampled fingerprint (head + middle + tail + exact size)
        digest.update(f"size:{size}:".encode("ascii"))
        with path.open("rb") as handle:
            digest.update(handle.read(_SAMPLE_WINDOW_BYTES))
            if size > _SAMPLE_WINDOW_BYTES * 2:
                handle.seek(max(0, (size // 2) - (_SAMPLE_WINDOW_BYTES // 2)))
                digest.update(handle.read(_SAMPLE_WINDOW_BYTES))
            if size > _SAMPLE_WINDOW_BYTES:
                handle.seek(max(0, size - _SAMPLE_WINDOW_BYTES))
                digest.update(handle.read(_SAMPLE_WINDOW_BYTES))
        return f"sampled:{digest.hexdigest()}"
    except OSError:
        return None


def _find_registered_workspace(workspace_id: str, config: dict[str, Any]) -> dict[str, Any] | None:
    want = str(workspace_id or "").strip().casefold()
    if not want:
        return None
    for root in (config.get("roots") or []):
        if not isinstance(root, dict):
            continue
        rid = str(root.get("id") or "").strip().casefold()
        if rid == want and root.get("enabled", True):
            return root
    return None


def _read_eye_inventory(
    workspace_id: str,
    domain: str = "workspace",
    *,
    full_verify: bool = False,
) -> tuple[dict[str, dict[str, Any]], int, dict[str, int]]:
    """Read verified file records for ``workspace_id`` from the canonical EYES SQLite DB."""
    db_path, _num = eye_database._next_database(domain)
    if not db_path.is_file():
        return {}, 0, {"too_large": 0, "unreadable": 0}
    conn = eye_database._connect(db_path)
    try:
        gen_row = conn.execute("SELECT value FROM meta WHERE key='canonical_generation'").fetchone()
        generation = int(gen_row[0]) if gen_row else 0
        rows = conn.execute(
            "SELECT relative_path, physical_path, size, modified_ns, ctime_ns, sha256, hash_status, last_seen_at "
            "FROM files WHERE domain=? AND source_id=? ORDER BY relative_path",
            (domain, workspace_id),
        ).fetchall()
    finally:
        conn.close()

    files: dict[str, dict[str, Any]] = {}
    skipped = {"too_large": 0, "unreadable": 0}
    for row in rows:
        status = str(row["hash_status"] or "")
        size = int(row["size"] or 0)
        sha = row["sha256"]
        content_fp: str | None = None
        if status == "too_large":
            skipped["too_large"] += 1
            content_fp = _fingerprint_large_file(Path(str(row["physical_path"])), size, full_verify=full_verify)
        elif status == "unreadable":
            skipped["unreadable"] += 1
        files[str(row["relative_path"])] = {
            "size": size,
            "modified_ns": int(row["modified_ns"] or 0),
            "ctime_ns": int(row["ctime_ns"] or 0),
            "sha256": sha,
            "content_fingerprint": content_fp,
            "hash_status": status,
        }
    return files, generation, skipped


def diff_snapshots(
    previous: dict[str, Any] | None,
    current_files: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Compute exact added, modified, and deleted file lists between two snapshots."""
    prev_files = (previous.get("files") if isinstance(previous, dict) else None) or {}
    prev_keys = set(prev_files.keys())
    curr_keys = set(current_files.keys())

    added = sorted(curr_keys - prev_keys)
    deleted = sorted(prev_keys - curr_keys)
    modified: list[str] = []
    unchanged = 0
    for rel in sorted(curr_keys & prev_keys):
        p = prev_files[rel]
        c = current_files[rel]
        unhashed = (p.get("sha256") is None or c.get("sha256") is None)
        if (
            p.get("sha256") != c.get("sha256")
            or p.get("content_fingerprint") != c.get("content_fingerprint")
            or p.get("size") != c.get("size")
            or p.get("hash_status") != c.get("hash_status")
            or (unhashed and (
                p.get("modified_ns") != c.get("modified_ns")
                or p.get("ctime_ns") != c.get("ctime_ns")
            ))
        ):
            modified.append(rel)
        else:
            unchanged += 1

    return {
        "previous_snapshot_id": previous.get("snapshot_id") if isinstance(previous, dict) else None,
        "previous_sequence": previous.get("sequence") if isinstance(previous, dict) else None,
        "previous_phase": previous.get("phase") if isinstance(previous, dict) else None,
        "previous_agent": previous.get("agent") if isinstance(previous, dict) else None,
        "previous_task_id": previous.get("task_id") if isinstance(previous, dict) else None,
        "added_count": len(added),
        "modified_count": len(modified),
        "deleted_count": len(deleted),
        "unchanged_count": unchanged,
        "added": added[:100],
        "modified": modified[:100],
        "deleted": deleted[:100],
        "workspace_changed": bool(added or modified or deleted) or previous is None,
    }


def list_workspace_snapshots(
    workspace_id: str,
    *,
    state_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Return retained snapshots for ``workspace_id`` ordered oldest -> newest."""
    ws_dir = default_snapshots_dir(state_root) / _safe_workspace_dir_name(workspace_id)
    if not ws_dir.is_dir():
        return []
    records: list[dict[str, Any]] = []
    for p in sorted(ws_dir.glob("snapshot_*.json")):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(obj, dict) and obj.get("snapshot_id"):
                records.append(obj)
        except (OSError, ValueError):
            continue
    records.sort(key=lambda r: int(r.get("sequence") or 0))
    return records


def _save_snapshot_atomic(ws_dir: Path, snapshot: dict[str, Any], max_retained: int = MAX_SNAPSHOTS_PER_WORKSPACE) -> Path:
    ws_dir.mkdir(parents=True, exist_ok=True)
    seq = int(snapshot["sequence"])
    sid = str(snapshot["snapshot_id"])
    target = ws_dir / f"snapshot_{seq:06d}_{sid}.json"
    serialized = json.dumps(snapshot, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".snap_", suffix=".tmp", dir=str(ws_dir))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
        # Harden snapshot file as read-only (runner-owned immutable history)
        try:
            os.chmod(target, stat_mod.S_IRUSR | stat_mod.S_IRGRP | stat_mod.S_IROTH)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    # Enforce rolling retention of last N snapshots per workspace
    existing = sorted(ws_dir.glob("snapshot_*.json"))
    if len(existing) > max_retained:
        for stale in existing[: len(existing) - max_retained]:
            try:
                os.chmod(stale, stat_mod.S_IRUSR | stat_mod.S_IWUSR)
            except OSError:
                pass
            try:
                stale.unlink()
            except OSError:
                pass
    return target


def _should_periodic_full_verify(previous: dict[str, Any] | None) -> bool:
    if not isinstance(previous, dict):
        return False
    prev_seq = int(previous.get("sequence") or 0)
    if prev_seq > 0 and (prev_seq % PERIODIC_FULL_VERIFY_EVERY == 0):
        return True
    prev_ts = _parse_iso(previous.get("completed_at"))
    if prev_ts is not None and (datetime.now(timezone.utc).timestamp() - prev_ts) >= PERIODIC_FULL_VERIFY_SECONDS:
        return True
    return False


def capture_or_verify_workspace_snapshot(
    workspace_id: str,
    *,
    task_id: str | None = None,
    agent: str | None = None,
    phase: str = "session_start",
    force_rehash: bool = False,
    force_new: bool = False,
    lbe_registered: bool = True,
    state_root: Path | None = None,
    ensure_watcher: Callable[[str], dict[str, Any]] | None = default_ensure_watcher,
) -> dict[str, Any]:
    """Reconcile EYES for a registered workspace and return its verified snapshot + delta."""
    started_at = _utc_now()
    config = eye_database.load_config()
    root_cfg = _find_registered_workspace(workspace_id, config)
    if root_cfg is None:
        return {
            "ok": False,
            "status": "unregistered_workspace",
            "workspace_id": workspace_id,
            "reconciled": False,
            "reason": "Snapshots only run on registered BirdEye/LBE workspaces.",
        }

    raw_path = str(root_cfg.get("path") or "").strip()
    if raw_path.lower().startswith("ssh://"):
        return {
            "ok": True,
            "status": "remote_workspace_deferred",
            "workspace_id": workspace_id,
            "machine": root_cfg.get("machine"),
            "reconciled": False,
            "reason": "Remote SSH workspace requires target-host EYES reconciliation.",
        }

    watcher_info: dict[str, Any] = {"status": "not_checked"}
    if ensure_watcher is not None:
        try:
            watcher_info = ensure_watcher(workspace_id) or {"status": "running"}
        except Exception as exc:
            return {
                "ok": False,
                "status": "watcher_start_failed",
                "workspace_id": workspace_id,
                "reconciled": False,
                "error": str(exc),
            }

    domain = "memory" if workspace_id == "memory" else "skills" if workspace_id == "skills" else "workspace"
    if not root_cfg.get("index", True):
        return {
            "ok": True,
            "status": "unindexed_workspace",
            "workspace_id": workspace_id,
            "reconciled": False,
            "reason": "Workspace root has index=false in configuration.",
        }

    history = list_workspace_snapshots(workspace_id, state_root=state_root)
    previous = history[-1] if history else None
    periodic_triggered = _should_periodic_full_verify(previous)
    effective_force_rehash = bool(force_rehash or periodic_triggered)

    # Scoped reconciliation ONLY for this registered workspace (reuses verified hashes unless full verify due)
    sync_result = eye_database.sync_all(roots={workspace_id}, force_rehash=effective_force_rehash)
    files, generation, skipped = _read_eye_inventory(
        workspace_id, domain=domain, full_verify=effective_force_rehash
    )
    delta = diff_snapshots(previous, files)

    # Reuse previous verified snapshot when nothing changed and force_new is False
    if previous is not None and not delta["workspace_changed"] and not force_new:
        return {
            "ok": True,
            "status": "snapshot_reused",
            "phase": phase,
            "workspace_id": workspace_id,
            "snapshot_id": previous["snapshot_id"],
            "sequence": previous["sequence"],
            "lbe_registered": bool(lbe_registered),
            "reconciled": True,
            "reconciliation": {
                "watcher": watcher_info,
                "canonical_generation": generation,
                "reused_hashes": sync_result.get("reused_hashes", {}).get(domain, 0),
                "rehashed": sync_result.get("rehashed", {}).get(domain, 0),
                "force_rehash": effective_force_rehash,
                "periodic_full_verify": periodic_triggered,
            },
            "file_count": len(files),
            "skipped_summary": {**skipped, "generated_excluded": True},
            "changes_since_previous": delta,
        }

    next_seq = (int(previous["sequence"]) + 1) if previous is not None else 1
    completed_at = _utc_now()
    manifest_digest = hashlib.sha256(
        json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    snapshot_id = f"snap-{manifest_digest[:12]}"

    snapshot = {
        "schema_version": 1,
        "snapshot_id": snapshot_id,
        "sequence": next_seq,
        "phase": phase,
        "workspace_id": workspace_id,
        "machine": root_cfg.get("machine") or socket.gethostname(),
        "lbe_registered": bool(lbe_registered),
        "task_id": task_id,
        "agent": agent,
        "started_at": started_at,
        "completed_at": completed_at,
        "canonical_generation": generation,
        "file_count": len(files),
        "manifest_sha256": manifest_digest,
        "skipped_summary": {**skipped, "generated_excluded": True},
        "reconciliation": {
            "watcher": watcher_info,
            "reused_hashes": sync_result.get("reused_hashes", {}).get(domain, 0),
            "rehashed": sync_result.get("rehashed", {}).get(domain, 0),
            "force_rehash": effective_force_rehash,
            "periodic_full_verify": periodic_triggered,
        },
        "files": files,
    }
    ws_dir = default_snapshots_dir(state_root) / _safe_workspace_dir_name(workspace_id)
    saved_path = _save_snapshot_atomic(ws_dir, snapshot)

    return {
        "ok": True,
        "status": "snapshot_created",
        "phase": phase,
        "workspace_id": workspace_id,
        "snapshot_id": snapshot_id,
        "sequence": next_seq,
        "snapshot_path": str(saved_path),
        "lbe_registered": bool(lbe_registered),
        "reconciled": True,
        "reconciliation": snapshot["reconciliation"],
        "file_count": len(files),
        "skipped_summary": snapshot["skipped_summary"],
        "manifest_sha256": manifest_digest,
        "changes_since_previous": delta,
    }


def build_session_change_receipt(
    workspace_id: str,
    task_id: str,
    closing_snapshot: dict[str, Any],
    *,
    state_root: Path | None = None,
) -> dict[str, Any]:
    """Compare a task's opening ``session_start`` snapshot against its closing ``session_end`` snapshot.

    Returns a runner-verified change receipt proving exact added, modified, and
    deleted files (including large files > 5 MB via content fingerprints).
    """
    if not isinstance(closing_snapshot, dict) or not closing_snapshot.get("reconciled"):
        return {
            "ok": False,
            "runner_verified": False,
            "proof_complete": False,
            "reason": "Closing snapshot is not reconciled.",
        }

    history = list_workspace_snapshots(workspace_id, state_root=state_root)
    closing_id = str(closing_snapshot.get("snapshot_id") or "")
    closing_record = next((s for s in reversed(history) if s.get("snapshot_id") == closing_id), None)
    if closing_record is None:
        return {
            "ok": False,
            "runner_verified": False,
            "proof_complete": False,
            "reason": "Closing snapshot record not found in runner history.",
        }

    # Find the earliest session_start snapshot for this task_id (falling back to earliest retained snapshot)
    opening_record = next(
        (
            s for s in history
            if s.get("task_id") == task_id and s.get("phase") == "session_start"
            and s.get("snapshot_id") != closing_id
        ),
        None,
    )
    if opening_record is None:
        opening_record = next(
            (s for s in history if s.get("snapshot_id") != closing_id),
            None,
        )

    closing_files = closing_record.get("files") or {}
    unreadable_count = sum(1 for meta in closing_files.values() if meta.get("hash_status") == "unreadable")
    uncovered_large = sum(
        1 for meta in closing_files.values()
        if meta.get("hash_status") == "too_large" and not meta.get("content_fingerprint")
    )
    large_files_covered = (uncovered_large == 0)

    session_delta = diff_snapshots(opening_record, closing_files)
    proof_complete = bool(opening_record is not None and large_files_covered and unreadable_count == 0)

    receipt_body = {
        "workspace_id": workspace_id,
        "task_id": task_id,
        "opening_snapshot_id": opening_record.get("snapshot_id") if opening_record else None,
        "opening_manifest_sha256": opening_record.get("manifest_sha256") if opening_record else None,
        "closing_snapshot_id": closing_record.get("snapshot_id"),
        "closing_manifest_sha256": closing_record.get("manifest_sha256"),
        "added": session_delta["added"],
        "modified": session_delta["modified"],
        "deleted": session_delta["deleted"],
    }
    receipt_digest = hashlib.sha256(
        json.dumps(receipt_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    return {
        "ok": True,
        "runner_verified": True,
        "proof_complete": proof_complete,
        "large_files_covered": large_files_covered,
        "uncovered_large_count": uncovered_large,
        "unreadable_count": unreadable_count,
        "receipt_sha256": receipt_digest,
        **receipt_body,
        "added_count": session_delta["added_count"],
        "modified_count": session_delta["modified_count"],
        "deleted_count": session_delta["deleted_count"],
        "unchanged_count": session_delta["unchanged_count"],
    }
