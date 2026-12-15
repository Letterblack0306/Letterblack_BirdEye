from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import agent
from audit_controller import RuleResult
from lbe_guard_inspector.evidence_service import EvidenceService
from lbe_guard_inspector.guard_runner import GuardRunner
from lbe_guard_inspector.runtime.governed_coding import (
    build_workspace_create_candidate_text_handler,
    build_workspace_patch_handler,
    build_workspace_write_text_handler,
    classify_governance_fields,
    workspace_create_candidate_text_spec,
    workspace_patch_spec,
    workspace_write_text_spec,
)
from lbe_guard_inspector.runtime.mode_controller import ModeRequest, resolve_mode
from lbe_guard_inspector.runtime.tool_orchestration import (
    GovernedToolOrchestrator,
    ToolExecutionContext,
    ToolReceiptStatus,
    ToolRegistry,
    ToolRequest,
    build_workspace_glob_handler,
    build_workspace_list_handler,
    build_workspace_read_handler,
    build_workspace_search_handler,
    workspace_glob_spec,
    workspace_list_spec,
    workspace_read_spec,
    workspace_search_spec,
)


def _bind_isolated_runtime(tmp_path: Path, monkeypatch, governance: dict) -> Path:
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "outside").mkdir(parents=True)
    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True)
    cfg = tmp_path / "config.json"
    gov = tmp_path / "governance.json"
    cfg.write_text(
        json.dumps({"knowledge_roots": [{"name": "testroot", "path": str(ws)}], "max_file_bytes": 1_000_000}),
        encoding="utf-8",
    )
    gov.write_text(json.dumps(governance), encoding="utf-8")
    monkeypatch.setattr(agent, "STATE_DIR", state_dir)
    monkeypatch.setattr(agent, "CONFIG_PATH", cfg)
    monkeypatch.setattr(agent, "GOVERNANCE_PATH", gov)
    monkeypatch.setattr(agent, "DATABASE_PATH", state_dir / "workspace.db")
    monkeypatch.setattr(agent, "PROGRESS_PATH", state_dir / "trace_progress.json")
    monkeypatch.setattr(agent, "SUMMARY_PATH", state_dir / "workspace_trace.json")
    monkeypatch.setattr(agent, "LAST_SEARCH_PATH", state_dir / "last_search.json")
    agent.open_database().close()
    return ws


