from __future__ import annotations

import base64
import gzip
import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from source.adapters import machine_ssh_target
from source.control import control_center_api as api
from source.indexing import eye, eye_query


def _base_config(tmp_path: Path, key_path: Path) -> dict:
    return {
        "schema_version": 2,
        "machine_hosts": {"main": "LETTERBLACK", "mini": "LetterBlack_Min", "oracle": "letterblack-oracle"},
        "machines": [
            {"id": "oracle", "hostname": "letterblack-oracle", "os": "Linux", "users": ["ubuntu"]},
            {"id": "main", "hostname": "LETTERBLACK", "os": "Windows", "ssh_target_id": "main-host", "users": ["Letterblack"]},
            {"id": "mini", "hostname": "LetterBlack_Min", "os": "Windows", "ssh_target_id": "mini-host-oracle", "users": ["prave"]},
        ],
        "roots": [
            {
                "id": "memory",
                "path": str(tmp_path / "memory"),
                "class": "memory",
                "source_class": "historical-memory",
                "authority": "historical",
                "enabled": True,
                "index": True,
                "git": False,
                "sources": [],
            }
        ],
        "ssh_targets": [
            {
                "id": "main-host",
                "caller": "letterblack-oracle",
                "host": "127.0.0.1",
                "port": 22010,
                "user": "Letterblack",
                "expected_hostname": "Letterblack",
                "identity_file": str(key_path),
                "default_workspace": "C:\\",
                "birdeye_root": "\\\\10.78.0.1\\Birdeye_MCP\\current",
                "transport": "lan-ssh",
            },
            {
                "id": "mini-host-oracle",
                "caller": "letterblack-oracle",
                "host": "127.0.0.1",
                "port": 22011,
                "user": "prave",
                "expected_hostname": "LetterBlack_Min",
                "identity_file": str(key_path),
                "default_workspace": "C:\\",
                "birdeye_root": "\\\\10.78.0.1\\Birdeye_MCP\\current",
                "transport": "lan-ssh",
            },
        ],
    }


def test_machine_identity_local_remote_and_explicit_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    key = tmp_path / "id_ed25519"
    key.write_text("dummy", encoding="utf-8")
    cfg = _base_config(tmp_path, key)

    # MAIN source on MAIN -> local
    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "LETTERBLACK")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "LETTERBLACK.local")
    assert machine_ssh_target.resolve_machine_identity("main", config=cfg)["status"] == "local"
    assert machine_ssh_target.resolve_machine_identity("Letterblack", config=cfg)["status"] == "local"

    # Arbitrary unknown hostname or IP must NOT be classified local or remote.
    unknown = machine_ssh_target.resolve_machine_identity("192.168.99.250", config=cfg)
    assert unknown["status"] == "unresolved"
    assert unknown["error"] == "SSH_TARGET_UNAVAILABLE"

    # Missing/corrupt configuration must report explicit error (never silent empty config).
    missing = machine_ssh_target.resolve_machine_identity("main", config_path=tmp_path / "missing.json")
    assert missing["status"] == "unresolved"
    assert missing["error"] == "SSH_TARGET_CONFIGURATION"
    assert "Failed to load configuration" in missing["message"]

    # Oracle source on Oracle -> local; MAIN & MINI on Oracle -> remote with preserved paths.
    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "letterblack-oracle")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "letterblack-oracle")
    assert machine_ssh_target.resolve_machine_identity("oracle", config=cfg)["status"] == "local"
    assert machine_ssh_target.resolve_machine_identity("main", config=cfg)["status"] == "remote"
    assert machine_ssh_target.resolve_machine_identity("mini", config=cfg)["status"] == "remote"

    win_src = eye.resolve_memory_source(
        {"id": "main-codex", "machine": "main", "path": r"C:\Users\Letterblack\.codex\sessions", "source_class": "agent-runtime"},
        registry_config=cfg,
    )
    assert win_src["resolution_status"] == "remote"
    assert win_src["path"] == r"C:\Users\Letterblack\.codex\sessions"
    assert win_src["source_category"] == "built-in-agent"

    # Linux path preserved when pointing at a remote Linux machine.
    cfg_from_win = _base_config(tmp_path, key)
    cfg_from_win["ssh_targets"].append({
        "id": "oracle-ssh", "caller": "LETTERBLACK", "host": "84.12.191.195", "port": 22,
        "user": "ubuntu", "expected_hostname": "letterblack-oracle", "identity_file": str(key),
    })
    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "LETTERBLACK")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "LETTERBLACK")
    linux_src = eye.resolve_memory_source(
        {"id": "oracle-codex", "machine": "oracle", "path": "/home/ubuntu/.codex/sessions", "source_class": "agent-runtime"},
        registry_config=cfg_from_win,
    )
    assert linux_src["resolution_status"] == "remote"
    assert linux_src["path"] == "/home/ubuntu/.codex/sessions"


