from __future__ import annotations

import sys

import pytest

from lbe_guard_inspector import server


def test_evidence_server_defaults_to_local_dedicated_port(monkeypatch: pytest.MonkeyPatch) -> None:
    addresses: list[tuple[str, int]] = []

    class Runtime:
        def __init__(self, *, active_profile: str) -> None:
            assert active_profile == "production"

        def startup(self) -> None:
            return None

        def shutdown(self) -> None:
            return None

    class LocalServer:
        def __init__(self, address: tuple[str, int], _handler: object) -> None:
            addresses.append(address)

        def serve_forever(self) -> None:
            return None

        def server_close(self) -> None:
            return None

    monkeypatch.setattr(sys, "argv", ["lbe-server"])
    monkeypatch.setattr(server, "RuntimeSlice", Runtime)
    monkeypatch.setattr(server, "EvidenceService", lambda: object())
    monkeypatch.setattr(server, "GuardInspector", lambda: object())
    monkeypatch.setattr(server, "GuardRunner", lambda **_kwargs: object())
    monkeypatch.setattr(server, "make_handler", lambda *_args: object())
    monkeypatch.setattr(server, "ThreadingHTTPServer", LocalServer)

    server.main()

    assert addresses == [("127.0.0.1", 8767)]


def test_evidence_server_rejects_non_loopback_bind(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["lbe-server", "--host", "0.0.0.0"])

    with pytest.raises(SystemExit) as error:
        server.main()

    assert error.value.code == 2