def test_read_policy_is_consistently_enforced_across_all_retrieval_paths(tmp_path: Path, monkeypatch) -> None:
    ws = _bind_isolated_runtime(
        tmp_path,
        monkeypatch,
        {
            "allowed_read_paths": ["src"],
            "allowed_write_paths": [],
            "forbidden_globs": ["**/.env", "**/secrets*", "**/credentials*", "**/*.key"],
            "max_changed_files": 0,
            "max_patch_bytes": 0,
        },
    )
    (ws / "src/allowed.txt").write_text("alpha_allowed_marker_111\n", encoding="utf-8")
    (ws / "src/secrets.json").write_text('{"secret": "beta_secret_marker_222"}\n', encoding="utf-8")
    (ws / "src/credentials.txt").write_text("gamma_cred_marker_333\n", encoding="utf-8")
    (ws / "src/.env").write_text("DELTA_ENV_MARKER_444=1\n", encoding="utf-8")
    (ws / "src/private.key").write_text("EPSILON_KEY_MARKER_555\n", encoding="utf-8")
    (ws / "outside/other.txt").write_text("ZETA_OUTSIDE_MARKER_666\n", encoding="utf-8")

    es = EvidenceService()
    reg = ToolRegistry()
    reg.register(workspace_read_spec(), build_workspace_read_handler(es))
    reg.register(workspace_search_spec(), build_workspace_search_handler(es))
    reg.register(workspace_list_spec(), build_workspace_list_handler())
    reg.register(workspace_glob_spec(), build_workspace_glob_handler())
    orch = GovernedToolOrchestrator(registry=reg)
    audit_mode = resolve_mode(ModeRequest(intent="inspect", permission="audit_only", runtime_policy="audit"))
    tctx = ToolExecutionContext(
        mode_decision=audit_mode,
        workspace_id="ws-read-policy",
        workspace_root=ws,
        configured_root_id="testroot",
    )

    # Allowed file succeeds everywhere
    allowed_read = orch.invoke(ToolRequest("op-read-ok", "workspace.read", {"path": "src/allowed.txt"}, tctx))
    assert allowed_read.status is ToolReceiptStatus.EXECUTED
    assert len(allowed_read.evidence) == 1
    assert allowed_read.evidence[0]["metadata"]["relative_path"] == "src/allowed.txt"

    # Protected & out-of-allowlist files are denied across EVERY path
    denied_cases = [
        ("src/secrets.json", "beta_secret_marker_222"),
        ("src/credentials.txt", "gamma_cred_marker_333"),
        ("src/.env", "DELTA_ENV_MARKER_444"),
        ("src/private.key", "EPSILON_KEY_MARKER_555"),
        ("outside/other.txt", "ZETA_OUTSIDE_MARKER_666"),
    ]
    for rel, marker in denied_cases:
        # 1. EvidenceService diagnostic
        diag = es.build_evidence_package(
            task_id=f"diag-{rel}",
            query=marker,
            workspace_id="ws-read-policy",
            workspace_root=str(ws),
            retrieval_mode="diagnostic",
        )
        assert diag["current_workspace_evidence"] == [], f"diagnostic leaked {rel}"

        # 2. EvidenceService guard
        guard = es.build_evidence_package(
            task_id=f"guard-{rel}",
            query=rel,
            workspace_id="ws-read-policy",
            workspace_root=str(ws),
            retrieval_mode="guard",
            rule_id="generic.check",
            path_patterns=[rel],
        )
        assert guard["current_workspace_evidence"] == [], f"guard leaked {rel}"

        # 3. workspace.read fails closed with GovernanceError
        read_receipt = orch.invoke(ToolRequest(f"op-read-{rel}", "workspace.read", {"path": rel}, tctx))
        assert read_receipt.status is ToolReceiptStatus.FAILED, f"workspace.read allowed {rel}"
        assert "GovernanceError" in str(read_receipt.error_message)
        assert read_receipt.evidence == ()

        # 4. workspace.search never returns restricted file
        search_receipt = orch.invoke(ToolRequest(f"op-search-{rel}", "workspace.search", {"query": marker}, tctx))
        assert search_receipt.status is ToolReceiptStatus.EXECUTED
        assert search_receipt.output["current_result_count"] == 0

        # 5. GuardRunner never embeds restricted file into current_workspace_evidence
        runner = GuardRunner(
            evidence_service=es,
            rule_runner=lambda pack_id, rule_id, _ctx, params: RuleResult(
                rule_id=rule_id, status="passed", message="ok", evidence={}
            ),
        )
        gr = runner.run(
            problem=f"inspect {rel}",
            workspace_root=str(ws),
            workspace_id="ws-read-policy",
            pack_id="generic",
            rule_id="generic.check",
            retrieval_mode="guard",
            query=rel,
            path_patterns=[rel],
        )
        assert gr["evidence_package"]["current_workspace_evidence"] == [], f"GuardRunner leaked {rel}"

    # workspace.list and workspace.glob hide forbidden and unallowlisted files
    listed = orch.invoke(ToolRequest("op-list-src", "workspace.list", {"path": "src"}, tctx))
    assert listed.status is ToolReceiptStatus.EXECUTED
    assert [e["name"] for e in listed.output["entries"]] == ["allowed.txt"]

    globbed = orch.invoke(ToolRequest("op-glob-all", "workspace.glob", {"pattern": "**/*"}, tctx))
    assert globbed.status is ToolReceiptStatus.EXECUTED
    matched_files = [m["path"] for m in globbed.output["matches"] if m["type"] == "file"]
    assert matched_files == ["src/allowed.txt"]


