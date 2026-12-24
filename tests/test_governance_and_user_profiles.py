"""End-to-end tests for BirdEye workspace governance, named user profiles, and Layer 7 privacy gate."""
from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path

import pytest

from source.control.user_profiles import (
    UserProfileError,
    default_user_profiles_dir,
    list_user_profiles,
    load_user_profile,
    resolve_effective_preferences,
    save_user_profile,
    validate_profile_name,
)
from tools.birdeye_gate import _is_forbidden_commit_path, check_privacy_and_portability


def test_default_user_profiles_dir_is_outside_repo(monkeypatch):
    monkeypatch.delenv("BIRDEYE_USER_CONFIG_DIR", raising=False)
    repo_root = Path(__file__).resolve().parents[1]
    users_dir = default_user_profiles_dir(repo_root)
    assert repo_root not in users_dir.parents
    assert users_dir != repo_root
    assert users_dir.name == "users"
    assert users_dir.parent.name == "config"


def test_user_profile_crud_and_isolation(tmp_path: Path):
    save_user_profile(
        "alice",
        {
            "display_name": "Alice Dev",
            "preferred_workspace": "main",
            "preferred_machine": "main",
            "preferred_skills_paths": ["D:\\Skills\\Alice"],
            "ui_preferences": {"theme": "dark", "compact_mode": True, "default_tab": "workspace"},
        },
        users_dir=tmp_path,
    )
    save_user_profile(
        "bob.ops-1",
        {
            "display_name": "Bob Ops",
            "preferred_workspace": "mini",
            "ui_preferences": {"theme": "light", "compact_mode": False, "default_tab": "access"},
        },
        users_dir=tmp_path,
    )

    assert list_user_profiles(tmp_path) == ["alice", "bob.ops-1"]
    alice = load_user_profile("alice", users_dir=tmp_path)
    bob = load_user_profile("bob.ops-1", users_dir=tmp_path)
    assert alice["user_id"] == "alice"
    assert alice["preferred_workspace"] == "main"
    assert bob["user_id"] == "bob.ops-1"
    assert bob["preferred_workspace"] == "mini"
    assert (tmp_path / "alice.config").is_file()
    assert (tmp_path / "bob.ops-1.config").is_file()


@pytest.mark.parametrize(
    "bad_name",
    [
        "",
        "   ",
        "../escape",
        "..\\escape",
        "a/b",
        "a\\b",
        ".hidden",
        "-leading-dash",
        "has space",
        "CON",
        "nul",
        "a" * 65,
    ],
)
def test_invalid_profile_names_rejected(bad_name: str, tmp_path: Path):
    with pytest.raises(UserProfileError):
        validate_profile_name(bad_name)
    with pytest.raises(UserProfileError):
        save_user_profile(bad_name, {"display_name": "Bad"}, users_dir=tmp_path)


def test_case_insensitive_collision_rejected(tmp_path: Path):
    save_user_profile("Alice", {"display_name": "Alice Upper"}, users_dir=tmp_path)
    with pytest.raises(UserProfileError, match="collision"):
        save_user_profile("alice", {"display_name": "Alice Lower"}, users_dir=tmp_path)


@pytest.mark.parametrize(
    "secret_payload",
    [
        {"password": "synthetic-value"},
        {"api_key": "synthetic-value"},
        {"auth_token": "synthetic-value"},
        {"ui_preferences": {"theme": "dark", "private_key": "synthetic-value"}},
    ],
)
def test_secret_fields_structurally_rejected(secret_payload: dict, tmp_path: Path):
    with pytest.raises(UserProfileError, match="Secret/credential"):
        save_user_profile("tester", secret_payload, users_dir=tmp_path)


def test_concurrent_atomic_writes_never_corrupt(tmp_path: Path):
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        try:
            for step in range(10):
                save_user_profile(
                    "concurrent_user",
                    {
                        "display_name": f"Worker {idx}-{step}",
                        "preferred_workspace": "main",
                        "ui_preferences": {"theme": "dark", "compact_mode": bool(step % 2)},
                    },
                    users_dir=tmp_path,
                )
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    loaded = load_user_profile("concurrent_user", users_dir=tmp_path)
    assert loaded["user_id"] == "concurrent_user"
    assert not list(tmp_path.glob("*.tmp"))


