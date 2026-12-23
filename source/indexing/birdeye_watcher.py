"""BirdEye live incremental index watcher.

Watches configured knowledge roots with watchdog and keeps the single
SQLite index (state/workspace.db) current while the MCP server runs. It never
builds a second index or a second search implementation: every event is routed
to agent.index_file_event(), the same write path used by `trace`.

Run alongside the MCP server:
    python -m source.indexing.birdeye_watcher [--roots name1,name2]
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
import threading
from collections import OrderedDict
import uuid
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

import agent
from agent import Context, matches_any, path_allowed
from source.indexing.eye_database import is_generated_workspace_path, record_file_event


class _WatcherLease:
    """Process-scoped exclusive lease for one BirdEye state/index."""

    def __init__(self, state_root: Path) -> None:
        self.path = state_root / "watcher.lock"
        self.handle = None

    def acquire(self) -> bool:
        from source.adapters.machine_ssh_target import validate_persistent_storage_path
        validate_persistent_storage_path(
            self.path.parent,
            config_path=agent.CONFIG_PATH,
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+b")
        self.handle.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                self.handle.close()
                self.handle = None
                return False
        else:
            import fcntl
            try:
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self.handle.close()
                self.handle = None
                return False
        self.handle.write(f"pid={os.getpid()}\n".encode("ascii"))
        self.handle.flush()
        return True

    def release(self) -> None:
        if self.handle is None:
            return
        try:
            self.handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        finally:
            self.handle.close()
            self.handle = None


def _virtual(root, relative: Path) -> str:
    posix = relative.as_posix()
    return root.name if posix == "." else f"{root.name}/{posix}"


def _is_excluded_relative(relative: Path, exclusions: tuple[str, ...] | list[str] | set[str]) -> bool:
    relative_text = relative.as_posix().strip("/")
    if not relative_text:
        return False
    lowered = relative_text.lower()
    for raw in exclusions:
        pattern = str(raw).strip().replace("\\", "/").strip("/")
        if not pattern:
            continue
        if pattern.lower() in lowered.split("/"):
            return True
        if lowered == pattern.lower() or lowered.startswith(pattern.lower() + "/"):
            return True
    return False


def _is_transient_skills_artifact(relative: Path | None, resolved: Path) -> bool:
    if relative is not None and any(part.lower() == ".skills" for part in relative.parts):
        return True
    name = resolved.name.lower()
    if name == ".mutex" or ".skills" in {p.lower() for p in resolved.parts}:
        return True
    return False


def _is_birdeye_database_artifact(path: Path) -> bool:
    """Return whether *path* is BirdEye's generated database state."""
    resolved = Path(path).resolve()
    name = resolved.name.lower()
    if not name.endswith((".db", ".db-wal", ".db-shm")):
        return False
    database_roots = (
        (agent.ROOT / "eye_Databa").resolve(),
        agent.STATE_DIR.resolve(),
    )
    return any(
        resolved == database_root or database_root in resolved.parents
        for database_root in database_roots
    )


def _governed(ctx: Context, root, relative: Path, virtual: str) -> bool:
    forbidden = list(ctx.governance.get("forbidden_globs", []))
    allowed = list(ctx.governance.get("allowed_read_paths", ["."]))
    if _is_excluded_relative(relative, getattr(root, "exclusions", ())):
        return False
    relative_text = str(relative).replace("\\", "/")
    if matches_any(virtual, forbidden) or matches_any(relative_text, forbidden):
        return False
    return path_allowed(relative_text, allowed)