def test_builtin_definitions_multiple_users_agents_and_missing_not_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    key = tmp_path / "id_ed25519"
    key.write_text("dummy", encoding="utf-8")
    cfg = _base_config(tmp_path, key)
    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "letterblack-oracle")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "letterblack-oracle")

    # Local multi-user probe with existing Codex for alice and missing agents for bob -> NOT FOUND cleanly.
    home_root = tmp_path / "homes"
    alice = home_root / "alice"
    bob = home_root / "bob"
    (alice / ".codex" / "sessions").mkdir(parents=True)
    bob.mkdir(parents=True)
    orig_path = eye.Path

    res = eye.resolve_builtin_agent_sources("oracle", users=["alice", "bob"], config=cfg)
    assert res["ok"] is True
    assert res["definitions_version"] == 1
    assert set(res["users"]) == {"alice", "bob"}
    assert all(item["status"] in {"FOUND", "NOT FOUND"} for item in res["sources"])
    assert any(item["status"] == "NOT FOUND" for item in res["sources"])

    # Unregistered machine -> explicit UNRESOLVED.
    unres = eye.resolve_builtin_agent_sources("unknown-box", config=cfg)
    assert unres["ok"] is False and unres["status"] == "UNRESOLVED"

    # SSH unavailable -> explicit SSH_TRANSPORT_UNAVAILABLE.
    def fail_ssh(*args, **kwargs):
        raise OSError("network unreachable")

    monkeypatch.setattr(machine_ssh_target.subprocess, "run", fail_ssh)
    down = eye.resolve_builtin_agent_sources("main", config=cfg)
    assert down["ok"] is False and down["error"] == "SSH_TRANSPORT_UNAVAILABLE"


def test_source_categories_idempotent_registration_and_custom_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    key = tmp_path / "id_ed25519"
    key.write_text("dummy", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "memory").mkdir()
    custom_dir = tmp_path / "my-logs"
    custom_dir.mkdir()
    cfg = _base_config(tmp_path, key)
    (tmp_path / "config/config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    (tmp_path / "config/eye_memory.json").write_text(json.dumps({"root": cfg["roots"][0]}), encoding="utf-8")
    (tmp_path / "config/eye_workspace.json").write_text(json.dumps({"roots": []}), encoding="utf-8")
    (tmp_path / "config/eye_skills.json").write_text(json.dumps({"root": None}), encoding="utf-8")

    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "letterblack-oracle")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "letterblack-oracle")
    monkeypatch.setattr(api, "ROOT", tmp_path)
    monkeypatch.setattr(api, "STATE", tmp_path / "state")
    (tmp_path / "state").mkdir()

    # Repeated registration produces zero duplicates.
    entries = [
        {"id": "oracle-ledger", "path": "state/project_ledger.sqlite3", "source_category": "birdeye-operational", "source_class": "decision-ledger"},
        {"id": "oracle-codex", "path": str(tmp_path / "codex"), "machine": "oracle", "source_category": "built-in-agent", "agent": "codex"},
    ]
    first = eye.upsert_memory_sources(entries, config_path=tmp_path / "config/config.json")
    second = eye.upsert_memory_sources(entries, config_path=tmp_path / "config/config.json")
    assert first["added"] == 2 and second["added"] == 0 and second["total"] == 2

    # Custom user source via control_center_api preserves custom-user category and rejects unknown machine.
    rev = api.root_revision((tmp_path / "config/config.json").read_bytes())
    bad = api.update_registry({"action": "add_source", "root_id": "memory", "id": "bad-src", "machine": "ghost-pc", "path": "/tmp", "revision": rev})
    assert bad["ok"] is False

    good_local = api.update_registry({"action": "add_source", "root_id": "memory", "id": "custom-local", "path": str(custom_dir), "revision": rev})
    assert good_local["ok"] is True

    rev2 = api.root_revision((tmp_path / "config/config.json").read_bytes())
    good_remote = api.update_registry({"action": "add_source", "root_id": "memory", "id": "custom-main", "machine": "main", "path": r"D:\CustomAgentLogs", "revision": rev2})
    assert good_remote["ok"] is True

    saved_sources = json.loads((tmp_path / "config/config.json").read_text(encoding="utf-8"))["roots"][0]["sources"]
    cats = {s["id"]: eye.classify_memory_source(s) for s in saved_sources}
    assert cats == {"oracle-ledger": "birdeye-operational", "oracle-codex": "built-in-agent", "custom-local": "custom-user", "custom-main": "custom-user"}