def test_security_policy_always_overrides_user_preferences():
    profile = {
        "user_id": "alice",
        "preferred_workspace": "C:\\Unapproved",
        "preferred_machine": "mini",
        "ui_preferences": {"theme": "dark"},
    }
    # Workspace-Only mode denies unapproved preferred_workspace
    eff_restricted = resolve_effective_preferences(
        {
            "paused": False,
            "system_access": False,
            "permission": "read_only",
            "approved_workspaces": ["D:\\SKILL"],
            "default_workspace": "D:\\SKILL",
        },
        profile,
    )
    assert eff_restricted["preferred_workspace_denied"] is True
    assert eff_restricted["effective_workspace"] == "D:\\SKILL"
    assert eff_restricted["permission"] == "read_only"

    # Paused installation forces read_only and denies preferred workspace even if system_access is True
    eff_paused = resolve_effective_preferences(
        {
            "paused": True,
            "system_access": True,
            "permission": "write_allowed",
            "default_workspace": "",
        },
        profile,
    )
    assert eff_paused["paused"] is True
    assert eff_paused["permission"] == "read_only"
    assert eff_paused["preferred_workspace_denied"] is True


def test_privacy_gate_path_classification():
    assert _is_forbidden_commit_path("alice.config") is True
    assert _is_forbidden_commit_path("config/users/alice.config") is True
    assert _is_forbidden_commit_path("config/config.json") is True
    assert _is_forbidden_commit_path("config/auth.json") is True
    assert _is_forbidden_commit_path(".env") is True
    assert _is_forbidden_commit_path("state/project_ledger.sqlite3") is True
    assert _is_forbidden_commit_path("config/templates/user.example.config") is False
    assert _is_forbidden_commit_path(".env.example") is False
    assert _is_forbidden_commit_path("config/templates/config.example.json") is False


def test_privacy_gate_blocks_staged_user_config_and_secrets(tmp_path: Path):
    # Build a minimal synthetic git repo with valid templates + one forbidden staged file
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=tmp_path, check=True)

    (tmp_path / "config" / "schemas").mkdir(parents=True)
    (tmp_path / "config" / "templates").mkdir(parents=True)
    (tmp_path / "config" / "schemas" / "config.schema.json").write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "schemas" / "user.schema.json").write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "schemas" / "network.schema.json").write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "templates" / "config.example.json").write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "templates" / "network.example.json").write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "templates" / "eye_memory.example.json").write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "templates" / "eye_workspace.example.json").write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "templates" / "user.example.config").write_text(
        json.dumps({"schema_version": 1, "user_id": "example_user"}), encoding="utf-8"
    )

    # Clean staged template passes
    subprocess.run(["git", "add", "config/templates/user.example.config"], cwd=tmp_path, check=True)
    res_clean = check_privacy_and_portability(tmp_path, staged_only=True)
    assert res_clean["ok"] is True

    # Staged personal user profile fails
    (tmp_path / "alice.config").write_text('{"schema_version": 1, "user_id": "alice"}', encoding="utf-8")
    subprocess.run(["git", "add", "alice.config"], cwd=tmp_path, check=True)
    res_bad_cfg = check_privacy_and_portability(tmp_path, staged_only=True)
    assert res_bad_cfg["ok"] is False
    assert "alice.config" in res_bad_cfg["forbidden_files"]
    subprocess.run(["git", "rm", "-q", "-f", "alice.config"], cwd=tmp_path, check=True)

    # Staged synthetic secret fails
    fake_tok = "".join(["g", "h", "p", "_"]) + ("A1b2C3" * 4)
    (tmp_path / "leak.txt").write_text(f"token={fake_tok}\n", encoding="utf-8")
    subprocess.run(["git", "add", "leak.txt"], cwd=tmp_path, check=True)
    res_leak = check_privacy_and_portability(tmp_path, staged_only=True)
    assert res_leak["ok"] is False
    assert any("github_pat" in hit for hit in res_leak["secret_hits"])
