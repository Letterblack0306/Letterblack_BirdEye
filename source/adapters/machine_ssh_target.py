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
    "workspace_run_sequence", "birdeye_inspect", "lbe",
})
_MARKER = "BIRDEYE_SSH_MCP_RESULT_V1:"
_MAX_STDOUT = 12_000_000
_MAX_STDERR = 600


_FORBIDDEN_STORAGE_SEGMENTS = frozenset({".birdeye", ".lbe"})


def _is_unc_or_network_path(raw: str) -> bool:
    text = str(raw or "").strip()
    return text.startswith(("\\\\", "//"))


def _oracle_endpoint_hint(config: dict[str, Any] | None) -> str:
    for cfg_path in (
        Path.home() / ".gemini" / "config" / "mcp_config.json",
        Path.home() / ".config" / "opencode" / "opencode.json",
    ):
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        be = (data.get("mcpServers") or {}).get("birdeye") or ((data.get("mcp") or {}).get("servers") or {}).get("birdeye")
        if isinstance(be, dict):
            url = be.get("serverUrl") or be.get("url")
            if isinstance(url, str) and url.strip():
                return url.strip()
    if isinstance(config, dict):
        for m in config.get("machines") or []:
            if isinstance(m, dict) and str(m.get("id") or "").casefold() == "oracle":
                ep = m.get("service_url") or m.get("endpoint")
                if isinstance(ep, str) and ep.strip():
                    return ep.strip()
    return "configured Oracle BirdEye MCP service"


def _storage_denial(message: str) -> PermissionError:
    error = PermissionError(message)
    error.details = {
        "rule_id": "oracle_only_storage_protection",
        "reason": message,
        "permitted_alternative_route": "oracle",
        "corrective_action": (
            "Use the authorized Oracle maintenance route for persistent storage. "
            "Keep ordinary inspections on the selected host with ephemeral state."
        ),
        "execution_target": {"hostname": socket.gethostname()},
    }
    return error


def validate_persistent_storage_path(
    candidate: str | os.PathLike[str],
    *,
    config_path: Path | None = None,
    config: dict[str, Any] | None = None,
    allow_ephemeral: bool = True,
) -> Path:
    """Enforce Oracle as sole persistent authority and forbid .birdeye/.lbe or SMB SQLite paths."""
    raw = os.fspath(candidate)
    raw_str = str(raw).strip()
    if not raw_str:
        raise _storage_denial("BirdEye persistent storage path cannot be empty")
    if _is_unc_or_network_path(raw_str):
        endpoint = _oracle_endpoint_hint(config)
        raise _storage_denial(
            f"Direct shared SMB/UNC storage is forbidden ({raw_str}); route persistent state through {endpoint}"
        )
    parts = Path(raw_str).expanduser().parts
    if any(p.lower() in _FORBIDDEN_STORAGE_SEGMENTS for p in parts):
        raise _storage_denial(
            f"Forbidden local BirdEye/LBE storage directory in path ({raw_str}); "
            "Oracle owns persistent state and neither .birdeye nor .lbe may be used by BirdEye"
        )
    resolved = Path(raw_str).expanduser().resolve()
    if _is_unc_or_network_path(str(resolved)) or any(
        p.lower() in _FORBIDDEN_STORAGE_SEGMENTS for p in resolved.parts
    ):
        raise _storage_denial(
            f"Resolved storage path violates Oracle-only persistent storage boundary: {resolved}"
        )

    if allow_ephemeral and os.environ.get("BIRDEYE_EPHEMERAL_EXECUTION") == "1":
        return resolved

    if os.environ.get("BIRDEYE_EXECUTION_CLIENT") == "1":
        endpoint = _oracle_endpoint_hint(config)
        raise _storage_denial(
            f"Execution clients cannot initialize persistent storage ({resolved}); "
            f"route persistent state through {endpoint}"
        )

    cfg, _ = _load_config_result(config_path=config_path, config=config)
    if isinstance(cfg, dict):
        has_oracle = any(
            isinstance(m, dict) and str(m.get("id") or "").casefold() == "oracle"
            for m in (cfg.get("machines") or [])
        ) or ("oracle" in {str(k).casefold() for k in (cfg.get("machine_hosts") or {})})
        if has_oracle:
            oracle_id = resolve_machine_identity("oracle", config=cfg)
            if oracle_id.get("status") != "local":
                endpoint = _oracle_endpoint_hint(cfg)
                raise _storage_denial(
                    "Persistent BirdEye storage is owned exclusively by Oracle "
                    f"(current host '{socket.gethostname()}' is an execution client); "
                    f"route persistent state through {endpoint}"
                )
    return resolved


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


