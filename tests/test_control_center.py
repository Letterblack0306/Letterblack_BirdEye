"""Focused public-route regression tests for the installed Control Center gateway."""
from __future__ import annotations

import asyncio
import json

import httpx

from source.control import control_center_api
import http_mcp_server


async def fetch_public_and_private_routes():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=http_mcp_server.build_app()),
        base_url="http://127.0.0.1:8766",
    ) as client:
        urls = [
            "/", "/apps/birdeye-control/", "/control.css", "/control.js",
            "/control/api/snapshot", "/control/api/workspace?root=__birdeye__",
            "/control/api/storage", "/control/api/config", "/apps/status",
            "/control/api/history?root=__birdeye__",
        ]
        return {url: await client.get(url) for url in urls}


def test_control_center_routes_serve_public_and_private_endpoints():
    result = asyncio.run(fetch_public_and_private_routes())
    assert all(reply.status_code == 200 for reply in result.values())
    home = result["/"].text
    assert 'BirdEye Control Center' in home
    app = result["/apps/birdeye-control/"].text
    assert 'Control Center' in app
    assert '/control.js' in app and '/control.css' in app
    assert result["/control.css"].headers["content-type"].startswith("text/css")
    data = result["/control/api/snapshot"].json()
    assert data["ok"]
    assert data["tools"]
    assert len(data["tools"]) == http_mcp_server._tool_definitions().__len__()
    assert data["host"]


def test_workspace_provenance_and_real_receipt_endpoints():
    result = asyncio.run(fetch_public_and_private_routes())
    workspace = result["/control/api/workspace?root=__birdeye__"].json()
    assert workspace["ok"] and workspace["exists"]
    assert workspace["git"]["is_repository"] is True
    assert workspace["evidence_source"].startswith("live filesystem")
    history = result["/control/api/history?root=__birdeye__"].json()
    assert history["ok"] and history["source"].endswith("receipt.json")
    assert "records" in history
    data = result["/control/api/storage"].json()
    assert data["ok"] and any(entry["name"] == "Execution receipts" for entry in data["stores"])


async def invalid_cases():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=http_mcp_server.build_app()),
        base_url="http://127.0.0.1:8766",
    ) as client:
        bad_root = await client.get("/control/api/workspace?root=does-not-exist")
        bad_receipt = await client.get("/control/api/receipt?id=../../windows/system.ini")
        invalid_write = await client.post(
            "/control/api/config", json={"id": "unknown-root", "enabled": False},
            headers={"origin": "http://127.0.0.1:8766"},
        )
        foreign_origin = await client.post(
            "/control/api/config", json={"id": "brew", "enabled": False},
            headers={"origin": "https://malicious.example"},
        )
        return bad_root, bad_receipt, invalid_write, foreign_origin


def test_invalid_targets_and_foreign_origin_are_rejected_without_config_changes():
    before = (control_center_api.ROOT / "config/config.json").read_bytes()
    bad_root, bad_receipt, invalid_write, foreign_origin = asyncio.run(invalid_cases())
    assert bad_root.status_code == 404
    assert bad_receipt.status_code == 400
    assert invalid_write.status_code == 409
    assert foreign_origin.status_code == 403
    assert (control_center_api.ROOT / "config/config.json").read_bytes() == before


def test_freellmapi_ping_contract_is_status_ok(monkeypatch):
    class FakeResponse:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, max_bytes): return b'{"status":"ok"}'
    monkeypatch.setattr(control_center_api, "urlopen", lambda url, timeout=1.4: FakeResponse())
    assert control_center_api.service_probe("http://127.0.0.1:8767/api/ping")["ok"]


def test_native_control_center_aliases_do_not_fall_into_generic_app_proxy():
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=http_mcp_server.build_app()),
            base_url="http://127.0.0.1:8766",
            follow_redirects=True,
        ) as client:
            good = ["/apps/birdeye-control/index.html", "/apps/birdeye-control//"]
            for url in good:
                reply = await client.get(url)
                assert reply.status_code == 200, (url, reply.status_code, reply.text)
                assert "Control Center" in reply.text, url
                assert "unknown app" not in reply.text
            bad = await client.get("/apps/birdeye-control/does-not-exist")
            assert bad.status_code == 404
            other = await client.get("/apps/nonexistent/")
            assert other.status_code == 404
            assert other.json() == {"error": "unknown app"}
    asyncio.run(run())

