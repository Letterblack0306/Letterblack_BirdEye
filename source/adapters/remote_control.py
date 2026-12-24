"""Unified BirdEye remote control adapter combining browser access and desktop screen control.

Routes browser automation actions through ``source.adapters.browser_remote`` and
desktop screen/input actions through ``source.adapters.desktop_remote`` under a
single canonical surface/action contract without duplicating governance or transport.
"""
from __future__ import annotations

import json
import sys
from typing import Any

from source.adapters import browser_remote, desktop_remote

SURFACES = ("browser", "desktop")
BROWSER_ACTIONS = browser_remote.ACTIONS
DESKTOP_ACTIONS = ("capture", "cursor", "move", "click", "type", "batch", "status")
ALL_ACTIONS = tuple(dict.fromkeys((*BROWSER_ACTIONS, *DESKTOP_ACTIONS)))
BROWSER_ONLY_ACTIONS = frozenset(set(BROWSER_ACTIONS) - set(DESKTOP_ACTIONS))
DESKTOP_ONLY_ACTIONS = frozenset(set(DESKTOP_ACTIONS) - set(BROWSER_ACTIONS))
READ_ACTIONS = frozenset(browser_remote.READ_ACTIONS | {"capture", "cursor", "status"})


def resolve_surface(params: dict[str, Any]) -> str:
    """Resolve target surface ('browser', 'desktop', or 'both' for combined status)."""
    raw = str(params.get("surface") or "").strip().lower()
    if raw in SURFACES:
        return raw
    if raw:
        raise ValueError(f"Unsupported surface {raw!r}; expected 'browser' or 'desktop'")
    action = str(params.get("action") or "").strip().lower()
    if action in BROWSER_ONLY_ACTIONS:
        return "browser"
    if action in DESKTOP_ONLY_ACTIONS:
        return "desktop"
    if action == "click":
        if params.get("selector") or params.get("index") is not None or params.get("element_index") is not None or params.get("expected_url"):
            return "browser"
        return "desktop"
    if action == "batch":
        steps = params.get("steps") or []
        if isinstance(steps, list) and steps and all(
            isinstance(s, dict) and str(s.get("action") or "").lower() in {"move", "click", "type", "wait"}
            and ("x" in s or "text" in s or str(s.get("action") or "").lower() == "wait")
            and "element_index" not in s and "selector" not in s
            for s in steps
        ):
            return "desktop"
        return "browser"
    if action == "status":
        return "both"
    raise ValueError(f"Unknown remote_control action: {action!r}")


def execute(params: dict[str, Any], output: str | None = None) -> dict[str, Any]:
    surface = resolve_surface(params)
    if surface == "browser":
        res = browser_remote.execute(params, output=output)
        return {**res, "surface": "browser"} if isinstance(res, dict) else res
    if surface == "desktop":
        res = desktop_remote.execute(params, output=output)
        return {**res, "surface": "desktop"} if isinstance(res, dict) else res
    # Combined status across both browser and desktop on the target host.
    browser_res = browser_remote.execute({**params, "action": "status"})
    desktop_res = desktop_remote.execute({**params, "action": "status"})
    ok = bool((isinstance(browser_res, dict) and browser_res.get("ok")) or (isinstance(desktop_res, dict) and desktop_res.get("ok")))
    return {
        "ok": ok,
        "surface": "both",
        "action": "status",
        "workspace": params.get("workspace") or params.get("client_id"),
        "browser": browser_res,
        "desktop": desktop_res,
    }


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    params = json.loads(args[0]) if args else {}
    output = args[1] if len(args) > 1 and args[1] else None
    result = execute(params, output=output)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if isinstance(result, dict) and result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
