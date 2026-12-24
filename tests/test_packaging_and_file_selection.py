"""Tests for BirdEye file selection, manifest completeness, and packaging consistency."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import verify
from tools import birdeye_gate
from tools.proven_publish import publish_proven

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_birdeye_gate_skip_dirs_derives_from_verify_local():
    local_dirs = verify.authoritative_local_dir_names()
    assert local_dirs.issubset(birdeye_gate.SKIP_DIRS)


def test_lbe_manifest_in_covers_all_pyproject_package_data():
    lbe_src = REPO_ROOT / "lbe_system" / "source"
    manifest_in = (lbe_src / "MANIFEST.in").read_text(encoding="utf-8")
    assert "recursive-include lbe_guard_inspector/memory *.sql" in manifest_in
    assert "recursive-include lbe_guard_inspector/runtime/cline_worker *.mjs *.json" in manifest_in
    assert "recursive-include schemas *.json" in manifest_in
    assert (lbe_src / "lbe_guard_inspector" / "memory" / "memory_schema.sql").is_file()


def test_windows_desktop_build_ps1_compiles_all_cs_files(tmp_path: Path):
    # Real repo passes
    res_real = birdeye_gate.check_windows_runtime(REPO_ROOT)
    assert res_real["ok"] is True, res_real

    # Synthetic workspace with an omitted newly added .cs file fails closed
    desk = tmp_path / "tools" / "windows-runtime" / "BirdEyeDesktop"
    desk.mkdir(parents=True)
    (desk / "Desktop.cs").write_text("// main\n", encoding="utf-8")
    (desk / "NewComponent.cs").write_text("// new\n", encoding="utf-8")
    (desk / "build.ps1").write_text("csc Desktop.cs\n", encoding="utf-8")
    (desk / "Desktop.exe").write_bytes(b"MZ")
    mjs_dir = tmp_path / "tools" / "windows-runtime" / "Windows-Puppeteer-Command-Bridge" / "src"
    mjs_dir.mkdir(parents=True)
    (mjs_dir / "browser.mjs").write_text("export {};\n", encoding="utf-8")

    res_missing = birdeye_gate.check_windows_runtime(tmp_path)
    assert res_missing["ok"] is False
    assert any("NewComponent.cs is not compiled" in item for item in res_missing["issues"])


def _minimal_valid_workspace(root: Path) -> None:
    for top in verify.TOP:
        (root / top).write_text("# ok\n", encoding="utf-8")
    for area in verify.AREAS:
        if area.startswith("."):
            continue
        (root / area).mkdir(parents=True, exist_ok=True)
    for cfg_name in verify.CONFIG - {"auth.json"}:
        (root / "config" / cfg_name).write_text("{}", encoding="utf-8")


def test_verify_inventory_rejects_missing_required_and_unassigned_components(tmp_path: Path):
    _minimal_valid_workspace(tmp_path)
    inv = verify.inventory(tmp_path, installed=False)
    assert inv["profile"] == "workspace"
    assert "source_sha256" in inv

    # Unexpected top-level file is rejected
    stray = tmp_path / "untracked_stray.txt"
    stray.write_text("oops\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unassigned root path"):
        verify.inventory(tmp_path, installed=False)
    stray.unlink()

    # Newly introduced unowned source/<component> directory is rejected
    new_comp = tmp_path / "source" / "unregistered_subsystem"
    new_comp.mkdir()
    (new_comp / "mod.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unassigned source component"):
        verify.inventory(tmp_path, installed=False)
    (new_comp / "mod.py").unlink()
    new_comp.rmdir()

    # Missing required top-level file is rejected
    (tmp_path / "AGENTS.md").unlink()
    with pytest.raises(ValueError, match="Missing required path"):
        verify.inventory(tmp_path, installed=False)


def test_proven_publish_inherits_birdeye_gate_forbidden_paths(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "master"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True, capture_output=True)
    (repo / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

    for forbidden in ("alice.config", "config/config.json", "state/test.sqlite3"):
        p = repo / forbidden
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"ok": True}), encoding="utf-8")
        res = publish_proven(
            repo=repo,
            files=[forbidden],
            message="Should be blocked",
            test_cmd=f"{sys.executable} -c \"print('ok')\"",
        )
        assert res["ok"] is False
        assert res["error"] == "FORBIDDEN_SECRET_FILE"
