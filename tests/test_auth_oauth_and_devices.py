from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

import http_mcp_server
from source.control import auth_manager, control_center_api, control_center_modules


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _pkce_pair() -> tuple[str, str]:
    verifier = "birdeye-pkce-verifier-" + ("a" * 32)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


@pytest.fixture
def isolated_auth_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    state_dir = tmp_path / "state"
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    auth_cfg = cfg_dir / "auth.json"
    store = auth_manager.BirdEyeAuthStore(state_dir=state_dir, config_path=auth_cfg)
    store.save_settings({
        "enforcement_mode": "enforced",
        "oauth_enabled": True,
        "allow_dcr": True,
        "allow_legacy_bearer": True,
        "issuer_url": "http://127.0.0.1:8766",
        "resource_url": "http://127.0.0.1:8766/mcp",
    })
    store.set_user_passphrase("owner", "owner-super-secret-pass")
    monkeypatch.setattr(auth_manager, "_AUTH_STORE", store)
    monkeypatch.setattr(control_center_api, "STATE", state_dir)
    monkeypatch.delenv("BIRDEYE_HTTP_TOKEN", raising=False)
    app = http_mcp_server.build_app()
    return app, store, auth_cfg, state_dir


@pytest.mark.anyio
async def test_oauth_pkce_full_flow_requires_real_owner_approval(isolated_auth_app) -> None:
    app, store, _, _ = isolated_auth_app
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8766") as client:
        # 1. Unauthenticated /mcp returns 401 with RFC 9728 resource_metadata
        unauth = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert unauth.status_code == 401
        assert "resource_metadata=" in unauth.headers.get("www-authenticate", "")

        # 2. Discovery metadata endpoints work
        meta = await client.get("/.well-known/oauth-authorization-server")
        assert meta.status_code == 200
        meta_json = meta.json()
        assert meta_json["authorization_endpoint"].endswith("/authorize")
        assert meta_json["token_endpoint"].endswith("/token")

        prm = await client.get("/.well-known/oauth-protected-resource")
        assert prm.status_code == 200
        assert prm.json()["resource"].endswith("/mcp")
        prm_mcp = await client.get("/.well-known/oauth-protected-resource/mcp")
        assert prm_mcp.status_code == 200
        assert prm_mcp.json()["resource"].endswith("/mcp")

        # 3. Dynamic Client Registration
        reg = await client.post(
            "/register",
            json={
                "client_name": "Test MCP Client",
                "redirect_uris": ["http://127.0.0.1:9999/callback"],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )
        assert reg.status_code == 201, reg.text
        client_id = reg.json()["client_id"]

        # 4. /authorize NEVER auto-issues a code; redirects to /oauth/consent
        verifier, challenge = _pkce_pair()
        auth_resp = await client.get(
            "/authorize",
            params={
                "client_id": client_id,
                "redirect_uri": "http://127.0.0.1:9999/callback",
                "response_type": "code",
                "scope": "mcp:tools mcp:read",
                "state": "xyz-state",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
            follow_redirects=False,
        )
        assert auth_resp.status_code == 302
        consent_loc = auth_resp.headers["location"]
        assert "/oauth/consent?request_id=" in consent_loc
        req_id = parse_qs(urlparse(consent_loc).query)["request_id"][0]

        # 5. GET consent screen renders client details
        consent_page = await client.get(consent_loc)
        assert consent_page.status_code == 200
        assert "Test MCP Client" in consent_page.text

        # 6. Wrong passphrase is rejected (401) and issues NO code
        bad_approve = await client.post(
            "/oauth/consent",
            data={"request_id": req_id, "username": "owner", "secret": "wrong-pass", "decision": "approve"},
            follow_redirects=False,
        )
        assert bad_approve.status_code == 401
        assert "Invalid credentials" in bad_approve.text

        # 7. Valid owner passphrase approves and redirects with single-use authorization code
        good_approve = await client.post(
            "/oauth/consent",
            data={"request_id": req_id, "username": "owner", "secret": "owner-super-secret-pass", "decision": "approve"},
            follow_redirects=False,
        )
        assert good_approve.status_code == 302
        cb_url = urlparse(good_approve.headers["location"])
        assert cb_url.netloc == "127.0.0.1:9999"
        qs = parse_qs(cb_url.query)
        assert qs["state"] == ["xyz-state"]
        auth_code = qs["code"][0]

        # 8. Exchange code + PKCE verifier at /token
        tok_resp = await client.post(
            "/token",
            data={
                "grant_type": "authorization_code",
                "code": auth_code,
                "redirect_uri": "http://127.0.0.1:9999/callback",
                "client_id": client_id,
                "code_verifier": verifier,
            },
        )
        assert tok_resp.status_code == 200, tok_resp.text
        tokens = tok_resp.json()
        access_token = tokens["access_token"]
        refresh_token = tokens["refresh_token"]
        assert access_token.startswith("be_oa_")

        # 9. Verify token works on auth verification and passes auth middleware
        verified = store.verify_bearer_token(access_token)
        assert verified is not None and verified["kind"] == "oauth" and verified["user_id"] == "owner"

        # 10. Refresh token rotates cleanly
        ref_resp = await client.post(
            "/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": client_id,
            },
        )
        assert ref_resp.status_code == 200, ref_resp.text
        new_access = ref_resp.json()["access_token"]
        assert store.verify_bearer_token(new_access) is not None

        # 11. Revoke invalidates token immediately
        rev = await client.post("/revoke", data={"token": new_access, "client_id": client_id, "client_secret": ""})
        assert rev.status_code == 200, rev.text
        assert store.verify_bearer_token(new_access) is None


def test_legacy_bearer_hash_only_and_user_keys_and_pc_activation(isolated_auth_app) -> None:
    _, store, auth_cfg, state_dir = isolated_auth_app

    # 1. Legacy Bearer token stored ONLY as SHA-256 hash
    legacy_raw = "91048c77fb5b1e9c257420096a03d3efe2fba4f6e4da7fd837e59dc91d1d65d3"
    added = store.add_legacy_bearer_token(legacy_raw, label="pre-migration")
    assert added["ok"] is True
    assert legacy_raw not in auth_cfg.read_text(encoding="utf-8")
    assert store.verify_bearer_token(legacy_raw)["kind"] == "legacy_bearer"

    # Disabling legacy bearer immediately rejects it
    store.save_settings({"allow_legacy_bearer": False})
    assert store.verify_bearer_token(legacy_raw) is None
    store.save_settings({"allow_legacy_bearer": True})
    assert store.verify_bearer_token(legacy_raw)["kind"] == "legacy_bearer"

    # 2. Multi-user + per-user API key generation, rotation, disable, revoke
    u = store.create_user(username="alex", display_name="Alex Dev", role="member")
    k1 = store.create_api_key(user_id=u["user_id"], label="alex-laptop")
    raw_k1 = k1["api_key"]
    assert raw_k1.startswith("be_usr_")
    assert store.verify_bearer_token(raw_k1)["user_id"] == u["user_id"]

    # Disable user -> key rejected immediately
    store.set_user_status(u["user_id"], "disabled")
    assert store.verify_bearer_token(raw_k1) is None
    store.set_user_status(u["user_id"], "active")
    assert store.verify_bearer_token(raw_k1) is not None

    # Rotate key -> old key invalid, new key valid
    k2 = store.rotate_api_key(k1["key_id"])
    assert store.verify_bearer_token(raw_k1) is None
    assert store.verify_bearer_token(k2["api_key"])["user_id"] == u["user_id"]
    store.revoke_api_key(k2["key_id"])
    assert store.verify_bearer_token(k2["api_key"]) is None

    # 3. PC registration, activation code exchange, suspension, revocation
    pc = store.register_pc(
        pc_id="studio-pc",
        name="Studio PC",
        hostname="STUDIO-WORKSTATION",
        os_name="Windows",
        owner_user_id=u["user_id"],
    )
    assert pc["status"] == "pending"
    act_code = pc["activation_code"]

    # Wrong hostname rejected
    with pytest.raises(ValueError, match="Hostname"):
        store.exchange_pc_activation_code(pc_id="studio-pc", activation_code=act_code, hostname="WRONG-HOST")

    # Correct hostname + code activates PC and issues device key
    activated = store.exchange_pc_activation_code(
        pc_id="studio-pc", activation_code=act_code, hostname="STUDIO-WORKSTATION"
    )
    assert activated["status"] == "active"
    dev_key = activated["device_key"]
    assert dev_key.startswith("be_pc_")
    verified_pc = store.verify_bearer_token(dev_key)
    assert verified_pc is not None and verified_pc["kind"] == "pc_key" and verified_pc["pc_id"] == "studio-pc"

    # Replaying single-use activation code fails
    with pytest.raises(ValueError, match="Invalid activation code"):
        store.exchange_pc_activation_code(
            pc_id="studio-pc", activation_code=act_code, hostname="STUDIO-WORKSTATION"
        )

    # Suspending PC blocks device key immediately; re-activating restores it
    store.set_pc_status("studio-pc", "suspended")
    assert store.verify_bearer_token(dev_key) is None
    store.set_pc_status("studio-pc", "active")
    assert store.verify_bearer_token(dev_key) is not None

    # Revoking PC permanently invalidates device keys
    store.set_pc_status("studio-pc", "revoked")
    assert store.verify_bearer_token(dev_key) is None


@pytest.mark.anyio
async def test_control_center_access_api_and_device_activate_endpoint(isolated_auth_app) -> None:
    app, store, _, state_dir = isolated_auth_app
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    headers = {"origin": "http://127.0.0.1:8766"}
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8766") as client:
        # Control Center modules list includes Access & Devices
        mods = await client.get("/control/api/modules")
        assert mods.status_code == 200
        assert any(m["id"] == "access" for m in mods.json()["modules"])

        # Access UI JS is served
        js = await client.get("/control/modules/access.js")
        assert js.status_code == 200
        assert "Access & Devices" in js.text

        # GET snapshot works on loopback
        snap = await client.get("/control/api/access")
        assert snap.status_code == 200
        assert snap.json()["settings"]["enforcement_mode"] == "enforced"

        # POST without same-origin rejected
        no_origin = await client.post("/control/api/access", json={"action": "create_user", "username": "bob"})
        assert no_origin.status_code == 403

        # Create user, generate key, register PC via UI API
        cu = await client.post("/control/api/access", headers=headers, json={"action": "create_user", "username": "bob", "role": "member"})
        assert cu.status_code == 200
        uid = cu.json()["user_id"]

        ck = await client.post("/control/api/access", headers=headers, json={"action": "create_key", "user_id": uid, "label": "bob-cli"})
        assert ck.status_code == 200
        raw_key = ck.json()["api_key"]
        assert raw_key.startswith("be_usr_")

        rp = await client.post(
            "/control/api/access",
            headers=headers,
            json={
                "action": "register_pc",
                "pc_id": "bob-pc",
                "name": "Bob Laptop",
                "hostname": "BOB-LAPTOP",
                "owner_user_id": uid,
                "sync_config": False,
            },
        )
        assert rp.status_code == 200
        code = rp.json()["activation_code"]

        # Device exchanges activation code at /oauth/device/activate
        act = await client.post(
            "/oauth/device/activate",
            json={"pc_id": "bob-pc", "activation_code": code, "hostname": "BOB-LAPTOP"},
        )
        assert act.status_code == 200
        dev_key = act.json()["device_key"]
        assert dev_key.startswith("be_pc_")

        # Audit log never contains raw secrets
        audit_text = (state_dir / "config_changes.jsonl").read_text(encoding="utf-8")
        assert raw_key not in audit_text
        assert code not in audit_text
        assert dev_key not in audit_text


@pytest.mark.anyio
async def test_pre_registered_gemini_bariar_client_via_oauth_prefix_routes(isolated_auth_app) -> None:
    app, store, _, _ = isolated_auth_app
    gemini_redirect = "https://oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-d9ac6dcdfc33b0d6f908aa8d"
    store.upsert_static_oauth_client(
        client_id="Bariar",
        client_name="Gemini Custom MCP",
        redirect_uris=[gemini_redirect],
        scope="birdeye mcp:tools mcp:read mcp:write",
        token_endpoint_auth_method="none",
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8766") as client:
        verifier, challenge = _pkce_pair()
        auth_resp = await client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": "Bariar",
                "redirect_uri": gemini_redirect,
                "scope": "birdeye",
                "resource": "http://127.0.0.1:8766/mcp",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": "gemini-state-123",
            },
            follow_redirects=False,
        )
        assert auth_resp.status_code == 302, auth_resp.text
        consent_loc = auth_resp.headers["location"]
        assert "/oauth/consent?request_id=" in consent_loc
        req_id = parse_qs(urlparse(consent_loc).query)["request_id"][0]

        approve = await client.post(
            "/oauth/consent",
            data={"request_id": req_id, "username": "owner", "secret": "owner-super-secret-pass", "decision": "approve"},
            follow_redirects=False,
        )
        assert approve.status_code == 302
        cb = urlparse(approve.headers["location"])
        assert cb.netloc == "oauth-redirect.googleusercontent.com"
        qs = parse_qs(cb.query)
        assert qs["state"] == ["gemini-state-123"]
        code = qs["code"][0]

        tok = await client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": gemini_redirect,
                "client_id": "Bariar",
                "code_verifier": verifier,
            },
        )
        assert tok.status_code == 200, tok.text
        access_token = tok.json()["access_token"]
        verified = store.verify_bearer_token(access_token)
        assert verified is not None and verified["client_id"] == "Bariar" and "birdeye" in verified["scopes"]
