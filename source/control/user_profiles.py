"""Named user configuration profiles (`<user_name>.config`) for BirdEye.

Design invariants:
- Profiles are stored OUTSIDE the Git repository at
  ``<install_root>/config/users/<user_name>.config`` (or the directory named by
  ``BIRDEYE_USER_CONFIG_DIR`` for isolated testing). They are never stored
  inside ``current/`` or committed to version control.
- Profile filenames identify user preference profiles only; they NEVER
  authenticate a user or grant execution authority.
- Strict identifier validation (``^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$``),
  resolved-path containment, and case-insensitive collision protection prevent
  path traversal and cross-OS (Windows/Linux) ambiguity.
- Credentials and secret fields (passwords, tokens, API keys, private keys) are
  structurally rejected; secrets remain in existing credential mechanisms.
- Installation security policies (``system_access=False``, ``paused=True``,
  ``permission="read_only"``, explicit ``DENY``) ALWAYS override user
  preferences.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

USER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
RESERVED_NAMES = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
ALLOWED_TOP_KEYS = frozenset({
    "schema_version",
    "user_id",
    "display_name",
    "preferred_workspace",
    "preferred_machine",
    "preferred_skills_paths",
    "ui_preferences",
    "updated_at",
})
ALLOWED_UI_KEYS = frozenset({"theme", "compact_mode", "default_tab"})
ALLOWED_THEMES = frozenset({"dark", "light", "system"})
ALLOWED_TABS = frozenset({"access", "workspace", "services", "display"})
SECRET_KEY_RE = re.compile(
    r"(pass(word|phrase)?|secret|token|api[_-]?key|private[_-]?key|credential|auth[_-]?header|bearer|cookie|session[_-]?key)",
    re.IGNORECASE,
)

_DIR_LOCKS: dict[str, threading.RLock] = {}
_DIR_LOCKS_GUARD = threading.Lock()


class UserProfileError(ValueError):
    """Raised when a user profile name, path, or payload violates policy."""


def _lock_for_dir(users_dir: Path) -> threading.RLock:
    key = str(users_dir.resolve())
    with _DIR_LOCKS_GUARD:
        lock = _DIR_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _DIR_LOCKS[key] = lock
        return lock


def default_user_profiles_dir(repo_root: Path | None = None) -> Path:
    """Return the canonical external directory for ``<user_name>.config`` files."""
    override = os.environ.get("BIRDEYE_USER_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    root = (repo_root or Path(__file__).resolve().parents[2]).resolve()
    # Install root is the parent of `current/` (e.g. /srv/Birdeye_MCP -> /srv/Birdeye_MCP/config/users)
    install_root = root.parent if root.name.lower() == "current" else root.parent
    return (install_root / "config" / "users").resolve()


def validate_profile_name(user_name: str) -> str:
    """Validate and return a safe profile identifier (without `.config` suffix)."""
    if not isinstance(user_name, str):
        raise UserProfileError("user_name must be a string")
    raw = user_name.strip()
    if not raw or not USER_NAME_RE.match(raw):
        raise UserProfileError(
            "Invalid user_name: must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
        )
    if ".." in raw or "/" in raw or "\\" in raw:
        raise UserProfileError("Invalid user_name: path traversal characters are forbidden")
    if raw.lower() in RESERVED_NAMES:
        raise UserProfileError(f"Invalid user_name: '{raw}' is a reserved OS name")
    return raw


def _reject_secret_keys(obj: Any, path: str = "") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k)
            full = f"{path}.{key_str}" if path else key_str
            if SECRET_KEY_RE.search(key_str):
                raise UserProfileError(
                    f"Secret/credential field '{full}' is forbidden in user configuration profiles"
                )
            _reject_secret_keys(v, full)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _reject_secret_keys(item, f"{path}[{idx}]")


def validate_profile_payload(user_name: str, data: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a user profile payload against ``user.schema.json``."""
    safe_name = validate_profile_name(user_name)
    if not isinstance(data, dict):
        raise UserProfileError("User profile payload must be a JSON object")
    _reject_secret_keys(data)

    unknown = set(data.keys()) - ALLOWED_TOP_KEYS
    if unknown:
        raise UserProfileError(f"Unsupported profile fields: {', '.join(sorted(unknown))}")

    schema_version = data.get("schema_version", 1)
    if schema_version != 1 or isinstance(schema_version, bool):
        raise UserProfileError("schema_version must be integer 1")

    user_id = data.get("user_id", safe_name)
    if not isinstance(user_id, str) or user_id != safe_name:
        raise UserProfileError("user_id must match the profile name")

    normalized: dict[str, Any] = {
        "schema_version": 1,
        "user_id": safe_name,
    }

    if "display_name" in data and data["display_name"] is not None:
        dn = data["display_name"]
        if not isinstance(dn, str) or not dn.strip() or len(dn) > 128:
            raise UserProfileError("display_name must be a non-empty string (<= 128 chars)")
        normalized["display_name"] = dn.strip()

    if "preferred_workspace" in data and data["preferred_workspace"] is not None:
        pw = data["preferred_workspace"]
        if not isinstance(pw, str) or len(pw) > 256:
            raise UserProfileError("preferred_workspace must be a string (<= 256 chars)")
        normalized["preferred_workspace"] = pw.strip()

    if "preferred_machine" in data and data["preferred_machine"] is not None:
        pm = data["preferred_machine"]
        if not isinstance(pm, str) or len(pm) > 64:
            raise UserProfileError("preferred_machine must be a string (<= 64 chars)")
        normalized["preferred_machine"] = pm.strip()

    if "preferred_skills_paths" in data and data["preferred_skills_paths"] is not None:
        raw_paths = data["preferred_skills_paths"]
        if not isinstance(raw_paths, list):
            raise UserProfileError("preferred_skills_paths must be a list of strings")
        deduped: list[str] = []
        seen: set[str] = set()
        for item in raw_paths:
            if not isinstance(item, str) or not item.strip() or len(item) > 512:
                raise UserProfileError("Each preferred_skills_paths entry must be a non-empty string")
            val = item.strip()
            if val not in seen:
                seen.add(val)
                deduped.append(val)
        normalized["preferred_skills_paths"] = deduped
    else:
        normalized["preferred_skills_paths"] = []

    if "ui_preferences" in data and data["ui_preferences"] is not None:
        ui = data["ui_preferences"]
        if not isinstance(ui, dict):
            raise UserProfileError("ui_preferences must be an object")
        bad_ui = set(ui.keys()) - ALLOWED_UI_KEYS
        if bad_ui:
            raise UserProfileError(f"Unsupported ui_preferences fields: {', '.join(sorted(bad_ui))}")
        ui_norm: dict[str, Any] = {}
        if "theme" in ui:
            if ui["theme"] not in ALLOWED_THEMES:
                raise UserProfileError(f"ui_preferences.theme must be one of {sorted(ALLOWED_THEMES)}")
            ui_norm["theme"] = ui["theme"]
        if "compact_mode" in ui:
            if not isinstance(ui["compact_mode"], bool):
                raise UserProfileError("ui_preferences.compact_mode must be boolean")
            ui_norm["compact_mode"] = ui["compact_mode"]
        if "default_tab" in ui:
            if ui["default_tab"] not in ALLOWED_TABS:
                raise UserProfileError(f"ui_preferences.default_tab must be one of {sorted(ALLOWED_TABS)}")
            ui_norm["default_tab"] = ui["default_tab"]
        normalized["ui_preferences"] = ui_norm
    else:
        normalized["ui_preferences"] = {}

    normalized["updated_at"] = (
        str(data["updated_at"])
        if isinstance(data.get("updated_at"), str) and data["updated_at"].strip()
        else datetime.now(timezone.utc).isoformat()
    )
    return normalized


