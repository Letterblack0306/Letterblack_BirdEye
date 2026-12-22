"""Oracle-managed OAuth 2.1, multi-user API keys, legacy Bearer compatibility, and PC registration/activation.

Security invariants:
- Raw tokens, API keys, activation codes, and passphrases are NEVER stored in SQLite, JSON config, or audit logs.
- All credentials are stored strictly as SHA-256 digests (for high-entropy tokens/keys) or salted PBKDF2-HMAC-SHA256
  hashes (for user passphrases) and verified with constant-time hmac.compare_digest.
- OAuth /authorize NEVER auto-issues tokens; it redirects to /oauth/consent where owner/user credentials
  (or Control Center local owner approval) must be genuinely verified before minting a PKCE-bound code.
- Legacy Bearer credentials remain supported alongside OAuth via hashed storage or BIRDEYE_HTTP_TOKEN.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from pydantic import AnyHttpUrl, AnyUrl
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUTH_CONFIG_PATH = ROOT / "config" / "auth.json"
USERNAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}$")
PC_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}$")
VALID_ROLES = frozenset({"owner", "member", "readonly"})
VALID_ENFORCEMENT_MODES = frozenset({"loopback-only", "optional", "enforced"})
VALID_PC_STATUSES = frozenset({"pending", "active", "suspended", "revoked"})
DEFAULT_SCOPES = ["birdeye", "mcp:tools", "mcp:read", "mcp:write"]
NO_CACHE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _hash_passphrase(passphrase: str, salt: bytes | None = None) -> tuple[str, str]:
    salt_bytes = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt_bytes, 200_000)
    return salt_bytes.hex(), digest.hex()


def _verify_passphrase(passphrase: str, salt_hex: str | None, hash_hex: str | None) -> bool:
    if not passphrase or not salt_hex or not hash_hex:
        return False
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    _, computed = _hash_passphrase(passphrase, salt)
    return hmac.compare_digest(computed, hash_hex)


def default_auth_settings() -> dict[str, Any]:
    port = int(os.environ.get("BIRDEYE_HTTP_PORT", "8766") or "8766")
    issuer = os.environ.get("BIRDEYE_OAUTH_ISSUER_URL", "").strip() or f"http://127.0.0.1:{port}"
    resource = os.environ.get("BIRDEYE_OAUTH_RESOURCE_URL", "").strip() or f"{issuer.rstrip('/')}/mcp"
    return {
        "schema_version": 1,
        "enforcement_mode": "optional",
        "oauth_enabled": True,
        "allow_dcr": True,
        "allow_legacy_bearer": True,
        "issuer_url": issuer.rstrip("/"),
        "resource_url": resource.rstrip("/"),
        "access_token_ttl_seconds": 3600,
        "refresh_token_ttl_seconds": 2592000,
        "scopes_supported": list(DEFAULT_SCOPES),
        "legacy_bearer_hashes": [],
        "static_oauth_clients": [],
    }


def _safe_model_kwargs(model_cls: type[Any], kwargs: dict[str, Any]) -> dict[str, Any]:
    fields = getattr(model_cls, "model_fields", None)
    if not isinstance(fields, dict):
        return kwargs
    return {k: v for k, v in kwargs.items() if k in fields}


class BirdEyeAuthStore:
    """Authoritative SQLite + config/auth.json store for OAuth, users, API keys, and PCs."""

    def __init__(
        self,
        *,
        state_dir: Path | None = None,
        config_path: Path | None = None,
    ) -> None:
        self.config_path = (config_path or DEFAULT_AUTH_CONFIG_PATH).resolve()
        if state_dir is None:
            raw_state = os.environ.get("BIRDEYE_LOCAL_STATE_ROOT") or os.environ.get("BIRDEYE_STATE_ROOT")
            state_dir = Path(raw_state) if raw_state else (ROOT / "state")
        self.state_dir = Path(state_dir).expanduser().resolve()
        self.db_path = self.state_dir / "auth.sqlite3"
        self._lock = threading.RLock()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._ensure_owner_user()

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=5000")
        try:
            with db:
                yield db
        finally:
            db.close()

    def _init_db(self) -> None:
        with self._lock, self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'member',
                    status TEXT NOT NULL DEFAULT 'active',
                    scopes_json TEXT NOT NULL DEFAULT '["mcp:tools","mcp:read","mcp:write"]',
                    passphrase_salt TEXT,
                    passphrase_hash TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS api_keys (
                    key_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    key_prefix TEXT NOT NULL,
                    key_hash TEXT UNIQUE NOT NULL,
                    key_type TEXT NOT NULL DEFAULT 'user',
                    pc_id TEXT,
                    scopes_json TEXT NOT NULL DEFAULT '["mcp:tools","mcp:read","mcp:write"]',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    expires_at TEXT,
                    last_used_at TEXT,
                    revoked_at TEXT
                );
                CREATE TABLE IF NOT EXISTS pcs (
                    pc_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    hostname TEXT NOT NULL,
                    os TEXT NOT NULL DEFAULT 'Windows',
                    owner_user_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    activation_code_hash TEXT,
                    activation_expires_at TEXT,
                    ssh_host TEXT,
                    ssh_port INTEGER,
                    ssh_user TEXT,
                    default_workspace TEXT,
                    activated_at TEXT,
                    last_seen_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oauth_clients (
                    client_id TEXT PRIMARY KEY,
                    client_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oauth_pending_auth (
                    request_id TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    redirect_uri TEXT NOT NULL,
                    redirect_uri_provided_explicitly INTEGER NOT NULL DEFAULT 1,
                    state TEXT,
                    scopes_json TEXT NOT NULL,
                    code_challenge TEXT NOT NULL,
                    resource TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    approved_user_id TEXT,
                    created_at TEXT NOT NULL,
                    expires_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oauth_codes (
                    code_hash TEXT PRIMARY KEY,
                    client_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    redirect_uri TEXT NOT NULL,
                    redirect_uri_provided_explicitly INTEGER NOT NULL DEFAULT 1,
                    scopes_json TEXT NOT NULL,
                    code_challenge TEXT NOT NULL,
                    resource TEXT,
                    expires_at REAL NOT NULL,
                    used_at TEXT
                );
                CREATE TABLE IF NOT EXISTS oauth_tokens (
                    token_hash TEXT PRIMARY KEY,
                    token_type TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    scopes_json TEXT NOT NULL,
                    resource TEXT,
                    expires_at INTEGER,
                    revoked_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS browser_sessions (
                    session_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    username TEXT NOT NULL,
                    role TEXT NOT NULL,
                    scopes_json TEXT NOT NULL,
                    auth_method TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    revoked_at TEXT
                );
                """
            )

    def _ensure_owner_user(self) -> None:
        now = utc_now()
        with self._lock, self._connect() as db:
            row = db.execute("SELECT user_id FROM users WHERE role='owner' LIMIT 1").fetchone()
            if row is None:
                db.execute(
                    """
                    INSERT INTO users (
                        user_id, username, display_name, role, status, scopes_json,
                        passphrase_salt, passphrase_hash, created_at, updated_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        "owner",
                        "owner",
                        "BirdEye Owner",
                        "owner",
                        "active",
                        json.dumps(DEFAULT_SCOPES),
                        None,
                        None,
                        now,
                        now,
                    ),
                )

    # ------------------------------------------------------------------
    # Settings (config/auth.json)
    # ------------------------------------------------------------------

    def get_settings(self) -> dict[str, Any]:
        settings = default_auth_settings()
        if self.config_path.is_file():
            try:
                loaded = json.loads(self.config_path.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, dict):
                    settings.update(loaded)
            except (OSError, ValueError):
                pass
        env_issuer = os.environ.get("BIRDEYE_OAUTH_ISSUER_URL", "").strip()
        if env_issuer:
            settings["issuer_url"] = env_issuer.rstrip("/")
        env_resource = os.environ.get("BIRDEYE_OAUTH_RESOURCE_URL", "").strip()
        if env_resource:
            settings["resource_url"] = env_resource.rstrip("/")
        elif not settings.get("resource_url"):
            settings["resource_url"] = f"{str(settings['issuer_url']).rstrip('/')}/mcp"
        if settings.get("enforcement_mode") not in VALID_ENFORCEMENT_MODES:
            settings["enforcement_mode"] = "optional"
        hashes = settings.get("legacy_bearer_hashes")
        if not isinstance(hashes, list):
            settings["legacy_bearer_hashes"] = []
        static_clients = settings.get("static_oauth_clients")
        if not isinstance(static_clients, list):
            settings["static_oauth_clients"] = []
        scopes = settings.get("scopes_supported")
        if not isinstance(scopes, list) or not scopes:
            settings["scopes_supported"] = list(DEFAULT_SCOPES)
        elif "birdeye" not in scopes:
            settings["scopes_supported"] = ["birdeye", *scopes]
        return settings

    def save_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            current = self.get_settings()
            if "enforcement_mode" in updates:
                mode = str(updates["enforcement_mode"] or "").strip()
                if mode not in VALID_ENFORCEMENT_MODES:
                    raise ValueError(f"enforcement_mode must be one of {sorted(VALID_ENFORCEMENT_MODES)}")
                current["enforcement_mode"] = mode
            for flag in ("oauth_enabled", "allow_dcr", "allow_legacy_bearer"):
                if flag in updates:
                    current[flag] = bool(updates[flag])
            if "issuer_url" in updates and str(updates["issuer_url"]).strip():
                url = str(updates["issuer_url"]).strip().rstrip("/")
                if not url.startswith(("http://", "https://")):
                    raise ValueError("issuer_url must start with http:// or https://")
                current["issuer_url"] = url
                if "resource_url" not in updates:
                    current["resource_url"] = f"{url}/mcp"
            if "resource_url" in updates and str(updates["resource_url"]).strip():
                rurl = str(updates["resource_url"]).strip().rstrip("/")
                if not rurl.startswith(("http://", "https://")):
                    raise ValueError("resource_url must start with http:// or https://")
                current["resource_url"] = rurl
            if "access_token_ttl_seconds" in updates:
                ttl = int(updates["access_token_ttl_seconds"])
                if not 300 <= ttl <= 86400 * 30:
                    raise ValueError("access_token_ttl_seconds must be between 300 and 2592000")
                current["access_token_ttl_seconds"] = ttl
            if "refresh_token_ttl_seconds" in updates:
                rttl = int(updates["refresh_token_ttl_seconds"])
                if not 3600 <= rttl <= 86400 * 365:
                    raise ValueError("refresh_token_ttl_seconds must be between 3600 and 31536000")
                current["refresh_token_ttl_seconds"] = rttl
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.config_path)
            return current

    def add_legacy_bearer_token(self, raw_token: str, *, label: str = "legacy-profile") -> dict[str, Any]:
        token = str(raw_token or "").strip()
        if len(token) < 16:
            raise ValueError("Legacy Bearer token must be at least 16 characters")
        digest = sha256_hex(token)
        prefix = token[:8] + "..."
        with self._lock:
            current = self.get_settings()
            entries = [e for e in current.get("legacy_bearer_hashes", []) if isinstance(e, dict)]
            if not any(e.get("sha256") == digest for e in entries):
                entries.append({
                    "id": f"leg-{uuid.uuid4().hex[:8]}",
                    "label": str(label or "legacy-profile")[:80],
                    "prefix": prefix,
                    "sha256": digest,
                    "added_at": utc_now(),
                })
            current["legacy_bearer_hashes"] = entries
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.config_path)
        return {"ok": True, "prefix": prefix, "sha256_prefix": digest[:12], "count": len(entries)}

    def upsert_static_oauth_client(
        self,
        *,
        client_id: str,
        client_name: str | None = None,
        redirect_uris: list[str],
        scope: str | None = None,
        token_endpoint_auth_method: str = "none",
        client_secret: str | None = None,
    ) -> dict[str, Any]:
        cid = str(client_id or "").strip()
        if not cid or len(cid) > 128:
            raise ValueError("client_id must be 1-128 characters")
        uris = [str(u).strip() for u in (redirect_uris or []) if str(u).strip().startswith(("http://", "https://"))]
        if not uris:
            raise ValueError("At least one valid http(s) redirect_uri is required")
        method = str(token_endpoint_auth_method or "none").strip()
        if method not in {"none", "client_secret_post", "client_secret_basic"}:
            raise ValueError("token_endpoint_auth_method must be none, client_secret_post, or client_secret_basic")
        scope_str = str(scope or " ".join(DEFAULT_SCOPES)).strip()
        entry: dict[str, Any] = {
            "client_id": cid,
            "client_name": str(client_name or cid).strip()[:120],
            "redirect_uris": uris,
            "scope": scope_str,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": method,
            "updated_at": utc_now(),
        }
        if client_secret and str(client_secret).strip():
            entry["client_secret"] = str(client_secret).strip()
        with self._lock:
            current = self.get_settings()
            clients = [c for c in (current.get("static_oauth_clients") or []) if isinstance(c, dict) and c.get("client_id") != cid]
            clients.append(entry)
            current["static_oauth_clients"] = clients
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.config_path)
        return {
            "ok": True,
            "client_id": cid,
            "client_name": entry["client_name"],
            "redirect_uris": uris,
            "scope": scope_str,
            "token_endpoint_auth_method": method,
            "has_secret": bool(entry.get("client_secret")),
        }

    def remove_static_oauth_client(self, client_id: str) -> dict[str, Any]:
        cid = str(client_id or "").strip()
        with self._lock:
            current = self.get_settings()
            before = [c for c in (current.get("static_oauth_clients") or []) if isinstance(c, dict)]
            after = [c for c in before if c.get("client_id") != cid]
            if len(after) == len(before):
                raise ValueError("Static OAuth client not found")
            current["static_oauth_clients"] = after
            tmp = self.config_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.config_path)
        return {"ok": True, "removed": cid}

    def remove_legacy_bearer_hash(self, entry_id: str) -> dict[str, Any]:
        with self._lock:
            current = self.get_settings()
            before = [e for e in current.get("legacy_bearer_hashes", []) if isinstance(e, dict)]
            after = [e for e in before if e.get("id") != entry_id]
            if len(after) == len(before):
                raise ValueError("Legacy token entry not found")
            current["legacy_bearer_hashes"] = after
            tmp = self.config_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.config_path)
        return {"ok": True, "removed": entry_id, "remaining": len(after)}

    # ------------------------------------------------------------------
    # Users & Passphrases
    # ------------------------------------------------------------------

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as db:
            rows = db.execute("SELECT * FROM users ORDER BY (role='owner') DESC, created_at ASC").fetchall()
            key_counts = {
                str(r["user_id"]): int(r["cnt"])
                for r in db.execute("SELECT user_id, COUNT(*) AS cnt FROM api_keys WHERE status='active' GROUP BY user_id")
            }
            pc_counts = {
                str(r["owner_user_id"]): int(r["cnt"])
                for r in db.execute("SELECT owner_user_id, COUNT(*) AS cnt FROM pcs WHERE status='active' GROUP BY owner_user_id")
            }
        result = []
        for row in rows:
            uid = str(row["user_id"])
            result.append({
                "user_id": uid,
                "username": row["username"],
                "display_name": row["display_name"],
                "role": row["role"],
                "status": row["status"],
                "scopes": json.loads(str(row["scopes_json"] or "[]")),
                "has_passphrase": bool(row["passphrase_hash"]),
                "active_key_count": key_counts.get(uid, 0),
                "active_pc_count": pc_counts.get(uid, 0),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            })
        return result

    def create_user(
        self,
        *,
        username: str,
        display_name: str | None = None,
        role: str = "member",
        scopes: list[str] | None = None,
        passphrase: str | None = None,
    ) -> dict[str, Any]:
        uname = str(username or "").strip()
        if not USERNAME_RE.fullmatch(uname):
            raise ValueError("username must be 2-64 characters (letters, digits, ., _, -)")
        if role not in VALID_ROLES:
            raise ValueError(f"role must be one of {sorted(VALID_ROLES)}")
        scope_list = [str(s).strip() for s in (scopes or (["mcp:read"] if role == "readonly" else DEFAULT_SCOPES)) if str(s).strip()]
        salt_hex, hash_hex = _hash_passphrase(passphrase) if passphrase else (None, None)
        uid = f"usr-{uuid.uuid4().hex[:10]}"
        now = utc_now()
        with self._lock, self._connect() as db:
            exists = db.execute("SELECT 1 FROM users WHERE lower(username)=lower(?)", (uname,)).fetchone()
            if exists:
                raise ValueError(f"User '{uname}' already exists")
            db.execute(
                """
                INSERT INTO users (
                    user_id, username, display_name, role, status, scopes_json,
                    passphrase_salt, passphrase_hash, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    uid,
                    uname,
                    (display_name or uname).strip()[:80],
                    role,
                    "active",
                    json.dumps(scope_list),
                    salt_hex,
                    hash_hex,
                    now,
                    now,
                ),
            )
        return {"ok": True, "user_id": uid, "username": uname, "role": role, "status": "active", "scopes": scope_list}

    def set_user_status(self, user_id: str, status: str) -> dict[str, Any]:
        if status not in {"active", "disabled"}:
            raise ValueError("status must be 'active' or 'disabled'")
        now = utc_now()
        with self._lock, self._connect() as db:
            row = db.execute("SELECT role FROM users WHERE user_id=?", (user_id,)).fetchone()
            if row is None:
                raise ValueError("User not found")
            if row["role"] == "owner" and status != "active":
                raise ValueError("Cannot disable the primary owner user")
            db.execute("UPDATE users SET status=?, updated_at=? WHERE user_id=?", (status, now, user_id))
        return {"ok": True, "user_id": user_id, "status": status}

    def set_user_passphrase(self, user_id: str, passphrase: str) -> dict[str, Any]:
        if not isinstance(passphrase, str) or len(passphrase) < 8:
            raise ValueError("Passphrase must be at least 8 characters")
        salt_hex, hash_hex = _hash_passphrase(passphrase)
        now = utc_now()
        with self._lock, self._connect() as db:
            row = db.execute("SELECT user_id FROM users WHERE user_id=?", (user_id,)).fetchone()
            if row is None:
                raise ValueError("User not found")
            db.execute(
                "UPDATE users SET passphrase_salt=?, passphrase_hash=?, updated_at=? WHERE user_id=?",
                (salt_hex, hash_hex, now, user_id),
            )
        return {"ok": True, "user_id": user_id, "has_passphrase": True}

    def authenticate_consent_secret(self, *, username: str | None, secret_value: str) -> dict[str, Any] | None:
        """Verify owner/user passphrase, active user API key, or active legacy Bearer token for OAuth consent."""
        raw = str(secret_value or "").strip()
        if not raw:
            return None
        # 1. Check user passphrase (matching username or owner)
        with self._lock, self._connect() as db:
            if username and username.strip():
                rows = db.execute(
                    "SELECT * FROM users WHERE lower(username)=lower(?) AND status='active'",
                    (username.strip(),),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM users WHERE status='active' ORDER BY (role='owner') DESC"
                ).fetchall()
        for row in rows:
            if _verify_passphrase(raw, row["passphrase_salt"], row["passphrase_hash"]):
                return {
                    "user_id": str(row["user_id"]),
                    "username": str(row["username"]),
                    "role": str(row["role"]),
                    "scopes": json.loads(str(row["scopes_json"] or "[]")),
                    "auth_method": "passphrase",
                }
        # 2. Check active user API key or legacy Bearer token
        verified = self.verify_bearer_token(raw)
        if verified and verified.get("kind") in {"api_key", "legacy_bearer"}:
            return {
                "user_id": str(verified.get("user_id") or "owner"),
                "username": str(verified.get("username") or "owner"),
                "role": str(verified.get("role") or "owner"),
                "scopes": list(verified.get("scopes") or DEFAULT_SCOPES),
                "auth_method": str(verified["kind"]),
            }
        return None

    # ------------------------------------------------------------------
    # Control Center Browser Sessions (hashed tokens only)
    # ------------------------------------------------------------------

    def create_browser_session(self, user_info: dict[str, Any], *, ttl_seconds: int = 86400) -> dict[str, Any]:
        import secrets
        raw_token = "bes_" + secrets.token_urlsafe(32)
        tok_hash = sha256_hex(raw_token)
        now_ts = time.time()
        exp_ts = now_ts + max(300, int(ttl_seconds))
        now_iso = utc_now()
        uid = str(user_info.get("user_id") or "owner")
        uname = str(user_info.get("username") or "owner")
        role = str(user_info.get("role") or "owner")
        scopes = list(user_info.get("scopes") or DEFAULT_SCOPES)
        with self._lock, self._connect() as db:
            db.execute("DELETE FROM browser_sessions WHERE expires_at < ? OR revoked_at IS NOT NULL", (now_ts,))
            db.execute(
                "INSERT INTO browser_sessions (session_hash,user_id,username,role,scopes_json,auth_method,created_at,expires_at,revoked_at) VALUES (?,?,?,?,?,?,?,?,NULL)",
                (tok_hash, uid, uname, role, json.dumps(scopes), str(user_info.get("auth_method") or "passphrase"), now_iso, exp_ts),
            )
        return {
            "token": raw_token, "user_id": uid, "username": uname, "role": role,
            "scopes": scopes, "expires_at": datetime.fromtimestamp(exp_ts, tz=timezone.utc).isoformat(),
            "max_age": max(300, int(ttl_seconds)),
        }

    def get_browser_session(self, raw_token: str | None) -> dict[str, Any] | None:
        tok = str(raw_token or "").strip()
        if not tok:
            return None
        with self._lock, self._connect() as db:
            row = db.execute("SELECT * FROM browser_sessions WHERE session_hash=? AND revoked_at IS NULL", (sha256_hex(tok),)).fetchone()
        if row is None or float(row["expires_at"]) <= time.time():
            return None
        return {
            "kind": "browser_session", "user_id": str(row["user_id"]), "username": str(row["username"]),
            "role": str(row["role"]), "scopes": json.loads(str(row["scopes_json"] or "[]")),
            "auth_method": str(row["auth_method"]),
            "expires_at": datetime.fromtimestamp(float(row["expires_at"]), tz=timezone.utc).isoformat(),
        }

    def revoke_browser_session(self, raw_token: str | None) -> bool:
        tok = str(raw_token or "").strip()
        if not tok:
            return False
        with self._lock, self._connect() as db:
            return db.execute("UPDATE browser_sessions SET revoked_at=? WHERE session_hash=? AND revoked_at IS NULL", (utc_now(), sha256_hex(tok))).rowcount > 0

    # ------------------------------------------------------------------
    # Per-User API Keys & PC Device Keys
    # ------------------------------------------------------------------

    def list_api_keys(self, *, user_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as db:
            if user_id:
                rows = db.execute(
                    "SELECT k.*, u.username FROM api_keys k LEFT JOIN users u ON u.user_id=k.user_id "
                    "WHERE k.user_id=? ORDER BY k.created_at DESC",
                    (user_id,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT k.*, u.username FROM api_keys k LEFT JOIN users u ON u.user_id=k.user_id "
                    "ORDER BY k.created_at DESC"
                ).fetchall()
        return [
            {
                "key_id": r["key_id"],
                "user_id": r["user_id"],
                "username": r["username"] or r["user_id"],
                "label": r["label"],
                "key_prefix": r["key_prefix"],
                "key_type": r["key_type"],
                "pc_id": r["pc_id"],
                "scopes": json.loads(str(r["scopes_json"] or "[]")),
                "status": r["status"],
                "created_at": r["created_at"],
                "expires_at": r["expires_at"],
                "last_used_at": r["last_used_at"],
                "revoked_at": r["revoked_at"],
            }
            for r in rows
        ]

    def create_api_key(
        self,
        *,
        user_id: str,
        label: str,
        expires_days: int | None = None,
        scopes: list[str] | None = None,
        key_type: str = "user",
        pc_id: str | None = None,
    ) -> dict[str, Any]:
        clean_label = str(label or "").strip()[:80]
        if not clean_label:
            raise ValueError("label is required")
        with self._lock, self._connect() as db:
            user = db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
            if user is None:
                raise ValueError("User not found")
            if user["status"] != "active":
                raise ValueError("Cannot issue keys for a disabled user")
            user_scopes = json.loads(str(user["scopes_json"] or "[]"))
            final_scopes = [str(s) for s in (scopes or user_scopes) if str(s).strip()]
            prefix_tag = "be_pc_" if key_type == "pc" else "be_usr_"
            raw_key = prefix_tag + secrets.token_urlsafe(32)
            key_prefix = raw_key[:14] + "..."
            key_hash = sha256_hex(raw_key)
            key_id = f"key-{uuid.uuid4().hex[:10]}"
            now = utc_now()
            expires_at = None
            if expires_days is not None and int(expires_days) > 0:
                expires_at = (datetime.now(timezone.utc) + timedelta(days=int(expires_days))).isoformat()
            db.execute(
                """
                INSERT INTO api_keys (
                    key_id, user_id, label, key_prefix, key_hash, key_type, pc_id,
                    scopes_json, status, created_at, expires_at, last_used_at, revoked_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    key_id,
                    user_id,
                    clean_label,
                    key_prefix,
                    key_hash,
                    key_type,
                    pc_id,
                    json.dumps(final_scopes),
                    "active",
                    now,
                    expires_at,
                    None,
                    None,
                ),
            )
        return {
            "ok": True,
            "key_id": key_id,
            "user_id": user_id,
            "label": clean_label,
            "key_prefix": key_prefix,
            "key_type": key_type,
            "pc_id": pc_id,
            "scopes": final_scopes,
            "expires_at": expires_at,
            "api_key": raw_key,  # Returned ONCE on creation; never persisted raw.
        }

    def revoke_api_key(self, key_id: str) -> dict[str, Any]:
        now = utc_now()
        with self._lock, self._connect() as db:
            row = db.execute("SELECT key_id FROM api_keys WHERE key_id=?", (key_id,)).fetchone()
            if row is None:
                raise ValueError("API key not found")
            db.execute(
                "UPDATE api_keys SET status='revoked', revoked_at=? WHERE key_id=?",
                (now, key_id),
            )
        return {"ok": True, "key_id": key_id, "status": "revoked", "revoked_at": now}

    def rotate_api_key(self, key_id: str) -> dict[str, Any]:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT * FROM api_keys WHERE key_id=?", (key_id,)).fetchone()
            if row is None:
                raise ValueError("API key not found")
            old = dict(row)
        self.revoke_api_key(key_id)
        created = self.create_api_key(
            user_id=str(old["user_id"]),
            label=str(old["label"]),
            scopes=json.loads(str(old["scopes_json"] or "[]")),
            key_type=str(old["key_type"] or "user"),
            pc_id=old["pc_id"],
        )
        created["rotated_from"] = key_id
        return created

    # ------------------------------------------------------------------
    # PC Registration & Activation Lifecycle
    # ------------------------------------------------------------------

    def list_pcs(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT p.*, u.username AS owner_username FROM pcs p "
                "LEFT JOIN users u ON u.user_id=p.owner_user_id ORDER BY p.created_at DESC"
            ).fetchall()
            pc_keys = {
                str(r["pc_id"]): {"key_id": r["key_id"], "key_prefix": r["key_prefix"], "last_used_at": r["last_used_at"]}
                for r in db.execute(
                    "SELECT pc_id, key_id, key_prefix, last_used_at FROM api_keys "
                    "WHERE key_type='pc' AND status='active' AND pc_id IS NOT NULL"
                )
            }
        out = []
        for r in rows:
            pid = str(r["pc_id"])
            key_meta = pc_keys.get(pid)
            out.append({
                "pc_id": pid,
                "name": r["name"],
                "hostname": r["hostname"],
                "os": r["os"],
                "owner_user_id": r["owner_user_id"],
                "owner_username": r["owner_username"] or r["owner_user_id"],
                "status": r["status"],
                "has_activation_code": bool(r["activation_code_hash"]),
                "activation_expires_at": r["activation_expires_at"],
                "ssh_host": r["ssh_host"],
                "ssh_port": r["ssh_port"],
                "ssh_user": r["ssh_user"],
                "default_workspace": r["default_workspace"],
                "activated_at": r["activated_at"],
                "last_seen_at": r["last_seen_at"],
                "active_key": key_meta,
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            })
        return out

    def register_pc(
        self,
        *,
        pc_id: str,
        name: str,
        hostname: str,
        os_name: str = "Windows",
        owner_user_id: str = "owner",
        ssh_host: str | None = None,
        ssh_port: int | None = None,
        ssh_user: str | None = None,
        default_workspace: str | None = None,
        auto_activate: bool = False,
    ) -> dict[str, Any]:
        pid = str(pc_id or "").strip().lower()
        if not PC_ID_RE.fullmatch(pid):
            raise ValueError("pc_id must be 2-64 characters (letters, digits, ., _, -)")
        clean_name = str(name or pid).strip()[:80]
        clean_host = str(hostname or "").strip()[:120]
        if not clean_host:
            raise ValueError("hostname is required")
        code = "BE-ACT-" + secrets.token_hex(4).upper() + "-" + secrets.token_hex(4).upper()
        code_hash = sha256_hex(code)
        now = utc_now()
        expires = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
        with self._lock, self._connect() as db:
            user = db.execute("SELECT user_id FROM users WHERE user_id=?", (owner_user_id,)).fetchone()
            if user is None:
                raise ValueError("owner_user_id not found")
            if db.execute("SELECT 1 FROM pcs WHERE pc_id=?", (pid,)).fetchone():
                raise ValueError(f"PC '{pid}' is already registered")
            db.execute(
                """
                INSERT INTO pcs (
                    pc_id, name, hostname, os, owner_user_id, status,
                    activation_code_hash, activation_expires_at,
                    ssh_host, ssh_port, ssh_user, default_workspace,
                    activated_at, last_seen_at, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    pid,
                    clean_name,
                    clean_host,
                    str(os_name or "Windows").strip()[:32],
                    owner_user_id,
                    "pending",
                    code_hash,
                    expires,
                    (ssh_host or "").strip() or None,
                    int(ssh_port) if ssh_port else None,
                    (ssh_user or "").strip() or None,
                    (default_workspace or "").strip() or None,
                    None,
                    None,
                    now,
                    now,
                ),
            )
        result: dict[str, Any] = {
            "ok": True,
            "pc_id": pid,
            "name": clean_name,
            "hostname": clean_host,
            "status": "pending",
            "activation_code": code,
            "activation_expires_at": expires,
        }
        if auto_activate:
            act = self.activate_pc(pid, issue_device_key=True)
            result["status"] = "active"
            result["activated_at"] = act["activated_at"]
            result["device_key"] = act.get("device_key")
            result["key_prefix"] = act.get("key_prefix")
        return result

    def regenerate_pc_activation_code(self, pc_id: str) -> dict[str, Any]:
        code = "BE-ACT-" + secrets.token_hex(4).upper() + "-" + secrets.token_hex(4).upper()
        now = utc_now()
        expires = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
        with self._lock, self._connect() as db:
            row = db.execute("SELECT status FROM pcs WHERE pc_id=?", (pc_id,)).fetchone()
            if row is None:
                raise ValueError("PC not found")
            if row["status"] == "revoked":
                raise ValueError("Cannot generate activation code for a revoked PC")
            db.execute(
                "UPDATE pcs SET activation_code_hash=?, activation_expires_at=?, updated_at=? WHERE pc_id=?",
                (sha256_hex(code), expires, now, pc_id),
            )
        return {"ok": True, "pc_id": pc_id, "activation_code": code, "activation_expires_at": expires}

    def activate_pc(self, pc_id: str, *, issue_device_key: bool = True) -> dict[str, Any]:
        now = utc_now()
        with self._lock, self._connect() as db:
            row = db.execute("SELECT * FROM pcs WHERE pc_id=?", (pc_id,)).fetchone()
            if row is None:
                raise ValueError("PC not found")
            if row["status"] == "revoked":
                raise ValueError("Revoked PC cannot be reactivated; register a new PC identity")
            owner_uid = str(row["owner_user_id"])
            pc_name = str(row["name"])
            db.execute(
                "UPDATE pcs SET status='active', activated_at=?, activation_code_hash=NULL, activation_expires_at=NULL, updated_at=? WHERE pc_id=?",
                (now, now, pc_id),
            )
        out: dict[str, Any] = {"ok": True, "pc_id": pc_id, "status": "active", "activated_at": now}
        if issue_device_key:
            # Revoke any previous active pc key for clean rotation
            with self._lock, self._connect() as db:
                db.execute(
                    "UPDATE api_keys SET status='revoked', revoked_at=? WHERE pc_id=? AND key_type='pc' AND status='active'",
                    (now, pc_id),
                )
            issued = self.create_api_key(
                user_id=owner_uid,
                label=f"PC:{pc_name} ({pc_id})",
                key_type="pc",
                pc_id=pc_id,
            )
            out["device_key"] = issued["api_key"]
            out["key_id"] = issued["key_id"]
            out["key_prefix"] = issued["key_prefix"]
        return out

    def exchange_pc_activation_code(self, *, pc_id: str, activation_code: str, hostname: str) -> dict[str, Any]:
        """Device-side activation: exchange a valid one-time activation code + matching hostname for a PC bearer key."""
        pid = str(pc_id or "").strip().lower()
        code = str(activation_code or "").strip()
        host = str(hostname or "").strip()
        if not pid or not code or not host:
            raise ValueError("pc_id, activation_code, and hostname are required")
        with self._lock, self._connect() as db:
            row = db.execute("SELECT * FROM pcs WHERE pc_id=?", (pid,)).fetchone()
            if row is None:
                raise ValueError("PC is not registered")
            if row["status"] == "revoked":
                raise ValueError("PC is revoked")
            stored_hash = row["activation_code_hash"]
            if not stored_hash or not hmac.compare_digest(sha256_hex(code), str(stored_hash)):
                raise ValueError("Invalid activation code")
            exp = row["activation_expires_at"]
            if exp and datetime.fromisoformat(str(exp)) < datetime.now(timezone.utc):
                raise ValueError("Activation code has expired")
            if str(row["hostname"]).casefold() != host.casefold():
                raise ValueError("Hostname does not match registered PC")
        return self.activate_pc(pid, issue_device_key=True)

    def set_pc_status(self, pc_id: str, status: str) -> dict[str, Any]:
        if status not in VALID_PC_STATUSES:
            raise ValueError(f"status must be one of {sorted(VALID_PC_STATUSES)}")
        now = utc_now()
        with self._lock, self._connect() as db:
            row = db.execute("SELECT pc_id FROM pcs WHERE pc_id=?", (pc_id,)).fetchone()
            if row is None:
                raise ValueError("PC not found")
            db.execute("UPDATE pcs SET status=?, updated_at=? WHERE pc_id=?", (status, now, pc_id))
            if status == "revoked":
                db.execute(
                    "UPDATE api_keys SET status='revoked', revoked_at=? WHERE pc_id=? AND status='active'",
                    (now, pc_id),
                )
        return {"ok": True, "pc_id": pc_id, "status": status}

    def delete_pc(self, pc_id: str) -> dict[str, Any]:
        now = utc_now()
        with self._lock, self._connect() as db:
            row = db.execute("SELECT pc_id FROM pcs WHERE pc_id=?", (pc_id,)).fetchone()
            if row is None:
                raise ValueError("PC not found")
            db.execute(
                "UPDATE api_keys SET status='revoked', revoked_at=? WHERE pc_id=? AND status='active'",
                (now, pc_id),
            )
            db.execute("DELETE FROM pcs WHERE pc_id=?", (pc_id,))
        return {"ok": True, "pc_id": pc_id, "deleted": True}

    # ------------------------------------------------------------------
    # Unified Bearer Verification (OAuth + User API Keys + PC Keys + Legacy)
    # ------------------------------------------------------------------

    def verify_bearer_token(self, raw_token: str) -> dict[str, Any] | None:
        token = str(raw_token or "").strip()
        if not token:
            return None
        digest = sha256_hex(token)
        now_ts = int(time.time())
        now_iso = utc_now()

        # 1. Active OAuth access token
        with self._lock, self._connect() as db:
            tok = db.execute(
                """
                SELECT t.*, u.username, u.role, u.status AS user_status
                FROM oauth_tokens t
                LEFT JOIN users u ON u.user_id = t.user_id
                WHERE t.token_hash=? AND t.token_type='access' AND t.revoked_at IS NULL
                """,
                (digest,),
            ).fetchone()
            if tok is not None:
                if tok["user_status"] and tok["user_status"] != "active":
                    return None
                if tok["expires_at"] is not None and int(tok["expires_at"]) <= now_ts:
                    return None
                return {
                    "kind": "oauth",
                    "client_id": str(tok["client_id"]),
                    "user_id": str(tok["user_id"]),
                    "username": str(tok["username"] or tok["user_id"]),
                    "role": str(tok["role"] or "member"),
                    "scopes": json.loads(str(tok["scopes_json"] or "[]")),
                    "expires_at": tok["expires_at"],
                    "resource": tok["resource"],
                }

            # 2. Active User API key or PC Device key
            key_row = db.execute(
                """
                SELECT k.*, u.username, u.role, u.status AS user_status
                FROM api_keys k
                LEFT JOIN users u ON u.user_id = k.user_id
                WHERE k.key_hash=? AND k.status='active'
                """,
                (digest,),
            ).fetchone()
            if key_row is not None:
                if key_row["user_status"] and key_row["user_status"] != "active":
                    return None
                if key_row["expires_at"] and datetime.fromisoformat(str(key_row["expires_at"])) < datetime.now(timezone.utc):
                    return None
                if key_row["key_type"] == "pc" and key_row["pc_id"]:
                    pc_row = db.execute("SELECT status FROM pcs WHERE pc_id=?", (key_row["pc_id"],)).fetchone()
                    if pc_row is None or pc_row["status"] != "active":
                        return None
                    db.execute("UPDATE pcs SET last_seen_at=? WHERE pc_id=?", (now_iso, key_row["pc_id"]))
                db.execute("UPDATE api_keys SET last_used_at=? WHERE key_id=?", (now_iso, key_row["key_id"]))
                return {
                    "kind": "pc_key" if key_row["key_type"] == "pc" else "api_key",
                    "key_id": str(key_row["key_id"]),
                    "pc_id": key_row["pc_id"],
                    "user_id": str(key_row["user_id"]),
                    "username": str(key_row["username"] or key_row["user_id"]),
                    "role": str(key_row["role"] or "member"),
                    "scopes": json.loads(str(key_row["scopes_json"] or "[]")),
                }

        # 3. Legacy Bearer token (env BIRDEYE_HTTP_TOKEN or config/auth.json hashed legacy tokens)
        env_token = os.environ.get("BIRDEYE_HTTP_TOKEN", "").strip()
        if env_token and hmac.compare_digest(token, env_token):
            return {
                "kind": "legacy_bearer",
                "user_id": "owner",
                "username": "owner",
                "role": "owner",
                "scopes": list(DEFAULT_SCOPES),
                "source": "env",
            }
        settings = self.get_settings()
        if settings.get("allow_legacy_bearer", True):
            for entry in settings.get("legacy_bearer_hashes") or []:
                stored = str(entry.get("sha256") or "") if isinstance(entry, dict) else ""
                if stored and hmac.compare_digest(digest, stored):
                    return {
                        "kind": "legacy_bearer",
                        "user_id": "owner",
                        "username": "owner",
                        "role": "owner",
                        "scopes": list(DEFAULT_SCOPES),
                        "source": str(entry.get("id") or "legacy"),
                    }
        return None

    # ------------------------------------------------------------------
    # OAuth State Helpers (Pending Approvals, Clients, Tokens)
    # ------------------------------------------------------------------

    def list_oauth_state(self) -> dict[str, Any]:
        now_ts = time.time()
        with self._lock, self._connect() as db:
            clients = [
                {
                    "client_id": r["client_id"],
                    "client_name": json.loads(r["client_json"]).get("client_name") or r["client_id"],
                    "redirect_uris": json.loads(r["client_json"]).get("redirect_uris") or [],
                    "created_at": r["created_at"],
                }
                for r in db.execute("SELECT * FROM oauth_clients ORDER BY created_at DESC")
            ]
            pending = [
                {
                    "request_id": r["request_id"],
                    "client_id": r["client_id"],
                    "redirect_uri": r["redirect_uri"],
                    "scopes": json.loads(r["scopes_json"]),
                    "status": r["status"],
                    "created_at": r["created_at"],
                    "expires_in_seconds": max(0, int(float(r["expires_at"]) - now_ts)),
                }
                for r in db.execute(
                    "SELECT * FROM oauth_pending_auth WHERE status='pending' AND expires_at > ? ORDER BY created_at DESC",
                    (now_ts,),
                )
            ]
            active_tokens = db.execute(
                "SELECT COUNT(*) FROM oauth_tokens WHERE token_type='access' AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > ?)",
                (int(now_ts),),
            ).fetchone()[0]
        settings = self.get_settings()
        existing_ids = {c["client_id"] for c in clients}
        for sc in settings.get("static_oauth_clients") or []:
            if not isinstance(sc, dict) or not sc.get("client_id"):
                continue
            cid = str(sc["client_id"])
            if cid in existing_ids:
                continue
            clients.append({
                "client_id": cid,
                "client_name": str(sc.get("client_name") or cid),
                "redirect_uris": list(sc.get("redirect_uris") or []),
                "scope": sc.get("scope"),
                "static": True,
                "token_endpoint_auth_method": sc.get("token_endpoint_auth_method") or "none",
                "created_at": sc.get("updated_at") or "",
            })
        return {
            "clients": clients,
            "pending_approvals": pending,
            "active_access_token_count": int(active_tokens),
        }

    def create_pending_auth(
        self,
        *,
        client_id: str,
        redirect_uri: str,
        redirect_uri_provided_explicitly: bool,
        state: str | None,
        scopes: list[str],
        code_challenge: str,
        resource: str | None,
    ) -> str:
        request_id = secrets.token_urlsafe(24)
        now = utc_now()
        expires = time.time() + 600.0
        with self._lock, self._connect() as db:
            db.execute(
                """
                INSERT INTO oauth_pending_auth (
                    request_id, client_id, redirect_uri, redirect_uri_provided_explicitly,
                    state, scopes_json, code_challenge, resource, status, approved_user_id,
                    created_at, expires_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    request_id,
                    client_id,
                    redirect_uri,
                    1 if redirect_uri_provided_explicitly else 0,
                    state,
                    json.dumps(scopes),
                    code_challenge,
                    resource,
                    "pending",
                    None,
                    now,
                    expires,
                ),
            )
        return request_id

    def get_pending_auth(self, request_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT * FROM oauth_pending_auth WHERE request_id=?", (request_id,)).fetchone()
        if row is None or row["status"] != "pending" or float(row["expires_at"]) <= time.time():
            return None
        return dict(row)

    def approve_pending_auth(self, request_id: str, *, user_id: str) -> tuple[str, str]:
        """Mint a 256-bit single-use PKCE authorization code and return (redirect_url, raw_code)."""
        with self._lock, self._connect() as db:
            row = db.execute("SELECT * FROM oauth_pending_auth WHERE request_id=?", (request_id,)).fetchone()
            if row is None or row["status"] != "pending" or float(row["expires_at"]) <= time.time():
                raise ValueError("Authorization request is invalid or expired")
            raw_code = secrets.token_urlsafe(32)
            code_hash = sha256_hex(raw_code)
            expires = time.time() + 300.0
            db.execute(
                "UPDATE oauth_pending_auth SET status='approved', approved_user_id=? WHERE request_id=?",
                (user_id, request_id),
            )
            db.execute(
                """
                INSERT INTO oauth_codes (
                    code_hash, client_id, user_id, redirect_uri, redirect_uri_provided_explicitly,
                    scopes_json, code_challenge, resource, expires_at, used_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    code_hash,
                    row["client_id"],
                    user_id,
                    row["redirect_uri"],
                    row["redirect_uri_provided_explicitly"],
                    row["scopes_json"],
                    row["code_challenge"],
                    row["resource"],
                    expires,
                    None,
                ),
            )
            params: dict[str, str] = {"code": raw_code}
            if row["state"]:
                params["state"] = str(row["state"])
            sep = "&" if "?" in str(row["redirect_uri"]) else "?"
            return f"{row['redirect_uri']}{sep}{urlencode(params)}", raw_code

    def deny_pending_auth(self, request_id: str) -> str:
        with self._lock, self._connect() as db:
            row = db.execute("SELECT * FROM oauth_pending_auth WHERE request_id=?", (request_id,)).fetchone()
            if row is None or row["status"] != "pending":
                raise ValueError("Authorization request is invalid or already handled")
            db.execute("UPDATE oauth_pending_auth SET status='denied' WHERE request_id=?", (request_id,))
            params: dict[str, str] = {
                "error": "access_denied",
                "error_description": "Owner denied authorization request",
            }
            if row["state"]:
                params["state"] = str(row["state"])
            sep = "&" if "?" in str(row["redirect_uri"]) else "?"
            return f"{row['redirect_uri']}{sep}{urlencode(params)}"

    def revoke_client_tokens(self, client_id: str, *, delete_client: bool = False) -> dict[str, Any]:
        now = utc_now()
        with self._lock, self._connect() as db:
            cur = db.execute(
                "UPDATE oauth_tokens SET revoked_at=? WHERE client_id=? AND revoked_at IS NULL",
                (now, client_id),
            )
            revoked = cur.rowcount
            if delete_client:
                db.execute("DELETE FROM oauth_clients WHERE client_id=?", (client_id,))
        return {"ok": True, "client_id": client_id, "revoked_tokens": revoked, "client_deleted": delete_client}

    def snapshot_for_ui(self) -> dict[str, Any]:
        settings = self.get_settings()
        safe_legacy = [
            {
                "id": e.get("id"),
                "label": e.get("label"),
                "prefix": e.get("prefix"),
                "sha256_prefix": str(e.get("sha256") or "")[:12],
                "added_at": e.get("added_at"),
            }
            for e in (settings.get("legacy_bearer_hashes") or [])
            if isinstance(e, dict)
        ]
        safe_settings = {
            k: v for k, v in settings.items()
            if k not in {"legacy_bearer_hashes", "static_oauth_clients"}
        }
        safe_settings["legacy_tokens"] = safe_legacy
        safe_settings["env_http_token_set"] = bool(os.environ.get("BIRDEYE_HTTP_TOKEN", "").strip())
        issuer = str(settings["issuer_url"]).rstrip("/")
        return {
            "ok": True,
            "settings": safe_settings,
            "endpoints": {
                "mcp": settings["resource_url"],
                "oauth_metadata": f"{issuer}/.well-known/oauth-authorization-server",
                "protected_resource": f"{issuer}/.well-known/oauth-protected-resource",
                "authorize": f"{issuer}/authorize",
                "token": f"{issuer}/token",
                "register": f"{issuer}/register",
                "consent": f"{issuer}/oauth/consent",
                "device_activate": f"{issuer}/oauth/device/activate",
            },
            "oauth": self.list_oauth_state(),
            "users": self.list_users(),
            "api_keys": self.list_api_keys(),
            "pcs": self.list_pcs(),
            "observed_at": utc_now(),
        }


class BirdEyeOAuthProvider:
    """MCP SDK OAuthAuthorizationServerProvider backed by BirdEyeAuthStore."""

    def __init__(self, store: BirdEyeAuthStore) -> None:
        self.store = store

    async def get_client(self, client_id: str):
        from mcp.shared.auth import OAuthClientInformationFull

        with self.store._lock, self.store._connect() as db:
            row = db.execute("SELECT client_json FROM oauth_clients WHERE client_id=?", (client_id,)).fetchone()
        if row is not None:
            return OAuthClientInformationFull.model_validate_json(str(row["client_json"]))
        settings = self.store.get_settings()
        for sc in settings.get("static_oauth_clients") or []:
            if isinstance(sc, dict) and str(sc.get("client_id") or "") == str(client_id):
                payload: dict[str, Any] = {
                    "client_id": str(sc["client_id"]),
                    "client_name": str(sc.get("client_name") or sc["client_id"]),
                    "redirect_uris": [AnyUrl(str(u)) for u in (sc.get("redirect_uris") or [])],
                    "grant_types": list(sc.get("grant_types") or ["authorization_code", "refresh_token"]),
                    "response_types": list(sc.get("response_types") or ["code"]),
                    "scope": str(sc.get("scope") or " ".join(settings.get("scopes_supported") or DEFAULT_SCOPES)),
                    "token_endpoint_auth_method": str(sc.get("token_endpoint_auth_method") or "none"),
                }
                if sc.get("client_secret"):
                    payload["client_secret"] = str(sc["client_secret"])
                return OAuthClientInformationFull.model_validate(payload)
        return None

    async def register_client(self, client_info) -> None:
        from mcp.server.auth.provider import RegistrationError

        settings = self.store.get_settings()
        if not settings.get("allow_dcr", True):
            raise RegistrationError(error="invalid_client_metadata", error_description="Dynamic client registration is disabled")
        now = utc_now()
        payload = client_info.model_dump_json()
        with self.store._lock, self.store._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO oauth_clients (client_id, client_json, created_at) VALUES (?,?,?)",
                (str(client_info.client_id), payload, now),
            )

    async def authorize(self, client, params) -> str:
        from mcp.server.auth.provider import AuthorizeError

        settings = self.store.get_settings()
        if not settings.get("oauth_enabled", True):
            raise AuthorizeError(error="access_denied", error_description="OAuth is disabled in BirdEye settings")
        scopes = list(params.scopes or settings.get("scopes_supported") or DEFAULT_SCOPES)
        request_id = self.store.create_pending_auth(
            client_id=str(client.client_id),
            redirect_uri=str(params.redirect_uri),
            redirect_uri_provided_explicitly=bool(params.redirect_uri_provided_explicitly),
            state=params.state,
            scopes=scopes,
            code_challenge=str(params.code_challenge),
            resource=str(params.resource) if params.resource else None,
        )
        issuer = str(settings["issuer_url"]).rstrip("/")
        return f"{issuer}/oauth/consent?request_id={request_id}"

    async def load_authorization_code(self, client, authorization_code: str):
        from mcp.server.auth.provider import AuthorizationCode

        code_hash = sha256_hex(authorization_code)
        with self.store._lock, self.store._connect() as db:
            row = db.execute(
                "SELECT * FROM oauth_codes WHERE code_hash=? AND client_id=? AND used_at IS NULL",
                (code_hash, str(client.client_id)),
            ).fetchone()
        if row is None or float(row["expires_at"]) <= time.time():
            return None
        kwargs = _safe_model_kwargs(
            AuthorizationCode,
            {
                "code": authorization_code,
                "scopes": json.loads(str(row["scopes_json"])),
                "expires_at": float(row["expires_at"]),
                "client_id": str(row["client_id"]),
                "code_challenge": str(row["code_challenge"]),
                "redirect_uri": AnyUrl(str(row["redirect_uri"])),
                "redirect_uri_provided_explicitly": bool(row["redirect_uri_provided_explicitly"]),
                "resource": row["resource"],
                "subject": str(row["user_id"]),
            },
        )
        return AuthorizationCode(**kwargs)

    async def exchange_authorization_code(self, client, authorization_code):
        from mcp.server.auth.provider import TokenError
        from mcp.shared.auth import OAuthToken

        code_hash = sha256_hex(authorization_code.code)
        now = utc_now()
        with self.store._lock, self.store._connect() as db:
            row = db.execute(
                "SELECT * FROM oauth_codes WHERE code_hash=? AND client_id=? AND used_at IS NULL",
                (code_hash, str(client.client_id)),
            ).fetchone()
            if row is None or float(row["expires_at"]) <= time.time():
                raise TokenError(error="invalid_grant", error_description="Authorization code is invalid or expired")
            db.execute("UPDATE oauth_codes SET used_at=? WHERE code_hash=?", (now, code_hash))
            user_id = str(row["user_id"])
            scopes = list(authorization_code.scopes)
            resource = row["resource"]
        return self._mint_token_pair(str(client.client_id), user_id, scopes, resource)

    def _mint_token_pair(self, client_id: str, user_id: str, scopes: list[str], resource: str | None):
        from mcp.shared.auth import OAuthToken

        settings = self.store.get_settings()
        access_ttl = int(settings.get("access_token_ttl_seconds") or 3600)
        refresh_ttl = int(settings.get("refresh_token_ttl_seconds") or 2592000)
        now_ts = int(time.time())
        now_iso = utc_now()
        access_raw = "be_oa_" + secrets.token_urlsafe(36)
        refresh_raw = "be_rf_" + secrets.token_urlsafe(36)
        with self.store._lock, self.store._connect() as db:
            db.execute(
                "INSERT INTO oauth_tokens VALUES (?,?,?,?,?,?,?,?,?)",
                (sha256_hex(access_raw), "access", client_id, user_id, json.dumps(scopes), resource, now_ts + access_ttl, None, now_iso),
            )
            db.execute(
                "INSERT INTO oauth_tokens VALUES (?,?,?,?,?,?,?,?,?)",
                (sha256_hex(refresh_raw), "refresh", client_id, user_id, json.dumps(scopes), resource, now_ts + refresh_ttl, None, now_iso),
            )
        return OAuthToken(
            access_token=access_raw,
            token_type="Bearer",
            expires_in=access_ttl,
            scope=" ".join(scopes) if scopes else None,
            refresh_token=refresh_raw,
        )

    async def load_refresh_token(self, client, refresh_token: str):
        from mcp.server.auth.provider import RefreshToken

        digest = sha256_hex(refresh_token)
        with self.store._lock, self.store._connect() as db:
            row = db.execute(
                "SELECT * FROM oauth_tokens WHERE token_hash=? AND token_type='refresh' AND client_id=? AND revoked_at IS NULL",
                (digest, str(client.client_id)),
            ).fetchone()
        if row is None or (row["expires_at"] is not None and int(row["expires_at"]) <= int(time.time())):
            return None
        kwargs = _safe_model_kwargs(
            RefreshToken,
            {
                "token": refresh_token,
                "client_id": str(row["client_id"]),
                "scopes": json.loads(str(row["scopes_json"])),
                "expires_at": int(row["expires_at"]) if row["expires_at"] is not None else None,
                "resource": row["resource"],
                "subject": str(row["user_id"]),
            },
        )
        return RefreshToken(**kwargs)

    async def exchange_refresh_token(self, client, refresh_token, scopes: list[str]):
        from mcp.server.auth.provider import TokenError

        digest = sha256_hex(refresh_token.token)
        now = utc_now()
        with self.store._lock, self.store._connect() as db:
            row = db.execute(
                "SELECT * FROM oauth_tokens WHERE token_hash=? AND token_type='refresh' AND client_id=? AND revoked_at IS NULL",
                (digest, str(client.client_id)),
            ).fetchone()
            if row is None:
                raise TokenError(error="invalid_grant", error_description="Refresh token is invalid or revoked")
            db.execute("UPDATE oauth_tokens SET revoked_at=? WHERE token_hash=?", (now, digest))
            user_id = str(row["user_id"])
            stored_scopes = json.loads(str(row["scopes_json"]))
            final_scopes = scopes or stored_scopes
            resource = row["resource"]
        return self._mint_token_pair(str(client.client_id), user_id, final_scopes, resource)

    async def load_access_token(self, token: str):
        from mcp.server.auth.provider import AccessToken

        verified = self.store.verify_bearer_token(token)
        if not verified:
            return None
        kwargs = _safe_model_kwargs(
            AccessToken,
            {
                "token": token,
                "client_id": str(verified.get("client_id") or verified.get("kind") or "birdeye"),
                "scopes": list(verified.get("scopes") or DEFAULT_SCOPES),
                "expires_at": verified.get("expires_at"),
                "resource": verified.get("resource"),
                "subject": str(verified.get("user_id") or "owner"),
            },
        )
        return AccessToken(**kwargs)

    async def revoke_token(self, token) -> None:
        raw = getattr(token, "token", None) or str(token)
        digest = sha256_hex(raw)
        now = utc_now()
        with self.store._lock, self.store._connect() as db:
            db.execute("UPDATE oauth_tokens SET revoked_at=? WHERE token_hash=?", (now, digest))


# ------------------------------------------------------------------
# Interactive Consent Page & Device Activation Routes
# ------------------------------------------------------------------

_LETTERBLACK_MARK_SVG = (
    '<svg viewBox="0 0 300 300" fill="none" aria-hidden="true">'
    '<rect x="10" y="10" width="280" height="280" rx="12" fill="#0d0e12" stroke="#374151" stroke-width="4"/>'
    '<rect x="42" y="42" width="216" height="216" rx="6" fill="none" stroke="#e8edf2" stroke-width="14"/>'
    '<path d="M122 96 H98 V204 H122" fill="none" stroke="#e8edf2" stroke-width="16" stroke-linecap="square"/>'
    '<path d="M178 96 H202 V204 H178" fill="none" stroke="#e8edf2" stroke-width="16" stroke-linecap="square"/>'
    '<rect x="142" y="90" width="16" height="120" fill="#d94a4a"/></svg>'
)

_CONSENT_STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#0b0c0e;color:#e8edf2;font:14px/1.5 Inter,"Segoe UI",sans-serif;display:grid;place-items:center;min-height:100vh;padding:24px}
.card{width:100%;max-width:480px;background:#0d0e12;border:1px solid #374151;border-radius:12px;padding:24px}
.brand{display:flex;align-items:center;gap:12px;margin-bottom:18px}
.brand .mark{width:34px;height:34px;flex:none;display:block}.brand .mark svg{width:100%;height:100%;display:block}
.brand strong{display:block;font-size:15px}.brand small{display:block;font-size:11px;letter-spacing:.08em;color:#8b95a5}
h1{margin:0 0 6px;font-size:20px;letter-spacing:-.02em}p.sub{margin:0 0 18px;color:#d1d5db;font-size:13px}
.meta{background:#14161d;border:1px solid #1e2028;border-radius:8px;padding:12px 14px;margin-bottom:18px;font-size:12px}
.meta div{margin:4px 0;word-break:break-all}.meta strong{color:#8b95a5;display:inline-block;width:96px}
label{display:block;margin:12px 0 6px;font-size:12px;color:#d1d5db}
input{width:100%;padding:10px 12px;border-radius:8px;border:1px solid #374151;background:#14161d;color:#e8edf2;font:inherit}
input:focus-visible,button:focus-visible,a:focus-visible{outline:2px solid #f0b5b5;outline-offset:2px}
.err{background:rgba(217,74,74,.14);border:1px solid #d94a4a;color:#ffb4b4;padding:10px 12px;border-radius:8px;margin-bottom:14px;font-size:13px}
.actions{display:flex;gap:10px;margin-top:18px}
button,a.btn{flex:1;padding:10px 14px;border-radius:8px;border:1px solid #374151;font:inherit;font-weight:600;cursor:pointer;text-align:center;text-decoration:none}
button.approve,a.btn.approve{background:#d94a4a;border-color:#d94a4a;color:#fff}
button.deny,a.btn.deny{background:#14161d;color:#d1d5db}.hint{margin:16px 0 0;color:#8b95a5;font-size:12px}
"""


def _consent_error_html(title: str, message: str) -> str:
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="theme-color" content="#0b0c0e">'
        f'<title>BirdEye · {html.escape(title)}</title><style>{_CONSENT_STYLE}</style></head><body>'
        f'<div class="card"><div class="brand"><span class="mark">{_LETTERBLACK_MARK_SVG}</span>'
        f'<div><strong>BirdEye<span style="color:#d94a4a">.</span></strong><small>AUTHORIZATION</small></div></div>'
        f'<h1>{html.escape(title)}</h1><div class="err" role="alert">{html.escape(message)}</div>'
        f'<p class="sub">Start the connection flow again from your client to generate a fresh request.</p>'
        f'<div class="actions"><a class="btn deny" href="/apps/birdeye-control/">Open Control Center</a></div>'
        f'</div></body></html>'
    )


def _consent_html(pending: dict[str, Any], *, client_name: str, error_message: str | None = None) -> str:
    req_id = html.escape(str(pending["request_id"]))
    cname = html.escape(client_name)
    cid = html.escape(str(pending["client_id"]))
    ruri = html.escape(str(pending["redirect_uri"]))
    scopes = ", ".join(json.loads(str(pending["scopes_json"] or "[]"))) or "mcp:tools"
    err_block = f'<div class="err" role="alert">{html.escape(error_message)}</div>' if error_message else ""
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="theme-color" content="#0b0c0e">'
        f'<title>BirdEye · Authorize Client</title><style>{_CONSENT_STYLE}</style></head><body>'
        f'<div class="card"><div class="brand"><span class="mark">{_LETTERBLACK_MARK_SVG}</span>'
        f'<div><strong>BirdEye<span style="color:#d94a4a">.</span></strong><small>AUTHORIZATION</small></div></div>'
        f'<h1>Authorize BirdEye Access</h1>'
        f'<p class="sub">Confirm your account credentials to allow this client to connect.</p>{err_block}'
        f'<div class="meta"><div><strong>Client:</strong> {cname}</div><div><strong>Client ID:</strong> {cid}</div>'
        f'<div><strong>Redirect URI:</strong> {ruri}</div><div><strong>Scopes:</strong> {html.escape(scopes)}</div></div>'
        f'<form method="post" action="/oauth/consent"><input type="hidden" name="request_id" value="{req_id}">'
        f'<label for="username">Username (leave blank for owner)</label>'
        f'<input id="username" name="username" type="text" placeholder="owner" autocomplete="username">'
        f'<label for="secret">Account passphrase or API key</label>'
        f'<input id="secret" name="secret" type="password" required autocomplete="current-password">'
        f'<div class="actions"><button class="approve" type="submit" name="decision" value="approve">Approve</button>'
        f'<button class="deny" type="submit" name="decision" value="deny" formnovalidate>Deny</button></div></form>'
        f'<p class="hint">Existing API keys and access tokens are also accepted here.</p></div></body></html>'
    )


def register_oauth_routes(app: Any, store: BirdEyeAuthStore) -> BirdEyeOAuthProvider:
    """Mount MCP SDK OAuth 2.1 routes plus BirdEye interactive consent and PC activation."""
    from mcp.server.auth.routes import create_auth_routes, create_protected_resource_routes
    from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions

    provider = BirdEyeOAuthProvider(store)
    settings = store.get_settings()
    issuer = AnyHttpUrl(str(settings["issuer_url"]).rstrip("/"))
    resource = AnyHttpUrl(str(settings["resource_url"]).rstrip("/"))

    auth_routes = create_auth_routes(
        provider=provider,
        issuer_url=issuer,
        client_registration_options=ClientRegistrationOptions(
            enabled=True,
            valid_scopes=list(settings.get("scopes_supported") or DEFAULT_SCOPES),
            default_scopes=list(settings.get("scopes_supported") or DEFAULT_SCOPES),
        ),
        revocation_options=RevocationOptions(enabled=True),
    )
    prm_routes = create_protected_resource_routes(
        resource_url=resource,
        authorization_servers=[issuer],
        scopes_supported=list(settings.get("scopes_supported") or DEFAULT_SCOPES),
        resource_name="BirdEye MCP",
    )
    existing_paths = {getattr(r, "path", None) for r in (*auth_routes, *prm_routes)}
    for route in (*auth_routes, *prm_routes):
        app.router.routes.append(route)
    from starlette.routing import Route

    # Expose /oauth/* aliases alongside root /authorize, /token, /register, /revoke
    # for pre-configured clients (such as Gemini custom MCP connectors using /oauth/authorize).
    for route in auth_routes:
        rpath = getattr(route, "path", "")
        if rpath in {"/authorize", "/token", "/register", "/revoke"}:
            alias = "/oauth" + rpath
            if alias not in existing_paths:
                app.router.routes.append(
                    Route(alias, endpoint=route.endpoint, methods=list(route.methods or ["GET", "POST"]))
                )
    if prm_routes and "/.well-known/oauth-protected-resource" not in existing_paths:
        app.router.routes.append(
            Route(
                "/.well-known/oauth-protected-resource",
                endpoint=prm_routes[0].endpoint,
                methods=["GET", "OPTIONS"],
            )
        )

    async def consent_endpoint(request: Request) -> Response:
        if request.method == "GET":
            req_id = str(request.query_params.get("request_id") or "").strip()
            pending = store.get_pending_auth(req_id)
            if pending is None:
                return HTMLResponse(_consent_error_html("Authorization request expired", "This authorization request was not found or has expired."), status_code=400, headers=NO_CACHE)
            client = await provider.get_client(str(pending["client_id"]))
            cname = (client.client_name if client and client.client_name else str(pending["client_id"]))
            return HTMLResponse(_consent_html(pending, client_name=cname), headers=NO_CACHE)

        form = await request.form()
        req_id = str(form.get("request_id") or "").strip()
        decision = str(form.get("decision") or "deny").strip().lower()
        pending = store.get_pending_auth(req_id)
        if pending is None:
            return HTMLResponse(_consent_error_html("Authorization request expired", "This authorization request was not found or has expired."), status_code=400, headers=NO_CACHE)
        if decision != "approve":
            redirect_url = store.deny_pending_auth(req_id)
            return RedirectResponse(url=redirect_url, status_code=302, headers=NO_CACHE)
        username = str(form.get("username") or "").strip() or None
        secret_value = str(form.get("secret") or "")
        verified = store.authenticate_consent_secret(username=username, secret_value=secret_value)
        if verified is None:
            client = await provider.get_client(str(pending["client_id"]))
            cname = (client.client_name if client and client.client_name else str(pending["client_id"]))
            return HTMLResponse(
                _consent_html(pending, client_name=cname, error_message="Invalid credentials. Authorization was not granted."),
                status_code=401,
                headers=NO_CACHE,
            )
        redirect_url, _ = store.approve_pending_auth(req_id, user_id=str(verified["user_id"]))
        return RedirectResponse(url=redirect_url, status_code=302, headers=NO_CACHE)

    async def device_activate_endpoint(request: Request) -> Response:
        try:
            payload = await request.json()
        except (ValueError, UnicodeDecodeError):
            return JSONResponse({"ok": False, "error": "invalid JSON"}, status_code=400, headers=NO_CACHE)
        if not isinstance(payload, dict):
            return JSONResponse({"ok": False, "error": "expected JSON object"}, status_code=400, headers=NO_CACHE)
        try:
            result = store.exchange_pc_activation_code(
                pc_id=str(payload.get("pc_id") or ""),
                activation_code=str(payload.get("activation_code") or ""),
                hostname=str(payload.get("hostname") or ""),
            )
            return JSONResponse(result, status_code=200, headers=NO_CACHE)
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=403, headers=NO_CACHE)

    app.router.add_route("/oauth/consent", consent_endpoint, methods=["GET", "POST"])
    app.router.add_route("/oauth/device/activate", device_activate_endpoint, methods=["POST"])
    return provider


_AUTH_STORE: BirdEyeAuthStore | None = None


def get_auth_store() -> BirdEyeAuthStore:
    global _AUTH_STORE
    if _AUTH_STORE is None:
        _AUTH_STORE = BirdEyeAuthStore()
    return _AUTH_STORE
