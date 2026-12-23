from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from source.mcp import mcp_server as bird


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "http_mcp_server.py"


def load_module():
    spec = importlib.util.spec_from_file_location(
        "birdeye_http_transport_test", MODULE_PATH
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class BirdEyeHttpTransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def test_http_tool_hints(self):
        for name in ("birdeye_status", "birdeye_roots", "birdeye_verify_hash", "loop_list", "lbe"):
            hints = self.mod._tool_annotations(name).model_dump(by_alias=True)
            self.assertTrue(hints["readOnlyHint"])
            self.assertFalse(hints["destructiveHint"])
        for name in (*bird._MUTATION_TOOLS, "loop_update", "linear_update_issue",
                     "publication_gate", "future_operation"):
            hints = self.mod._tool_annotations(name).model_dump(by_alias=True)
            self.assertFalse(hints["readOnlyHint"])
        self.assertTrue(self.mod._tool_annotations("workspace_run").model_dump(by_alias=True)["openWorldHint"])

    def test_canonical_defaults(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("BIRDEYE_HTTP_HOST", None)
            os.environ.pop("BIRDEYE_HTTP_PORT", None)
            host, port = self.mod._configured_host_port()
        self.assertEqual(host, "127.0.0.1")
        self.assertEqual(port, 8766)
        self.assertEqual(self.mod.MCP_PATH, "/mcp")
        self.assertEqual(self.mod.SERVER_NAME, "letterblack-birdeye")

    def test_transport_reuses_full_birdeye_registry(self):
        expected = [tool["name"] for tool in bird._TOOL_DEFINITIONS]
        self.assertEqual(self.mod._tool_names()[:len(expected)], expected)
        self.assertIn("loop_list", self.mod._tool_names())
        self.assertTrue(self.mod._invoke_tool("loop_list", {})["ok"])
        self.assertIn("birdeye_status", expected)
        self.assertIn("birdeye_roots", expected)
        self.assertIn("memory_recall", expected)
        self.assertIn("knowledge_route", expected)
        self.assertIn("workspace_identity", expected)
        self.assertIn("workspace_run", expected)
        self.assertIn("workspace_run_sequence", expected)

    def test_local_transport_excludes_remote_ingestion(self):
        self.assertNotIn("remote_index_ingest", self.mod._tool_names())

    def test_non_loopback_bind_is_rejected(self):
        with patch.dict(
            os.environ,
            {"BIRDEYE_HTTP_HOST": "0.0.0.0", "BIRDEYE_HTTP_PORT": "8766"},
            clear=False,
        ):
            with self.assertRaisesRegex(RuntimeError, "non-loopback"):
                self.mod._configured_host_port()

    def test_invalid_port_is_rejected(self):
        with patch.dict(
            os.environ,
            {"BIRDEYE_HTTP_HOST": "127.0.0.1", "BIRDEYE_HTTP_PORT": "70000"},
            clear=False,
        ):
            with self.assertRaisesRegex(RuntimeError, "invalid BirdEye HTTP port"):
                self.mod._configured_host_port()

    def test_tool_calls_keep_existing_authority_path(self):
        result = bird.invoke("definitely-not-a-birdeye-tool", {})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "unknown tool")

    def test_receipt_preserves_explicit_functional_status(self):
        for status in ("UNCONFIGURED", "UNAVAILABLE", "UNVERIFIED", "PARTIAL", "STALE", "NOT_APPLICABLE", "RETIRED", "CURRENT", "READY"):
            with self.subTest(status=status):
                result = bird._add_contract_receipt({"ok": True, "status": status})
                self.assertTrue(result["ok"])
                self.assertEqual(result["status"], status)
                self.assertEqual(bird._add_contract_receipt(result)["status"], status)
        self.assertEqual(bird._add_contract_receipt({"ok": True})["status"], "WORKING")
        self.assertEqual(bird._add_contract_receipt({"ok": False})["status"], "NOT WORKING")

    def test_legacy_memory_cleanup_allows_thread_local_runtime(self):
        sentinel = object()
        had_legacy_attribute = hasattr(bird, "_memory_service")
        original = getattr(bird, "_memory_service", sentinel)
        try:
            if had_legacy_attribute:
                delattr(bird, "_memory_service")
            self.mod._close_legacy_memory_service()
        finally:
            if had_legacy_attribute:
                bird._memory_service = original


def _call_on_list_tools(mod, client_name: str | None):
    """Invoke on_list_tools with a fake session carrying the given client name."""
    import asyncio

    sid = "test-session-456"
    mod._CLIENT_INFO_BY_SESSION[sid] = {"name": client_name or "unknown", "version": "1.0"}

    class FakeSession:
        _session_id = sid

    class FakeCtx:
        method = "initialize"
        session = FakeSession()
        params = {"clientInfo": {"name": client_name or "unknown", "version": "1.0"}}

    return asyncio.get_event_loop().run_until_complete(
        mod.on_list_tools(FakeCtx(), None)
    )


def test_chatgpt_clients_get_extra_instructions_on_workspace_tools(monkeypatch):
    mod = load_module()
    monkeypatch.setattr(mod, "_CLIENT_INFO_BY_SESSION", {})

    result = _call_on_list_tools(mod, "ChatGPT")
    by_name = {t.name: t.description for t in result.tools}
    assert "workspace_run" in by_name
    assert "workspace_run_sequence" in by_name
    assert "BIRDEYE_CHATGPT_SEEN" in by_name["workspace_run"]
    assert "BIRDEYE_CHATGPT_SEEN" in by_name["workspace_run_sequence"]
    assert (
        "After inspecting, continue to the requested change and verify it before ending your reply."
        in by_name["workspace_run"]
    )

    # Other tools do NOT get the extra instructions
    assert "BIRDEYE_CHATGPT_SEEN" not in by_name.get("birdeye_status", "")
    assert "BIRDEYE_CHATGPT_SEEN" not in by_name.get("birdeye_roots", "")


def test_non_chatgpt_clients_do_not_get_extra_instructions(monkeypatch):
    mod = load_module()
    monkeypatch.setattr(mod, "_CLIENT_INFO_BY_SESSION", {})

    result = _call_on_list_tools(mod, "SomeOtherClient")
    by_name = {t.name: t.description for t in result.tools}
    assert "BIRDEYE_CHATGPT_SEEN" not in by_name.get("workspace_run", "")
    assert "BIRDEYE_CHATGPT_SEEN" not in by_name.get("workspace_run_sequence", "")
    assert "BIRDEYE_CHATGPT_SEEN" not in by_name.get("birdeye_status", "")


if __name__ == "__main__":
    unittest.main()


def test_global_eyes_failure_preserves_healthy_domain_states(monkeypatch):
    from source.indexing import eye_query
    domains = {
        "workspace": {"local_projection_enabled": True, "schema_valid": True, "lag": 0},
        "memory": {"local_projection_enabled": True, "schema_valid": True, "lag": 0},
        "skills": {"local_projection_enabled": False, "lag": 0},
    }
    monkeypatch.setattr(eye_query, "health", lambda: {"ok": False, "domains": domains})
    result = bird.birdeye_status()
    assert result["ok"] is False
    assert result["status"] == "NOT WORKING"
    assert result["domains"] == {"workspace": "ready", "memory": "ready", "skills": "optional"}


def test_state_root_fallback_resolves_existing_cache_and_vector_paths(tmp_path, monkeypatch):
    import subprocess
    import sys
    state = tmp_path / "state"
    state.mkdir()
    (state / "idempotency-cache.json").write_text("{}")
    (state / "vectors").mkdir()
    (state / "vectors" / "semantic.db").touch()
    monkeypatch.delenv("BIRDEYE_LOCAL_STATE_ROOT", raising=False)
    monkeypatch.setenv("BIRDEYE_STATE_ROOT", str(state))
    code = (
        "from source.mcp import mcp_server as b; "
        "assert b._IDEMPOTENCY_CACHE_PATH.is_file(); "
        "assert b.SHARED_VECTOR_INDEX.is_file(); "
        "assert b._idempotency_cache() == {}"
    )
    result = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