def profile_path(user_name: str, users_dir: Path | None = None) -> Path:
    """Resolve the path for ``<user_name>.config`` and verify containment."""
    safe_name = validate_profile_name(user_name)
    base = (users_dir or default_user_profiles_dir()).resolve()
    target = (base / f"{safe_name}.config").resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise UserProfileError("Resolved profile path escapes user config directory") from exc
    if target.parent != base:
        raise UserProfileError("Profile path must reside directly inside user config directory")
    return target


def _check_case_collision(safe_name: str, base: Path) -> None:
    if not base.is_dir():
        return
    expected_lower = f"{safe_name}.config".lower()
    expected_exact = f"{safe_name}.config"
    for entry in base.iterdir():
        if entry.name.lower() == expected_lower and entry.name != expected_exact:
            raise UserProfileError(
                f"Case-insensitive profile collision: '{expected_exact}' conflicts with existing '{entry.name}'"
            )


def list_user_profiles(users_dir: Path | None = None) -> list[str]:
    """Return sorted valid profile names present in ``users_dir``."""
    base = (users_dir or default_user_profiles_dir()).resolve()
    if not base.is_dir():
        return []
    names: list[str] = []
    for entry in sorted(base.iterdir()):
        if entry.is_file() and entry.name.endswith(".config"):
            stem = entry.name[:-len(".config")]
            try:
                names.append(validate_profile_name(stem))
            except UserProfileError:
                continue
    return names


