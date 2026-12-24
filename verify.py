"""Build and check the BirdEye workspace or installed-file manifest. Standard library only."""
import argparse
import ast
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORKSPACE = "WORKSPACE_MANIFEST.json"
INSTALLED = "INSTALLATION_MANIFEST.json"
LAUNCH = "python -m http_mcp_server"
AREAS = {
    "source": "BirdEye implementation",
    "source/core": "Ledger and workflow",
    "source/mcp": "MCP dispatch and loops",
    "source/control": "Control Center API and application gateway",
    "source/workspace": "Workspace identity, authorization and execution",
    "source/evidence": "Evidence, evaluation and activity monitoring",
    "source/indexing": "EYES, projections, watchers and migration",
    "source/adapters": "Machine, browser, desktop, provider and transport adapters",
    "ui": "Control Center web assets",
    "config": "Host-owned configuration",
    "config/schemas": "Configuration schemas",
    "config/templates": "Sanitized configuration templates",
    "lbe_system": "Embedded BirdEye governance",
    "bridge": "Machine bridge",
    "browser_relay": "Browser extension and relay",
    "Skills": "Shared agent skills",
    "Plan": "Historical planning references",
    "docs": "Operating documentation",
    "tools": "Maintenance and smoke checks",
    "tests": "BirdEye regressions",
    ".github": "CI workflows",
    ".vscode": "MAIN developer launch settings",
}
TOP = {
    "agent.py", "http_mcp_server.py", "verify.py", "README.md", "AGENTS.md",
    ".gitignore", ".gitattributes", ".env.example", "pytest.ini",
}
CONFIG = {
    "config.json", "eye_workspace.json", "eye_memory.json", "eye_skills.json",
    "governance.json", "managed_child_ports.json", "auth.json",
}
LOCAL = {
    "state", "user_data", "eye_Databa", "systems", ".venv", ".pytest_cache", ".git", ".skills",
    "archive", "authority", "lbe_system/source/state",
    "lbe_system/source/lbe_guard_inspector.egg-info", "lbe_system/source/build",
    "lbe_system/source/lbe_guard_inspector/runtime/cline_worker/node_modules",
    "tools/windows-runtime/Windows-Puppeteer-Command-Bridge/node_modules",
    "tools/windows-runtime/runtime-bundle.tar",
    "tools/windows-runtime/runtime-bundle.sha256",
    "lbe_system/source/Design_User/Letterblack LBE \u2014 Terminal Interface.zip",
    "lbe_system/source/Design_User/Letterblack LBE \u2014 Terminal Interface (1).zip",
    "bridge/bridge.config.json", "browser_relay/state.json", ".env",
}
UNMANAGED_SIBLING_DIRS = {
    ".previous-dfbbcb6",
    "chat_&_Session",
    "corrupt-ledger-backup-20261217",
    "Skills",
    "Temp",
}
# Reconcile top-level README.md with current/README.md before removing it.
UNMANAGED_SIBLING_FILES = {
    "README.md",
}


def authoritative_local_dir_names() -> frozenset[str]:
    """Return top-level local/runtime directory names excluded from product manifests."""
    return frozenset(item for item in LOCAL if "/" not in item and not item.startswith(".env"))


