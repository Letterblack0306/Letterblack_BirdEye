from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from time import sleep
from types import SimpleNamespace
from unittest.mock import Mock

from source.indexing import birdeye_watcher as watcher


def _handler(tmp_path, monkeypatch, source_name="ledger", source_suffix=".sqlite3"):
    source = tmp_path / f"project_ledger{source_suffix}"
    source.write_bytes(b"ledger")
    root = SimpleNamespace(
        name="memory",
        path=tmp_path,
        root_class="memory",
        sources=[SimpleNamespace(name=source_name, path=source)],
    )
    ctx = SimpleNamespace(roots=[root])
    handler = watcher._IndexHandler(ctx, "test-run")
    monkeypatch.setattr(watcher, "_governed", lambda *args: True)
    monkeypatch.setattr(watcher, "_virtual", lambda root, relative: f"{root.name}/{relative.as_posix()}")
    monkeypatch.setattr(handler, "_update_domain_query", lambda *args: None)
    return handler, source


def _success():
    return {"ok": True, "action": "indexed", "hash_status": "hashed"}


def test_failed_index_is_not_signature_cached_and_same_event_retries(tmp_path, monkeypatch):
    handler, source = _handler(tmp_path, monkeypatch)
    index = Mock(side_effect=[
        {"ok": False, "action": "error", "error": "transient"},
        _success(),
    ])
    eye = Mock(return_value={"ok": True, "hash_status": "hashed"})
    monkeypatch.setattr(watcher.agent, "index_file_event", index)
    monkeypatch.setattr(watcher, "record_file_event", eye)

    handler._index(str(source))
    key = handler._cache_key(source)
    assert key not in handler._last_stat

    handler._index(str(source))
    assert key in handler._last_stat
    handler._index(str(source))
    assert index.call_count == 2
    assert eye.call_count == 2


def test_same_size_content_change_is_reindexed(tmp_path, monkeypatch):
    handler, source = _handler(tmp_path, monkeypatch)
    index = Mock(return_value=_success())
    monkeypatch.setattr(watcher.agent, "index_file_event", index)
    monkeypatch.setattr(watcher, "record_file_event", Mock(return_value={"ok": True, "hash_status": "hashed"}))

    handler._index(str(source))
    before = source.stat()
    source.write_bytes(b"change")
    source.write_bytes(b"update")
    after = source.stat()
    import os
    os.utime(source, ns=(after.st_atime_ns, before.st_mtime_ns + 2_000_000))
    assert source.stat().st_size == before.st_size

    handler._index(str(source))
    assert index.call_count == 2


def test_delete_recreate_clears_cache_and_reindexes(tmp_path, monkeypatch):
    handler, source = _handler(tmp_path, monkeypatch)
    index = Mock(return_value=_success())
    monkeypatch.setattr(watcher.agent, "index_file_event", index)
    monkeypatch.setattr(watcher, "record_file_event", Mock(return_value={"ok": True, "hash_status": "hashed"}))

    handler._index(str(source))
    key = handler._cache_key(source)
    assert key in handler._last_stat

    source.unlink()
    handler._remove(str(source))
    assert key not in handler._last_stat

    source.write_bytes(b"again")
    handler._index(str(source))
    assert index.call_count == 3


def test_cache_is_bounded_and_evicts_old_paths(tmp_path, monkeypatch):
    handler, first = _handler(tmp_path, monkeypatch)
    handler.MAX_CACHE_ENTRIES = 8
    index = Mock(return_value=_success())
    monkeypatch.setattr(watcher.agent, "index_file_event", index)
    monkeypatch.setattr(watcher, "record_file_event", Mock(return_value={"ok": True, "hash_status": "hashed"}))

    paths = [first]
    root = handler.roots[0]
    for i in range(10):
        path = tmp_path / f"other-{i}.txt"
        path.write_text(str(i), encoding="utf-8")
        paths.append(path)
        root.sources.append(SimpleNamespace(name=path.name, path=path))
    for path in paths:
        handler._index(str(path))

    assert len(handler._last_stat) <= 8
    assert handler._cache_key(first) not in handler._last_stat


def test_concurrent_duplicate_events_are_coalesced(tmp_path, monkeypatch):
    handler, source = _handler(tmp_path, monkeypatch)
    lock = Lock()
    calls = {"count": 0}

    def index(*args, **kwargs):
        with lock:
            calls["count"] += 1
        sleep(0.04)
        return _success()

    monkeypatch.setattr(watcher.agent, "index_file_event", index)
    monkeypatch.setattr(watcher, "record_file_event", Mock(return_value={"ok": True, "hash_status": "hashed"}))

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda _: handler._index(str(source)), range(6)))

    assert calls["count"] == 1
    assert len(handler._last_stat) == 1


def test_wal_events_use_database_aware_eyes_without_legacy_full_hash(tmp_path, monkeypatch):
    handler, source = _handler(tmp_path, monkeypatch)
    wal = Path(str(source) + "-wal")
    wal.write_bytes(b"wal-data")
    index = Mock(return_value=_success())
    eye = Mock(return_value={"ok": True, "hash_status": "too_large"})
    projection = Mock()
    monkeypatch.setattr(watcher.agent, "index_file_event", index)
    monkeypatch.setattr(watcher, "record_file_event", eye)
    monkeypatch.setattr(handler, "_update_domain_query", projection)

    handler._index(str(wal))

    assert not index.called
    assert eye.call_args.args[0] == source
    assert eye.call_args.kwargs["force_change"] is True
    assert projection.called

    eye.reset_mock()
    projection.reset_mock()
    handler._remove(str(wal))
    assert not index.called
    assert eye.call_args.args[0] == source
    assert eye.call_args.kwargs["force_change"] is True
    assert projection.called


def test_startup_reconciliation_checks_configured_state_files_and_wal(tmp_path, monkeypatch):
    handler, source = _handler(tmp_path, monkeypatch)
    wal = Path(str(source) + "-wal")
    wal.write_bytes(b"active-wal")
    journal = tmp_path / "project_ledger.jsonl"
    journal.write_text('{"event_id":"e1"}\n', encoding="utf-8")
    handler.roots[0].sources.append(SimpleNamespace(name="ledger-jsonl", path=journal))
    index = Mock(return_value=_success())
    eye = Mock(return_value={"ok": True, "hash_status": "too_large"})
    monkeypatch.setattr(watcher.agent, "index_file_event", index)
    monkeypatch.setattr(watcher, "record_file_event", eye)

    attempted = handler.reconcile_state_sources()

    assert attempted == 3
    # The database file and JSONL still use the legacy index; the WAL
    # companion is handled only by EYES' database-aware extractor.
    assert index.call_count == 2
    assert [call.args[2] for call in index.call_args_list].count(source) == 1
    assert [call.args[2] for call in index.call_args_list].count(journal) == 1
    assert eye.call_count == 3
