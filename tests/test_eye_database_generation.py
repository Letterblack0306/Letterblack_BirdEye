"""Focused tests for the EYES canonical generation/change journal contract."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from source.indexing import eye_database
from source.indexing import eye_query
from source.indexing import eye


def _config(root: Path) -> dict:
    return {
        "roots": [
            {
                "id": "workspace-test",
                "path": str(root),
                "class": "workspace",
            }
        ]
    }


def test_mutations_advance_generation_and_unchanged_does_not(tmp_path, monkeypatch):
    source_root = tmp_path / "source"
    source_root.mkdir()
    target = source_root / "file.txt"
    target.write_text("one", encoding="utf-8")
    data_dir = tmp_path / "eye_Databa"
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", data_dir)
    monkeypatch.setattr(eye_database, "load_config", lambda: _config(source_root))

    first = eye_database.record_file_event(target, "created")
    unchanged = eye_database.record_file_event(target, "modified")
    target.write_text("two", encoding="utf-8")
    second = eye_database.record_file_event(target, "modified")
    deleted = eye_database.record_file_event(target, "deleted")

    assert first["ok"] and second["ok"] and deleted["ok"]
    conn = sqlite3.connect(data_dir / "eye_workspace_data_01.db")
    try:
        assert conn.execute("SELECT value FROM meta WHERE key='canonical_generation'").fetchone()[0] == "3"
        rows = conn.execute(
            "SELECT generation,event FROM changes ORDER BY generation"
        ).fetchall()
    finally:
        conn.close()
    assert rows == [(1, "created"), (2, "modified"), (3, "deleted")]
    assert unchanged["action"] == "indexed"


def test_existing_schema_is_upgraded_with_generation_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(eye_database, "load_config", lambda: {"roots": []})
    db = tmp_path / "legacy.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE files(domain TEXT, source_id TEXT, relative_path TEXT, PRIMARY KEY(domain, source_id, relative_path));"
        "CREATE TABLE changes(id INTEGER PRIMARY KEY AUTOINCREMENT, domain TEXT, source_id TEXT, relative_path TEXT, event TEXT, old_sha256 TEXT, new_sha256 TEXT, observed_at TEXT);"
    )
    conn.close()

    conn = eye_database._connect(db)
    try:
        assert "last_generation" in {row[1] for row in conn.execute("PRAGMA table_info(files)")}
        assert "ctime_ns" in {row[1] for row in conn.execute("PRAGMA table_info(files)")}
        assert "generation" in {row[1] for row in conn.execute("PRAGMA table_info(changes)")}
        assert conn.execute("SELECT value FROM meta WHERE key='canonical_generation'").fetchone()[0] == "0"
    finally:
        conn.close()


def test_sync_reconciles_deleted_files_and_projection(tmp_path, monkeypatch):
    source_root = tmp_path / "source"
    source_root.mkdir()
    target = source_root / "delete.txt"
    target.write_text("remove me", encoding="utf-8")
    data_dir = tmp_path / "eye_Databa"
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", data_dir)
    monkeypatch.setattr(eye_database, "load_config", lambda: _config(source_root))
    monkeypatch.setattr(eye_query, "EYE_DATABASE_DIR", data_dir)
    monkeypatch.setattr(eye, "load_config", lambda: _config(source_root))

    eye_database.sync_all()
    assert eye_query.project_pending_changes("workspace")["ok"] is True
    target.unlink()
    eye_database.sync_all()
    eye_query.project_pending_changes("workspace")

    data_conn = sqlite3.connect(data_dir / "eye_workspace_data_01.db")
    query_conn = sqlite3.connect(data_dir / "eye_workspace_query_01.db")
    try:
        assert data_conn.execute("SELECT 1 FROM files WHERE relative_path='delete.txt'").fetchone() is None
        assert query_conn.execute("SELECT 1 FROM files WHERE path='workspace-test/delete.txt'").fetchone() is None
    finally:
        data_conn.close()
        query_conn.close()


def test_sync_reconciles_renamed_files_and_projection(tmp_path, monkeypatch):
    source_root = tmp_path / "source"
    source_root.mkdir()
    old = source_root / "old.txt"
    new = source_root / "new.txt"
    old.write_text("move me", encoding="utf-8")
    data_dir = tmp_path / "eye_Databa"
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", data_dir)
    monkeypatch.setattr(eye_database, "load_config", lambda: _config(source_root))
    monkeypatch.setattr(eye_query, "EYE_DATABASE_DIR", data_dir)
    monkeypatch.setattr(eye, "load_config", lambda: _config(source_root))

    eye_database.sync_all()
    eye_query.project_pending_changes("workspace")
    old.rename(new)
    eye_database.sync_all()
    eye_query.project_pending_changes("workspace")

    query_conn = sqlite3.connect(data_dir / "eye_workspace_query_01.db")
    try:
        assert query_conn.execute("SELECT 1 FROM files WHERE path='workspace-test/old.txt'").fetchone() is None
        assert query_conn.execute("SELECT 1 FROM files WHERE path='workspace-test/new.txt'").fetchone() is not None
    finally:
        query_conn.close()

def test_generated_dependencies_not_recorded_or_rescanned(tmp_path, monkeypatch):
    root = tmp_path / "source"
    (root / "node_modules" / "package").mkdir(parents=True)
    ignored = root / "node_modules" / "package" / "index.js"
    ignored.write_text("compiled", encoding="utf-8")
    valid = root / "important.py"
    valid.write_text("x = 1", encoding="utf-8")
    data_dir = tmp_path / "eyes"
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", data_dir)
    monkeypatch.setattr(eye_database, "load_config", lambda: _config(root))
    assert eye_database.record_file_event(ignored)["action"] == "ignored_generated"
    assert not data_dir.exists()
    assert eye_database.sync_all()["indexed"]["workspace"] == 1
    import sqlite3
    with sqlite3.connect(data_dir / "eye_workspace_data_01.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
        assert conn.execute("SELECT relative_path FROM files").fetchone()[0] == "important.py"


def test_large_file_metadata_changes_advance_generation_without_hashing(tmp_path, monkeypatch):
    source_root = tmp_path / "source"
    source_root.mkdir()
    target = source_root / "project_ledger.sqlite3"
    target.write_bytes(b"a" * 5_000_001)
    data_dir = tmp_path / "eye_Databa"
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", data_dir)
    monkeypatch.setattr(eye_database, "load_config", lambda: _config(source_root))

    first = eye_database.record_file_event(target, "created")
    unchanged = eye_database.record_file_event(target, "modified")
    assert first["hash_status"] == "too_large"
    assert unchanged["hash_status"] == "too_large"

    target.write_bytes(b"b" * 5_000_001)
    stat = target.stat()
    import os
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    second = eye_database.record_file_event(target, "modified")
    assert second["hash_status"] == "too_large"

    with sqlite3.connect(data_dir / "eye_workspace_data_01.db") as conn:
        generation = conn.execute(
            "SELECT value FROM meta WHERE key='canonical_generation'"
        ).fetchone()[0]
        row = conn.execute(
            "SELECT size,modified_ns,ctime_ns,hash_status,sha256 FROM files WHERE relative_path=?",
            (target.name,),
        ).fetchone()
    assert generation == "2"
    assert row[0] == 5_000_001
    assert row[3] == "too_large"
    assert row[4] is None


def test_file_valued_source_uses_filename_relative_path(tmp_path, monkeypatch):
    source_root = tmp_path / "source"
    source_root.mkdir()
    target = source_root / "project_ledger.sqlite3"
    target.write_bytes(b"ledger")
    data_dir = tmp_path / "eye_Databa"
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", data_dir)
    config = {
        "roots": [{
            "id": "memory",
            "path": str(source_root),
            "class": "memory",
            "sources": [{"id": "oracle-project-ledger", "path": str(target)}],
        }]
    }
    monkeypatch.setattr(eye_database, "load_config", lambda: config)

    result = eye_database.record_file_event(target, "created")
    assert result["ok"] is True
    with sqlite3.connect(data_dir / "eye_memory_data_01.db") as conn:
        row = conn.execute(
            "SELECT source_id,relative_path FROM files"
        ).fetchone()
    assert row == ("oracle-project-ledger", "project_ledger.sqlite3")