def test_cumulative_changed_files_and_patch_bytes_are_enforced_across_orchestrator_session(
    tmp_path: Path, monkeypatch
) -> None:
    ws = _bind_isolated_runtime(
        tmp_path,
        monkeypatch,
        {
            "allowed_read_paths": ["."],
            "allowed_write_paths": ["src"],
            "forbidden_globs": [],
            "max_changed_files": 1,
            "max_patch_bytes": 50,
        },
    )
    reg = ToolRegistry()
    reg.register(workspace_write_text_spec(), build_workspace_write_text_handler())
    reg.register(workspace_patch_spec(), build_workspace_patch_handler())
    reg.register(workspace_create_candidate_text_spec(), build_workspace_create_candidate_text_handler())
    orch = GovernedToolOrchestrator(registry=reg)
    coding = resolve_mode(ModeRequest(intent="modify_code", permission="write_allowed", runtime_policy="development"))
    tctx = ToolExecutionContext(
        mode_decision=coding,
        workspace_id="ws-cum",
        workspace_root=ws,
        configured_root_id="testroot",
    )

    # First write of 20 bytes on src/a.txt succeeds (1 file, 20 bytes used)
    r1 = orch.invoke(ToolRequest("op-1", "workspace.write_text", {"path": "src/a.txt", "content": "a" * 20}, tctx))
    assert r1.status is ToolReceiptStatus.EXECUTED
    sha_a = r1.output["sha256"]

    # Idempotent replay of op-1 does not double-count
    r1_replay = orch.invoke(ToolRequest("op-1", "workspace.write_text", {"path": "src/a.txt", "content": "a" * 20}, tctx))
    assert r1_replay is r1
    assert orch.cumulative_mutation_usage() == (frozenset({"src/a.txt"}), 20)

    # Second distinct file src/b.txt fails cumulative max_changed_files=1
    r2_file = orch.invoke(ToolRequest("op-2", "workspace.write_text", {"path": "src/b.txt", "content": "b" * 10}, tctx))
    assert r2_file.status is ToolReceiptStatus.FAILED
    assert "cumulative changed files (2) exceeds active max_changed_files (1)" in r2_file.error_message
    assert not (ws / "src/b.txt").exists()

    # Updating SAME file src/a.txt with 20 more bytes stays within 1 file and 40/50 bytes -> succeeds
    r3_same = orch.invoke(
        ToolRequest("op-3", "workspace.patch", {"path": "src/a.txt", "content": "c" * 20, "expected_sha256": sha_a}, tctx)
    )
    assert r3_same.status is ToolReceiptStatus.EXECUTED
    sha_a2 = r3_same.output["sha256"]
    assert orch.cumulative_mutation_usage() == (frozenset({"src/a.txt"}), 40)

    # Another 15-byte update on src/a.txt would total 55 > 50 cumulative patch bytes -> fails
    r4_bytes = orch.invoke(
        ToolRequest("op-4", "workspace.write_text", {"path": "src/a.txt", "content": "d" * 15, "expected_sha256": sha_a2}, tctx)
    )
    assert r4_bytes.status is ToolReceiptStatus.FAILED
    assert "max_patch_bytes (50)" in r4_bytes.error_message
    assert (ws / "src/a.txt").read_text(encoding="utf-8") == "c" * 20


def test_classify_governance_fields_distinguishes_active_and_inactive_keys() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    gov = json.loads((repo_root / "governance.json").read_text(encoding="utf-8"))
    classified = classify_governance_fields(gov)
    assert classified["allowed_read_paths"]["status"] == "active"
    assert classified["allowed_write_paths"]["status"] == "active"
    assert classified["forbidden_globs"]["status"] == "active"
    assert classified["max_changed_files"]["status"] == "active_cumulative"
    assert classified["max_patch_bytes"]["status"] == "active_cumulative"
    assert classified["allowed_commands"]["status"] == "superseded_by_registered_catalog"
    for inactive_key in (
        "required_files",
        "required_validation_commands",
        "require_clean_base_hash",
        "store_only_verified_repairs",
    ):
        assert classified[inactive_key]["status"] == "inactive_unconsumed"


