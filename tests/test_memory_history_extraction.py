import json
import sqlite3

from source.indexing import eye_query


def _extract(path, source_id):
    meta = {
        "id": source_id,
        "machine": "oracle",
        "agent": "birdeye",
        "source_category": "birdeye-operational",
    }
    return list(eye_query._LOCAL_EXTRACTOR_NS["extract_records_for_file"](path, meta))


def test_execution_events_jsonl_is_first_class_and_keeps_execution_identity(tmp_path):
    run = tmp_path / "execution-1"
    run.mkdir()
    receipt = {
        "execution_id": "exec-1",
        "task_id": "task-1",
        "workspace": "oracle",
    }
    (run / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    events = run / "events.jsonl"
    event = {
        "execution_id": "exec-1",
        "sequence": 7,
        "event": "command.completed",
        "timestamp": "2026-12-20T12:00:00Z",
        "argv": ["pytest", "-q"],
        "exit_code": 0,
        "stdout_sha256": "abc123",
    }
    events.write_text(json.dumps(event) + chr(10), encoding="utf-8")

    eligible = eye_query._LOCAL_EXTRACTOR_NS["_eligible_files_under"](run)
    assert events in eligible

    records = _extract(events, "oracle-gateway-execution-receipts")
    assert len(records) == 1
    record = records[0]
    assert record["conversation_id"] == "execution-task-1"
    assert record["node_id"] == "event-exec-1-7"
    assert "command.completed" in record["title"]
    assert "pytest" in record["content_text"]
    assert "stdout_sha256" in record["content_text"]


def test_ledger_jsonl_and_sqlite_share_stable_event_identity(tmp_path):
    payload = {"requirement_id": "req-1", "status": "verified"}
    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    event = {
        "event_id": "evt-1",
        "task_id": "task-1",
        "kind": "test_report.recorded",
        "created_at": "2026-12-20T12:00:00Z",
        "payload": payload,
        "payload_sha256": "payload-hash",
    }
    jsonl = tmp_path / "project_ledger.jsonl"
    jsonl.write_text(json.dumps(event) + chr(10), encoding="utf-8")

    db = tmp_path / "project_ledger.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE tasks (task_id TEXT, created_at TEXT, title TEXT, workspace TEXT, "
            "status TEXT, owner TEXT, intent TEXT, requirements_json TEXT, evidence_json TEXT, updated_at TEXT)"
        )
        conn.execute(
            "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("task-1", "2026-12-20T11:00:00Z", "Test task", "oracle", "active", "agent",
             "verify requirement evidence", "[]", "{}", "2026-12-20T12:00:00Z"),
        )
        conn.execute(
            "CREATE TABLE ledger_events (event_id TEXT, task_id TEXT, kind TEXT, "
            "payload_json TEXT, payload_sha256 TEXT, created_at TEXT)"
        )
        conn.execute(
            "INSERT INTO ledger_events VALUES (?, ?, ?, ?, ?, ?)",
            ("evt-1", "task-1", "test_report.recorded", payload_json, "payload-hash", "2026-12-20T12:00:00Z"),
        )

    jsonl_records = _extract(jsonl, "oracle-project-ledger-jsonl")
    sqlite_records = _extract(db, "oracle-project-ledger")
    jsonl_event = next(r for r in jsonl_records if r["node_id"] == "event-evt-1")
    sqlite_event = next(r for r in sqlite_records if r["node_id"] == "event-evt-1")

    assert jsonl_event["conversation_id"] == sqlite_event["conversation_id"] == "ledger-task-task-1"
    assert jsonl_event["node_id"] == sqlite_event["node_id"] == "event-evt-1"
    assert "test_report.recorded" in sqlite_event["title"]
    assert "payload-hash" in jsonl_event["content_text"]
    assert jsonl_event["content_text"] == sqlite_event["content_text"]
