"""Tests for unified remote_control tool combining browser access and desktop screen control."""
from __future__ import annotations

import pytest

from source.adapters import remote_control
from source.mcp import mcp_server as bird


def test_tools_list_exposes_single_remote_control_tool():
    names = [t["name"] for t in bird._TOOL_DEFINITIONS]
    assert "remote_control" in names
    assert "browser_action" not in names
    assert "desktop_action" not in names


def test_resolve_surface_routes_browser_desktop_click_and_combined_status():
    assert remote_control.resolve_surface({"action": "tabs"}) == "browser"
    assert remote_control.resolve_surface({"action": "snapshot"}) == "browser"
    assert remote_control.resolve_surface({"action": "goto"}) == "browser"
    assert remote_control.resolve_surface({"action": "capture"}) == "desktop"
    assert remote_control.resolve_surface({"action": "cursor"}) == "desktop"
    assert remote_control.resolve_surface({"action": "move"}) == "desktop"
    assert remote_control.resolve_surface({"action": "type"}) == "desktop"
    assert remote_control.resolve_surface({"action": "click", "selector": "#ok"}) == "browser"
    assert remote_control.resolve_surface({"action": "click", "x": 100, "y": 200}) == "desktop"
    assert remote_control.resolve_surface({"action": "status"}) == "both"
    assert remote_control.resolve_surface({"surface": "browser", "action": "status"}) == "browser"
    assert remote_control.resolve_surface({"surface": "desktop", "action": "status"}) == "desktop"
    with pytest.raises(ValueError):
        remote_control.resolve_surface({"surface": "invalid", "action": "status"})