class _IndexHandler(FileSystemEventHandler):
    MAX_CACHE_ENTRIES = 4096

    def __init__(self, ctx: Context, run_id: str) -> None:
        self.ctx = ctx
        self.run_id = run_id
        self.roots = ctx.roots
        self._last_stat = OrderedDict()
        self._cache_lock = threading.RLock()
        self._inflight = set()
        self._pending = set()

    @staticmethod
    def _cache_key(path):
        return str(Path(path).resolve(strict=False))

    def _forget(self, path):
        key = self._cache_key(path)
        with self._cache_lock:
            self._last_stat.pop(key, None)
            self._pending.discard(key)

    def _sqlite_companion_source(self, path):
        resolved = Path(path).resolve(strict=False)
        raw = str(resolved)
        if raw.endswith("-shm"):
            return None
        for root in self.roots:
            for source in root.sources:
                source_value = getattr(source, "path", None)
                if not source_value:
                    continue
                source_path = Path(source_value).resolve(strict=False)
                if source_path.suffix.lower() not in {".db", ".sqlite", ".sqlite3", ".jsonl"}:
                    continue
                if raw in {str(source_path) + "-wal", str(source_path) + "-journal"}:
                    return source_path
        return None

    @staticmethod
    def _signature(path, fallback, event_token):
        try:
            stat = path.stat()
        except OSError:
            stat = fallback.stat()
        return (
            int(stat.st_size),
            int(stat.st_mtime_ns),
            int(getattr(stat, "st_ctime_ns", 0)),
            int(getattr(stat, "st_ino", 0)),
            int(getattr(stat, "st_dev", 0)),
            event_token,
        )

    def _resolve(self, path: str):
        resolved = Path(path).resolve()
        if _is_birdeye_database_artifact(resolved):
            return None, None
        for root in self.roots:
            for source in root.sources:
                source_path = source.path.resolve()
                try:
                    source_relative = resolved.relative_to(source_path)
                except ValueError:
                    continue
                if not source_path.is_dir() and not source_relative.parts:
                    source_relative = Path(source_path.name)
                return root, Path("sources") / source.name / source_relative
            try:
                relative = resolved.relative_to(root.path)
            except ValueError:
                continue
            if not root.path.is_dir() and not relative.parts:
                relative = Path(root.path.name)
            return root, relative
        return None, None

    @staticmethod
    def _index_ok(result):
        return (
            isinstance(result, dict)
            and result.get("ok") is True
            and result.get("hash_status") != "unreadable"
        )

    def _index(
        self, src_path, dest_path=None, *, cache_path=None, signature_path=None,
        force_change=False, event_token="file", retry_on_pending=True
    ):
        event_path = Path(src_path)
        companion = self._sqlite_companion_source(event_path)
        if companion is not None:
            target = companion
            cache_path = cache_path or event_path
            signature_path = signature_path or event_path
            force_change = True
            if event_token == "file":
                event_token = "tok"
        else:
            target = Path(dest_path or src_path).resolve(strict=False)
            cache_path = cache_path or target
            signature_path = signature_path or target

        root, relative = self._resolve(str(target))
        if root is None or relative is None or not target.is_file():
            return
        if root.root_class == "workspace" and (
            is_generated_workspace_path(relative) or _is_transient_skills_artifact(relative, target)
        ):
            return
        virtual = _virtual(root, relative)
        if not _governed(self.ctx, root, relative, virtual):
            return

        cache_key = self._cache_key(cache_path)
        try:
            signature = self._signature(Path(signature_path), target, event_token)
        except OSError:
            return

        with self._cache_lock:
            if self._last_stat.get(cache_key) == signature:
                self._last_stat.move_to_end(cache_key)
                return
            if cache_key in self._inflight:
                self._pending.add(cache_key)
                return
            self._inflight.add(cache_key)

        result = {"ok": False, "action": "not-run"}
        eye_result = {"ok": False, "error": "not-run"}
        try:
            if event_token.startswith("tok"):
                # SQLite WAL/journal events are ingested by EYES through the
                # database-aware read-only extractor below. Do not also send the
                # parent database through the legacy workspace index, which
                # performs an unnecessary full-file hash for large databases.
                result = {"ok": True, "action": "sqlite_companion"}
            else:
                try:
                    result = agent.index_file_event(
                        self.ctx, root, target, virtual, run_id=self.run_id
                    )
                except Exception as exc:
                    result = {"ok": False, "action": "error", "error": f"{type(exc).__name__}: {exc}"}
            try:
                eye_result = record_file_event(
                    target, "modified", force_change=force_change
                )
            except (OSError, RuntimeError, ValueError, sqlite3.Error, TypeError) as exc:
                eye_result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

            action = result.get("action", "skip") if isinstance(result, dict) else "skip"
            print(f"[watcher] {action} {virtual}", file=sys.stderr, flush=True)
            if not self._index_ok(eye_result):
                detail = eye_result.get("error", eye_result.get("reason", "unknown error")) if isinstance(eye_result, dict) else "invalid result"
                print(f"[eye] persistence failed for {virtual}: {detail}", file=sys.stderr, flush=True)
            if self._index_ok(eye_result):
                self._update_domain_query(target, root, virtual, "modified")
        finally:
            success = self._index_ok(result) and self._index_ok(eye_result)
            with self._cache_lock:
                self._inflight.discard(cache_key)
                pending = cache_key in self._pending
                self._pending.discard(cache_key)
                if success:
                    self._last_stat[cache_key] = signature
                    self._last_stat.move_to_end(cache_key)
                    while len(self._last_stat) > self.MAX_CACHE_ENTRIES:
                        self._last_stat.popitem(last=False)

        if pending and retry_on_pending:
            self._index(
                str(target), cache_path=cache_path, signature_path=signature_path,
                force_change=force_change, event_token=event_token,
                retry_on_pending=False,
            )

    def _remove(self, src_path):
        companion = self._sqlite_companion_source(src_path)
        if companion is not None:
            self._index(
                str(companion), cache_path=src_path, signature_path=companion,
                force_change=True, event_token="tok-deleted",
            )
            return

        root, relative = self._resolve(src_path)
        self._forget(src_path)
        if root is None or relative is None:
            return
        if root.root_class == "workspace" and (
            is_generated_workspace_path(relative) or _is_transient_skills_artifact(relative, Path(src_path))
        ):
            return
        virtual = _virtual(root, relative)
        try:
            result = agent.index_file_event(
                self.ctx, root, Path(src_path), virtual, deleted=True, run_id=self.run_id
            )
        except Exception as exc:
            result = {"ok": False, "action": "error", "error": f"{type(exc).__name__}: {exc}"}
        try:
            eye_result = record_file_event(src_path, "deleted")
        except (OSError, RuntimeError, ValueError, sqlite3.Error, TypeError) as exc:
            eye_result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        print(f"[watcher] deleted {virtual}", file=sys.stderr, flush=True)
        if not self._index_ok(eye_result):
            detail = eye_result.get("error", eye_result.get("reason", "unknown error")) if isinstance(eye_result, dict) else "invalid result"
            print(f"[eye] persistence failed for {virtual}: {detail}", file=sys.stderr, flush=True)
        if self._index_ok(eye_result):
            self._update_domain_query(Path(src_path), root, virtual, "deleted")

    def reconcile_state_sources(self):
        """Reconcile configured SQLite and append-only JSONL file sources only."""
        attempted = 0
        seen = set()
        for root in self.roots:
            for source in root.sources:
                source_value = getattr(source, "path", None)
                if not source_value:
                    continue
                source_path = Path(source_value).resolve(strict=False)
                if source_path.suffix.lower() not in {".db", ".sqlite", ".sqlite3", ".jsonl"}:
                    continue
                if source_path.is_file() and str(source_path) not in seen:
                    seen.add(str(source_path))
                    self._index(str(source_path))
                    attempted += 1
                if source_path.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
                    wal_path = Path(str(source_path) + "-wal")
                    if wal_path.is_file() and str(wal_path) not in seen:
                        seen.add(str(wal_path))
                        self._index(str(wal_path))
                        attempted += 1
        return attempted

    def _update_domain_query(self, path: Path, root, virtual: str, event: str) -> None:
        """Keep the EYES query projection current by replaying the canonical ledger."""
        try:
            if root.root_class == "memory":
                from source.indexing.eye_query import _memory_root, path as eye_path, project_pending_changes
                query_db = eye_path("memory", "query", 1)
                if query_db.is_file():
                    # Fast O(1) watermark check: avoid full _memory_inputs() stat/stamp walk
                    # when no canonical memory change generation is pending and remote sources
                    # suppress stamp-based full rebuilds.
                    data_db = eye_path("memory", "data", 1)
                    if data_db.is_file():
                        try:
                            dcon = sqlite3.connect(data_db.as_uri() + "?mode=ro", uri=True, timeout=5)
                            try:
                                row = dcon.execute("SELECT value FROM meta WHERE key='canonical_generation'").fetchone()
                                canonical_gen = int(row[0]) if row else 0
                            finally:
                                dcon.close()
                            qcon = sqlite3.connect(query_db.as_uri() + "?mode=ro", uri=True, timeout=5)
                            try:
                                arow = qcon.execute("SELECT value FROM meta WHERE key='applied_generation'").fetchone()
                                applied_gen = int(arow[0]) if arow else 0
                                has_rows = qcon.execute("SELECT 1 FROM embeddings WHERE namespace='memory' LIMIT 1").fetchone() is not None
                            finally:
                                qcon.close()
                            if has_rows and canonical_gen <= applied_gen:
                                mroot = _memory_root()
                                has_remote = bool(mroot and any(
                                    isinstance(s, dict) and s.get("enabled", True)
                                    and str(s.get("machine") or "").lower() not in ("", "local", "oracle")
                                    for s in (mroot.get("sources") or [])
                                ))
                                if has_remote:
                                    return
                        except (OSError, ValueError, sqlite3.Error):
                            pass
                    result = project_pending_changes("memory")
                    if result.get("ok") is not True:
                        print(f"[eye] memory projection reported failure for {virtual}: {result.get('error', 'unknown')}", file=sys.stderr, flush=True)
                return
            domain = "skills" if root.name == "skills" else "workspace"
            from source.indexing.eye_query import project_pending_changes
            result = project_pending_changes(domain)
            if result.get("ok") is not True:
                print(f"[eye] query projection reported failure for {virtual}: {result.get('error', 'unknown')}", file=sys.stderr, flush=True)
        except (OSError, RuntimeError, ValueError, ImportError, sqlite3.Error) as exc:
            print(f"[eye] query projection failed for {virtual}: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)

    def on_created(self, event) -> None:
        if not event.is_directory:
            self._index(event.src_path)

    def on_modified(self, event) -> None:
        if not event.is_directory:
            self._index(event.src_path)

    def on_deleted(self, event) -> None:
        if not event.is_directory:
            self._remove(event.src_path)

    def on_moved(self, event) -> None:
        if event.is_directory:
            return
        self._remove(event.src_path)
        self._index(event.dest_path)


def start_watcher(ctx: Context, selected: set[str] | None = None):
    """Start the incremental watcher and return its observer handle.

    The MCP server uses this lifecycle hook so BirdEye starts watching only
    when the stdio server is launched, rather than requiring a separate
    permanently running process.
    """
    available = [
        root for root in ctx.roots
        if root.enabled and root.index_enabled
    ]
    selected_names = (
        {root.name for root in available}
        if selected is None
        else set(selected)
    )
    roots = [root for root in available if root.name in selected_names]
    if not roots:
        if selected is None and not available:
            return None
        raise ValueError(f"no roots selected. Available: {', '.join(r.name for r in ctx.roots)}")

    # Watch each root and any explicitly registered source outside that root.
    # File paths are watched through their parent and filtered by _resolve.
    watch_paths: dict[Path, bool] = {}

    def add_watch(path: Path, recursive: bool) -> None:
        candidate = path.resolve()
        if candidate.is_file():
            candidate = candidate.parent
            recursive = False
        if not candidate.is_dir():
            return
        for existing, existing_recursive in list(watch_paths.items()):
            if existing == candidate:
                watch_paths[existing] = existing_recursive or recursive
                return
            if existing_recursive and (candidate == existing or existing in candidate.parents):
                return
        watch_paths[candidate] = recursive

    def covered_by_recursive_watch(path: Path) -> bool:
        candidate = path.resolve()
        return any(
            recursive and (candidate == existing or existing in candidate.parents)
            for existing, recursive in watch_paths.items()
        )

    for root in roots:
        add_watch(root.path, recursive=root.path.is_dir())
        for source in root.sources:
            source_path = source.path.resolve()
            if covered_by_recursive_watch(source_path):
                continue
            add_watch(source_path, recursive=source_path.is_dir())

    if not watch_paths:
        raise ValueError(f"no existing paths to watch. Available: {', '.join(r.name for r in ctx.roots)}")

    state_root = Path(
        os.environ.get("BIRDEYE_LOCAL_STATE_ROOT")
        or os.environ.get("BIRDEYE_STATE_ROOT")
        or str(agent.STATE_DIR)
    ).resolve()
    lease = _WatcherLease(state_root)
    if not lease.acquire():
        return None

    run_id = f"watcher:{uuid.uuid4().hex}"
    handler = _IndexHandler(ctx, run_id)
    observer = Observer()
    for path, recursive in watch_paths.items():
        observer.schedule(handler, str(path), recursive=recursive)
    observer.daemon = True
    observer.start()
    try:
        reconciled = handler.reconcile_state_sources()
        if reconciled:
            print(
                f"[watcher] reconciled {reconciled} configured state source/sidecar paths",
                file=sys.stderr,
                flush=True,
            )
    except Exception as exc:
        print(
            f"[watcher] SQLite startup reconciliation failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
            flush=True,
        )
    return observer, lease


def stop_watcher(observer) -> None:
    """Stop an observer previously returned by start_watcher."""
    if observer is None:
        return
    actual, lease = observer
    actual.stop()
    actual.join(timeout=5)
    lease.release()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BirdEye live incremental index watcher")
    parser.add_argument("--roots", help="comma-separated root names to watch (default: all)")
    args = parser.parse_args(argv)

    ctx = Context.load()
    selected = (
        {name.strip() for name in args.roots.split(",") if name.strip()}
        if args.roots
        else {root.name for root in ctx.roots}
    )
    roots = [
        root for root in ctx.roots
        if root.name in selected and root.enabled and root.index_enabled
    ]
    if not roots:
        if not args.roots and not any(root.enabled and root.index_enabled for root in ctx.roots):
            print("[watcher] no enabled source roots configured; watcher idle", file=sys.stderr, flush=True)
            return 0
        print(f"[watcher] no roots selected. Available: {', '.join(r.name for r in ctx.roots)}", file=sys.stderr, flush=True)
        return 1

    watcher = start_watcher(ctx, selected)
    if watcher is None:
        print("[watcher] another BirdEye watcher already owns this state/index", file=sys.stderr, flush=True)
        return 0
    observer, _lease = watcher
    for root in roots:
        print(f"[watcher] watching {root.name} ({root.path})", file=sys.stderr, flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("[watcher] stopping", file=sys.stderr, flush=True)
        stop_watcher(observer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
