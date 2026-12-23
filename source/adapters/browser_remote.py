"""Run the shared BirdEye browser adapter (Puppeteer CDP) on a registered Windows host.

Decoupled from the Desktop tray listener so browser status/tabs/automation never
block on a 5-second Desktop pipe timeout. Performs a fast (<0.5s) loopback CDP
health probe before invoking Node/Puppeteer.
"""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import sys
from source.adapters.machine_ssh_target import _route, run_ssh_program
from source.adapters.windows_runtime_sync import REMOTE_LOCAL_POLICY_SNIPPET, REMOTE_RESOLVE_SNIPPET

ROOT = Path(__file__).resolve().parents[2]
ACTIONS = ("status", "describe", "tabs", "snapshot", "goto", "screenshot", "click", "fill", "press")
READ_ACTIONS = frozenset({"status", "describe", "tabs", "snapshot", "screenshot"})

REMOTE = REMOTE_RESOLVE_SNIPPET + REMOTE_LOCAL_POLICY_SNIPPET + r'''
import base64, hashlib, json, os, shutil, socket, subprocess, tempfile, urllib.request
from pathlib import Path
from urllib.parse import urlparse

_pol_deny, _pol_summary = _check_local_system_policy(is_status=(action in ("status", "describe")))
if _pol_deny is not None:
    return {**_pol_deny, "host": socket.gethostname(), "local_policy": _pol_summary}

_exe, bridge_root = _resolve_windows_runtime(birdeye_root)
if bridge_root is None:
    return {"ok": False, "state": "NOT_INSTALLED", "host": socket.gethostname(), "error": "Browser runtime is not installed on this target"}

script = bridge_root / "src" / "browser.mjs"
node = shutil.which("node") or shutil.which("node.exe")
if not node:
    return {"ok": False, "state": "NODE_MISSING", "host": socket.gethostname(), "error": "Node.js executable is unavailable on this target"}

cdp_url = str(endpoint or os.environ.get("BROWSER_CDP_URL") or "http://127.0.0.1:9222").rstrip("/")
parsed_ep = urlparse(cdp_url)
if parsed_ep.scheme != "http" or parsed_ep.hostname not in ("127.0.0.1", "localhost", "::1"):
    return {"ok": False, "state": "INVALID_ENDPOINT", "error": "Only local loopback HTTP CDP endpoints are permitted"}

def _probe_cdp():
    try:
        with urllib.request.urlopen(cdp_url + "/json/version", timeout=0.6) as resp:
            return True, json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return False, None

try:
    if action == "describe":
        return {
            "ok": True,
            "state": "READY",
            "host": socket.gethostname(),
            "platform": "win32",
            "actions": ["status", "describe", "tabs", "snapshot", "goto", "screenshot", "click", "fill", "press"],
            "endpoint": cdp_url,
            "bridge_root": str(bridge_root),
        }

    cdp_ok, cdp_info = _probe_cdp()
    if action == "status":
        return {
            "ok": True,
            "state": "READY" if cdp_ok else "NOT_RUNNING",
            "cdp_connected": cdp_ok,
            "endpoint": cdp_url,
            "browser": (cdp_info or {}).get("Browser"),
            "host": socket.gethostname(),
            "message": "Automation Chrome connected." if cdp_ok else f"No automation Chrome listening on {cdp_url}.",
        }

    if not cdp_ok:
        msg = f"No automation Chrome listening on {cdp_url}."
        if action == "tabs":
            return {"ok": True, "state": "NOT_RUNNING", "cdp_connected": False, "endpoint": cdp_url, "tabs": [], "host": socket.gethostname(), "message": msg}
        return {"ok": False, "state": "NOT_RUNNING", "cdp_connected": False, "endpoint": cdp_url, "host": socket.gethostname(), "error": msg}

    cmd = [node, str(script), action, "--endpoint", cdp_url]
    if index is not None:
        cmd.extend(["--index", str(index)])
    if url:
        cmd.extend(["--url", str(url)])
    if expected_url:
        cmd.extend(["--expected-url", str(expected_url)])
    if selector:
        cmd.extend(["--selector", str(selector)])
    if value is not None:
        cmd.extend(["--value", str(value)])
    if key:
        cmd.extend(["--key", str(key)])
    if max_chars is not None:
        cmd.extend(["--max-chars", str(max_chars)])

    temp_shot = None
    if action == "screenshot":
        fd, temp_shot = tempfile.mkstemp(prefix="birdeye-browser-", suffix=".png")
        os.close(fd)
        cmd.extend(["--output", temp_shot])

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
            shell=False,
        )
        out = (proc.stdout or b"").decode("utf-8-sig", errors="replace").strip()
        err = (proc.stderr or b"").decode("utf-8-sig", errors="replace").strip()
        if proc.returncode != 0:
            return {"ok": False, "state": "ERROR", "host": socket.gethostname(), "error": err or out or f"Browser command failed (exit {proc.returncode})"}
        parsed = json.loads(out) if out else {}
        if action == "screenshot" and temp_shot and Path(temp_shot).is_file():
            raw = Path(temp_shot).read_bytes()
            parsed["png"] = base64.b64encode(raw).decode("ascii")
            parsed["sha256"] = hashlib.sha256(raw).hexdigest()
            parsed["bytes"] = len(raw)
        return {"ok": True, "state": "READY", "cdp_connected": True, "host": socket.gethostname(), "result": parsed}
    finally:
        if temp_shot:
            try:
                Path(temp_shot).unlink(missing_ok=True)
            except OSError:
                pass
except Exception as exc:
    return {"ok": False, "state": "ERROR", "host": socket.gethostname(), "error": str(exc)}
'''


def execute(params: dict, output: str | Path | None = None) -> dict:
    workspace = params.get("workspace") or params.get("client_id")
    route = _route(workspace, ROOT / "config/config.json")
    if not route or route[0] != "target" or route[3]:
        raise ValueError("Select a registered Windows workspace explicitly")
    action = str(params.get("action") or "")
    if action not in ACTIONS:
        raise ValueError(f"Unsupported browser action: {action}")
    birdeye_root = str(route[1].get("birdeye_root") or "") if isinstance(route[1], dict) else ""
    fields = (
        action,
        params.get("index"),
        params.get("url"),
        params.get("expected_url"),
        params.get("selector"),
        params.get("value"),
        params.get("key"),
        params.get("max_chars"),
        params.get("endpoint"),
        birdeye_root,
    )
    body = (
        "action,index,url,expected_url,selector,value,key,max_chars,endpoint,birdeye_root = "
        + ascii(fields)
        + "\n"
        + REMOTE
    )
    reply = run_ssh_program(route[1], body, timeout=40)
    if not reply.get("ok"):
        return reply
    result = reply["result"]
    if not result.get("ok"):
        return result
    payload = result.pop("result", {})
    if not isinstance(payload, dict):
        payload = {"result": payload}
    png = payload.pop("png", None)
    if action == "screenshot" and png:
        raw = base64.b64decode(png, validate=True)
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Invalid screenshot")
        digest = hashlib.sha256(raw).hexdigest()
        if payload.get("sha256") and digest != payload["sha256"]:
            raise ValueError("Screenshot digest mismatch")
        if output:
            with open(output, "xb") as handle:
                handle.write(raw)
        payload.update(image_sha256=digest, bytes=len(raw), mimeType="image/png")
    return {**result, **payload, "workspace": workspace, "action": action}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    result = execute(json.loads(args[0]), args[1] if len(args) > 1 and args[1] else None)
    print(json.dumps(result))
    return 0 if result.get("ok") is True else 1


if __name__ == "__main__":
    sys.exit(main())
