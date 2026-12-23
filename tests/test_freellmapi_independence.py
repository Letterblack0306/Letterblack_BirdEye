"""Verify BirdEye and FreeLLMAPI operate as independent services with failure isolation."""
from __future__ import annotations

import httpx
from source.adapters import llm_gateway_bridge


def test_llm_status_reports_independent_unavailable_without_raising(monkeypatch):
    def _fail_get(self, url, *args, **kwargs):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx.Client, "get", _fail_get)
    res = llm_gateway_bridge.invoke_tool("llm_status", {})
    assert res["ok"] is True
    assert res["independent_service"] is True
    assert res["available"] is False
    assert res["state"] == "UNAVAILABLE"
    assert res["birdeye_affected"] is False


def test_llm_status_reports_online_when_independent_service_responds(monkeypatch):
    class _FakeResponse:
        status_code = 200

    def _ok_get(self, url, *args, **kwargs):
        return _FakeResponse()

    monkeypatch.setattr(httpx.Client, "get", _ok_get)
    res = llm_gateway_bridge.invoke_tool("llm_status", {})
    assert res["ok"] is True
    assert res["independent_service"] is True
    assert res["available"] is True
    assert res["state"] == "ONLINE"
    assert res["birdeye_affected"] is False


def test_llm_generate_fails_cleanly_when_freellmapi_down(monkeypatch):
    monkeypatch.setattr(llm_gateway_bridge, "_unified_key", lambda: "test-key")

    def _fail_post(self, url, *args, **kwargs):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx.Client, "post", _fail_post)
    res = llm_gateway_bridge.invoke_tool("llm_generate", {"prompt": "hello"})
    assert res["ok"] is False
    assert res["error"] == "FreeLLMAPIUnavailable"
    assert res["independent_service"] is True
    assert res["birdeye_affected"] is False
