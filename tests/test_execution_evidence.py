"""Regression tests for lossless Unicode and streaming large-file evidence capture."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from source.evidence import execution_evidence as ee


def _init_repo(repo: Path) -> None:
    subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@letterblack.local"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), check=True)
    (repo / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)


def test_capture_diff_state_handles_unicode_and_4mb_pdf_losslessly(tmp_path: Path) -> None:
    _init_repo(tmp_path)

    unicode_rel = "Design_User/Letterblack LBE — Terminal Interface/notes café.txt"
    unicode_file = tmp_path / unicode_rel
    unicode_file.parent.mkdir(parents=True, exist_ok=True)
    unicode_file.write_text("unicode content\n", encoding="utf-8")

    pdf_rel = "LBE_AGENT_WALL.pdf"
    pdf_bytes = (b"%PDF-1.4\n" + b"A" * 1023) * 4400  # ~4.5 MB (> old 1 MB limit)
    (tmp_path / pdf_rel).write_bytes(pdf_bytes)
    expected_pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()

    state = ee.capture_diff_state(tmp_path)
    assert state["is_repository"] is True
    assert state["verified"] is True, state.get("error")
    assert state["error"] is None
    assert unicode_rel in state["dirty_file_sha256"]
    assert len(state["dirty_file_sha256"][unicode_rel]) == 64
    assert state["dirty_file_sha256"][pdf_rel] == expected_pdf_sha
    assert unicode_rel in state["changed_paths"]
    assert pdf_rel in state["changed_paths"]


def test_capture_diff_state_fails_closed_when_file_exceeds_cap(tmp_path: Path, monkeypatch) -> None:
    _init_repo(tmp_path)
    monkeypatch.setattr(ee, "_MAX_UNTRACKED_FILE_BYTES", 1024)
    (tmp_path / "oversized.bin").write_bytes(b"X" * 2048)

    state = ee.capture_diff_state(tmp_path)
    assert state["is_repository"] is True
    assert state["verified"] is False
    assert state["error"] == "Incomplete untracked file capture"
