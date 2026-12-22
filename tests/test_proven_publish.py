from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from tools.proven_publish import publish_proven


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "master"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True, capture_output=True)
    (repo / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    return repo


def test_failing_verification_blocks_commit(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "feature.py").write_text("x = 1\n", encoding="utf-8")
    res = publish_proven(
        repo=repo,
        files=["feature.py"],
        message="Add feature",
        test_cmd=f"{sys.executable} -c \"import sys; sys.exit(1)\"",
    )
    assert res["ok"] is False
    assert res["error"] == "TESTS_FAILED"
    log = subprocess.run(["git", "log", "--oneline"], cwd=repo, check=True, capture_output=True, text=True).stdout
    assert len(log.strip().splitlines()) == 1


def test_secret_pattern_blocks_commit(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    fake_secret = "api_key = '" + "A" * 24 + "'\n"
    (repo / "leak.py").write_text(fake_secret, encoding="utf-8")
    res = publish_proven(
        repo=repo,
        files=["leak.py"],
        message="Leaky commit",
        test_cmd=f"{sys.executable} -c \"print('ok')\"",
    )
    assert res["ok"] is False
    assert res["error"] == "SECRET_PATTERN_BLOCKED"
    log = subprocess.run(["git", "log", "--oneline"], cwd=repo, check=True, capture_output=True, text=True).stdout
    assert len(log.strip().splitlines()) == 1


def test_proven_commit_scopes_files_and_ignores_unrelated_dirty(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "feature.py").write_text("x = 2\n", encoding="utf-8")
    (repo / "unrelated.py").write_text("y = 99\n", encoding="utf-8")
    res = publish_proven(
        repo=repo,
        files=["feature.py"],
        message="Add proven feature",
        test_cmd=f"{sys.executable} -c \"print('pass')\"",
    )
    assert res["ok"] is True
    assert res["proven"] is True
    assert res["commit_sha"]
    show = subprocess.run(
        ["git", "show", "--stat", "--format=%B", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "Proven-Verification:" in show
    assert "feature.py" in show
    assert "unrelated.py" not in show
