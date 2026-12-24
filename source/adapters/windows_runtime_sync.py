"""Shared single-source Windows runtime resolver for remote SSH execution.

Oracle owns the single canonical copy of BirdEyeDesktop and
Windows-Puppeteer-Command-Bridge under ``tools/windows-runtime/``.
Remote Windows hosts auto-sync the content-addressed bundle into a local
ephemeral cache (``%LOCALAPPDATA%\\BirdEye\\runtime-cache``) whenever the
Oracle SHA-256 stamp changes, so both MAIN and MINI reuse the exact same
tools with zero per-machine manual installation.
"""
from __future__ import annotations

REMOTE_RESOLVE_SNIPPET = r'''
def _ensure_smb_root(_root):
    if not _root or not str(_root).startswith("\\\\"):
        return
    try:
        os.listdir(_root)
        return
    except OSError:
        pass
    try:
        import ctypes
        from ctypes import wintypes
        from pathlib import PureWindowsPath
        _share = PureWindowsPath(_root).anchor.rstrip("\\")
        class _NETRESOURCE(ctypes.Structure):
            _fields_ = [
                ("dwScope", wintypes.DWORD), ("dwType", wintypes.DWORD),
                ("dwDisplayType", wintypes.DWORD), ("dwUsage", wintypes.DWORD),
                ("lpLocalName", wintypes.LPWSTR), ("lpRemoteName", wintypes.LPWSTR),
                ("lpComment", wintypes.LPWSTR), ("lpProvider", wintypes.LPWSTR),
            ]
        _cred_path = Path.home() / ".ssh" / "birdeye_smb_password.txt"
        if not _cred_path.is_file():
            return
        _cred = _cred_path.read_text(encoding="utf-8").splitlines()
        if len(_cred) < 2:
            return
        _res = _NETRESOURCE(0, 1, 0, 0, None, _share, None, None)
        _connect = ctypes.windll.mpr.WNetAddConnection2W
        _connect.argtypes = [ctypes.POINTER(_NETRESOURCE), wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        _connect.restype = wintypes.DWORD
        _connect(ctypes.byref(_res), _cred[1].strip(), _cred[0].strip(), 4)
    except Exception:
        pass

def _resolve_windows_runtime(_birdeye_root):
    import tarfile
    _ensure_smb_root(_birdeye_root)
    _cache_base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "BirdEye" / "runtime"
    if _birdeye_root:
        try:
            _src_dir = Path(_birdeye_root) / "tools" / "windows-runtime"
            _sha_file = _src_dir / "runtime-bundle.sha256"
            _tar_file = _src_dir / "runtime-bundle.tar"
            if _sha_file.is_file() and _tar_file.is_file():
                _expected = _sha_file.read_text(encoding="utf-8").strip()
                _stamp = _cache_base / "runtime-bundle.sha256"
                _current = _stamp.read_text(encoding="utf-8").strip() if _stamp.is_file() else ""
                _cached_exe = _cache_base / "BirdEyeDesktop" / "Desktop.exe"
                _cached_bridge = _cache_base / "Windows-Puppeteer-Command-Bridge" / "src" / "browser.mjs"
                if _expected and (_current != _expected or not _cached_exe.is_file() or not _cached_bridge.is_file()):
                    _cache_base.mkdir(parents=True, exist_ok=True)
                    with tarfile.open(_tar_file, "r") as _tf:
                        _base_resolved = _cache_base.resolve()
                        for _m in _tf.getmembers():
                            _dest = (_cache_base / _m.name).resolve()
                            if not str(_dest).startswith(str(_base_resolved)):
                                raise ValueError("Unsafe tar member path")
                            if _m.isdir():
                                _dest.mkdir(parents=True, exist_ok=True)
                            elif _m.isfile():
                                _dest.parent.mkdir(parents=True, exist_ok=True)
                                _src = _tf.extractfile(_m)
                                if _src is not None:
                                    with _src:
                                        _dest.write_bytes(_src.read())
                    _stamp.write_text(_expected + "\n", encoding="utf-8")
        except OSError:
            pass
    _exe_candidates = [
        os.environ.get("BIRDEYE_DESKTOP_EXE"),
        str(_cache_base / "BirdEyeDesktop" / "Desktop.exe"),
        str(Path(_birdeye_root) / "tools" / "windows-runtime" / "BirdEyeDesktop" / "Desktop.exe") if _birdeye_root else "",
        str(Path.home() / "BirdEyeDesktop" / "Desktop.exe"),
    ]
    _exe = None
    for _c in _exe_candidates:
        if not _c:
            continue
        try:
            if Path(_c).is_file():
                _exe = Path(_c)
                break
        except OSError:
            continue
    _bridge_candidates = [
        str(_cache_base / "Windows-Puppeteer-Command-Bridge"),
        str(Path(_birdeye_root) / "tools" / "windows-runtime" / "Windows-Puppeteer-Command-Bridge") if _birdeye_root else "",
    ]
    _bridge = None
    for _b in _bridge_candidates:
        if not _b:
            continue
        try:
            if (Path(_b) / "src" / "browser.mjs").is_file():
                _bridge = Path(_b)
                break
        except OSError:
            continue
    return _exe, _bridge
'''

