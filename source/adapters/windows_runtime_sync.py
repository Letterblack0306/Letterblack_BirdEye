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
