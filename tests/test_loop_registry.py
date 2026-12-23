"""Regression tests for LoopRegistry type safety, fail-closed reads, and upsert reporting."""
from __future__ import annotations

from pathlib import Path
import pytest

from source.core.loop_registry import LoopRegistry


def test_update_preserves_int_relay_port_and_reports_replaced(tmp_path: Path):
    reg = LoopRegistry(tmp_path / "loops.json")
    r1 = reg.register(
        loop_id="loop-1",
        thread_url="https://chatgpt.com/c/1234",
        relay_port=7726,
    )
    assert r1["ok"] is True
    assert r1["replaced"] is False
    assert r1["loop"]["relay_port"] == 7726
    assert type(r1["loop"]["relay_port"]) is int

    r2 = reg.register(
        loop_id="loop-1",
        thread_url="https://chatgpt.com/c/1234",
        relay_port=7726,
    )
    assert r2["replaced"] is True

    u = reg.update("loop-1", relay_port="7727", status="executing")
    assert u["ok"] is True
    assert u["loop"]["relay_port"] == 7727
    assert type(u["loop"]["relay_port"]) is int


def test_corrupt_registry_fails_closed_without_clobbering(tmp_path: Path):
    p = tmp_path / "loops.json"
    p.write_text("{corrupt json", encoding="utf-8")
    reg = LoopRegistry(p)
    with pytest.raises(RuntimeError, match="Unreadable or corrupt loop registry"):
        reg.list()
    assert p.read_text(encoding="utf-8") == "{corrupt json"
