import json

import pytest
from source.mcp import mcp_server as bird
from source.workspace import workspace_bridge as bridge


@pytest.fixture
def local_workspace(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"roots": [{"id": "project", "class": "workspace",
                                         "permission": "write_allowed", "path": str(root)}]}))
    monkeypatch.setattr(bridge, "__file__", str(tmp_path / "source/workspace/workspace_bridge.py"))
    monkeypatch.setattr(
        bridge,
        "_validate_registered_mutation_contract",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(bird, "CONFIG_PATH", cfg)
    monkeypatch.setattr(bird, "_IDEMPOTENCY_CACHE_PATH", tmp_path / "cache.json")
    return root, cfg