def test_service_probe_reports_actionable_failure(monkeypatch):
    def refused(*args, **kwargs):
        raise ConnectionRefusedError("simulated local endpoint refused")
    monkeypatch.setattr(control_center_api, "urlopen", refused)
    result = control_center_api.service_probe("http://127.0.0.1:7726/health")
    assert result["ok"] is False
    assert result["reason"] == "ConnectionRefusedError"
    assert "existing service" in result["next_action"]


def test_browser_service_up_but_extension_missing_is_not_connected(monkeypatch):
    class FakeResponse:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, max_bytes):
            return json.dumps({"ok": True, "service": "birdeye-browser-relay",
                               "browser_client": {"seen": 100.0, "version": "0.3.2"}}).encode()
    monkeypatch.setattr(control_center_api, "urlopen", lambda *args, **kwargs: FakeResponse())
    result = control_center_api.service_probe("http://127.0.0.1:7726/health")
    assert result["ok"] is True
    assert result["client_connected"] is False
    assert "30 seconds" in result["client_reason"]


def test_index_and_connection_diagnostics_hooks_exist():
    from pathlib import Path
    js = (Path(__file__).parent.parent / "ui/control_center.js").read_text(encoding="utf8")
    for marker in ("function diagnostic(", "function serviceStatus(", "root-failure-reason",
                   "Chrome extension connection not verified", "Projection is behind by",
                   "Configured storage location is not present", "Recorded execution evidence failed"):
        assert marker in js


def test_receipt_integrity_history_and_detail(tmp_path, monkeypatch):
    from source.evidence.execution_evidence import ExecutionHistory

    monkeypatch.setattr(control_center_api, "STATE", tmp_path)
    history = ExecutionHistory(tmp_path, "example", ["python", "--version"])
    record = history.finalize(tmp_path, {"overall_evidence": "PROVEN", "exit_code": 0})
    folder = tmp_path / "executions" / record["execution_id"]
    events = folder / "events.jsonl"
    original = events.read_bytes()

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=http_mcp_server.build_app()),
                                     base_url="http://127.0.0.1:8766") as client:
            url = "/control/api/receipt?id=" + record["execution_id"]
            assert (await client.get(url)).json()["integrity"] == "HASH_MATCH"
            gateway = (await client.get("/control/api/history?root=__birdeye__")).json()
            assert gateway["records"][0]["execution_id"] == record["execution_id"]
            assert gateway["records"][0]["integrity"] == "HASH_MATCH"
            events.write_bytes(original + b"\n")
            assert (await client.get(url)).status_code == 409
            assert control_center_api.recent_receipts()["records"][0]["overall_evidence"] == "UNVERIFIED"
            events.write_bytes(original)
            receipt = folder / "receipt.json"
            data = json.loads(receipt.read_bytes())
            data["exit_code"] = 1
            receipt.write_text(json.dumps(data))
            assert (await client.get(url)).status_code == 409
            from source.evidence.execution_evidence import _canonical_sha256
            data.pop("event_history_sha256")
            data.pop("receipt_sha256")
            data["receipt_sha256"] = _canonical_sha256(data)
            receipt.write_text(json.dumps(data))
            legacy = (await client.get(url)).json()
            assert legacy["integrity"] == "UNVERIFIED" and legacy["events"]
            assert control_center_api.recent_receipts()["records"][0]["overall_evidence"] == "UNVERIFIED"

    asyncio.run(check())