def test_implementation_gate_intent_ledger_path_resolves_and_validates_in_isolated_repo(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    gate_data = {
        "active_plan": "isolated intent-ledger fixture",
        "status": "OPEN",
        "active_phase": "TEST",
        "active_slice": "TEST_SLICE",
        "implementation_allowed": True,
        "next_phase_locked": True,
        "blocking_statuses": ["FAIL", "UNVERIFIED", "DOCUMENT_CONFLICT", "MISSING_EVIDENCE"],
        "rules": {
            "one_active_slice": True,
            "no_next_phase_without_pass": True,
            "no_parallel_architecture": True,
            "existing_owner_audit_required": True,
            "reuse_evaluation_required": True,
            "architecture_change_requires_user_authorization": True,
            "checkpoint_required_before_advance": True,
            "fail_closed": True,
        },
        "intent_and_structure_governance": {
            "required": True,
            "intent_required_before_mutation": True,
            "root_index": "PROJECT_INDEX.md",
            "intent_ledger": "docs/PROJECT_INTENT_LEDGER.md",
        },
    }
    configured_ledger = gate_data["intent_and_structure_governance"]["intent_ledger"]
    assert configured_ledger == "docs/PROJECT_INTENT_LEDGER.md"

    # Build isolated git repo matching the configured path and valid active intent
    (tmp_path / "scripts").mkdir()
    (tmp_path / ".lbe/governance").mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    shutil.copy2(repo_root / "scripts/check-implementation-gate.py", tmp_path / "scripts/check-implementation-gate.py")

    index_content = "# Index\n- `PROJECT_INDEX.md`\n- `docs/`\n"
    (tmp_path / "PROJECT_INDEX.md").write_text(index_content, encoding="utf-8")

    (tmp_path / "docs/PROJECT_INTENT_LEDGER.md").write_text(
        "\n".join([
            "# Ledger",
            "## INTENT LBE-INTENT-FIXTURE-001",
            "STATUS: ACTIVE",
            "MACHINE_SLICE: FIXTURE_SLICE",
            "EXISTING_OWNER: test-owner",
            "EXPECTED_PATH_PREFIXES: docs/,PROJECT_INDEX.md",
            "",
        ]),
        encoding="utf-8",
    )
    updated_index = "# Index\n- `PROJECT_INDEX.md`\n- `docs/`\n- `docs/note.md`\n"
    index_sha = hashlib.sha256(updated_index.encode("utf-8")).hexdigest().upper()
    fixture_gate = dict(gate_data)
    fixture_gate["active_slice"] = "FIXTURE_SLICE"
    fixture_gate["active_intent"] = {
        "intent_id": "LBE-INTENT-FIXTURE-001",
        "owner": "test-owner",
        "index_revision": index_sha,
    }
    (tmp_path / ".lbe/governance/implementation-gates.json").write_text(
        json.dumps(fixture_gate, indent=2),
        encoding="utf-8",
    )

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@local"], cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, check=True)

    (tmp_path / "docs/note.md").write_text("ok\n", encoding="utf-8")
    (tmp_path / "PROJECT_INDEX.md").write_text(updated_index, encoding="utf-8")
    subprocess.run(["git", "add", "docs/note.md", "PROJECT_INDEX.md"], cwd=tmp_path, stdin=subprocess.DEVNULL, capture_output=True, check=True)
    res = subprocess.run(
        [sys.executable, str(tmp_path / "scripts/check-implementation-gate.py")],
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert res.returncode == 0, res.stderr
    assert "LBE IMPLEMENTATION GATE: PASS" in res.stdout


def test_cumulative_limits_survive_orchestrator_restart_process_restart_and_session_recovery(
    tmp_path: Path, monkeypatch
) -> None:
    from lbe_guard_inspector.memory import MemoryPromoter, WorkspaceMemoryStore
    from lbe_guard_inspector.recovery import FailureClass, RetryPolicy, load_recovery_state, run_with_recovery

    ws = _bind_isolated_runtime(
        tmp_path,
        monkeypatch,
        {
            "allowed_read_paths": ["."],
            "allowed_write_paths": ["src"],
            "forbidden_globs": [],
            "max_changed_files": 1,
            "max_patch_bytes": 50,
        },
    )
    state_db = tmp_path / "state" / "session-budget.db"
    cfg_path = tmp_path / "config.json"
    gov_path = tmp_path / "governance.json"
    repo_root = Path(__file__).resolve().parents[1]

    def run_write_in_fresh_process(op_id: str, rel_path: str, content: str, expected_sha: str | None = None) -> dict:
        code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(repo_root)!r})
import agent
from lbe_guard_inspector.runtime.governed_coding import build_workspace_write_text_handler, workspace_write_text_spec
from lbe_guard_inspector.runtime.mode_controller import ModeRequest, resolve_mode
from lbe_guard_inspector.runtime.tool_orchestration import GovernedToolOrchestrator, ToolExecutionContext, ToolRegistry, ToolRequest