REMOTE_LOCAL_POLICY_SNIPPET = r'''
def _load_or_create_machine_identity():
    import socket, uuid
    _base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "BirdEye"
    _idfile = _base / "machine-identity.json"
    _host = socket.gethostname()
    try:
        if _idfile.is_file():
            _d = json.loads(_idfile.read_text(encoding="utf-8-sig"))
            if isinstance(_d, dict) and isinstance(_d.get("machine_id"), str) and _d["machine_id"].strip():
                return _d["machine_id"].strip(), _host
    except Exception:
        pass
    _mid = f"machine-{uuid.uuid4().hex[:8]}"
    try:
        _base.mkdir(parents=True, exist_ok=True)
        _idfile.write_text(json.dumps({"machine_id": _mid, "hostname": _host}, indent=2), encoding="utf-8")
    except Exception:
        pass
    return _mid, _host

def _load_local_access_policy():
    _base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "BirdEye"
    _pfile = _base / "local-access-policy.json"
    if not _pfile.is_file():
        return None
    try:
        _data = json.loads(_pfile.read_text(encoding="utf-8-sig"))
        if isinstance(_data, dict):
            return _data
    except Exception:
        return {"paused": True, "system_access": False, "allowed_paths": [], "_corrupt": True}
    return None

def _check_local_workspace_policy(target_path):
    _pol = _load_local_access_policy()
    if _pol is None:
        return None, None
    if _pol.get("_corrupt"):
        _msg = "local-access-policy.json on this machine is unreadable; open the BirdEye App to repair it."
        return {
            "reason": _msg,
            "still_allowed": "workspace discovery and status checks",
            "next_action": {"tool": "birdeye_roots", "arguments": {}},
            "ok": False,
            "status": "DENIED",
            "error": "LOCAL_POLICY_CORRUPT",
            "message": _msg,
            "authority": {"decision": "DENY", "reason": _msg},
        }, None
    if _pol.get("paused"):
        _msg = "All remote agent actions on this machine are currently paused by the local user in the BirdEye App."
        return {
            "reason": _msg,
            "still_allowed": "status checks until the user resumes agents in the BirdEye App",
            "next_action": {"tool": "birdeye_status", "arguments": {}},
            "ok": False,
            "status": "DENIED",
            "error": "LOCAL_USER_PAUSED",
            "message": _msg,
            "authority": {"decision": "DENY", "reason": _msg},
        }, None
    if _pol.get("system_access"):
        return None, {"policy": _pol, "permission": "write_allowed"}
    _raw_allowed = [e for e in (_pol.get("allowed_paths") or []) if isinstance(e, dict) and e.get("path")]
    _approved_list = [str(e["path"]) for e in _raw_allowed]
    _approved_hint = ", ".join(_approved_list[:5]) if _approved_list else "none"
    if not target_path or not isinstance(target_path, str):
        _msg = f"This machine is in Workspace-Only mode; specify one of the user's approved workspace folders ({_approved_hint}) or ask the user to add the folder in the BirdEye App."
        return {
            "reason": _msg,
            "still_allowed": f"operations inside user-approved folders ({_approved_hint}), read-only discovery, and browser/desktop interaction under their own controls",
            "next_action": {"tool": "birdeye_roots", "arguments": {}},
            "ok": False,
            "status": "DENIED",
            "error": "LOCAL_WORKSPACE_POLICY_DENY",
            "message": _msg,
            "authority": {"decision": "DENY", "reason": _msg},
        }, None
    try:
        _target_norm = os.path.normcase(os.path.realpath(os.path.abspath(target_path)))
    except Exception:
        _msg = f"Target path '{target_path}' could not be resolved under Workspace-Only policy (approved folders: {_approved_hint})."
        return {
            "reason": _msg,
            "still_allowed": f"operations inside user-approved folders ({_approved_hint}), read-only discovery, and browser/desktop interaction under their own controls",
            "next_action": {"tool": "birdeye_roots", "arguments": {}},
            "ok": False,
            "status": "DENIED",
            "error": "LOCAL_WORKSPACE_POLICY_DENY",
            "message": _msg,
            "authority": {"decision": "DENY", "reason": _msg},
        }, None
    _matched_perm = None
    _matched_lbe = True
    for _entry in _raw_allowed:
        try:
            _allowed_norm = os.path.normcase(os.path.realpath(os.path.abspath(str(_entry["path"]))))
            if os.path.commonpath([_target_norm, _allowed_norm]) == _allowed_norm:
                _matched_perm = str(_entry.get("permission") or "read_only").strip().lower()
                _matched_lbe = bool(_entry.get("lbe_enabled", True))
                break
        except ValueError:
            continue
    if _matched_perm is None:
        _mid, _host = _load_or_create_machine_identity()
        _msg = (
            f"Machine {_mid} ({_host}): Path '{target_path}' is outside the user's approved BirdEye App workspace folders "
            f"(Workspace-Only mode; approved: {_approved_hint}). "
            "Investigate within existing permissions or ask the user to register this folder in the BirdEye App's Workspace tab."
        )
        _next = (
            {"tool": "workspace_identity", "arguments": {"workspace": _approved_list[0]}}
            if _approved_list
            else {"tool": "birdeye_roots", "arguments": {}}
        )
        return {
            "reason": _msg,
            "reason_detail": {
                "code": "WORKSPACE_NOT_APPROVED",
                "message": _msg,
                "machine_id": _mid,
                "hostname": _host,
                "requested_path": target_path,
                "policy": "WORKSPACE_ONLY",
                "scope": "LOCAL_WORKSPACE_POLICY",
            },
            "still_allowed": [
                "Discover filesystem locations and registered workspaces",
                f"Operate inside user-approved workspace folders ({_approved_hint})",
                "Use browser or desktop interaction under their own independent controls (Pause, Read-Only Desktop, Display Lock, CDP)",
                "Investigate governance rules and history via lbe or workspace_command_history",
            ],
            "next_action": _next,
            "ok": False,
            "status": "DENIED",
            "error": "LOCAL_WORKSPACE_POLICY_DENY",
            "message": _msg,
            "authority": {"decision": "DENY", "reason": _msg},
        }, None
    return None, {"policy": _pol, "permission": _matched_perm, "lbe_enabled": _matched_lbe}

def _check_local_system_policy(is_status=False):
    """Enforce machine-level pause/corrupt guards for desktop & browser interaction.

    Workspace-Only mode (system_access=False) scopes terminal/filesystem workspace
    operations to user-approved folders; it must NOT blanket-block browser,
    screen-capture, or UI interaction tools, which remain governed by their own
    session/display/read-only/CDP boundaries.
    """
    _pol = _load_local_access_policy()
    if _pol is None:
        return None, None
    _summary = {
        "system_access": bool(_pol.get("system_access")),
        "paused": bool(_pol.get("paused")),
        "allowed_paths_count": len(_pol.get("allowed_paths") or []),
    }
    if is_status:
        return None, _summary
    if _pol.get("_corrupt"):
        _msg = "local-access-policy.json is unreadable; open the BirdEye App to repair it."
        return {
            "reason": _msg,
            "still_allowed": ["Status checks"],
            "next_action": {"tool": "birdeye_status", "arguments": {}},
            "ok": False,
            "status": "DENIED",
            "state": "DENIED",
            "error": _msg,
            "authority": {"decision": "DENY", "reason": _msg},
        }, _summary
    if _pol.get("paused"):
        _msg = "All agent actions on this machine are paused by the local user in the BirdEye App."
        return {
            "reason": _msg,
            "still_allowed": ["Status checks until the user resumes agents in the BirdEye App"],
            "next_action": {"tool": "birdeye_status", "arguments": {}},
            "ok": False,
            "status": "DENIED",
            "state": "PAUSED",
            "error": _msg,
            "authority": {"decision": "DENY", "reason": _msg},
        }, _summary
    return None, _summary
'''