def _remote_python_cmd(target: dict[str, Any]) -> str:
    raw = str(target.get("remote_python") or "python").strip()
    if not raw or "\n" in raw or "\r" in raw or "\x00" in raw:
        return "python -"
    if any(ch.isspace() for ch in raw):
        return f'"{raw}" -'
    return f"{raw} -"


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
        f"{username}@{address}", _remote_python_cmd(target),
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


def _split_machine_prefix(workspace: str) -> tuple[str, str] | None:
    text = str(workspace or "")
    if "::" in text:
        prefix, _, remainder = text.partition("::")
        prefix_clean = prefix.strip()
        if prefix_clean and remainder:
            return prefix_clean, remainder
        return None
    if ":" in text and not _is_windows_abs(text):
        prefix, _, remainder = text.partition(":")
        prefix_clean = prefix.strip()
        if (
            len(prefix_clean) >= 2
            and remainder
            and all(ch.isalnum() or ch in "-_" for ch in prefix_clean)
        ):
            return prefix_clean, remainder
    return None


def unwrap_local_machine_workspace(workspace: Any, config_path: Path | None = None) -> Any:
    """Strip a local machine prefix (e.g. oracle::/path or mini:C:\\...) when executing locally."""
    if not isinstance(workspace, str):
        return workspace
    split = _split_machine_prefix(workspace)
    if split is None:
        return workspace
    prefix, remainder = split
    identity = resolve_machine_identity(prefix, config_path=config_path)
    if identity.get("status") == "local":
        return remainder
    return workspace


def resolve_local_machine_alias_root(name: str, config_path: Path, default_root: Path) -> Path | None:
    """Return default_root when name matches a registered local machine alias."""
    cfg, _ = _load_config_result(config_path)
    if not isinstance(cfg, dict):
        return None
    norm = str(name or "").strip().casefold()
    if not norm:
        return None
    local_names = _local_host_identities()
    for machine in cfg.get("machines", []):
        if not isinstance(machine, dict):
            continue
        aliases = {
            str(machine.get("id") or "").strip().casefold(),
            str(machine.get("hostname") or "").strip().casefold(),
            *(str(a).strip().casefold() for a in (machine.get("aliases") or []) if a),
        }
        aliases.discard("")
        if norm in aliases and (_host_tokens(machine.get("hostname")) & local_names):
            return default_root.resolve()
    return None


def _match_prefix_target(
    workspace: str,
    targets: list[dict[str, Any]],
    config: dict[str, Any],
    caller_ok: Any,
) -> tuple[dict[str, Any], str] | None:
    split = _split_machine_prefix(workspace)
    if split is None:
        return None
    prefix, remainder = split
    prefix_key = prefix.casefold()
    if not prefix_key or not remainder:
        return None
    local_names = _local_host_identities()
    target_by_id = {str(t.get("id") or "").strip().casefold(): t for t in targets if t.get("id")}
    # Direct ssh_target alias match (e.g. main-host::C:\... or main-host:C:\...)
    direct = target_by_id.get(prefix_key)
    if direct and caller_ok(direct) and not (_host_tokens(direct.get("expected_hostname")) & local_names):
        return direct, remainder
    # Machine ID / alias match (e.g. main::C:\..., mini::C:\..., main:C:\...)
    for machine in config.get("machines", []):
        if not isinstance(machine, dict):
            continue
        aliases = {str(machine.get("id") or "").strip().casefold(), str(machine.get("hostname") or "").strip().casefold()}
        aliases.update(str(a).strip().casefold() for a in (machine.get("aliases") or []) if a)
        if prefix_key in aliases:
            tid = str(machine.get("ssh_target_id") or "").strip().casefold()
            matched = target_by_id.get(tid) or next(
                (t for t in targets if _host_tokens(t.get("expected_hostname")) & _host_tokens(machine.get("hostname"))),
                None,
            )
            if matched and caller_ok(matched) and not (_host_tokens(matched.get("expected_hostname")) & local_names):
                return matched, remainder
    return None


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
    prefixed = _match_prefix_target(workspace, targets, config, _caller_ok)
    if prefixed is not None:
        return ("target", prefixed[0], prefixed[1], True)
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
            # Absolute project paths belong to the owning machine, not its default root.
            project_path = root.get("path")
            target_workspace = project_path if (_is_windows_abs(project_path) or _is_posix_abs(project_path)) else (root.get("remote_id") or root.get("id") or project_path)
            return ("target", matched, target_workspace, False)
    return None


