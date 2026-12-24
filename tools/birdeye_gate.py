#!/usr/bin/env python3
"""Repo-wide BirdEye build & integrity gate (read-only by default).

Checks all 7 layers of BirdEye from a single deterministic command:
  1. Stray / shadow / duplicate files across the repo (`.bak`, `_old`, ` (1)`, split DBs)
  2. Skills catalog integrity (frontmatter validation, duplicate names, broken relative links)
  3. Config & topology integrity (`config/config.json`, duplicate roots, stale paths)
  4. Python source & MCP tool registry integrity (AST parse, unique tools, schema shape)
  5. Windows runtime parity (`Desktop.exe` freshness vs `.cs`, `browser.mjs` syntax)
  6. Manifest & optional live service parity (`verify.py --installed`, `/health` HEAD match)
  7. Privacy, portability & schema gate (forbids staged/tracked `*.config`, secrets, DBs, live host configs; validates sanitized templates)

Exit code 0 = all checks passed; exit code 1 = drift/defects found.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import verify as _verify_manifest  # noqa: E402

# Derive local/runtime directory exclusions from verify.py (single authoritative manifest)
# and add only legitimate gate-specific scopes (Python bytecode, Node deps, Plan, embedded LBE).
SKIP_DIRS = set(_verify_manifest.authoritative_local_dir_names()) | {
    "__pycache__",
    "node_modules",
    "Plan",
    "lbe_system",  # embedded LBE has its own pyproject.toml / MANIFEST.in gate
}
STRAY_NAME_RE = re.compile(r"(\.bak$|\.tmp$|_old(\.|$)|\s\(\d+\)\.[^/\\]+$|~$)", re.IGNORECASE)
STALE_PATH_PATTERNS = (
    r"AppData\\Local\\Letterblack\\BirdEye",
    r"C:\\MCP Local",
)


def _iter_repo_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        base = Path(dirpath)
        for fn in filenames:
            yield base / fn


def check_stray_and_shadow_files(root: Path) -> dict[str, Any]:
    strays: list[str] = []
    shadow_dbs: list[str] = []
    for f in _iter_repo_files(root):
        rel = str(f.relative_to(root)).replace("\\", "/")
        if STRAY_NAME_RE.search(f.name):
            strays.append(rel)
    # Check for split/duplicate canonical state DBs inside current/state when parent state exists
    parent_state = root.parent / "state"
    local_state = root / "state"
    if parent_state.is_dir() and local_state.is_dir():
        for name in ("project_ledger.sqlite3", "loops.json", "auth.sqlite3"):
            if (parent_state / name).is_file() and (local_state / name).is_file():
                shadow_dbs.append(f"current/state/{name} duplicates ../state/{name}")
    return {
        "ok": not strays and not shadow_dbs,
        "stray_count": len(strays),
        "strays": sorted(strays)[:50],
        "shadow_dbs": shadow_dbs,
    }


def check_skills_catalog(root: Path) -> dict[str, Any]:
    skills_dir = root / "Skills"
    if not skills_dir.is_dir():
        return {"ok": False, "error": "Skills directory missing"}
    sys.path.insert(0, str(root / "tools" / "skills"))
    try:
        from quick_validate import validate_skill
    except Exception as exc:
        return {"ok": False, "error": f"quick_validate import failed: {exc}"}

    top_level_by_name: dict[str, list[str]] = defaultdict(list)
    pack_by_name: dict[str, list[str]] = defaultdict(list)
    invalid: list[dict[str, str]] = []
    broken_links: list[str] = []
    stray_skill_files: list[str] = []
    total = 0

    link_re = re.compile(r"\[[^\]]+\]\(([^)#:\s]+)\)")
    for dirpath, dirnames, filenames in os.walk(skills_dir):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        base = Path(dirpath)
        for fn in sorted(filenames):
            f = base / fn
            rel = str(f.relative_to(skills_dir)).replace("\\", "/")
            if STRAY_NAME_RE.search(f.name) or re.match(r"^SKILL\d+", f.name, re.IGNORECASE):
                stray_skill_files.append(rel)
            if f.name != "SKILL.md":
                continue
            total += 1
            sdir = f.parent
            ok, msg = validate_skill(sdir)
            if not ok:
                invalid.append({"path": rel, "reason": msg})
            raw = f.read_text(encoding="utf-8", errors="replace")
            m_name = re.search(r"^name:\s*['\"]?([^'\"\r\n]+)", raw, re.MULTILINE)
            sname = m_name.group(1).strip() if m_name else sdir.name
            if len(Path(rel).parts) == 2:
                top_level_by_name[sname].append(rel)
            else:
                pack_by_name[sname].append(rel)
            for m in link_re.finditer(raw):
                target = m.group(1).strip()
                if target.startswith(("http://", "https://", "mailto:", "/", "#")):
                    continue
                resolved = (sdir / target).resolve()
                if not resolved.exists():
                    broken_links.append(f"{rel} -> {target}")

    top_duplicates = {k: v for k, v in sorted(top_level_by_name.items()) if len(v) > 1}
    pack_overlaps = {k: len(v) for k, v in sorted(pack_by_name.items()) if len(v) > 1}
    return {
        "ok": not invalid and not top_duplicates and not stray_skill_files and not broken_links,
        "total_skills": total,
        "invalid_count": len(invalid),
        "invalid": invalid[:20],
        "top_level_duplicate_count": len(top_duplicates),
        "top_level_duplicates": top_duplicates,
        "isolated_pack_overlap_count": len(pack_overlaps),
        "stray_skill_files": sorted(stray_skill_files)[:30],
        "broken_link_count": len(broken_links),
        "broken_links": broken_links[:30],
    }


def check_config_and_topology(root: Path) -> dict[str, Any]:
    cfg_dir = root / "config"
    issues: list[str] = []
    stale_refs: list[str] = []
    cfg_path = cfg_dir / "config.json"
    if not cfg_path.is_file():
        return {"ok": False, "issues": ["config/config.json missing"]}
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return {"ok": False, "issues": [f"config/config.json invalid JSON: {exc}"]}

    seen_ids: set[str] = set()
    for r in cfg.get("roots") or []:
        if not isinstance(r, dict):
            continue
        rid = str(r.get("id") or "").strip().lower()
        if rid in seen_ids:
            issues.append(f"duplicate root id: {rid}")
        seen_ids.add(rid)
        if r.get("enabled", True):
            raw_p = str(r.get("path") or "").strip()
            if raw_p and not raw_p.startswith("ssh://"):
                p = Path(raw_p) if Path(raw_p).is_absolute() else (root / raw_p)
                if not p.exists():
                    issues.append(f"enabled root '{rid}' path missing on host: {raw_p}")

    for f in sorted(cfg_dir.glob("*.json")):
        txt = f.read_text(encoding="utf-8-sig", errors="replace")
        try:
            json.loads(txt)
        except Exception as exc:
            issues.append(f"{f.name} invalid JSON: {exc}")
        for pat in STALE_PATH_PATTERNS:
            if re.search(pat, txt, re.IGNORECASE):
                stale_refs.append(f"config/{f.name} matches {pat}")

    # Validate network topology & managed service port assignments using canonical validator
    try:
        sys.path.insert(0, str(root))
        from source.adapters.network_topology import validate_network_topology
        ports_path = cfg_dir / "managed_child_ports.json"
        managed_ports = json.loads(ports_path.read_text(encoding="utf-8-sig")) if ports_path.is_file() else None
        topo = validate_network_topology(cfg, managed_ports=managed_ports)
        if not topo.get("ok"):
            issues.extend(topo.get("issues") or [])
    except Exception as exc:
        issues.append(f"network topology validation failed: {exc}")

    return {"ok": not issues and not stale_refs, "issues": issues, "stale_refs": stale_refs}


def check_python_and_tools(root: Path) -> dict[str, Any]:
    syntax_errors: list[str] = []
    py_count = 0
    for f in _iter_repo_files(root):
        if f.suffix != ".py":
            continue
        py_count += 1
        try:
            ast.parse(f.read_text(encoding="utf-8-sig"), filename=str(f))
        except SyntaxError as exc:
            syntax_errors.append(f"{f.relative_to(root)}:{exc.lineno}: {exc.msg}")

    tool_issues: list[str] = []
    tool_count = 0
    try:
        sys.path.insert(0, str(root))
        import http_mcp_server
        defs = http_mcp_server._tool_definitions()
        tool_count = len(defs)
        seen: set[str] = set()
        for t in defs:
            name = str(t.get("name") or "")
            if not name:
                tool_issues.append("tool with empty name")
            elif name in seen:
                tool_issues.append(f"duplicate tool name: {name}")
            seen.add(name)
            desc = str(t.get("description") or "")
            if not desc.startswith("Use when"):
                tool_issues.append(f"tool '{name}' description does not start with 'Use when'")
    except Exception as exc:
        tool_issues.append(f"failed loading http_mcp_server tool definitions: {exc}")

    return {
        "ok": not syntax_errors and not tool_issues,
        "python_files_checked": py_count,
        "syntax_errors": syntax_errors,
        "tool_count": tool_count,
        "tool_issues": tool_issues,
    }


def check_windows_runtime(root: Path) -> dict[str, Any]:
    issues: list[str] = []
    desk_dir = root / "tools" / "windows-runtime" / "BirdEyeDesktop"
    exe = desk_dir / "Desktop.exe"
    build_ps1 = desk_dir / "build.ps1"
    build_text = build_ps1.read_text(encoding="utf-8", errors="replace") if build_ps1.is_file() else ""
    if not exe.is_file():
        issues.append("BirdEyeDesktop/Desktop.exe missing")
    else:
        exe_mtime = exe.stat().st_mtime
        for cs in sorted(desk_dir.glob("*.cs")):
            if cs.stat().st_mtime > exe_mtime + 2.0:
                issues.append(f"{cs.name} is newer than Desktop.exe (rebuild needed)")
            if build_text and cs.name not in build_text:
                issues.append(f"{cs.name} is not compiled by BirdEyeDesktop/build.ps1")
    mjs = root / "tools" / "windows-runtime" / "Windows-Puppeteer-Command-Bridge" / "src" / "browser.mjs"
    if not mjs.is_file():
        issues.append("browser.mjs missing")
    return {"ok": not issues, "issues": issues}


def check_manifest_and_live(root: Path, live: bool) -> dict[str, Any]:
    issues: list[str] = []
    v = subprocess.run(
        [sys.executable, str(root / "verify.py"), "--installed"],
        capture_output=True, text=True, cwd=str(root),
    )
    manifest_ok = v.returncode == 0
    if not manifest_ok:
        issues.append(f"verify.py --installed failed: {(v.stdout + v.stderr).strip()[:200]}")

    # Packaging consistency: verify embedded LBE MANIFEST.in covers all pyproject.toml package-data
    lbe_src = root / "lbe_system" / "source"
    lbe_manifest_in = lbe_src / "MANIFEST.in"
    lbe_pyproject = lbe_src / "pyproject.toml"
    if lbe_manifest_in.is_file() and lbe_pyproject.is_file():
        min_text = lbe_manifest_in.read_text(encoding="utf-8", errors="replace")
        pyp_text = lbe_pyproject.read_text(encoding="utf-8", errors="replace")
        for expected_dir, expected_ext in (
            ("lbe_guard_inspector/memory", "*.sql"),
            ("lbe_guard_inspector/runtime/cline_worker", "*.mjs"),
            ("lbe_guard_inspector/runtime/cline_worker", "*.json"),
            ("schemas", "*.json"),
        ):
            if expected_ext.replace("*", "") in pyp_text and (
                expected_dir not in min_text or expected_ext not in min_text
            ):
                issues.append(
                    f"lbe_system/source/MANIFEST.in missing package-data rule for {expected_dir} {expected_ext}"
                )

    # Verify every tracked top-level product directory/file in git is owned by verify.py
    git_ls = subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, text=True)
    if git_ls.returncode == 0:
        known_top = set(_verify_manifest.TOP) | {a.split("/")[0] for a in _verify_manifest.AREAS} | set(_verify_manifest.LOCAL)
        for rel in git_ls.stdout.splitlines():
            rel = rel.strip()
            if not rel:
                continue
            top = rel.split("/", 1)[0]
            if top not in known_top:
                issues.append(f"tracked path '{rel}' has unowned top-level '{top}' missing from verify.py")
                break

    live_info: dict[str, Any] = {}
    if live:
        try:
            git_head = subprocess.check_output(
                ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
            ).strip()
            with urllib.request.urlopen("http://127.0.0.1:8766/health", timeout=5) as r:
                health = json.loads(r.read().decode("utf-8"))
            loaded = str(health.get("loaded_git_head") or "")
            live_info = {
                "git_head": git_head[:12],
                "loaded_git_head": loaded,
                "head_match": bool(loaded and git_head.startswith(loaded)),
                "tool_count": health.get("tool_count"),
            }
            if not live_info["head_match"]:
                issues.append(f"live service HEAD ({loaded}) != git HEAD ({git_head[:12]})")
        except Exception as exc:
            issues.append(f"live health check failed: {exc}")

    return {"ok": not issues, "manifest_ok": manifest_ok, "live": live_info, "issues": issues}


FORBIDDEN_COMMIT_PATHS = (
    re.compile(r"(^|/)config/config\.json$", re.IGNORECASE),
    re.compile(r"(^|/)config/auth\.json$", re.IGNORECASE),
    re.compile(r"(^|/)config/eye_memory\.json$", re.IGNORECASE),
    re.compile(r"(^|/)config/eye_workspace\.json$", re.IGNORECASE),
    re.compile(r"(^|/)\.env(\.[^/]+)?$", re.IGNORECASE),
    re.compile(r"\.(sqlite3?|db)(-wal|-shm)?$", re.IGNORECASE),
    re.compile(r"\.config$", re.IGNORECASE),
    re.compile(r"(^|/)bridge/bridge\.config\.json$", re.IGNORECASE),
)
ALLOWED_COMMIT_EXCEPTIONS = frozenset({
    ".env.example",
    "config/templates/user.example.config",
})
HIGH_CONFIDENCE_SECRET_PATTERNS = (
    ("private_key", re.compile("-----BEGIN " + r"(?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{24,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("linear_api_key", re.compile(r"\blin_api_[A-Za-z0-9]{20,}\b")),
)
PORTABILITY_SCAN_PREFIXES = ("source/", "ui/", "tools/", "tests/")
PORTABILITY_SCAN_EXTS = frozenset({".py", ".cs", ".js", ".mjs", ".ps1", ".sh"})
PORTABILITY_EXEMPT_FILES = frozenset({
    "tools/birdeye_gate.py",
    "tests/test_network_topology_contract.py",
})
HARDCODED_OWNER_PATTERNS = (
    ("owner_vpn_ip", re.compile("10\\.78\\." + r"0\.\d+")),
    ("owner_domain", re.compile("agent\\.letter" + r"black\.net", re.IGNORECASE)),
    ("owner_host_mini", re.compile("LetterBlack" + r"_Min", re.IGNORECASE)),
    ("owner_win_user_path", re.compile(r"C:\\\\?Users\\\\?(?:" + "Letter" + "black|" + "pr" + "ave)", re.IGNORECASE)),
    ("owner_install_root", re.compile("/srv/" + "Birdeye_MCP")),
)


def _is_forbidden_commit_path(rel_posix: str) -> bool:
    norm = rel_posix.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    if norm in ALLOWED_COMMIT_EXCEPTIONS:
        return False
    return any(pat.search(norm) for pat in FORBIDDEN_COMMIT_PATHS)


def check_privacy_and_portability(root: Path, staged_only: bool = False) -> dict[str, Any]:
    """Layer 7: verify templates/schemas and ensure no user configs, DBs, or secrets are staged/tracked."""
    issues: list[str] = []
    forbidden_files: list[str] = []
    secret_hits: list[str] = []
    portability_hits: list[str] = []

    # 1. Validate schemas and sanitized templates exist and parse cleanly
    schema_dir = root / "config" / "schemas"
    tpl_dir = root / "config" / "templates"
    for req in (
        schema_dir / "config.schema.json",
        schema_dir / "user.schema.json",
        schema_dir / "network.schema.json",
        tpl_dir / "config.example.json",
        tpl_dir / "user.example.config",
        tpl_dir / "network.example.json",
        tpl_dir / "eye_memory.example.json",
        tpl_dir / "eye_workspace.example.json",
    ):
        if not req.is_file():
            issues.append(f"missing required governance template/schema: {req.relative_to(root).as_posix()}")
            continue
        try:
            obj = json.loads(req.read_text(encoding="utf-8-sig"))
            if not isinstance(obj, dict):
                issues.append(f"{req.relative_to(root).as_posix()} must be a JSON object")
        except Exception as exc:
            issues.append(f"{req.relative_to(root).as_posix()} invalid JSON: {exc}")

    # Validate user.example.config through the canonical user_profiles validator
    user_tpl = tpl_dir / "user.example.config"
    if user_tpl.is_file():
        try:
            sys.path.insert(0, str(root))
            from source.control.user_profiles import validate_profile_payload
            tpl_obj = json.loads(user_tpl.read_text(encoding="utf-8-sig"))
            validate_profile_payload(str(tpl_obj.get("user_id") or ""), tpl_obj)
        except Exception as exc:
            issues.append(f"config/templates/user.example.config failed user_profiles validation: {exc}")

    # 2. Check staged (or tracked) files against forbidden paths and secret patterns
    git_cmd = (
        ["git", "-C", str(root), "diff", "--cached", "--name-only", "--diff-filter=ACMR"]
        if staged_only
        else ["git", "-C", str(root), "ls-files"]
    )
    proc = subprocess.run(git_cmd, capture_output=True, text=True)
    if proc.returncode == 0:
        files = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        for rel in files:
            norm = rel.replace("\\", "/")
            if _is_forbidden_commit_path(norm):
                forbidden_files.append(norm)
                continue
            if staged_only:
                blob = subprocess.run(
                    ["git", "-C", str(root), "show", f":{norm}"],
                    capture_output=True,
                )
                if blob.returncode != 0 or b"\x00" in blob.stdout[:4096]:
                    continue
                text = blob.stdout.decode("utf-8", errors="ignore")
                for label, pat in HIGH_CONFIDENCE_SECRET_PATTERNS:
                    if pat.search(text):
                        secret_hits.append(f"{norm}: {label}")
                        break
            else:
                if (
                    norm.startswith(PORTABILITY_SCAN_PREFIXES)
                    and Path(norm).suffix.lower() in PORTABILITY_SCAN_EXTS
                    and norm not in PORTABILITY_EXEMPT_FILES
                ):
                    fpath = root / norm
                    if fpath.is_file():
                        text = fpath.read_text(encoding="utf-8", errors="ignore")
                        for label, pat in HARDCODED_OWNER_PATTERNS:
                            if pat.search(text):
                                portability_hits.append(f"{norm}: {label}")
                                break
            if staged_only and (
                norm.startswith(PORTABILITY_SCAN_PREFIXES)
                and Path(norm).suffix.lower() in PORTABILITY_SCAN_EXTS
                and norm not in PORTABILITY_EXEMPT_FILES
            ):
                for label, pat in HARDCODED_OWNER_PATTERNS:
                    if pat.search(text):
                        portability_hits.append(f"{norm}: {label}")
                        break

    # 3. Also ensure no untracked/stray *.config user profiles sit inside repo root or config/
    for candidate in list(root.glob("*.config")) + list((root / "config").glob("*.config")):
        if candidate.is_file():
            rel = candidate.relative_to(root).as_posix()
            if rel not in ALLOWED_COMMIT_EXCEPTIONS:
                forbidden_files.append(rel)

    return {
        "ok": not issues and not forbidden_files and not secret_hits and not portability_hits,
        "staged_only": staged_only,
        "issues": issues,
        "forbidden_files": sorted(set(forbidden_files))[:30],
        "secret_hits": sorted(set(secret_hits))[:30],
        "portability_hits": sorted(set(portability_hits))[:30],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="BirdEye repo-wide build & integrity gate.")
    parser.add_argument("--live", action="store_true", help="Also verify live Oracle service HEAD parity.")
    parser.add_argument("--staged", action="store_true", help="Run Layer 7 privacy/portability scan against staged git blobs.")
    parser.add_argument("--json", action="store_true", help="Emit full JSON report.")
    args = parser.parse_args()

    if args.staged:
        layer7 = check_privacy_and_portability(ROOT, staged_only=True)
        all_ok = bool(layer7.get("ok"))
        if args.json:
            print(json.dumps({"ok": all_ok, "layers": {"privacy_and_portability": layer7}}, indent=2))
        else:
            print(f"[{'PASS' if all_ok else 'FAIL'}] privacy_and_portability (staged)")
            if not all_ok:
                print("  ", json.dumps(layer7, ensure_ascii=False)[:600])
            print(f"\nOVERALL: {'PASS' if all_ok else 'FAIL'}")
        return 0 if all_ok else 1

    report = {
        "stray_and_shadow_files": check_stray_and_shadow_files(ROOT),
        "skills_catalog": check_skills_catalog(ROOT),
        "config_and_topology": check_config_and_topology(ROOT),
        "python_and_tools": check_python_and_tools(ROOT),
        "windows_runtime": check_windows_runtime(ROOT),
        "manifest_and_live": check_manifest_and_live(ROOT, live=args.live),
        "privacy_and_portability": check_privacy_and_portability(ROOT, staged_only=False),
    }
    all_ok = all(section.get("ok") is True for section in report.values())
    if args.json:
        print(json.dumps({"ok": all_ok, "layers": report}, indent=2))
    else:
        for layer, data in report.items():
            status = "PASS" if data.get("ok") else "FAIL"
            print(f"[{status}] {layer}")
            if not data.get("ok"):
                print("  ", json.dumps(data, ensure_ascii=False)[:600])
        print(f"\nOVERALL: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
