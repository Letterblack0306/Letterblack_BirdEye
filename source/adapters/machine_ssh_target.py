"""Machine-qualified execution through an existing BirdEye MCP via trusted LAN SSH.

This is a transport adapter, not another executor or policy engine. The remote
BirdEye process remains the sole workspace execution and receipt authority.
Only configured SSH targets can route; failures never fall back to local work.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import socket
import subprocess
from typing import Any

_TOOLS = frozenset({
    "workspace_identity", "revision_status", "workspace_run",
    "workspace_run_sequence", "workspace_command_history",
})
_MARKER = "BIRDEYE_SSH_MCP_RESULT_V1:"
_MAX_STDOUT = 12_000_000
_MAX_STDERR = 600


def _error(kind: str, detail: str, machine: str) -> dict[str, Any]:
    return {"ok": False, "error": kind, "message": detail[:600],
            "execution_target": {"machine": machine, "transport": "lan-ssh",
                                 "verified": False}}


def _load_config_result(
    config_path: Path | None = None,
    config: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    if config is not None:
        if not isinstance(config, dict):
            return None, "Machine configuration must be a JSON object"
        return config, None
    if config_path is None:
        return None, "No configuration path or machine registry was supplied"
    try:
        loaded = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return None, f"Failed to load configuration '{config_path}': {type(exc).__name__}: {exc}"
    if not isinstance(loaded, dict):
        return None, f"Configuration '{config_path}' must contain a JSON object"
    return loaded, None


def _host_tokens(value: Any) -> set[str]:
    if not isinstance(value, str) or not value.strip():
        return set()
    low = value.strip().casefold()
    return {low, low.split(".", 1)[0]}


def _local_host_identities() -> set[str]:
    host = socket.gethostname().strip()
    fqdn = socket.getfqdn().strip()
    return (
        {"local", "localhost", "127.0.0.1", "::1"}
        | _host_tokens(host)
        | _host_tokens(fqdn)
    )


def _caller_matches(target: dict[str, Any], local_names: set[str]) -> bool:
    caller = str(target.get("caller") or "").strip()
    return not caller or bool(_host_tokens(caller) & local_names)


def resolve_machine_identity(
    machine: Any,
    *,
    config_path: Path | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve a machine identifier against BirdEye's canonical machine and SSH configuration."""
    local_names = _local_host_identities()
    local_host = socket.gethostname()
    if machine is None or (isinstance(machine, str) and not machine.strip()):
        return {"status": "local", "machine": local_host, "hostname": local_host}
    if not isinstance(machine, str):
        return {
            "status": "unresolved",
            "machine": str(machine),
            "error": "SSH_TARGET_CONFIGURATION",
            "message": f"Invalid machine identifier: {machine!r}",
        }

    raw = machine.strip()
    tokens = _host_tokens(raw)
    if tokens & local_names:
        return {"status": "local", "machine": raw, "hostname": local_host}

    cfg, cfg_error = _load_config_result(config_path, config)
    if cfg is None:
        return {
            "status": "unresolved",
            "machine": raw,
            "error": "SSH_TARGET_CONFIGURATION",
            "message": cfg_error or "Machine configuration is unavailable",
        }

    # Preserve historical machine_hosts mapping (e.g. machine_hosts.main=LETTERBLACK).
    machine_hosts = cfg.get("machine_hosts")
    if isinstance(machine_hosts, dict):
        for alias_key, host_val in machine_hosts.items():
            alias_tokens = _host_tokens(alias_key)
            host_tokens = _host_tokens(host_val)
            if tokens & (alias_tokens | host_tokens):
                if host_tokens & local_names:
                    return {"status": "local", "machine": raw, "hostname": local_host}
                tokens |= alias_tokens | host_tokens

    machines = [m for m in cfg.get("machines", []) if isinstance(m, dict)]
    matched_record = next(
        (
            rec for rec in machines
            if tokens & (
                _host_tokens(rec.get("id"))
                | _host_tokens(rec.get("hostname"))
                | _host_tokens(rec.get("fqdn"))
                | {tok for a in (rec.get("aliases") or []) for tok in _host_tokens(a)}
            )
        ),
        None,
    )
    if matched_record is not None:
        rec_tokens = _host_tokens(matched_record.get("hostname")) | _host_tokens(matched_record.get("fqdn"))
        if rec_tokens & local_names:
            return {"status": "local", "machine": raw, "hostname": local_host, "record": matched_record}
        for key in ("id", "hostname", "fqdn", "ssh_target_id"):
            tokens |= _host_tokens(matched_record.get(key))

    targets = [t for t in cfg.get("ssh_targets", []) if isinstance(t, dict)]
    matching = [
        t for t in targets
        if tokens & (
            _host_tokens(t.get("id"))
            | _host_tokens(t.get("machine_id"))
            | _host_tokens(t.get("expected_hostname"))
            | _host_tokens(t.get("host"))
            | _host_tokens(t.get("default_workspace_id"))
        )
    ]
    routable = [t for t in matching if _caller_matches(t, local_names)]
    for t in routable:
        if _host_tokens(t.get("expected_hostname")) & local_names:
            return {"status": "local", "machine": raw, "hostname": local_host, "target": t}
    if routable:
        return {"status": "remote", "machine": raw, "target": routable[0]}

    # Also treat a root whose machine is registered locally and points to a local identity as local.
    for root in cfg.get("roots", []):
        if not isinstance(root, dict):
            continue
        root_machine = str(root.get("machine") or "").strip()
        if root_machine and (tokens & (_host_tokens(root.get("id")) | _host_tokens(root_machine))):
            if _host_tokens(root_machine) & local_names:
                return {"status": "local", "machine": raw, "hostname": local_host}

    if matched_record is not None or matching or (isinstance(machine_hosts, dict) and (tokens & {t for k in machine_hosts for t in _host_tokens(k)})):
        return {
            "status": "unresolved",
            "machine": raw,
            "error": "SSH_TARGET_UNAVAILABLE",
            "message": f"Machine '{raw}' has no configured SSH target route from '{local_host}'",
        }
    return {
        "status": "unresolved",
        "machine": raw,
        "error": "SSH_TARGET_UNAVAILABLE",
        "message": f"Unregistered machine identity '{raw}'",
    }