agent.CONFIG_PATH = Path({str(cfg_path)!r})
agent.GOVERNANCE_PATH = Path({str(gov_path)!r})
reg = ToolRegistry()
reg.register(workspace_write_text_spec(), build_workspace_write_text_handler())
orch = GovernedToolOrchestrator(registry=reg, state_db=Path({str(state_db)!r}))
coding = resolve_mode(ModeRequest(intent="modify_code", permission="write_allowed", runtime_policy="development"))
ctx = ToolExecutionContext(mode_decision=coding, workspace_id="ws-restart", workspace_root=Path({str(ws)!r}), configured_root_id="testroot", task_id="task-restart-1")
args = {{"path": {rel_path!r}, "content": {content!r}}}
if {expected_sha!r} is not None:
    args["expected_sha256"] = {expected_sha!r}
r = orch.invoke(ToolRequest({op_id!r}, "workspace.write_text", args, ctx))
print(json.dumps({{"status": r.status.value, "error": r.error_message, "output": r.output}}))
"""
        proc = subprocess.run(
            [sys.executable, "-c", code],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        return json.loads(proc.stdout)

    # Process 1 creates src/a.txt (30 bytes) -> EXECUTED
    p1 = run_write_in_fresh_process("proc-op-1", "src/a.txt", "a" * 30)
    assert p1["status"] == "EXECUTED"
    sha_a = p1["output"]["sha256"]

    # Process 2 (fresh OS process, new orchestrator) tries a 2nd file -> DENIED
    p2 = run_write_in_fresh_process("proc-op-2", "src/b.txt", "b" * 10)
    assert p2["status"] == "FAILED"
    assert "cumulative changed files (2) exceeds active max_changed_files (1)" in p2["error"]
    assert not (ws / "src/b.txt").exists()

    # Process 3 (fresh OS process) tries 25 more bytes on src/a.txt (30+25=55 > 50) -> DENIED
    p3 = run_write_in_fresh_process("proc-op-3", "src/a.txt", "c" * 25, expected_sha=sha_a)
    assert p3["status"] == "FAILED"
    assert "max_patch_bytes (50)" in p3["error"]
    assert (ws / "src/a.txt").read_text(encoding="utf-8") == "a" * 30

    # Process 4 (fresh OS process) writes 15 bytes on src/a.txt (30+15=45 <= 50, still 1 file) -> EXECUTED
    p4 = run_write_in_fresh_process("proc-op-4", "src/a.txt", "d" * 15, expected_sha=sha_a)
    assert p4["status"] == "EXECUTED"
    assert (ws / "src/a.txt").read_text(encoding="utf-8") == "d" * 15

    # Session recovery on the same state_db preserves the cumulative budget
    store = WorkspaceMemoryStore(state_db)
    promoter = MemoryPromoter(store)
    attempts = {"n": 0}

    def recovered_check():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise TimeoutError("transient interruption")
        reg = ToolRegistry()
        reg.register(workspace_write_text_spec(), build_workspace_write_text_handler())
        orch = GovernedToolOrchestrator(registry=reg, state_db=state_db)
        coding = resolve_mode(ModeRequest(intent="modify_code", permission="write_allowed", runtime_policy="development"))
        ctx = ToolExecutionContext(mode_decision=coding, workspace_id="ws-restart", workspace_root=ws, configured_root_id="testroot", task_id="task-restart-1")
        return orch.invoke(ToolRequest("rec-op-5", "workspace.write_text", {"path": "src/c.txt", "content": "x"}, ctx))

    rec_receipt = run_with_recovery(
        operation=recovered_check,
        policy=RetryPolicy(max_attempts=2, retryable_failure_classes=frozenset({FailureClass.TIMEOUT})),
        store=store,
        promoter=promoter,
        project_workspace_id="ws-restart",
        canonical_workspace_root=str(ws),
        task_id="task-restart-1",
        operation_id="op-recovery-budget-check",
        idempotent=True,
    )
    assert rec_receipt.status is ToolReceiptStatus.FAILED
    assert "cumulative changed files (2) exceeds active max_changed_files (1)" in rec_receipt.error_message
    reloaded = load_recovery_state(store=store, project_workspace_id="ws-restart", task_id="task-restart-1", operation_id="op-recovery-budget-check")
    assert reloaded is not None and reloaded.succeeded is True and reloaded.attempt_count == 2


def test_cumulative_limits_enforce_atomically_under_concurrent_execution(
    tmp_path: Path, monkeypatch
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    import threading

    ws = _bind_isolated_runtime(
        tmp_path,
        monkeypatch,
        {
            "allowed_read_paths": ["."],
            "allowed_write_paths": ["src"],
            "forbidden_globs": [],
            "max_changed_files": 1,
            "max_patch_bytes": 100,
        },
    )
    state_db = tmp_path / "state" / "concurrent-budget.db"
    barrier = threading.Barrier(4)

    def worker(idx: int):
        reg = ToolRegistry()
        reg.register(workspace_write_text_spec(), build_workspace_write_text_handler())
        orch = GovernedToolOrchestrator(registry=reg, state_db=state_db)
        coding = resolve_mode(ModeRequest(intent="modify_code", permission="write_allowed", runtime_policy="development"))
        ctx = ToolExecutionContext(
            mode_decision=coding,
            workspace_id="ws-conc",
            workspace_root=ws,
            configured_root_id="testroot",
            task_id="task-concurrent-1",
        )
        barrier.wait(timeout=10)
        return orch.invoke(
            ToolRequest(
                f"conc-op-{idx}",
                "workspace.write_text",
                {"path": f"src/race_{idx}.txt", "content": f"payload-{idx}"},
                ctx,
            )
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        receipts = list(pool.map(worker, range(4)))

    executed = [r for r in receipts if r.status is ToolReceiptStatus.EXECUTED]
    failed = [r for r in receipts if r.status is ToolReceiptStatus.FAILED]
    assert len(executed) == 1
    assert len(failed) == 3
    assert all("cumulative changed files" in str(r.error_message) for r in failed)
    created_files = list((ws / "src").glob("race_*.txt"))
    assert len(created_files) == 1


def test_birdeye_http_mcp_handler_connects_to_canonical_http_endpoint_and_reports_auth_errors(
    tmp_path: Path, monkeypatch
) -> None:
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading
    from lbe_guard_inspector.runtime.external_capabilities import (
        birdeye_mcp_tool_spec,
        build_birdeye_mcp_handler,
    )

    class StubBirdEyeHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            auth = self.headers.get("Authorization", "")
            if auth != "Bearer valid-test-token":
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            method = body.get("method")
            if method == "initialize":
                resp = {
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {"serverInfo": {"name": "letterblack-birdeye", "version": "1.0"}},
                }
            else:
                resp = {
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps({"ok": True, "source": "local-http", "evidence": [{"ref": "birdeye:local:1"}]}),
                            }
                        ]
                    },
                }
            raw = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Mcp-Session-Id", "sess-birdeye-1")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = HTTPServer(("127.0.0.1", 0), StubBirdEyeHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("LBE_BIRDEYE_MCP_URL", f"http://127.0.0.1:{port}/mcp")
        monkeypatch.delenv("LBE_BIRDEYE_MCP_SERVER", raising=False)
        monkeypatch.delenv("BREW_BIRDEYE_TOKEN", raising=False)

        reg = ToolRegistry()
        reg.register(birdeye_mcp_tool_spec("memory_search"), build_birdeye_mcp_handler("memory_search"))
        orch = GovernedToolOrchestrator(registry=reg)
        audit_mode = resolve_mode(ModeRequest(intent="inspect", permission="audit_only", runtime_policy="audit"))
        ctx = ToolExecutionContext(mode_decision=audit_mode, workspace_id="ws-be", workspace_root=tmp_path, configured_root_id="testroot")

        # Missing token -> clean PermissionError mentioning HTTP 401
        monkeypatch.delenv("LBE_BIRDEYE_TOKEN", raising=False)
        denied = orch.invoke(ToolRequest("be-unauth", "mcp.birdeye.memory_search", {"arguments": {"query": "lbe"}}, ctx))
        assert denied.status is ToolReceiptStatus.FAILED
        assert "PermissionError" in str(denied.error_message)
        assert "HTTP 401" in str(denied.error_message)

        # Valid token -> EXECUTED with local BirdEye result and evidence
        monkeypatch.setenv("LBE_BIRDEYE_TOKEN", "valid-test-token")
        allowed = orch.invoke(ToolRequest("be-auth", "mcp.birdeye.memory_search", {"arguments": {"query": "lbe"}}, ctx))
        assert allowed.status is ToolReceiptStatus.EXECUTED
        assert allowed.output["source"] == "local-http"
        assert allowed.evidence == ({"ref": "birdeye:local:1"},)
    finally:
        server.shutdown()
        server.server_close()