def test_indexing_operational_agent_active_wal_redaction_and_ssh_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    key = tmp_path / "id_ed25519"
    key.write_text("dummy", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "state").mkdir()
    (tmp_path / "eye_Databa").mkdir()
    mem_dir = tmp_path / "memory"
    mem_dir.mkdir()

    # Preserve existing canonical memory.db record.
    mdb = sqlite3.connect(str(mem_dir / "memory.db"))
    mdb.execute("CREATE TABLE messages(conversation_id TEXT, node_id TEXT, title TEXT, role TEXT, create_time_iso TEXT, content_text TEXT, is_reasoning INTEGER DEFAULT 0)")
    mdb.execute("INSERT INTO messages VALUES('legacy-conv','n1','Prior Chat','user','2026-10-01T00:00:00Z','Legacy orchid canonical record',0)")
    mdb.commit()
    mdb.close()

    # Active WAL operational ledger + journal.
    ledger = sqlite3.connect(str(tmp_path / "state/project_ledger.sqlite3"))
    ledger.execute("PRAGMA journal_mode=WAL")
    ledger.execute("CREATE TABLE tasks(task_id TEXT PRIMARY KEY, title TEXT, workspace TEXT, status TEXT, owner TEXT, intent TEXT, requirements_json TEXT, evidence_json TEXT, created_at TEXT, updated_at TEXT)")
    ledger.execute("CREATE TABLE owed_items(owed_id TEXT PRIMARY KEY, task_id TEXT, area TEXT, description TEXT, status TEXT, created_at TEXT, resolved_at TEXT)")
    ledger.execute("CREATE TABLE ledger_events(event_id TEXT PRIMARY KEY, task_id TEXT, event_type TEXT, payload_json TEXT, created_at TEXT)")
    ledger.execute("INSERT INTO tasks VALUES('task-1','Stabilize Memory','main','in_progress','agent','Operational decision test','[]','{}','2026-12-17T00:00:00Z','2026-12-17T00:00:00Z')")
    ledger.execute("INSERT INTO ledger_events VALUES('ev-1','task-1','recorded','{\"ok\":true}','2026-12-17T00:00:00Z')")
    ledger.commit()

    (tmp_path / "state/workspace_journal.jsonl").write_text(
        json.dumps({"timestamp": "2026-12-17T00:10:00Z", "workspace": "main", "task_id": "task-1", "argv": ["git", "status"], "classification": "LBE_ALLOW", "receipt_id": "receipt-1"}) + "\n",
        encoding="utf-8",
    )

    # Codex local rollout starting in home (/home/ubuntu -> UNRESOLVED project), then moving to project dir.
    codex_dir = tmp_path / "codex_local"
    codex_dir.mkdir()
    (codex_dir / "rollout-1.jsonl").write_text(
        json.dumps({"timestamp": "2026-12-17T00:20:00Z", "type": "session_meta", "payload": {"session_id": "cx-1", "cwd": "/home/ubuntu"}}) + "\n"
        + json.dumps({"timestamp": "2026-12-17T00:20:01Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "text", "text": "Check startup at C:\\Users\\prave\\.ssh\\birdeye_startup.py"}]}}) + "\n"
        + json.dumps({"timestamp": "2026-12-17T00:20:05Z", "type": "turn_context", "cwd": "/srv/Birdeye_MCP/current"}) + "\n"
        + json.dumps({"timestamp": "2026-12-17T00:20:06Z", "type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "text", "text": "Moved into /srv/Birdeye_MCP/current and verified."}]}}) + "\n",
        encoding="utf-8",
    )

    # Local agent transcript with secret + oversized text (>2400 chars).
    agy = tmp_path / "agy" / "sess-abc" / ".system_generated" / "logs"
    agy.mkdir(parents=True)
    secret_tok = "lin_api_1234567890ABCDEFGHIJKLMN"
    huge = "alpha " * 700
    (agy / "transcript.jsonl").write_text(
        json.dumps({"step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-17T01:00:00Z", "content": f"Use key {secret_tok} and {huge}"}) + "\n"
        + json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "created_at": "2026-12-17T01:00:05Z", "content": "Analyzed decision history cleanly."}) + "\n",
        encoding="utf-8",
    )

    cfg = _base_config(tmp_path, key)
    cfg["roots"][0]["sources"] = [
        {"id": "oracle-ledger", "path": "state/project_ledger.sqlite3", "source_category": "birdeye-operational", "source_class": "decision-ledger"},
        {"id": "oracle-journal", "path": "state/workspace_journal.jsonl", "source_category": "birdeye-operational", "source_class": "decision-ledger"},
        {"id": "oracle-codex", "path": str(codex_dir), "machine": "oracle", "source_category": "built-in-agent", "agent": "codex"},
        {"id": "oracle-agy", "path": str(tmp_path / "agy"), "source_category": "built-in-agent", "agent": "antigravity-cli"},
        {"id": "missing-src", "path": str(tmp_path / "does-not-exist"), "source_category": "built-in-agent", "agent": "cline"},
        {"id": "main-codex", "machine": "main", "path": r"C:\Users\Letterblack\.codex\sessions", "source_category": "built-in-agent", "agent": "codex"},
        {"id": "bad-machine", "machine": "mystery-host", "path": "/tmp/logs", "source_category": "custom-user"},
    ]
    (tmp_path / "config/config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    (tmp_path / "config/eye_memory.json").write_text(json.dumps({"root": cfg["roots"][0]}), encoding="utf-8")
    (tmp_path / "config/eye_workspace.json").write_text(json.dumps({"roots": []}), encoding="utf-8")
    (tmp_path / "config/eye_skills.json").write_text(json.dumps({"root": None}), encoding="utf-8")

    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "letterblack-oracle")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "letterblack-oracle")
    monkeypatch.setattr(eye, "EYE_ROOT", tmp_path)
    monkeypatch.setattr(eye, "EYE_CONFIG_PATH", tmp_path / "config/config.json")
    monkeypatch.setattr(eye, "EYE_WORKSPACE_PATH", tmp_path / "config/eye_workspace.json")
    monkeypatch.setattr(eye, "EYE_MEMORY_PATH", tmp_path / "config/eye_memory.json")
    monkeypatch.setattr(eye, "EYE_SKILLS_PATH", tmp_path / "config/eye_skills.json")
    monkeypatch.setattr(eye_query, "EYE_DATABASE_DIR", tmp_path / "eye_Databa")
    from source.indexing import eye_database
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", tmp_path / "eye_Databa")

    # Remote payload via verified SSH target.
    remote_rec = {"conversation_id": "codex-main-s1", "node_id": "msg-0", "title": "[main/built-in-agent/codex] Codex Main Run", "role": "assistant", "create_time_iso": "2026-12-17T02:00:00Z", "content_text": "Codex executed acceptance check on MAIN", "is_reasoning": 0, "_sid": "main-codex", "_spath": r"remote://main/C:\Users\Letterblack\.codex\sessions\r.jsonl"}
    payload_b64 = base64.b64encode(gzip.compress(json.dumps(remote_rec).encode())).decode("ascii")
    ok_env = json.dumps({"hostname": "Letterblack", "result": {"ok": True, "statuses": [{"id": "main-codex", "status": "FOUND", "files": 1, "records": 1}], "payload_b64": payload_b64}})

    monkeypatch.setattr(machine_ssh_target.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 0, stdout=f"BIRDEYE_SSH_MCP_RESULT_V1:{ok_env}\n", stderr=""))
    res1 = eye_query.rebuild_query_projection("memory")
    # Run twice -> incremental / zero duplicates.
    res2 = eye_query.rebuild_query_projection("memory")
    ledger.close()

    assert res1["ok"] is True and res1["documents"] == res2["documents"] == 9
    qconn = sqlite3.connect(str(tmp_path / "eye_Databa/eye_memory_query_01.db"))
    rows = qconn.execute("SELECT conversation_id, content_text, source_shard, session_context FROM embeddings WHERE namespace='memory'").fetchall()
    meta_status = {x["id"]: x for x in json.loads(qconn.execute("SELECT value FROM meta WHERE key='memory_sources_status'").fetchone()[0])}
    qconn.close()

    assert len(rows) == 9
    joined = "\n".join(r[1] for r in rows)
    assert "Legacy orchid canonical record" in joined
    assert "Operational decision test" in joined
    assert "LBE_ALLOW" in joined
    assert "Codex executed acceptance check on MAIN" in joined
    assert secret_tok not in joined and "[REDACTED]" in joined
    assert "...[truncated]" in joined
    assert meta_status["missing-src"]["status"] == "NOT FOUND"
    assert meta_status["bad-machine"]["status"] == "UNRESOLVED"

    # Session context preserves launch_cwd without inventing project_path, and captures cwd transition.
    cx_contexts = [json.loads(r[3]) for r in rows if r[2] == "oracle-codex" and r[3]]
    assert cx_contexts[0]["launch_cwd"] == "/home/ubuntu"
    assert cx_contexts[0]["project_association"] == "UNRESOLVED"
    assert cx_contexts[0]["project_path"] is None
    assert r"C:\Users\prave\.ssh\birdeye_startup.py" in cx_contexts[0]["referenced_paths"]
    assert cx_contexts[1]["project_path"] == "/srv/Birdeye_MCP/current"
    assert cx_contexts[1]["project_association"] == "RESOLVED"

    # Live query must serve from existing DB without triggering SSH when row_count > 0.
    monkeypatch.setattr(machine_ssh_target.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("SSH should not run on recall")))
    recalled = eye_query.memory_query("recall", query="LBE_ALLOW", k=3)
    assert recalled["ok"] is True and recalled["count"] >= 1
    assert any(r["source_shard"] == "oracle-journal" for r in recalled["results"])

    # Unscoped memory_sources returns bounded per-shard provenance summary (never unbounded row dump).
    summary = eye_query.memory_query("sources")
    assert summary["ok"] is True
    assert summary["scope"] == "summary"
    assert summary["total_rows"] >= 3
    shards = {item["source_shard"]: item for item in summary["results"]}
    assert "oracle-journal" in shards and shards["oracle-journal"]["rows"] >= 1
    assert "main-codex" in shards and shards["main-codex"]["rows"] >= 1
    assert isinstance(summary["configured_sources"], list) and summary["configured_sources"]

    # Scoped memory_sources returns bounded provenance rows for the requested conversation.
    first_cid = recalled["results"][0]["conversation_id"]
    scoped = eye_query.memory_query("sources", conversation_id=first_cid)
    assert scoped["ok"] is True and scoped["count"] >= 1
    assert all(r["conversation_id"] == first_cid for r in scoped["results"])
    assert all("content_text" not in r and "vec" not in r for r in scoped["results"])
    assert scoped["truncated"] is False

    # Unscoped timeline/conversation queries remain strictly bounded by limit.
    bounded = eye_query.memory_query("timeline", limit=1)
    assert bounded["ok"] is True and bounded["count"] == 1 and bounded["truncated"] is True

    # SSH failure and hostname mismatch both fail explicitly without claiming remote indexed.
    mismatch_env = json.dumps({"hostname": "WRONGHOST", "result": {"ok": True}})
    monkeypatch.setattr(machine_ssh_target.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 0, stdout=f"BIRDEYE_SSH_MCP_RESULT_V1:{mismatch_env}\n", stderr=""))
    eye_query.rebuild_query_projection("memory")
    qconn = sqlite3.connect(str(tmp_path / "eye_Databa/eye_memory_query_01.db"))
    mismatch_status = {x["id"]: x for x in json.loads(qconn.execute("SELECT value FROM meta WHERE key='memory_sources_status'").fetchone()[0])}
    qconn.close()
    assert mismatch_status["main-codex"]["status"] == "SSH_HOST_IDENTITY_MISMATCH"