def run_ssh_program(
    target: dict[str, Any],
    inner_python: str,
    *,
    timeout: int = 120,
    marker: str = _MARKER,
) -> dict[str, Any]:
    """Run a bounded Python program on a verified SSH target after hostname authentication."""
    alias = str(target.get("id") or target.get("expected_hostname") or "remote")
    expected_host = str(target.get("expected_hostname", "")).strip()
    address = str(target.get("host", "")).strip()
    username = str(target.get("user", "")).strip()
    identity = Path(os.path.expanduser(str(target.get("identity_file", "")))).expanduser()
    port = target.get("port", 22)
    if (not expected_host or not address or not username or not identity.is_file()
            or type(port) is not int or not 1 <= port <= 65535):
        return _error("SSH_TARGET_CONFIGURATION", "SSH target is not fully configured", alias)

    wrapper = (
        "import json, socket\n"
        f"_expected = {expected_host!r}\n"
        "_observed = socket.gethostname()\n"
        "if _observed.casefold() != _expected.casefold() and _observed.split('.', 1)[0].casefold() != _expected.split('.', 1)[0].casefold():\n"
        "    _res = {'ok': False, 'error': 'SSH_HOST_IDENTITY_MISMATCH', 'message': 'Connected SSH host did not match the configured machine identity'}\n"
        "else:\n"
        "    def _run_remote():\n"
        + "\n".join("        " + ln for ln in inner_python.splitlines())
        + "\n    _res = _run_remote()\n"
        f"print({marker!r} + json.dumps({{'hostname': _observed, 'result': _res}}, ensure_ascii=True, default=str))\n"
    )
    ssh = [
        "ssh", "-T", "-i", str(identity),
        "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
        "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=7",
        "-o", "ConnectionAttempts=1", "-o", "NumberOfPasswordPrompts=0",
        "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
        "-o", "LogLevel=ERROR", "-p", str(port),
        f"{username}@{address}", "python -",
    ]
    try:
        completed = subprocess.run(
            ssh, input=wrapper, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, shell=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return _error("SSH_TRANSPORT_UNAVAILABLE", type(exc).__name__, alias)
    if completed.returncode:
        message = completed.stderr.strip()[-_MAX_STDERR:] or f"SSH exit status {completed.returncode}"
        return _error("SSH_TRANSPORT_UNAVAILABLE", message, alias)
    if len(completed.stdout) > _MAX_STDOUT:
        return _error("SSH_RESPONSE_TOO_LARGE", "Remote output exceeds bounded transport response", alias)
    try:
        matches = [line[len(marker):] for line in completed.stdout.splitlines() if line.startswith(marker)]
        if not matches:
            raise ValueError("Missing authenticated remote BirdEye result")
        envelope = json.loads(matches[-1])
        remote_host = str(envelope["hostname"])
        if not (_host_tokens(remote_host) & _host_tokens(expected_host)):
            return _error("SSH_HOST_IDENTITY_MISMATCH", "Remote machine identity differed", alias)
        result = envelope["result"]
        if not isinstance(result, dict):
            raise ValueError("Unexpected remote tool result")
    except (ValueError, KeyError, TypeError) as exc:
        return _error("SSH_REMOTE_PROTOCOL_ERROR", str(exc), alias)
    return {"ok": True, "hostname": remote_host, "alias": alias, "address": address, "result": result}


_VALID_ROOT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _is_windows_abs(value: Any) -> bool:
    return isinstance(value, str) and len(value) >= 3 and value[1:3] == ":\\" and "\x00" not in value


def _route(workspace: Any, config_path: Path):
    if not isinstance(workspace, str) or not workspace:
        return None
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    targets = [t for t in config.get("ssh_targets", []) if isinstance(t, dict)]
    _caller_host = socket.gethostname().casefold()
    def _caller_ok(t):
        c = str(t.get("caller") or "").strip()
        return not c or c.casefold() == _caller_host
    for target in targets:
        alias = target.get("id")
        if not isinstance(alias, str) or not alias:
            continue
        if workspace == alias and _caller_ok(target):
            target_ws = target.get("default_workspace_id") or target.get("default_workspace")
            return ("target", target, target_ws, False)
        prefix = alias + "::"
        if workspace.startswith(prefix) and _caller_ok(target):
            return ("target", target, workspace[len(prefix):], True)
    norm_ws = workspace.strip().lower()
    local_host = socket.gethostname().casefold()
    for root in config.get("roots", []):
        if not isinstance(root, dict) or not root.get("enabled", True):
            continue
        rid = str(root.get("id") or "").strip().lower()
        if rid != norm_ws:
            continue
        machine = str(root.get("machine") or "").strip()
        if machine and machine.casefold() != local_host and machine.lower() not in {"localhost", "local"}:
            matched = next(
                (
                    t for t in targets
                    if (str(t.get("id") or "").casefold() == machine.casefold()
                    or str(t.get("expected_hostname") or "").casefold() == machine.casefold()) and _caller_ok(t)
                ),
                None,
            )
            if matched is None:
                return ("unconfigured_remote", None, machine, False)
            return ("target", matched, root.get("remote_id") or root.get("id") or root.get("path"), False)
    return None


def maybe_invoke(tool: str, params: dict[str, Any], config_path: Path) -> dict[str, Any] | None:
    """Return None only for an unrecognized/local request.

    For a matched remote alias or remote-owned root, every transport failure
    returns a tagged error instead of ever attempting local execution.
    """
    if tool not in _TOOLS or not isinstance(params, dict):
        return None
    match = _route(params.get("workspace"), config_path)
    if match is None:
        return None
    kind, target, target_workspace, explicit_prefix = match
    if kind == "unconfigured_remote":
        machine = str(target_workspace or "remote")
        return _error(
            "SSH_TARGET_UNAVAILABLE",
            f"Workspace '{params.get('workspace')}' is owned by remote machine '{machine}', which has no configured SSH target",
            machine,
        )
    alias = target["id"]
    expected_host = str(target.get("expected_hostname", "")).strip()
    address = str(target.get("host", "")).strip()
    username = str(target.get("user", "")).strip()
    python_root = str(target.get("birdeye_root", "")).strip()
    identity = Path(str(target.get("identity_file", ""))).expanduser()
    port = target.get("port", 22)
    if (not expected_host or not address or not username or not python_root or
            not identity.is_file() or type(port) is not int or not 1 <= port <= 65535):
        return _error("SSH_TARGET_CONFIGURATION", "SSH target is not fully configured", alias)
    # Explicit prefix requires an absolute Windows path; target defaults and
    # machine-owned root routing may supply either an absolute Windows path or
    # a registered remote root ID.
    valid_target_ws = _is_windows_abs(target_workspace) or (
        not explicit_prefix
        and isinstance(target_workspace, str)
        and "\x00" not in target_workspace
        and bool(_VALID_ROOT_ID.fullmatch(target_workspace))
    )
    if not valid_target_ws:
        return _error("SSH_TARGET_WORKSPACE", "An absolute Windows workspace path or valid root ID is required", alias)
    remote_params = dict(params)
    remote_params["workspace"] = target_workspace
    request_json = json.dumps(
        {"tool": tool, "params": remote_params, "expected": expected_host, "root": python_root},
        ensure_ascii=True,
    )

    try:
        requested = int(params.get("timeout_seconds") or 120)
    except (TypeError, ValueError):
        requested = 120
    timeout = min(340, max(20, requested + 30))
    inner = (
        "import os,shutil,sys,tempfile\n"
        f"request=json.loads({repr(request_json)})\n"
        "_root=request['root']\n"
        "if _root.startswith('\\\\\\\\'):\n"
        "    try:\n"
        "        os.listdir(_root)\n"
        "    except OSError:\n"
        "        try:\n"
        "            import subprocess as _sp\n"
        "            _cred=open(os.path.join(os.path.expanduser('~'),'.ssh','birdeye_smb_password.txt')).read().splitlines()\n"
        "            if len(_cred)>=2: _sp.run(['net','use',_root,_cred[1].strip(),'/user:'+_cred[0].strip()],capture_output=True,timeout=30)\n"
        "        except Exception: pass\n"
        "_tmp=tempfile.mkdtemp(prefix='birdeye_ssh_')\n"
        "os.environ['BIRDEYE_LOCAL_STATE_ROOT']=os.path.join(_tmp,'state')\n"
        "os.environ['BIRDEYE_EYE_DATA_DIR']=os.path.join(_tmp,'eye_Databa')\n"
        "os.environ['BIRDEYE_STATE_ROOT']=os.path.join(_tmp,'state')\n"
        "sys.path.insert(0,request['root'])\n"
        "os.chdir(request['root'])\n"
        "try:\n"
        "    from source.mcp import mcp_server as bird\n"
        "    result=bird.invoke(request['tool'],request['params'])\n"
        "    if isinstance(result,dict):\n"
        "        _arts={}\n"
        "        def _collect(_h):\n"
        "            if not isinstance(_h,dict): return\n"
        "            _eid=_h.get('execution_id'); _rp=_h.get('receipt_path'); _ep=_h.get('events_path')\n"
        "            if isinstance(_eid,str) and isinstance(_rp,str) and os.path.isfile(_rp):\n"
        "                _entry={'receipt':open(_rp,encoding='utf-8',errors='replace').read()}\n"
        "                if isinstance(_ep,str) and os.path.isfile(_ep):\n"
        "                    _entry['events']=open(_ep,encoding='utf-8',errors='replace').read()\n"
        "                _arts[_eid]=_entry\n"
        "        _collect(result.get('execution_history'))\n"
        "        for _cmd in (result.get('commands') or []):\n"
        "            if isinstance(_cmd,dict): _collect(_cmd.get('execution_history'))\n"
        "        if _arts: result['_remote_artifacts']=_arts\n"
        "except Exception as exc:\n"
        "    result={'ok':False,'error':type(exc).__name__,'message':str(exc)[:500]}\n"
        "finally:\n"
        "    shutil.rmtree(_tmp,ignore_errors=True)\n"
        "return result\n"
    )
    ssh_res = run_ssh_program(target, inner, timeout=timeout)
    if not ssh_res.get("ok"):
        return ssh_res
    remote_host = str(ssh_res["hostname"])
    result = dict(ssh_res["result"])
    result["execution_target"] = {
        "machine": alias,
        "hostname": remote_host,
        "host_address": address,
        "workspace": target_workspace,
        "transport": "lan-ssh",
        "verified": True,
        "authority": "remote-birdeye",
    }
    return result
