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


if __name__ == "__main__":
    unittest.main()