def test_contextual_dedup_compact_project_correlation_and_incremental_lag_zero(tmp_path: Path, monkeypatch):
    key = tmp_path / "id_ed25519"
    key.write_text("dummy", encoding="utf-8")
    cfg = _base_config(tmp_path, key)
    mem_dir = tmp_path / "memory"
    mem_dir.mkdir(exist_ok=True)
    mdb = sqlite3.connect(str(mem_dir / "memory.db"))
    mdb.execute("CREATE TABLE messages(conversation_id TEXT, node_id TEXT, title TEXT, role TEXT, create_time_iso TEXT, content_text TEXT, is_reasoning INTEGER DEFAULT 0)")
    long_text = ("alpha preamble " * 45) + "UNIQUE_CONTEXTUAL_ANCHOR " + ("omega details " * 45)
    mdb.execute("INSERT INTO messages VALUES('dup-c1','n1','Dup 1','assistant','2026-12-17T00:00:00Z',?,0)", (long_text,))
    mdb.execute("INSERT INTO messages VALUES('dup-c2','n2','Dup 2','assistant','2026-12-17T00:01:00Z',?,0)", (long_text,))
    mdb.commit()
    mdb.close()

    agy_dir = tmp_path / "agy" / "sess-1" / ".system_generated" / "logs"
    agy_dir.mkdir(parents=True)
    transcript = agy_dir / "transcript.jsonl"
    transcript.write_text("\n".join([
        json.dumps({
            "step_index": 0, "type": "USER_INPUT", "created_at": "2026-12-17T01:00:00Z",
            "content": "Command Working Directory: C:/LBE-TUI-Lab\n<USER_REQUEST>\ninspect LBE-TUI-Lab acceptance\n</USER_REQUEST>",
        }),
        json.dumps({
            "step_index": 1, "type": "PLANNER_RESPONSE", "created_at": "2026-12-17T01:00:05Z",
            "response": "Checking UNIQUE_AGY_TOKEN inside LBE runtime",
        }),
    ]) + "\n", encoding="utf-8")

    journal = tmp_path / "state" / "workspace_journal.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text(json.dumps({"timestamp": "2026-12-17T02:00:00Z", "workspace": "main", "classification": "LBE_ALLOW", "argv": ["status"], "receipt_id": "r-inc-1"}) + "\n", encoding="utf-8")

    cfg["roots"][0]["sources"] = [
        {"id": "oracle-agy", "path": str(tmp_path / "agy"), "source_category": "built-in-agent", "machine": "local", "agent": "antigravity-cli", "enabled": True},
        {"id": "oracle-journal", "path": str(journal), "source_category": "birdeye-operational", "machine": "local", "enabled": True},
    ]
    (tmp_path / "config").mkdir(exist_ok=True)
    cfg_path = tmp_path / "config" / "config.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    (tmp_path / "config" / "eye_memory.json").write_text(json.dumps({"root": cfg["roots"][0]}), encoding="utf-8")
    (tmp_path / "config" / "eye_workspace.json").write_text(json.dumps({"roots": []}), encoding="utf-8")
    (tmp_path / "config" / "eye_skills.json").write_text(json.dumps({"root": None}), encoding="utf-8")

    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "letterblack-oracle")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "letterblack-oracle")
    monkeypatch.setattr(eye, "EYE_ROOT", tmp_path)
    monkeypatch.setattr(eye, "EYE_CONFIG_PATH", cfg_path)
    monkeypatch.setattr(eye, "EYE_WORKSPACE_PATH", tmp_path / "config/eye_workspace.json")
    monkeypatch.setattr(eye, "EYE_MEMORY_PATH", tmp_path / "config/eye_memory.json")
    monkeypatch.setattr(eye, "EYE_SKILLS_PATH", tmp_path / "config/eye_skills.json")
    monkeypatch.setattr(eye_query, "EYE_DATABASE_DIR", tmp_path / "eye_Databa")
    from source.indexing import eye_database
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", tmp_path / "eye_Databa")

    eye_query.rebuild_query_projection("memory")
    # 1. Duplicate content_hash collapsed to 1 result & bounded excerpt centers on query anchor.
    recalled = eye_query.memory_query("recall", query="UNIQUE_CONTEXTUAL_ANCHOR", k=5)
    assert recalled["count"] == 1
    hit = recalled["results"][0]
    assert hit["truncated"] is True and len(hit["content_text"]) <= 490
    assert "UNIQUE_CONTEXTUAL_ANCHOR" in hit["content_text"]

    # 2. Antigravity transcript resolves project_path across steps via Command Working Directory.
    agy_hits = eye_query.memory_query("recall", query="UNIQUE_AGY_TOKEN", k=5)
    assert agy_hits["count"] >= 1
    assert agy_hits["results"][0]["session_context"]["project_path"] == "C:/LBE-TUI-Lab"
    assert agy_hits["results"][0]["session_context"]["project_association"] == "RESOLVED"

    # 3. Canonical generation bump on local journal projects incrementally with lag == 0.
    journal.write_text(
        journal.read_text(encoding="utf-8")
        + json.dumps({"timestamp": "2026-12-17T02:01:00Z", "workspace": "main", "classification": "LBE_ALLOW", "argv": ["check"], "receipt_id": "r-inc-2"}) + "\n",
        encoding="utf-8",
    )
    ev = eye_database.record_file_event(journal, "modified")
    assert ev["ok"] is True

    proj = eye_query.project_pending_changes("memory")
    assert proj["ok"] is True and proj["lag"] == 0 and proj["replayed"] >= 1
    inc_hits = eye_query.memory_query("recall", query="r-inc-2", k=3)
    assert inc_hits["count"] >= 1


