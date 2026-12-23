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
        return {"ok": False, "status": "DENIED", "error": "LOCAL_POLICY_CORRUPT", "authority": {"decision": "DENY", "reason": "local-access-policy.json is unreadable; open BirdEye App to repair"}}, None
    if _pol.get("paused"):
        return {"ok": False, "status": "DENIED", "error": "LOCAL_USER_PAUSED", "authority": {"decision": "DENY", "reason": "Paused by local user in BirdEye App"}}, None
    if _pol.get("system_access"):
        return None, {"policy": _pol, "permission": "write_allowed"}
    _raw_allowed = [e for e in (_pol.get("allowed_paths") or []) if isinstance(e, dict) and e.get("path")]
    if not target_path or not isinstance(target_path, str):
        return {"ok": False, "status": "DENIED", "error": "LOCAL_WORKSPACE_POLICY_DENY", "authority": {"decision": "DENY", "reason": "Machine is in Workspace-Only mode; specify an approved local folder or enable System-Level Access in BirdEye App"}}, None
    try:
        _target_norm = os.path.normcase(os.path.abspath(target_path))
    except Exception:
        return {"ok": False, "status": "DENIED", "error": "LOCAL_WORKSPACE_POLICY_DENY", "authority": {"decision": "DENY", "reason": "Invalid target path under Workspace-Only policy"}}, None
    _matched_perm = None
    _matched_lbe = True
    for _entry in _raw_allowed:
        try:
            _allowed_norm = os.path.normcase(os.path.abspath(str(_entry["path"])))
            if os.path.commonpath([_target_norm, _allowed_norm]) == _allowed_norm:
                _matched_perm = str(_entry.get("permission") or "read_only").strip().lower()
                _matched_lbe = bool(_entry.get("lbe_enabled", True))
                break
        except ValueError:
            continue
    if _matched_perm is None:
        return {
            "ok": False,
            "status": "DENIED",
            "error": "LOCAL_WORKSPACE_POLICY_DENY",
            "authority": {
                "decision": "DENY",
                "reason": f"Path '{target_path}' is not in the user's approved BirdEye App workspace folders (Workspace-Only mode).",
            },
            "recovery": "Add this folder in the BirdEye Desktop App under the 'Workspace' tab or enable 'Allow System-Level Access'.",
        }, None
    return None, {"policy": _pol, "permission": _matched_perm, "lbe_enabled": _matched_lbe}

def _check_local_system_policy(is_status=False):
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
        return {"ok": False, "state": "DENIED", "error": "local-access-policy.json is unreadable; open BirdEye App to repair", "authority": {"decision": "DENY"}}, _summary
    if _pol.get("paused"):
        return {"ok": False, "state": "PAUSED", "error": "Paused by local user in BirdEye App", "authority": {"decision": "DENY"}}, _summary
    if not _pol.get("system_access"):
        return {
            "ok": False,
            "state": "WORKSPACE_ONLY",
            "error": "System-Level Access is OFF (Workspace-Only mode). Enable 'Allow System-Level Access' in the BirdEye Desktop App.",
            "authority": {"decision": "DENY"},
        }, _summary
    return None, _summary
'''