_READ_ONLY_DISCOVERY_TOOLS = frozenset({"workspace_identity", "revision_status"})


def _is_posix_abs(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("/") and "\x00" not in value


def _invoke_target(
    tool: str,
    params: dict[str, Any],
    target: dict[str, Any],
    target_workspace: Any,
    explicit_prefix: bool,
    *,
    allow_fallback: bool = True,
) -> dict[str, Any]:
    alias = str(target.get("id") or "remote")
    expected_host = str(target.get("expected_hostname", "")).strip()
    address = str(target.get("host", "")).strip()
    username = str(target.get("user", "")).strip()
    python_root = str(target.get("birdeye_root", "")).strip()
    identity = Path(os.path.expanduser(str(target.get("identity_file", "")))).expanduser()
    port = target.get("port", 22)
    if (not expected_host or not address or not username or not python_root or
            not identity.is_file() or type(port) is not int or not 1 <= port <= 65535):
        return _error("SSH_TARGET_CONFIGURATION", "SSH target is not fully configured", alias)
    valid_target_ws = _is_windows_abs(target_workspace) or _is_posix_abs(target_workspace) or (
        not explicit_prefix
        and isinstance(target_workspace, str)
        and "\x00" not in target_workspace
        and bool(_VALID_ROOT_ID.fullmatch(target_workspace))
    )
    if not valid_target_ws:
        return _error("SSH_TARGET_WORKSPACE", "An absolute workspace path or valid root ID is required", alias)
    remote_params = dict(params)
    param_key = "path" if tool == "birdeye_inspect" else "workspace"
    remote_params[param_key] = target_workspace
    request_json = json.dumps(
        {"tool": tool, "params": remote_params, "expected": expected_host, "root": python_root},
        ensure_ascii=True,
    )

    try:
        requested = int(params.get("timeout_seconds") or 120)
    except (TypeError, ValueError):
        requested = 120
    timeout = min(340, max(20, requested + 30))
    from source.adapters.windows_runtime_sync import REMOTE_LOCAL_POLICY_SNIPPET
    inner = (
        "import os,shutil,sys,tempfile\n"
        "from pathlib import Path\n"
        + REMOTE_LOCAL_POLICY_SNIPPET + "\n"
        f"request=json.loads({repr(request_json)})\n"
        "_req_params=request.get('params') or {}\n"
        "_req_target=_req_params.get('path') if request.get('tool')=='birdeye_inspect' else _req_params.get('workspace')\n"
        "_root=request['root']\n"
        'if _root.startswith(\'\\\\\\\\\'):\n    try:\n        os.listdir(_root)\n    except OSError as _first:\n        try:\n            import ctypes\n            from ctypes import wintypes\n            from pathlib import Path,PureWindowsPath\n            _share=PureWindowsPath(_root).anchor.rstrip(chr(92))\n            class _NETRESOURCE(ctypes.Structure):\n                _fields_=[("dwScope",wintypes.DWORD),("dwType",wintypes.DWORD),("dwDisplayType",wintypes.DWORD),("dwUsage",wintypes.DWORD),("lpLocalName",wintypes.LPWSTR),("lpRemoteName",wintypes.LPWSTR),("lpComment",wintypes.LPWSTR),("lpProvider",wintypes.LPWSTR)]\n            _credential_path=Path.home()/\'.ssh\'/\'birdeye_smb_password.txt\'\n            _cred=_credential_path.read_text().splitlines()\n            if len(_cred)<2:\n                return {"ok":False,"error":"SSH_SHARED_ROOT_UNAVAILABLE","message":"Existing SMB credential file is incomplete"}\n            _res=_NETRESOURCE(0,1,0,0,None,_share,None,None)\n            _connect=ctypes.windll.mpr.WNetAddConnection2W\n            _connect.argtypes=[ctypes.POINTER(_NETRESOURCE),wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.DWORD]\n            _connect.restype=wintypes.DWORD\n            _rc=_connect(ctypes.byref(_res),_cred[1].strip(),_cred[0].strip(),4)\n            del _cred\n            try:\n                os.listdir(_root)\n            except OSError as _after:\n                return {"ok":False,"error":"SSH_SHARED_ROOT_UNAVAILABLE","message":"Existing share reconnect did not restore source access","smb_reconnect_code":_rc,"winerror":getattr(_after,"winerror",None)}\n        except Exception as _failure:\n            return {"ok":False,"error":"SSH_SHARED_ROOT_UNAVAILABLE","message":"Existing share reconnect failed","failure_type":type(_failure).__name__}\n'
        "_tmp=tempfile.mkdtemp(prefix='birdeye_ssh_')\n"
        "os.environ['BIRDEYE_EPHEMERAL_EXECUTION']='1'\n"
        "os.environ['BIRDEYE_LOCAL_STATE_ROOT']=os.path.join(_tmp,'state')\n"
        "os.environ['BIRDEYE_EYE_DATA_DIR']=os.path.join(_tmp,'eye_Databa')\n"
        "os.environ['BIRDEYE_STATE_ROOT']=os.path.join(_tmp,'state')\n"
        + ("" if allow_fallback else "os.environ['BIRDEYE_SSH_NO_FALLBACK']='1'\n")
        + "sys.path.insert(0,request['root'])\n"
        "os.chdir(request['root'])\n"
        "try:\n"
        "    # Authoritatively resolve workspace/root path before checking local filesystem policy.\n"
        "    _resolved_target=_req_target\n"
        "    if isinstance(_req_target,str) and _req_target.strip():\n"
        "        _raw_t=_req_target.strip()\n"
        "        _is_abs=(len(_raw_t)>=3 and _raw_t[1:3]==':\\\\') or _raw_t.startswith('/')\n"
        "        if _is_abs:\n"
        "            _resolved_target=os.path.realpath(_raw_t)\n"
        "        else:\n"
        "            try:\n"
        "                _cfg_p=Path(request['root'])/'config'/'config.json'\n"
        "                _cfg=json.loads(_cfg_p.read_text(encoding='utf-8-sig')) if _cfg_p.is_file() else {}\n"
        "                for _r in (_cfg.get('roots') or []):\n"
        "                    if isinstance(_r,dict) and str(_r.get('id') or '').strip().casefold()==_raw_t.casefold():\n"
        "                        _rp=str(_r.get('path') or '').strip()\n"
        "                        if _rp and not _rp.startswith('ssh:'):\n"
        "                            _resolved_target=os.path.realpath(_rp)\n"
        "                        break\n"
        "            except Exception:\n"
        "                pass\n"
        "    _pol_deny,_pol_ctx=_check_local_workspace_policy(_resolved_target)\n"
        "    if _pol_deny is not None:\n"
        "        return _pol_deny\n"
        "    if isinstance(_pol_ctx,dict) and _pol_ctx.get('permission')=='read_only':\n"
        "        os.environ['BIRDEYE_LOCAL_FORCE_READ_ONLY']='1'\n"
        "    if isinstance(_pol_ctx,dict) and 'lbe_enabled' in _pol_ctx:\n"
        "        os.environ['BIRDEYE_LOCAL_LBE_ENABLED']='1' if _pol_ctx.get('lbe_enabled') else '0'\n"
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
        "    if isinstance(exc,PermissionError) and getattr(exc,'details',{}).get('rule_id')=='oracle_only_storage_protection': result.update(exc.details)\n"
        "finally:\n"
        "    shutil.rmtree(_tmp,ignore_errors=True)\n"
        "return result\n"
    )
    ssh_res = run_ssh_program(target, inner, timeout=timeout)
    if not ssh_res.get("ok"):
        return ssh_res
    remote_host = str(ssh_res["hostname"])
    result = _qualify_remote_result_paths(dict(ssh_res["result"]), alias)
    result["execution_target"] = {
        "machine": alias,
        "hostname": remote_host,
        "host_address": address,
        "workspace": _qualify_remote_path(alias, target_workspace),
        "transport": "lan-ssh",
        "verified": True,
        "authority": "remote-birdeye",
    }
    return result


def _qualify_remote_path(alias: str, value: Any) -> Any:
    if not isinstance(value, str):
        return value
    raw = value.strip()
    if not raw or raw.lower().startswith(f"{alias.lower()}:"):
        return value
    if _is_windows_abs(raw) or _is_posix_abs(raw):
        return f"{alias}:{raw}"
    return value


def _qualify_remote_result_paths(result: dict[str, Any], alias: str) -> dict[str, Any]:
    """Ensure remote response paths stay bound to their owning registered system."""
    if "workspace" in result:
        result["workspace"] = _qualify_remote_path(alias, result["workspace"])
    na = result.get("next_action")
    if isinstance(na, dict):
        args = na.get("arguments")
        if isinstance(args, dict):
            if "workspace" in args:
                args["workspace"] = _qualify_remote_path(alias, args["workspace"])
            if "path" in args:
                args["path"] = _qualify_remote_path(alias, args["path"])
    return result


_REMOTE_INSPECT_TOOLS = frozenset({"birdeye_inspect"})


_EXECUTION_FALLBACK_TOOLS = frozenset({"workspace_run", "workspace_run_sequence"})


def _fallback_find_across_systems(
    tool: str,
    params: dict[str, Any],
    config_path: Path,
) -> dict[str, Any] | None:
    """When an absolute path does not resolve locally, discover its owning registered system.

    For read-only discovery/inspect tools, probes configured targets directly.
    For workspace_run / workspace_run_sequence, first probes read-only via workspace_identity
    (zero side effects) to find the unique owning machine where the path exists and passes
    that machine's local-access-policy.json, then routes execution there (or surfaces an
    honest policy DENY / ambiguity error instead of a bogus 'unregistered workspace').
    """
    is_exec = tool in _EXECUTION_FALLBACK_TOOLS
    if tool not in (_READ_ONLY_DISCOVERY_TOOLS | _REMOTE_INSPECT_TOOLS | _EXECUTION_FALLBACK_TOOLS):
        return None
    if os.environ.get("BIRDEYE_SSH_NO_FALLBACK") == "1":
        return None
    is_inspect = tool in _REMOTE_INSPECT_TOOLS
    ws = params.get("path" if is_inspect else "workspace")
    is_win = _is_windows_abs(ws)
    is_posix = _is_posix_abs(ws)
    if not (is_win or is_posix):
        return None
    # If the path exists locally on this host, let the local handler resolve it directly.
    if (os.name == "nt" and is_win) or (os.name != "nt" and is_posix):
        local_candidate = Path(str(ws))
        if (local_candidate.is_file() if is_inspect else local_candidate.is_dir()):
            return None

    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    targets = [t for t in config.get("ssh_targets", []) if isinstance(t, dict)]
    local_names = _local_host_identities()
    candidates = [t for t in targets if _caller_matches(t, local_names)]
    if not candidates:
        return None

    checked: list[dict[str, Any]] = [
        {
            "machine": socket.gethostname(),
            "resolved": False,
            "reason": "path not present on local host",
        }
    ]
    if is_exec:
        from concurrent.futures import ThreadPoolExecutor
        from source.adapters.windows_runtime_sync import REMOTE_LOCAL_POLICY_SNIPPET

        probe_inner = (
            "import json, os, socket\n"
            "from pathlib import Path\n"
            + REMOTE_LOCAL_POLICY_SNIPPET + "\n"
            f"_ws = {ws!r}\n"
            "if not os.path.isdir(_ws):\n"
            "    return {'ok': False, 'exists': False, 'error': 'PATH_NOT_FOUND'}\n"
            "_real = os.path.realpath(_ws)\n"
            "_deny, _ctx = _check_local_workspace_policy(_real)\n"
            "if _deny is not None:\n"
            "    return {**_deny, 'exists': True}\n"
            "return {'ok': True, 'exists': True, 'resolved_path': _real}\n"
        )

        def _probe_one(target: dict[str, Any]) -> tuple[dict[str, Any], str, dict[str, Any]]:
            alias = str(target.get("id") or "remote")
            ssh_r = run_ssh_program(target, probe_inner, timeout=12)
            if not ssh_r.get("ok"):
                return target, alias, {"ok": False, "exists": False, "error": ssh_r.get("error"), "message": ssh_r.get("message")}
            payload = dict(ssh_r.get("result") or {})
            payload["hostname"] = ssh_r.get("hostname")
            return target, alias, payload

        matched_targets: list[tuple[dict[str, Any], str]] = []
        policy_denials: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max(1, len(candidates))) as pool:
            for target, alias, probe in pool.map(_probe_one, candidates):
                if probe.get("ok") is True:
                    matched_targets.append((target, alias))
                    checked.append({"machine": alias, "hostname": probe.get("hostname"), "resolved": True})
                elif probe.get("exists") and probe.get("error") in {"LOCAL_WORKSPACE_POLICY_DENY", "LOCAL_USER_PAUSED", "LOCAL_POLICY_CORRUPT"}:
                    policy_denials.append(probe)
                    checked.append({"machine": alias, "hostname": probe.get("hostname"), "resolved": False, "error": probe.get("error"), "reason": str(probe.get("message") or "")[:240]})
                else:
                    checked.append({"machine": alias, "hostname": probe.get("hostname"), "resolved": False, "error": probe.get("error"), "reason": str(probe.get("message") or "path not present on host")[:240]})

        if len(matched_targets) == 1:
            target, alias = matched_targets[0]
            res = _invoke_target(tool, params, target, ws, explicit_prefix=True, allow_fallback=False)
            res["checked_systems"] = checked
            if isinstance(res.get("execution_target"), dict):
                res["execution_target"]["resolution"] = "cross-system-discovered"
            return res
        if len(matched_targets) > 1:
            choices = [f"{alias}:{ws}" for _, alias in matched_targets]
            return {
                "ok": False,
                "status": "OPEN",
                "error": "AMBIGUOUS_WORKSPACE_PATH",
                "message": f"Path '{ws}' exists on multiple registered machines; specify the machine prefix: {', '.join(choices)}",
                "needs": [f"re-run with an explicit machine-qualified workspace ({' or '.join(choices)})"],
                "workspace": ws,
                "checked_systems": checked,
            }
        if len(policy_denials) == 1:
            denied = dict(policy_denials[0])
            denied["checked_systems"] = checked
            return denied
        return {
            "ok": False,
            "error": "WORKSPACE_PATH_NOT_FOUND",
            "message": f"Path did not resolve on any configured system: {ws}",
            "workspace": ws,
            "checked_systems": checked,
        }

    for target in candidates:
        alias = str(target.get("id") or "remote")
        res = _invoke_target(tool, params, target, ws, explicit_prefix=True, allow_fallback=False)
        if res.get("ok") is True:
            checked.append({"machine": alias, "hostname": (res.get("execution_target") or {}).get("hostname"), "resolved": True})
            res["checked_systems"] = checked
            if isinstance(res.get("execution_target"), dict):
                res["execution_target"]["resolution"] = "cross-system-fallback"
            return res
        checked.append({
            "machine": alias,
            "resolved": False,
            "error": res.get("error"),
            "reason": str(res.get("message") or "path not resolved")[:240],
        })

    return {
        "ok": False,
        "error": "WORKSPACE_PATH_NOT_FOUND",
        "message": f"Path did not resolve on any configured system: {ws}",
        "workspace": ws,
        "checked_systems": checked,
    }


def maybe_invoke(tool: str, params: dict[str, Any], config_path: Path) -> dict[str, Any] | None:
    """Return None only for an unrecognized/local request.

    For a matched remote alias or remote-owned root, every transport failure
    returns a tagged error instead of ever attempting local execution.
    For an unqualified absolute path that does not exist locally, probes other
    configured systems instead of blocking.
    """
    if tool not in _TOOLS or not isinstance(params, dict):
        return None
    route_key = params.get("path" if tool in _REMOTE_INSPECT_TOOLS else "workspace")
    match = _route(route_key, config_path)
    if match is None:
        return _fallback_find_across_systems(tool, params, config_path)
    kind, target, target_workspace, explicit_prefix = match
    if kind == "unconfigured_remote":
        machine = str(target_workspace or "remote")
        return _error(
            "SSH_TARGET_UNAVAILABLE",
            f"Workspace '{params.get('workspace')}' is owned by remote machine '{machine}', which has no configured SSH target",
            machine,
        )
    return _invoke_target(tool, params, target, target_workspace, explicit_prefix)