def test_oracle_sole_persistence_blocks_local_db_and_dot_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject .birdeye, .lbe, UNC SMB SQLite, and non-Oracle persistent DB creation."""
    from source.core.project_ledger import ProjectLedger
    from source.indexing import eye_database
    from source.mcp import mcp_server as bird

    key = tmp_path / "id_ed25519"
    key.write_text("dummy", encoding="utf-8")
    cfg = _base_config(tmp_path, key)
    (tmp_path / "config").mkdir(exist_ok=True)
    cfg_path = tmp_path / "config" / "config.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

    # 1. Forbidden .birdeye and .lbe storage paths never get created or opened.
    for forbidden in (tmp_path / ".birdeye" / "state", tmp_path / ".lbe" / "state"):
        with pytest.raises(PermissionError):
            machine_ssh_target.validate_persistent_storage_path(forbidden, config_path=cfg_path)
        with pytest.raises(PermissionError):
            ProjectLedger(forbidden)
        assert not forbidden.exists()
        assert not forbidden.parent.exists()

    # 2. Direct SMB/UNC SQLite storage is always rejected.
    with pytest.raises(PermissionError):
        machine_ssh_target.validate_persistent_storage_path(
            r"\\10.78.0.1\Birdeye_MCP\current\state\workspace.db",
            config_path=cfg_path,
        )

    # 3. On execution clients (host != oracle in config.json), persistent DB initialization fails closed.
    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "LetterBlack_Min")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "LetterBlack_Min")
    monkeypatch.delenv("BIRDEYE_EPHEMERAL_EXECUTION", raising=False)
    monkeypatch.setattr(eye_query, "ROOT", tmp_path)
    monkeypatch.setattr(eye_query, "EYE_DATABASE_DIR", tmp_path / "eye_Databa")
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", tmp_path / "eye_Databa")
    import agent
    monkeypatch.setattr(agent, "CONFIG_PATH", cfg_path)
    monkeypatch.setattr(agent, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(agent, "DATABASE_PATH", tmp_path / "state" / "workspace.db")

    for target_call in (
        lambda: ProjectLedger(tmp_path / "state"),
        lambda: eye_query.connect_query("memory"),
        lambda: agent.open_database(),
    ):
        with pytest.raises(PermissionError):
            target_call()
    assert not (tmp_path / "state").exists()
    assert not (tmp_path / "eye_Databa").exists()

    # 4. Importing mcp_server lazily avoids creating project_ledger.sqlite3 at import time.
    assert bird is not None
    # Restore ORACLE host identity for ephemeral check.
    monkeypatch.setattr(machine_ssh_target.socket, "gethostname", lambda: "letterblack-oracle")
    monkeypatch.setattr(machine_ssh_target.socket, "getfqdn", lambda: "letterblack-oracle")
    resolved_ok = machine_ssh_target.validate_persistent_storage_path(tmp_path / "state", config_path=cfg_path)
    assert resolved_ok == (tmp_path / "state").resolve()


def test_shared_project_memory_plans_recall_sources_and_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Query configured shared Project Memory plans via recall/search/sources/message without exposing keys."""
    from source.adapters import shared_memory_plans
    from source.indexing import eye_database

    chat_dir = tmp_path / "chat_&_Session"
    chat_dir.mkdir()
    local_log = tmp_path / "notes" / "workspace_journal.jsonl"
    local_log.parent.mkdir()
    local_log.write_text(
        json.dumps({"timestamp": "2026-12-17T10:00:00Z", "workspace": "main", "classification": "LBE_ALLOW", "argv": ["BirdEye", "plan"], "receipt_id": "local-plan-1"}) + "\n",
        encoding="utf-8",
    )
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    secret_key = "test-shared-memory-secret-value-0001"
    (state_dir / "shared_memory_plans.json").write_text(
        json.dumps({
            "url": f"https://memory-plans.example.invalid/shared#{secret_key}",
            "key_header": "X-Memory-Key",
        }),
        encoding="utf-8",
    )

    monkeypatch.setenv("BIRDEYE_STATE_ROOT", str(state_dir))
    monkeypatch.setattr(eye_query, "EYE_DATABASE_DIR", tmp_path / "eye_Databa")
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", tmp_path / "eye_Databa")
    test_cfg = {
        "roots": [
            {
                "id": "memory",
                "path": str(chat_dir),
                "class": "memory",
                "enabled": True,
                "index": True,
                "sources": [
                    {"id": "local-notes", "path": str(local_log), "source_category": "birdeye-operational", "enabled": True},
                    {
                        "id": "project-memory-plans",
                        "kind": "remote-mcp-memory",
                        "state_config": "shared_memory_plans.json",
                        "source_category": "project-memory-plans",
                        "source_class": "project-plans",
                        "enabled": True,
                    },
                ],
            }
        ]
    }
    monkeypatch.setattr(eye, "load_config", lambda: test_cfg)
    monkeypatch.setattr(eye_database, "load_config", lambda: test_cfg)

    rec_id = "a" * 64
    observed_headers: dict[str, str] = {}

    class FakeResp:
        def __init__(self, body: dict):
            self._raw = json.dumps(body).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit: int = -1):
            return self._raw

    def fake_urlopen(req, timeout=6.0):
        observed_headers.update(dict(req.header_items()))
        rpc = json.loads(req.data.decode("utf-8"))
        name = rpc["params"]["name"]
        if name == "search_memory":
            return FakeResp({
                "jsonrpc": "2.0",
                "id": rpc["id"],
                "result": {
                    "content": [{
                        "type": "text",
                        "text": json.dumps({
                            "matches": [{
                                "id": rec_id,
                                "title": "Manual mark",
                                "locator": "Architectural plan 2026-12-17",
                                "url": "",
                                "status": "manually marked",
                                "passage": "Oracle owns persistent BirdEye state; plans remain queryable through Memory." * 10,
                            }]
                        }),
                    }]
                },
            })
        if name == "get_history_record":
            return FakeResp({
                "jsonrpc": "2.0",
                "id": rpc["id"],
                "result": {
                    "content": [{
                        "type": "text",
                        "text": json.dumps({
                            "id": rec_id,
                            "title": "Architectural plan",
                            "locator": "Architectural plan 2026-12-17",
                            "url": "",
                            "status": "manually marked",
                            "passage": "Full architectural plan text from Project Memory.",
                        }),
                    }]
                },
            })
        raise AssertionError(f"Unexpected MCP call: {name}")

    monkeypatch.setattr(shared_memory_plans.urllib.request, "urlopen", fake_urlopen)

    sources_out = eye_query.memory_query("sources")
    assert sources_out["ok"] is True
    assert secret_key not in json.dumps(sources_out)
    assert any(
        item.get("source_shard") == "project-memory-plans" and item.get("status") == "READY"
        for item in sources_out["results"]
    )

    recall_out = eye_query.memory_query("recall", query="BirdEye plan", k=5)
    assert recall_out["ok"] is True
    assert observed_headers.get("X-memory-key") == secret_key
    assert secret_key not in json.dumps(recall_out)
    plan_hits = [r for r in recall_out["results"] if r.get("source_shard") == "project-memory-plans"]
    assert len(plan_hits) == 1
    assert plan_hits[0]["node_id"] == rec_id
    assert plan_hits[0]["authority"] == "project-memory-plans"
    assert plan_hits[0]["truncated"] is True

    msg_out = eye_query.memory_query("message", conversation_id=plan_hits[0]["conversation_id"], node_id=rec_id)
    assert msg_out["ok"] is True and msg_out["count"] == 1
    assert "Full architectural plan text" in msg_out["results"][0]["content_text"]
    assert secret_key not in json.dumps(msg_out)

    # Unavailable remote endpoint must degrade with a warning rather than breaking local memory recall.
    monkeypatch.setattr(
        shared_memory_plans.urllib.request,
        "urlopen",
        lambda req, timeout=6.0: (_ for _ in ()).throw(TimeoutError("timed out")),
    )
    degraded = eye_query.memory_query("search", query="BirdEye plan", k=5)
    assert degraded["ok"] is True and degraded["count"] >= 1
    assert any("project-memory-plans" in w for w in degraded.get("warnings", []))


def test_session_correlation_uses_active_cwd_when_project_path_is_missing():
    conn = sqlite3.connect(":memory:")
    row = {
        "conversation_id": "codex-main-active-cwd",
        "session_context": json.dumps({
            "machine_id": "main",
            "agent_id": "codex",
            "session_id": "session-1",
            "launch_cwd": "/home/ubuntu",
            "active_cwd": "/srv/Birdeye_MCP/current",
            "project_path": None,
            "project_association": "UNRESOLVED",
        }),
        "content_text": "Continuing the BirdEye workspace task",
    }
    correlated = eye_query._correlate_session_context(
        row, known_roots=[], conv_cache={}, conn=conn
    )
    conn.close()
    assert correlated is not None
    assert correlated["project_path"] == "/srv/Birdeye_MCP/current"
    assert correlated["project_association"] == "RESOLVED"
