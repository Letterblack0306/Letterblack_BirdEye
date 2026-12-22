from __future__ import annotations

import json
from pathlib import Path

import agent


def _context(tmp_path: Path) -> agent.Context:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({
            "roots": [{"id": "demo", "path": str(workspace), "class": "workspace"}],
        }),
        encoding="utf-8",
    )
    governance = tmp_path / "governance.json"
    governance.write_text(json.dumps({}), encoding="utf-8")
    return agent.Context(
        config={"max_file_bytes": 5_000_000},
        governance={},
        roots=(agent.KnowledgeRoot("demo", workspace.resolve(), "workspace"),),
    )


def _use_database(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(agent, "SUMMARY_PATH", tmp_path / "state" / "summary.json")
    monkeypatch.setattr(agent, "PROGRESS_PATH", tmp_path / "state" / "progress.json")
    monkeypatch.setattr(agent, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(agent, "DATABASE_PATH", tmp_path / "state" / "workspace.db")
    monkeypatch.setattr(agent, "LAST_SEARCH_PATH", tmp_path / "state" / "last_search.json")


def test_search_uses_indexed_content_and_path_prefix_without_reading_files(tmp_path, monkeypatch):
    _use_database(tmp_path, monkeypatch)
    context = _context(tmp_path)
    connection = agent.open_database()
    connection.execute(
        """
        INSERT INTO files(
            root,path,physical_path,size,modified_ns,sha256,content,hash_status,error,
            first_seen_at,last_seen_at,last_seen_run
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            "demo",
            "demo/runtime/authorization.js",
            str(tmp_path / "does-not-exist.js"),
            64,
            1,
            "a" * 64,
            "authorization resolver handles MCP event transport",
            "cached",
            None,
            agent.utc_now(),
            agent.utc_now(),
            "run-1",
        ),
    )
    connection.commit()
    connection.close()

    result = agent.search_workspace(
        context,
        "authorization resolver",
        path_prefix="runtime",
    )

    assert result["result_count"] == 1
    assert result["results"][0]["path"] == "demo/runtime/authorization.js"
    assert result["results"][0]["content_status"] == "cached"
    assert result["results"][0]["version_status"] == "indexed"
    assert result["applied_filters"]["path_prefix"] == "runtime"


def test_search_freshness_refreshes_changed_indexed_file(tmp_path, monkeypatch):
    _use_database(tmp_path, monkeypatch)
    context = _context(tmp_path)
    source = tmp_path / "workspace" / "runtime.js"
    source.write_text("old content", encoding="utf-8")
    stat = source.stat()
    connection = agent.open_database()
    connection.execute(
        """
        INSERT INTO files(
            root,path,physical_path,size,modified_ns,sha256,content,hash_status,error,
            first_seen_at,last_seen_at,last_seen_run
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            "demo",
            "demo/runtime.js",
            str(source),
            stat.st_size,
            stat.st_mtime_ns,
            agent.sha256_file(source),
            "old content",
            "hashed",
            None,
            agent.utc_now(),
            agent.utc_now(),
            "run-1",
        ),
    )
    connection.commit()
    connection.close()

    source.write_text("authorization resolver", encoding="utf-8")
    result = agent.search_workspace(context, "authorization resolver", verify_freshness=True)

    assert result["result_count"] == 1
    item = result["results"][0]
    assert item["version_status"] == "refreshed"
    assert item["content_status"] == "cached"
    assert item["sha256"] == agent.sha256_file(source)

    connection = agent.open_database()
    row = connection.execute(
        "SELECT content, sha256 FROM files WHERE root=? AND path=?",
        ("demo", "demo/runtime.js"),
    ).fetchone()
    connection.close()
    assert row["content"] == "authorization resolver"
    assert row["sha256"] == item["sha256"]

def test_retired_legacy_search_uses_projection_only(tmp_path, monkeypatch):
    from source.indexing import eye_query

    _use_database(tmp_path, monkeypatch)
    context = _context(tmp_path)
    source = context.roots[0].path / "cloud.txt"
    source.write_text("canonical cloud search needle", encoding="utf-8")
    agent.trace_workspace(context)
    import sqlite3
    projection = tmp_path / "eye_Databa" / "eye_workspace_query_01.db"
    projection.parent.mkdir()
    with sqlite3.connect(agent.DATABASE_PATH) as source_db, sqlite3.connect(projection) as target:
        source_db.backup(target)
    source_db.close()
    target.close()
    monkeypatch.setattr(agent, "legacy_storage_retired", lambda: True)
    def open_projection(domain):
        assert domain == "workspace"
        conn = sqlite3.connect(projection)
        conn.row_factory = sqlite3.Row
        return conn
    monkeypatch.setattr(eye_query, "connect_query", open_projection)

    def forbidden_legacy_open():
        raise AssertionError("cloud search must not use the legacy database")

    monkeypatch.setattr(agent, "open_database", forbidden_legacy_open)
    result = agent.search_workspace(context, "canonical cloud search needle")
    assert result["result_count"] == 1
    assert result["results"][0]["path"] == "demo/cloud.txt"
    assert "canonical cloud search needle" in result["results"][0]["snippet"]


def test_excluded_root_search_uses_live_filesystem_without_index(tmp_path, monkeypatch):
    _use_database(tmp_path, monkeypatch)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    proj = workspace / "proj"
    proj.mkdir()
    (proj / "app.py").write_text("def run():\n    return 'project_needle_alpha'\n", encoding="utf-8")
    nm = workspace / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    (nm / "ignored.js").write_text("project_needle_alpha", encoding="utf-8")

    context = agent.Context(
        config={"max_file_bytes": 5_000_000},
        governance={},
        roots=(agent.KnowledgeRoot("demo", workspace.resolve(), "workspace", enabled=True, index_enabled=False),),
    )

    result = agent.search_workspace(context, "project_needle_alpha")

    assert result["search_completed"] is True
    assert result["search_mode"] == "live"
    assert result["live_fallback_roots"] == ["demo"]
    assert result["result_count"] == 1
    assert result["results"][0]["path"] == "demo/proj/app.py"
    assert result["results"][0]["version_status"] == "live"
    assert result["results"][0]["evidence_class"] == "LIVE_FILE_VERIFIED"
    assert result["results"][0]["line"] == 2


def test_retired_legacy_without_query_db_still_searches_excluded_root_live(tmp_path, monkeypatch):
    _use_database(tmp_path, monkeypatch)
    monkeypatch.delenv("BIRDEYE_EYE_DATA_DIR", raising=False)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "notes.md").write_text("excluded root live search needle", encoding="utf-8")
    context = agent.Context(
        config={"max_file_bytes": 5_000_000},
        governance={},
        roots=(agent.KnowledgeRoot("demo", workspace.resolve(), "workspace", enabled=True, index_enabled=False),),
    )
    monkeypatch.setattr(agent, "legacy_storage_retired", lambda: True)

    result = agent.search_workspace(context, "excluded root live search needle")

    assert result["search_completed"] is True
    assert result["search_mode"] == "live"
    assert result["result_count"] == 1
    assert result["results"][0]["path"] == "demo/notes.md"


def test_hybrid_search_combines_indexed_and_excluded_roots(tmp_path, monkeypatch):
    _use_database(tmp_path, monkeypatch)
    indexed_dir = tmp_path / "indexed_ws"
    live_dir = tmp_path / "live_ws"
    indexed_dir.mkdir()
    live_dir.mkdir()
    (live_dir / "live.py").write_text("shared_hybrid_token = True\n", encoding="utf-8")

    connection = agent.open_database()
    connection.execute(
        """
        INSERT INTO files(
            root,path,physical_path,size,modified_ns,sha256,content,hash_status,error,
            first_seen_at,last_seen_at,last_seen_run
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            "idx",
            "idx/indexed.py",
            str(indexed_dir / "indexed.py"),
            32,
            1,
            "b" * 64,
            "shared_hybrid_token = False",
            "cached",
            None,
            agent.utc_now(),
            agent.utc_now(),
            "run-1",
        ),
    )
    connection.commit()
    connection.close()

    context = agent.Context(
        config={"max_file_bytes": 5_000_000},
        governance={},
        roots=(
            agent.KnowledgeRoot("idx", indexed_dir.resolve(), "workspace", enabled=True, index_enabled=True),
            agent.KnowledgeRoot("live", live_dir.resolve(), "workspace", enabled=True, index_enabled=False),
        ),
    )

    result = agent.search_workspace(context, "shared_hybrid_token")

    assert result["search_completed"] is True
    assert result["search_mode"] == "hybrid"
    assert result["indexed_roots"] == ["idx"]
    assert result["live_fallback_roots"] == ["live"]
    assert {item["path"] for item in result["results"]} == {"idx/indexed.py", "live/live.py"}


def test_disabled_root_is_not_searched_by_live_fallback(tmp_path, monkeypatch):
    _use_database(tmp_path, monkeypatch)
    workspace = tmp_path / "disabled_ws"
    workspace.mkdir()
    (workspace / "secret.py").write_text("disabled_root_needle", encoding="utf-8")
    context = agent.Context(
        config={"max_file_bytes": 5_000_000},
        governance={},
        roots=(agent.KnowledgeRoot("off", workspace.resolve(), "workspace", enabled=False, index_enabled=False),),
    )

    result = agent.search_workspace(context, "disabled_root_needle")

    assert result["search_completed"] is True
    assert result["result_count"] == 0
    assert result["outcome"] == "scope_empty"


def test_concurrent_last_search_writers_use_distinct_temporary_files(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    target = tmp_path / "last_search.json"
    barrier = Barrier(2)
    original_replace = Path.replace

    def concurrent_replace(self, destination):
        barrier.wait(timeout=5)
        return original_replace(self, destination)

    monkeypatch.setattr(Path, "replace", concurrent_replace)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda i: agent.write_json(target, {"writer": i}), (1, 2)))
    assert json.loads(target.read_text())["writer"] in (1, 2)
    assert list(tmp_path.iterdir()) == [target]


def test_search_failure_is_not_reported_as_success(tmp_path, monkeypatch):
    from source.mcp.mcp_server import _add_contract_receipt
    _use_database(tmp_path, monkeypatch)
    context = _context(tmp_path)
    original_write = agent.write_json

    def fail_last_search(path, value):
        if path == agent.LAST_SEARCH_PATH:
            raise OSError("isolated last-search write failure")
        return original_write(path, value)

    monkeypatch.setattr(agent, "write_json", fail_last_search)
    result = _add_contract_receipt(agent.search_workspace(context, "needle"))
    assert result["ok"] is False
    assert result["search_completed"] is False
    assert result["status"] == "NOT WORKING"
    assert "isolated last-search write failure" in result["error"]
