import json

import pytest
import mcp_server as bird
import workspace_bridge as bridge


@pytest.fixture
def local_workspace(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"roots": [{"id": "project", "class": "workspace",
                                         "permission": "write_allowed", "path": str(root)}]}))
    monkeypatch.setattr(bridge, "__file__", str(tmp_path / "workspace_bridge.py"))
    monkeypatch.setattr(bird, "CONFIG_PATH", cfg)
    monkeypatch.setattr(bird, "_IDEMPOTENCY_CACHE_PATH", tmp_path / "cache.json")
    return root, cfg