def load_user_profile(user_name: str, users_dir: Path | None = None) -> dict[str, Any]:
    """Load and validate an existing ``<user_name>.config`` profile."""
    safe_name = validate_profile_name(user_name)
    base = (users_dir or default_user_profiles_dir()).resolve()
    target = profile_path(safe_name, base)
    with _lock_for_dir(base):
        _check_case_collision(safe_name, base)
        if not target.is_file():
            raise FileNotFoundError(f"User profile not found: {safe_name}.config")
        raw = json.loads(target.read_text(encoding="utf-8"))
        return validate_profile_payload(safe_name, raw)


def save_user_profile(
    user_name: str,
    data: dict[str, Any],
    users_dir: Path | None = None,
) -> Path:
    """Validate and atomically write ``<user_name>.config`` (temp + fsync + replace)."""
    safe_name = validate_profile_name(user_name)
    base = (users_dir or default_user_profiles_dir()).resolve()
    target = profile_path(safe_name, base)
    payload = validate_profile_payload(
        safe_name,
        {**data, "user_id": safe_name, "updated_at": datetime.now(timezone.utc).isoformat()},
    )
    serialized = json.dumps(payload, indent=2, sort_keys=True) + "\n"

    with _lock_for_dir(base):
        base.mkdir(parents=True, exist_ok=True)
        _check_case_collision(safe_name, base)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{safe_name}.", suffix=".tmp", dir=str(base))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(serialized)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    return target


def resolve_effective_preferences(
    install_policy: dict[str, Any],
    user_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute effective runtime preferences with strict security-policy precedence.

    Precedence (highest to lowest):
      1. Installation security policy (``paused``, ``system_access``, ``allowed_paths``,
         ``permission``, explicit ``DENY``) — NEVER overridden by user preferences.
      2. Installation defaults.
      3. User profile preferences (UI theme, preferred workspace/machine/skills
         paths, filtered by installation security policy).
    """
    policy = install_policy if isinstance(install_policy, dict) else {}
    profile = user_profile if isinstance(user_profile, dict) else {}

    paused = bool(policy.get("paused", False))
    system_access = bool(policy.get("system_access", False))
    approved_workspaces = {
        str(w).strip().lower()
        for w in (policy.get("approved_workspaces") or [])
        if str(w).strip()
    }
    policy_permission = str(policy.get("permission") or "read_only").strip().lower()
    if policy_permission not in {"read_only", "write_allowed"}:
        policy_permission = "read_only"

    preferred_workspace = str(profile.get("preferred_workspace") or "").strip()
    workspace_allowed = True
    if preferred_workspace:
        if paused:
            workspace_allowed = False
        elif not system_access and approved_workspaces and preferred_workspace.lower() not in approved_workspaces:
            workspace_allowed = False

    effective_workspace = preferred_workspace if (preferred_workspace and workspace_allowed) else str(
        policy.get("default_workspace") or ""
    ).strip()

    return {
        "user_id": profile.get("user_id"),
        "paused": paused,
        "system_access": system_access,
        "permission": "read_only" if paused else policy_permission,
        "effective_workspace": effective_workspace,
        "preferred_workspace_denied": bool(preferred_workspace and not workspace_allowed),
        "preferred_machine": str(profile.get("preferred_machine") or policy.get("default_machine") or "").strip(),
        "preferred_skills_paths": list(profile.get("preferred_skills_paths") or []),
        "ui_preferences": dict(profile.get("ui_preferences") or {}),
    }
