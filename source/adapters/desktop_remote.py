"""Run the installed desktop client on an explicitly registered Windows host."""
import base64
import hashlib
import json
from pathlib import Path
import sys
from source.adapters.machine_ssh_target import _route, run_ssh_program
from source.adapters.windows_runtime_sync import REMOTE_LOCAL_POLICY_SNIPPET, REMOTE_RESOLVE_SNIPPET

ROOT = Path(__file__).resolve().parents[2]
REMOTE = REMOTE_RESOLVE_SNIPPET + REMOTE_LOCAL_POLICY_SNIPPET + r'''
import os, socket, subprocess, json, time
from pathlib import Path
_pol_deny, _pol_summary = _check_local_system_policy(is_status=(action == "status"))
if _pol_deny is not None:
    return {**_pol_deny, "host": socket.gethostname(), "local_policy": _pol_summary}
exe, _bridge = _resolve_windows_runtime(birdeye_root)
if exe is None:
    return {"ok": False, "state": "NOT_INSTALLED", "host": socket.gethostname(), "error": "Desktop adapter is not installed on this target"}

def _pipe_present():
    try:
        return any(name.startswith("BirdEye.Desktop.") for name in os.listdir(r"\\.\pipe\\"))
    except OSError:
        return True

if not _pipe_present():
    msg = "BirdEye Desktop tray app is not running on this host."
    if action == "status":
        return {"ok": True, "state": "NOT_RUNNING", "active": False, "host": socket.gethostname(), "message": msg}
    return {"ok": False, "state": "NOT_RUNNING", "active": False, "host": socket.gethostname(), "error": msg}

def call(*args):
    proc = subprocess.run([str(exe), *map(str, args)], capture_output=True, timeout=20,
                          creationflags=subprocess.CREATE_NO_WINDOW, shell=False)
    data = json.loads(proc.stdout.decode("utf-8-sig"))
    if proc.returncode or not data.get("ok"):
        raise RuntimeError(data.get("error", "Desktop command failed"))
    return data["result"]

try:
    info = call("describe")
    if info.get("locked"):
        state = "LOCKED"
    elif not info.get("active"):
        state = "PAUSED"
    else:
        state = "READY"
    if action == "status":
        return {"ok": True, "state": state, **info}
    if state == "LOCKED":
        return {"ok": False, "state": "LOCKED", "error": "Desktop session locked", "host": info.get("host"), "session": info.get("session")}
    if state == "PAUSED":
        return {"ok": False, "state": "PAUSED", "error": "Desktop paused", "host": info.get("host"), "session": info.get("session")}
    if action == "capture":
        result = call("frame", display, width, mode)
    elif action == "cursor":
        result = call("cursor")
    elif action == "move":
        result = call("motion", x, y, 620)
    elif action in ("click", "type"):
        window = call("focus")
        if action == "click":
            call("motion", x, y, 620)
            result = call("click", window, x, y) if button == "left" else call("button", window, x, y, button)
        else:
            result = call("type", window, text)
    elif action == "batch":
        if not isinstance(steps, list) or not (1 <= len(steps) <= 25):
            raise ValueError("batch requires steps list of 1..25 actions")
        step_results = []
        for idx, st in enumerate(steps):
            sa = str(st.get("action") or "").strip().lower()
            if sa == "wait":
                ms = max(50, min(int(st.get("ms", 300)), 5000))
                time.sleep(ms / 1000.0)
                step_results.append({"step": idx, "action": "wait", "ms": ms, "ok": True})
            elif sa == "move":
                r = call("motion", int(st["x"]), int(st["y"]), 620)
                pos = r.get("end", r)
                step_results.append({"step": idx, "action": "move", "x": pos["X"], "y": pos["Y"], "ok": True})
            elif sa == "click":
                window = call("focus")
                sx, sy = int(st["x"]), int(st["y"])
                sb = str(st.get("button") or "left")
                call("motion", sx, sy, 620)
                r = call("click", window, sx, sy) if sb == "left" else call("button", window, sx, sy, sb)
                pos = r.get("end", r)
                step_results.append({"step": idx, "action": "click", "x": pos["X"], "y": pos["Y"], "ok": True})
            elif sa == "type":
                window = call("focus")
                call("type", window, str(st.get("text") or ""))
                step_results.append({"step": idx, "action": "type", "ok": True})
            else:
                raise ValueError(f"Unsupported desktop batch step: {sa}")
        result = {"steps_completed": len(step_results), "steps": step_results}
    else:
        raise ValueError("Unknown action")
    if action in ("move", "click", "cursor"):
        pos = result.get("end", result)
        result = {"x": pos["X"], "y": pos["Y"]}
    if include_screenshot and action in ("move", "click", "type", "batch"):
        frame = call("frame", display, width, mode)
        if isinstance(frame, dict):
            result = {**result, **frame}
    return {"ok": True, "state": "READY", "host": info["host"], "session": info["session"], "result": result}
except Exception as exc:
    return {"ok": False, "state": "ERROR", "host": socket.gethostname(), "error": str(exc)}
'''


def execute(params, output=None):
    workspace = params.get("workspace") or params.get("client_id")
    route = _route(workspace, ROOT / "config/config.json")
    if not route or route[0] != "target" or route[3]:
        raise ValueError("Select a registered Windows workspace explicitly")
    action = params["action"]
    mode = "full" if params.get("force_full") else params.get("mode", "full")
    width = params.get("max_width", 1280)
    display = params.get("display", -1)
    if not 64 <= width <= 1920 or display < -1:
        raise ValueError("Width must be 64..1920 and display >= -1")
    birdeye_root = str(route[1].get("birdeye_root") or "") if isinstance(route[1], dict) else ""
    include_shot = bool(params.get("include_screenshot", action == "batch"))
    fields = (
        action, display, width, mode, params.get("x"), params.get("y"),
        params.get("button", "left"), params.get("text"), birdeye_root,
        params.get("steps"), include_shot,
    )
    body = "action,display,width,mode,x,y,button,text,birdeye_root,steps,include_screenshot = " + ascii(fields) + "\n" + REMOTE
    reply = run_ssh_program(route[1], body, timeout=30)
    if not reply.get("ok"):
        return reply
    result = reply["result"]
    if not result.get("ok"):
        return result
    value = result.pop("result", {})
    if not isinstance(value, dict):
        value = {"result": value}
    png = value.pop("png", None)
    if action == "capture" or (include_shot and png):
        if action == "capture" and mode in ("full", "last") and not png:
            raise ValueError("Missing capture")
        if png:
            raw = base64.b64decode(png, validate=True)
            if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("Invalid screenshot")
            digest = hashlib.sha256(raw).hexdigest()
            if value.get("sha256") and mode in ("full", "last") and digest != value["sha256"]:
                raise ValueError("Screenshot digest mismatch")
            if output:
                with open(output, "xb") as f:
                    f.write(raw)
            value.update(image_sha256=digest, bytes=len(raw), mimeType="image/png")
        value.update(mode=mode, display=display)
    return {**result, **value, "workspace": workspace, "action": action}


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    result = execute(json.loads(args[0]), args[1] or None)
    print(json.dumps(result))
    return 0 if result.get("ok") is True else 1


if __name__ == "__main__":
    sys.exit(main())