def test_excluded_root_discovery_search_and_diagnostics(tmp_path, monkeypatch):
    from source.control import control_center_modules
    import agent

    ws = tmp_path / "ws"
    proj = ws / "sample-project"
    proj.mkdir(parents=True)
    (proj / "package.json").write_text('{"name":"sample-project"}', encoding="utf-8")
    (proj / "app.js").write_text("export const marker = 'ui_discovery_needle_99';\n", encoding="utf-8")

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    cfg_path = cfg_dir / "config.json"
    cfg_path.write_text(
        json.dumps({
            "schema_version": 2,
            "roots": [{
                "id": "main",
                "path": str(ws),
                "class": "workspace",
                "enabled": True,
                "index": False,
                "git": False,
            }],
            "ssh_targets": [],
        }),
        encoding="utf-8",
    )
    gov_path = cfg_dir / "governance.json"
    gov_path.write_text(json.dumps({}), encoding="utf-8")
    (tmp_path / "state").mkdir()

    monkeypatch.setenv("BIRDEYE_EYES_ACTIVE", "0")
    monkeypatch.setattr(control_center_api, "ROOT", tmp_path)
    monkeypatch.setattr(control_center_api, "STATE", tmp_path / "state")
    monkeypatch.setattr(agent, "ROOT", tmp_path)
    monkeypatch.setattr(agent, "CONFIG_PATH", cfg_path)
    monkeypatch.setattr(agent, "GOVERNANCE_PATH", gov_path)
    monkeypatch.setattr(agent, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(agent, "DATABASE_PATH", tmp_path / "state" / "workspace.db")
    monkeypatch.setattr(agent, "LAST_SEARCH_PATH", tmp_path / "state" / "last_search.json")

    described = control_center_api.describe_workspace("main")
    assert described["ok"] is True
    assert described["index_enabled"] is False
    assert described["discovery_mode"] == "live"
    assert any(p["name"] == "sample-project" and "package.json" in p["markers"] for p in described["projects"])

    async def check_search():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=http_mcp_server.build_app()),
            base_url="http://127.0.0.1:8766",
        ) as client:
            res = await client.get("/control/api/search?q=ui_discovery_needle_99&root=main")
            assert res.status_code == 200
            payload = res.json()
            assert payload["search_completed"] is True
            assert payload["search_mode"] == "live"
            assert payload["result_count"] == 1
            assert payload["results"][0]["path"] == "main/sample-project/app.js"

    asyncio.run(check_search())

    monkeypatch.setattr(
        control_center_modules.bird,
        "invoke",
        lambda name, args: (
            {"ok": True, "knowledge_roots": [{"id": "main", "status": "EXCLUDED", "index_enabled": False}]}
            if name == "birdeye_roots"
            else {"ok": True}
        ),
    )
    diag = control_center_modules._read_diagnostics_state()
    assert diag["root_issues"] == []


def test_letterblack_branding_emblem_and_tokens():
    from pathlib import Path
    root = Path(__file__).parent.parent
    html = (root / "ui/control_center.html").read_text(encoding="utf-8")
    css = (root / "ui/control_center.css").read_text(encoding="utf-8")
    integrations_js = (root / "ui/control_modules/integrations.js").read_text(encoding="utf-8")
    diagnostics_js = (root / "ui/control_modules/diagnostics.js").read_text(encoding="utf-8")
    assert 'content="#0b0c0e"' in html
    assert 'viewBox="0 0 300 300"' in html
    assert "#d94a4a" in html.lower()
    assert "--bg:#0b0c0e" in css and "--accent:#d94a4a" in css and "--focus:#f0b5b5" in css
    assert "set_linear_key" in integrations_js and "clear_linear_key" in integrations_js
    assert 'action: "complete"' in diagnostics_js and 'action: "resolve"' in diagnostics_js and 'action: "gate"' in diagnostics_js

    async def check_launcher():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=http_mcp_server.build_app()),
            base_url="http://127.0.0.1:8766",
        ) as client:
            res = await client.get("/")
            assert res.status_code == 200
            body = res.text
            assert "#0b0c0e" in body and "#d94a4a" in body
            assert 'viewBox="0 0 300 300"' in body
            assert "BirdEye Control Center" in body

    asyncio.run(check_launcher())


