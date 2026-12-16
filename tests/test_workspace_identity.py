import pytest
from source.workspace.workspace_bridge import BridgeError, resolve_workspace


def test_only_registered_id_resolves_for_execution(local_workspace):
    root, cfg = local_workspace
    assert resolve_workspace(cfg, "project").path == root
    for name in ("missing", str(root)):
        with pytest.raises(BridgeError, match="unregistered"):
            resolve_workspace(cfg, name)
