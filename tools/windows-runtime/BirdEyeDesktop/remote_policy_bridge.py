#!/usr/bin/env python3
"""Read or update local-access-policy.json on a registered remote Windows machine over Oracle SSH."""
from __future__ import annotations

import base64
import json
import pathlib
import re
import subprocess
import sys
from typing import Any

CONFIG_PATH = pathlib.Path(__file__).resolve().parents[3] / "config" / "config.json"


def _find_target(machine_id: str) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", machine_id):
        raise ValueError(f"Invalid machine_id: {machine_id!r}")
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
    targets = sorted(
        [x for x in (cfg.get("ssh_targets") or []) if isinstance(x, dict)],
        key=lambda x: int(x.get("priority") or 99),
    )
    want = machine_id.lower()
    for item in targets:
        tid = str(item.get("id") or "").lower()
        cmid = str(item.get("canonical_machine_id") or "").lower()
        dwid = str(item.get("default_workspace_id") or "").lower()
        aliases = [str(a).lower() for a in (item.get("aliases") or [])]
        if want in {tid, cmid, dwid} or want in aliases:
            return item
    raise LookupError(f"No SSH target configured for machine '{machine_id}'")


def _run_remote_ps(target: dict[str, Any], ps_script: str, timeout: int = 12) -> str:
    encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
    cmd = ["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", "-p", str(target.get("port", 22))]
    if target.get("identity_file"):
        cmd += ["-i", str(target["identity_file"])]
    cmd += [
        f"{target['user']}@{target['host']}",
        f"powershell -NoProfile -NonInteractive -EncodedCommand {encoded}",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if res.returncode != 0:
        err = (res.stderr or res.stdout or f"ssh exit {res.returncode}").strip()
        raise RuntimeError(err)
    return res.stdout.strip()


def cmd_get(machine_id: str) -> dict[str, Any]:
    target = _find_target(machine_id)
    ps = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$p = Join-Path $env:LOCALAPPDATA 'BirdEye\local-access-policy.json'
$pol = $null
if (Test-Path $p) {
  try { $pol = Get-Content -Path $p -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $pol = $null }
}
if ($null -eq $pol) {
  $pol = [ordered]@{ schema_version = 1; system_access = $false; paused = $false; allowed_paths = @() }
}
$drives = @()
foreach ($d in [System.IO.DriveInfo]::GetDrives()) {
  if ($d.IsReady -and $d.DriveType -eq [System.IO.DriveType]::Fixed) {
    $freeGb = [math]::Floor($d.AvailableFreeSpace / 1GB)
    $lbl = if ([string]::IsNullOrWhiteSpace($d.VolumeLabel)) { 'Local' } else { $d.VolumeLabel.Trim() }
    $drives += [ordered]@{ root = $d.Name; label = ($d.Name.TrimEnd('\') + ' - ' + $lbl + ' (' + $freeGb + ' GB free)') }
  }
}
[ordered]@{ ok = $true; policy = $pol; drives = $drives } | ConvertTo-Json -Depth 6 -Compress
"""
    raw = _run_remote_ps(target, ps)
    return json.loads(raw)


def cmd_set(machine_id: str, b64_payload: str) -> dict[str, Any]:
    target = _find_target(machine_id)
    decoded = base64.b64decode(b64_payload.encode("ascii")).decode("utf-8")
    obj = json.loads(decoded)
    if not isinstance(obj, dict):
        raise ValueError("Policy payload must be a JSON object")
    clean_b64 = base64.b64encode(json.dumps(obj, ensure_ascii=False).encode("utf-8")).decode("ascii")
    ps = f"""
$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:LOCALAPPDATA 'BirdEye'
New-Item -ItemType Directory -Path $dir -Force | Out-Null
$p = Join-Path $dir 'local-access-policy.json'
$tmp = $p + '.tmp'
$bytes = [System.Convert]::FromBase64String('{clean_b64}')
[System.IO.File]::WriteAllBytes($tmp, $bytes)
Move-Item -Path $tmp -Destination $p -Force
'{{"ok":true}}'
"""
    raw = _run_remote_ps(target, ps)
    return json.loads(raw)


def main() -> int:
    try:
        if len(sys.argv) < 3:
            raise ValueError("Usage: remote_policy_bridge.py <get|set> <machine_id> [b64_json]")
        action = sys.argv[1].strip().lower()
        machine_id = sys.argv[2].strip()
        if action == "get":
            out = cmd_get(machine_id)
        elif action == "set":
            if len(sys.argv) < 4:
                raise ValueError("Missing base64 policy payload")
            out = cmd_set(machine_id, sys.argv[3].strip())
        else:
            raise ValueError(f"Unsupported action: {action}")
        print(json.dumps(out, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