def _sha256_file(path: Path, chunk_size: int = 65536) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dependencies(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(item.name for item in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module)
    return sorted(names)


def inventory(root: Path, installed: bool) -> dict:
    entries = {}
    prefix = "current/" if installed else ""
    if installed:
        for p in sorted(root.parent.iterdir()):
            if p.name in {"current", "state", ".venv", "config", INSTALLED}:
                continue
            if p.is_symlink():
                raise ValueError(f"Unexpected link in installation root: {p.name}")
            if p.is_dir() and p.name in UNMANAGED_SIBLING_DIRS:
                print(f"Unmanaged sibling directory excluded: {p.name!r}", file=sys.stderr)
                continue
            if p.is_file() and p.name in UNMANAGED_SIBLING_FILES:
                print(f"Unmanaged sibling file excluded: {p.name!r}", file=sys.stderr)
                continue
            raise ValueError(f"Unassigned installation path: {p.name}")
        for name in ("state", ".venv", "current"):
            if not (root.parent / name).is_dir():
                raise ValueError(f"Missing installation directory: {name}")

    def walk(directory: Path) -> None:
        for p in sorted(directory.iterdir()):
            rel = p.relative_to(root).as_posix()
            if rel in LOCAL or p.name == "__pycache__" or p.suffix == ".pyc":
                continue
            if not installed and rel == WORKSPACE:
                continue
            if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
                raise ValueError(f"Unexpected link: {rel}")
            parts = rel.split("/")
            if len(parts) == 1 and rel not in (AREAS if p.is_dir() else TOP):
                raise ValueError(f"Unassigned root path: {rel}")
            if parts[0] == "source" and len(parts) > 1 and "/".join(parts[:2]) not in AREAS:
                raise ValueError(f"Unassigned source component: {rel}")
            if installed and parts[0] == ".vscode":
                raise ValueError("Editor settings belong on MAIN")
            area = next(
                (a for a in sorted(AREAS, key=len, reverse=True) if rel == a or rel.startswith(a + "/")),
                "root",
            )
            entry = {"type": "directory" if p.is_dir() else "file", "owner": area}
            entries[prefix + rel] = entry
            if p.is_dir():
                walk(p)
            elif not p.is_file():
                raise ValueError(f"Not a regular file: {rel}")
            elif area == "config":
                if p.name not in CONFIG or not isinstance(json.loads(p.read_text(encoding="utf-8-sig")), dict):
                    raise ValueError(f"Invalid host configuration: {rel}")
                entry["verification"] = "local JSON object"
            else:
                entry["sha256"] = _sha256_file(p)
                if p.suffix == ".py" and (parts[0] == "source" or area == "root"):
                    entry["imports"] = dependencies(p)

    walk(root)
    for rel in TOP | {a for a in AREAS if not a.startswith(".")} | {"config/" + n for n in CONFIG - {"auth.json"}}:
        if prefix + rel not in entries:
            raise ValueError(f"Missing required path: {rel}")
    shared = {
        k[len(prefix):]: v["sha256"]
        for k, v in entries.items()
        if "sha256" in v and not k[len(prefix):].startswith(".vscode/")
    }
    digest = hashlib.sha256(json.dumps(shared, sort_keys=True).encode()).hexdigest()
    local_only = sorted(prefix + n for n in LOCAL) + (
        [".venv", "state", *sorted(UNMANAGED_SIBLING_DIRS - {"chat_&_Session"})] if installed else []
    )
    return {
        "source_sha256": digest,
        "version": 1,
        "product": "BirdEye V1.2",
        "profile": "installation" if installed else "workspace",
        "entrypoint": LAUNCH,
        "working_directory": "current" if installed else ".",
        "purpose_by_owner": {
            "root": "Launch, verify and orient",
            **{k: v for k, v in AREAS.items() if not installed or k != ".vscode"},
        },
        "local_only": local_only,
        "entries": entries,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="record an intentional layout or source change")
    parser.add_argument("--installed", action="store_true", help="verify the installed current/ tree")
    args = parser.parse_args()
    installed = args.installed or (ROOT.name == "current" and (ROOT.parent / INSTALLED).is_file())
    target = ROOT.parent / INSTALLED if installed else ROOT / WORKSPACE
    actual = inventory(ROOT, installed)
    if args.refresh:
        temp = target.with_suffix(".json.tmp")
        with temp.open("w", encoding="utf-8", newline="\n") as out:
            json.dump(actual, out, indent=2, ensure_ascii=False, sort_keys=True)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, target)
    saved = json.loads(target.read_text(encoding="utf-8"))
    if saved != actual:
        a, b = saved.get("entries", {}), actual["entries"]
        for key in sorted(set(a) | set(b)):
            if a.get(key) != b.get(key):
                print("missing" if key not in b else "unexpected" if key not in a else "changed", key)
        raise ValueError("Manifest drift. Review changes before refreshing.")
    print("Shared source SHA-256:", actual["source_sha256"])
    files = sum(e["type"] == "file" for e in actual["entries"].values())
    print(f"{target.name} OK: {files} files, {len(actual['entries']) - files} directories")


if __name__ == "__main__":
    try:
        main()
    except (OSError, SyntaxError, ValueError) as exc:
        sys.exit(str(exc))