def test_ui_integrations_key_and_ledger_actions(tmp_path, monkeypatch):
    import socket
    from source.adapters import linear_gateway as lg
    from source.control import control_center_modules
    from source.core.project_ledger import ProjectLedger
    from source.evidence.execution_evidence import ExecutionHistory

    monkeypatch.setattr(socket, "gethostname", lambda: "letterblack-oracle")
    monkeypatch.setattr(socket, "getfqdn", lambda *args: "letterblack-oracle")
    monkeypatch.setattr(control_center_api, "STATE", tmp_path)
    monkeypatch.setattr(control_center_modules, "_PROJECT_LEDGER", ProjectLedger(tmp_path))
    store_file = tmp_path / "linear.dpapi"
    monkeypatch.setattr(lg, "STORE", store_file)
    monkeypatch.setattr(lg, "POLICY", tmp_path / "linear-policy.json")
    # Isolate DPAPI encrypt/decrypt when running headless or in test fixture
    monkeypatch.setattr(lg, "save_key_secret", lambda s: store_file.write_bytes(b"DPAPI:" + s.strip().encode("utf-8")) if s.strip() else (_ for _ in ()).throw(ValueError("No key entered")))
    monkeypatch.setattr(lg, "_key", lambda: store_file.read_bytes().removeprefix(b"DPAPI:").decode("utf-8") if store_file.is_file() else None)

    history = ExecutionHistory(tmp_path, "ws-ui", ["python", "--version"])
    finalized = history.finalize(tmp_path, {"overall_evidence": "PROVEN", "exit_code": 0, "task_id": "ui-task-1"})
    control_center_modules._PROJECT_LEDGER.record_task(task_id="ui-task-1", title="Verify UI task", workspace="ws-ui")
    control_center_modules._PROJECT_LEDGER.record_execution(
        task_id="ui-task-1", workspace="ws-ui", execution_id=finalized["execution_id"],
        argv=["python", "--version"], exit_code=0, timed_out=False,
        overall_evidence="PROVEN", evaluation_status="PASS", requirement_status=None,
        receipt_path=finalized["receipt_path"], receipt_sha256=finalized["receipt_sha256"],
        event_history_sha256=finalized["event_history_sha256"],
    )

    headers = {"Origin": "http://127.0.0.1:8766", "Host": "127.0.0.1:8766"}

    async def check_routes():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=http_mcp_server.build_app()),
            base_url="http://127.0.0.1:8766",
        ) as client:
            set_res = await client.post("/control/api/integrations", headers=headers, json={"action": "set_linear_key", "api_key": "lin_test_secret_123"})
            assert set_res.status_code == 200
            set_body = set_res.json()
            assert set_body["ok"] is True and set_body["status"]["credential_usable"] is True
            assert "lin_test_secret_123" not in json.dumps(set_body)

            clr_res = await client.post("/control/api/integrations", headers=headers, json={"action": "clear_linear_key"})
            assert clr_res.status_code == 200 and clr_res.json()["status"]["credential_stored"] is False

            rec_res = await client.post("/control/api/ledger", headers=headers, json={"action": "record", "task_id": "ui-task-1", "title": "Verify UI task", "workspace": "ws-ui"})
            assert rec_res.status_code == 200 and rec_res.json()["ok"] is True

            owe_res = await client.post("/control/api/ledger", headers=headers, json={"action": "owe", "task_id": "ui-task-1", "area": "ui-check", "description": "Check button"})
            owed_id = owe_res.json()["owed_id"]
            res_res = await client.post("/control/api/ledger", headers=headers, json={"action": "resolve", "owed_id": owed_id, "evidence": {"ok": True}})
            assert res_res.status_code == 200

            comp_res = await client.post("/control/api/ledger", headers=headers, json={"action": "complete", "task_id": "ui-task-1", "target": "ws-ui"})
            assert comp_res.status_code == 200 and comp_res.json()["status"] == "completed"

            gate_res = await client.post("/control/api/ledger", headers=headers, json={"action": "gate", "target": "control-center"})
            assert gate_res.status_code == 200 and gate_res.json()["ready"] is True

    asyncio.run(check_routes())
