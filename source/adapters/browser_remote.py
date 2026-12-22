"""Run the shared BirdEye browser adapter (Desktop.exe web + Puppeteer) on a registered Windows host."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import sys
from source.adapters.machine_ssh_target import _route, run_ssh_program
from source.adapters.windows_runtime_sync import REMOTE_RESOLVE_SNIPPET

ROOT = Path(__file__).resolve().parents[2]
ACTIONS = ("describe", "tabs", "snapshot", "goto", "screenshot", "click", "fill", "press")
READ_ACTIONS = frozenset({"describe", "tabs", "snapshot", "screenshot"})

REMOTE = REMOTE_RESOLVE_SNIPPET + r'''
import base64, hashlib, json, os, subprocess, tempfile
from pathlib import Path

exe, bridge_root = _resolve_windows_runtime(birdeye_root)
if exe is None:
    return {"ok": False, "error": "Desktop/Browser adapter is not installed on this target"}

env = dict(os.environ)
if bridge_root is not None:
    env["BIRDEYE_BROWSER_ROOT"] = str(bridge_root)
if endpoint:
    env["BROWSER_CDP_URL"] = str(endpoint)

def run_exe(*args, timeout=30):
    proc = subprocess.run(
        [str(exe), *map(str, args)],
        capture_output=True,
        timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW,
        shell=False,
        env=env,
    )
    out = (proc.stdout or b"").decode("utf-8-sig", errors="replace").strip()
    err = (proc.stderr or b"").decode("utf-8-sig", errors="replace").strip()
    return proc.returncode, out, err

try:
    if action != "describe":
        rc, out, err = run_exe("describe", timeout=15)
        if rc != 0 or not out:
            return {"ok": False, "error": err or out or "Desktop listener unavailable"}
        state = json.loads(out)
        if not state.get("ok"):
            return {"ok": False, "error": state.get("error", "Desktop listener unavailable")}
        info = state.get("result") or {}
        if info.get("locked"):
            return {"ok": False, "error": "Desktop session locked or disconnected", "host": info.get("host")}
        if not info.get("active"):
            return {"ok": False, "error": "Desktop paused", "host": info.get("host"), "session": info.get("session")}

    cmd = ["web", action]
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
    if endpoint:
        cmd.extend(["--endpoint", str(endpoint)])

    temp_shot = None
    if action == "screenshot":
        fd, temp_shot = tempfile.mkstemp(prefix="birdeye-browser-", suffix=".png")
        os.close(fd)
        cmd.extend(["--output", temp_shot])

    try:
        rc, out, err = run_exe(*cmd, timeout=30)
        if rc != 0:
            if action == "tabs" and not endpoint and not env.get("BROWSER_CDP_URL"):
                nrc, nout, nerr = run_exe("browser", timeout=15)
                if nrc == 0 and nout:
                    native = json.loads(nout)
                    if native.get("ok"):
                        return {
                            "ok": True,
                            "route": "Windows UI Automation",
                            "cdp": False,
                            "windows": native.get("result"),
                            "cdp_error": err or out,
                        }
            return {"ok": False, "error": err or out or f"Browser command failed (exit {rc})"}
        parsed = json.loads(out) if out else {}
        if action == "screenshot" and temp_shot and Path(temp_shot).is_file():
            raw = Path(temp_shot).read_bytes()
            parsed["png"] = base64.b64encode(raw).decode("ascii")
            parsed["sha256"] = hashlib.sha256(raw).hexdigest()
            parsed["bytes"] = len(raw)
        return {"ok": True, "result": parsed}
    finally:
        if temp_shot:
            try:
                Path(temp_shot).unlink(missing_ok=True)
            except OSError:
                pass
except Exception as exc:
    return {"ok": False, "error": str(exc)}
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
