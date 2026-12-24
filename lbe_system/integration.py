from __future__ import annotations

from contextlib import closing
import json
import sqlite3
import sys
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote


BIRDEYE_ROOT = Path(__file__).absolute().parents[1]
LBE_SOURCE_DIR = Path(__file__).absolute().parent / "source"
LBE_MANIFEST_PATH = Path(__file__).absolute().parent / "source-manifest.json"
LBE_MEMORY_ARCHIVE = BIRDEYE_ROOT / "state" / "lbe" / "source-workspace.db"

if str(BIRDEYE_ROOT) not in sys.path:
    sys.path.insert(0, str(BIRDEYE_ROOT))

from agent import (  # noqa: E402
    Context,
    GovernanceError,
    KnowledgeRoot,
    inspect_file,
    safe_root_name,
    search_workspace,
)


def _memory_statuses() -> frozenset[str]:
    """Use LBE's own validation-status vocabulary instead of a local copy."""
    _ensure_lbe_import_path()
    from lbe_guard_inspector.memory.models import ValidationStatus  # type: ignore[reportMissingImports]

    return frozenset(status.value for status in ValidationStatus)


def _ensure_lbe_import_path() -> None:
    if not LBE_SOURCE_DIR.is_dir():
        raise FileNotFoundError(f"LBE source package is missing: {LBE_SOURCE_DIR}")
    resolved_source = LBE_SOURCE_DIR.resolve()
    existing = sys.modules.get("lbe_guard_inspector")
    if existing is not None:
        existing_file = getattr(existing, "__file__", None)
        if not existing_file or not Path(existing_file).resolve().is_relative_to(resolved_source):
            raise GovernanceError("A different LBE installation is already loaded")
        return
    source_path = str(resolved_source)
    if not any(Path(entry).resolve() == resolved_source for entry in sys.path if entry):
        sys.path.insert(0, source_path)
    import lbe_guard_inspector
    loaded_file = getattr(lbe_guard_inspector, "__file__", None)
    if not loaded_file or not Path(loaded_file).resolve().is_relative_to(resolved_source):
        raise GovernanceError("A different LBE installation is already loaded")


def _load_manifest() -> dict[str, Any]:
    try:
        value = json.loads(LBE_MANIFEST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GovernanceError(f"LBE source manifest is unavailable: {exc}") from exc
    if not isinstance(value, dict):
        raise GovernanceError("LBE source manifest must contain a JSON object")
    return value


def _load_lbe_components() -> dict[str, Any]:
    _ensure_lbe_import_path()
    try:
        from lbe_guard_inspector.evidence_service import EvidenceService  # type: ignore[reportMissingImports]
        from lbe_guard_inspector.guard_catalog import evidence_contract_for_guard, select_guard_catalog  # type: ignore[reportMissingImports]
        from lbe_guard_inspector.guard_runner import GuardRunner  # type: ignore[reportMissingImports]
        from lbe_guard_inspector.project_profiler import ProjectProfiler  # type: ignore[reportMissingImports]
    except ImportError as exc:
        raise GovernanceError(f"LBE runtime package could not be loaded: {exc}") from exc
    return {
        "EvidenceService": EvidenceService,
        "GuardRunner": GuardRunner,
        "ProjectProfiler": ProjectProfiler,
        "evidence_contract_for_guard": evidence_contract_for_guard,
        "select_guard_catalog": select_guard_catalog,
    }


def _load_context() -> Context:
    return Context.load()


def _workspace_root(workspace: str) -> tuple[Context, KnowledgeRoot]:
    if not isinstance(workspace, str) or not workspace.strip():
        raise GovernanceError("workspace must be a registered BirdEye root ID")
    ctx = _load_context()
    from source.workspace.workspace_identity import _workspace_root as resolve_identity, _remote_ssh_uri
    root_id = safe_root_name(workspace)
    configured = next((item for item in ctx.roots if item.name == root_id), None)
    if configured is not None and (not configured.enabled or configured.root_class != "workspace"):
        raise GovernanceError(f"LBE inspection requires a workspace root (enabled): {root_id}")
    try:
        resolved = resolve_identity(ctx, workspace)
    except GovernanceError as exc:
        raise GovernanceError(f"BirdEye workspace root is not configured or invalid: {workspace}: {exc}") from exc
    if _remote_ssh_uri(resolved.path):
        raise GovernanceError(f"Remote workspace requires machine-qualified routing: {workspace}")
    if isinstance(resolved, KnowledgeRoot):
        root = resolved
    else:
        root = KnowledgeRoot(safe_root_name(resolved.name), resolved.path, "workspace")
        ctx = Context(config=ctx.config, governance=ctx.governance, roots=(*ctx.roots, root))
    return ctx, root


def _read_profile_signal(ctx: Context, root: KnowledgeRoot, path: Path) -> bytes:
    relative = path.resolve().relative_to(root.path.resolve()).as_posix()
    inspected = inspect_file(ctx, f"{root.name}/{relative}")
    content = inspected.get("content")
    if not isinstance(content, str):
        raise GovernanceError(f"LBE profile signal could not be read: {root.name}/{relative}")
    return content.encode("utf-8")


def _profile_workspace(
    ctx: Context, root: KnowledgeRoot
) -> tuple[dict[str, Any], dict[str, Any]]:
    components = _load_lbe_components()
    profiler = components["ProjectProfiler"]()
    profile = profiler.profile(
        root.path,
        configured_root_id=root.name,
        file_reader=lambda path: _read_profile_signal(ctx, root, path),
    )
    catalog = components["select_guard_catalog"](profile)
    return profile, catalog


def scoped_history(canonical_path: str, intent: str, *, ephemeral: bool, host: str = ""):
    """Match verified references only. A host alias alone is never a project identity."""
    needle = intent.strip().lower()
    if not canonical_path or not needle:
        return [], "no_scoped_match"
    history = []
    archive_status = "oracle_only" if ephemeral else "unavailable"
    if not ephemeral and LBE_MEMORY_ARCHIVE.is_file():
        try:
            with closing(_connect_memory_archive()) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='snapshot_metadata'").fetchone():
                    source_host = db.execute("SELECT host FROM snapshot_metadata").fetchone()[0]
                    if not host or host.casefold() != source_host.casefold():
                        return [], "no_scoped_match"
                rows = db.execute(
                    "SELECT memory_id,subject,predicate FROM workspace_memory "
                    "WHERE canonical_workspace_root=? AND validation_status='verified' "
                    "AND superseded_by IS NULL AND (instr(lower(subject),?) OR instr(lower(predicate),?)) "
                    "ORDER BY updated_at DESC LIMIT 5", (canonical_path, needle, needle))
                history = [dict(row, source="historical_only") for row in rows]
                archive_status = "matched" if history else "no_scoped_match"
        except (sqlite3.Error, OSError, GovernanceError):
            archive_status = "unavailable"
    return history, archive_status


def execution_context(workspace: str, path: Path, policy: dict[str, Any],
                      intent: str, *, ephemeral: bool) -> dict[str, Any]:
    """Advisory project signals. Never issue approval or satisfy task acceptance."""
    import socket
    try:
        _ensure_lbe_import_path()
        from lbe_guard_inspector.runtime.context_assembly import assemble_reasoning_context

        resolved_path = Path(path).expanduser().resolve()
        root = KnowledgeRoot(safe_root_name(workspace), resolved_path, "workspace")
        try:
            base_config = dict(_load_context().config)
        except Exception:
            base_config = {}
        ctx = Context(config=base_config, governance=policy, roots=(root,))
        profile, catalog = _profile_workspace(ctx, root)
    except (OSError, ValueError, ImportError, GovernanceError) as exc:
        return {"profile": "unavailable", "reason": type(exc).__name__, "advisory": True}
    signals = [{"workspace_id": profile["workspace_id"], "path": s["path"],
                "hash": s["sha256"], "source": "current_workspace"} for s in profile["signals"]]
    history, archive_status = scoped_history(
        resolved_path.as_posix(), intent, ephemeral=ephemeral, host=socket.gethostname()
    )
    references = assemble_reasoning_context(
        request_context=[{"workspace": workspace, "intent": intent}, *signals],
        current_workspace_evidence=signals, indexed_reference_evidence=history)
    return {"advisory": True, "profile": profile["outcome"], "project_types": profile["project_types"],
            "guard_packs": profile["guard_packs"], "foundation_guards": catalog["foundation_guard_ids"],
            "optional_guards": catalog["optional_guard_ids"], "memory": archive_status,
            "references": list(references)}


def _memory_archive_uri(path: Path) -> str:
    """Build a read-only SQLite URI that survives UNC and drive-letter roots.

    A UNC root such as ``\\\\HOST\\share\\repo`` becomes
    ``file:////HOST/share/repo`` so the host lands in the path, not the URI
    authority; SQLite rejects the authority form with
    ``invalid uri authority``.
    """
    posix = path.as_posix()
    if not posix.startswith("/"):
        posix = "/" + posix
    return f"file://{quote(posix, safe='/:')}?mode=ro"


def _connect_memory_archive() -> sqlite3.Connection:
    if not LBE_MEMORY_ARCHIVE.is_file():
        raise FileNotFoundError(
            f"Historical LBE memory archive is missing: {LBE_MEMORY_ARCHIVE}"
        )
    try:
        connection = sqlite3.connect(
            _memory_archive_uri(LBE_MEMORY_ARCHIVE),
            uri=True,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        return connection
    except sqlite3.Error as exc:
        raise GovernanceError(f"Could not open LBE memory archive read-only: {exc}") from exc


def _memory_archive_status() -> dict[str, Any]:
    # Standalone installations may have no historical MINI snapshot.
    if not LBE_MEMORY_ARCHIVE.is_file():
        return {"available": False, "read_only": True, "authority": "historical_only",
                "model_weights": False, "reason": "Historical archive unavailable"}
    with closing(_connect_memory_archive()) as connection:
        try:
            status_counts = {
                str(row["validation_status"]): int(row["count"])
                for row in connection.execute(
                    "SELECT validation_status, COUNT(*) AS count "
                    "FROM workspace_memory GROUP BY validation_status"
                )
            }
            memory_count = sum(status_counts.values())
            snapshot = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshot_metadata'"
            ).fetchone()
            indexed_file_count = 0 if snapshot else int(
                connection.execute("SELECT COUNT(*) FROM files").fetchone()[0])
            provenance = dict(connection.execute("SELECT * FROM snapshot_metadata").fetchone()) if snapshot else {}
        except sqlite3.Error as exc:
            raise GovernanceError(f"Could not inspect LBE memory archive: {exc}") from exc
    return {
        "available": True,
        "path": str(LBE_MEMORY_ARCHIVE),
        "bytes": LBE_MEMORY_ARCHIVE.stat().st_size,
        "memory_records": memory_count,
        "validation_status_counts": status_counts,
        "indexed_file_records": indexed_file_count,
        "source_snapshot": provenance,
        "read_only": True,
        "authority": "historical_only",
        "model_weights": False,
    }


def lbe_status() -> dict[str, Any]:
    manifest = _load_manifest()
    ctx = _load_context()
    return {
        "ok": True,
        "source_revision": manifest.get("source_revision"),
        "source_worktree_changed_paths": manifest.get("source_worktree_changed_paths"),
        "package_root": str(LBE_SOURCE_DIR),
        "configured_roots": [
            {
                "id": root.name,
                "root_class": root.root_class,
                "enabled": root.enabled,
                "path": str(root.path),
            }
            for root in ctx.roots
        ],
        "memory_archive": _memory_archive_status(),
        "authority": {
            "workspace_roots": "BirdEye config.json",
            "active_read_policy": "BirdEye governance.json",
            "historical_memory": "Read-only MINI LBE snapshot",
        },
        "transport": {
            "birdEye_integration": "in_process",
            "oracle_fallback": False,
            "external_http_policy": "loopback_only",
        },
    }


def lbe_workspace_profile(workspace: str) -> dict[str, Any]:
    ctx, root = _workspace_root(workspace)
    profile, catalog = _profile_workspace(ctx, root)
    return {
        "ok": True,
        "workspace": root.name,
        "profile": profile,
        "guard_catalog": catalog,
        "read_only": True,
    }


def _evidence_service(ctx: Context | None = None):
    components = _load_lbe_components()

    def indexed_search(
        *,
        query: str,
        max_results: int,
        extensions: list[str] | None = None,
        roots: list[str] | None = None,
        verify_freshness: bool = False,
    ) -> dict[str, Any]:
        return search_workspace(
            ctx if ctx is not None else _load_context(),
            query,
            max_results=max_results,
            extensions=extensions,
            roots=roots,
            verify_freshness=verify_freshness,
        )

    return components["EvidenceService"](
        indexed_search=indexed_search,
        context_loader=(lambda: ctx) if ctx is not None else None,
    )


def lbe_evidence_search(
    workspace: str,
    query: str,
    max_results: int = 10,
) -> dict[str, Any]:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must not be empty")
    if isinstance(max_results, bool) or not isinstance(max_results, int) or not 1 <= max_results <= 50:
        raise ValueError("max_results must be an integer between 1 and 50")
    ctx, root = _workspace_root(workspace)
    components = _load_lbe_components()
    workspace_id = components["ProjectProfiler"].workspace_id(root.path)
    evidence = _evidence_service(ctx).build_evidence_package(
        task_id=f"birdeye-lbe-{uuid.uuid4().hex}",
        query=query,
        workspace_id=workspace_id,
        workspace_root=str(root.path),
        max_results=max_results,
        roots=[root.name],
        retrieval_mode="diagnostic",
    )
    return {
        "ok": True,
        "workspace": root.name,
        "workspace_id": workspace_id,
        "indexed_source": "BirdEye.search_workspace",
        "evidence_package": evidence,
        "read_only": True,
    }


def lbe_guard_run(
    workspace: str,
    problem: str,
    guard_id: str,
    max_results: int = 10,
) -> dict[str, Any]:
    if not isinstance(problem, str) or not problem.strip():
        raise ValueError("problem must not be empty")
    if not isinstance(guard_id, str) or not guard_id.strip():
        raise ValueError("guard_id must not be empty")
    if isinstance(max_results, bool) or not isinstance(max_results, int) or not 1 <= max_results <= 50:
        raise ValueError("max_results must be an integer between 1 and 50")

    ctx, root = _workspace_root(workspace)
    profile, catalog = _profile_workspace(ctx, root)
    approved_guard_ids = set(catalog["foundation_guard_ids"]) | set(
        catalog["optional_guard_ids"]
    )
    if guard_id not in approved_guard_ids:
        raise GovernanceError(
            f"Guard is not selected for this workspace profile: {guard_id}"
        )

    components = _load_lbe_components()
    try:
        evidence_contract = components["evidence_contract_for_guard"](guard_id)
    except KeyError as exc:
        raise GovernanceError(f"Selected guard has no evidence contract: {guard_id}") from exc
    pack_id = guard_id.split(".", 1)[0]
    result = components["GuardRunner"](
        evidence_service=_evidence_service(ctx), context_loader=lambda: ctx,
    ).run(
        problem=problem,
        query=problem,
        workspace_root=str(root.path),
        workspace_id=profile["workspace_id"],
        pack_id=pack_id,
        rule_id=guard_id,
        guard_id=guard_id,
        roots=[root.name],
        max_results=max_results,
        retrieval_mode="guard",
        path_patterns=list(evidence_contract["path_patterns"]),
        evidence_requirements=list(evidence_contract["evidence_requirements"]),
        extensions=(
            list(evidence_contract["extensions"])
            if evidence_contract.get("extensions") is not None
            else None
        ),
    )
    return {
        "ok": True,
        "workspace": root.name,
        "profile": profile,
        "guard_id": guard_id,
        "result": result,
        "read_only": True,
    }


def lbe_memory_search(
    query: str,
    validation_status: str = "verified",
    limit: int = 10,
) -> dict[str, Any]:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must not be empty")
    if len(query) > 500:
        raise ValueError("query must be no longer than 500 characters")
    if validation_status != "all" and validation_status not in _memory_statuses():
        raise ValueError(
            "validation_status must be " + ", ".join(sorted(_memory_statuses())) + ", or all"
        )
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError("limit must be an integer between 1 and 50")

    with closing(_connect_memory_archive()) as connection:
        try:
            if validation_status == "all":
                rows = connection.execute(
                    "SELECT * FROM workspace_memory "
                    "ORDER BY authority DESC, confidence DESC, updated_at DESC LIMIT 1000"
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM workspace_memory WHERE validation_status=? "
                    "ORDER BY authority DESC, confidence DESC, updated_at DESC LIMIT 1000",
                    (validation_status,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise GovernanceError(f"Could not search LBE memory archive: {exc}") from exc

    needle = query.casefold()
    matches = [
        dict(row)
        for row in rows
        if needle in " ".join(str(value) for value in dict(row).values()).casefold()
    ]
    return {
        "ok": True,
        "query": query,
        "validation_status": validation_status,
        "match_count": len(matches),
        "records": matches[:limit],
        "source": "MINI LBE historical memory snapshot",
        "historical_only": True,
        "current_workspace_authority": False,
        "read_only": True,
    }


def lbe_lifecycle_context(
    workspace: str,
    intent: str,
    task_id: str | None = None,
) -> dict[str, Any]:
    """Build one bounded LBE context snapshot for an agent task lifecycle."""
    if not isinstance(workspace, str) or not workspace.strip():
        raise ValueError("workspace must not be empty")
    if not isinstance(intent, str) or not intent.strip():
        raise ValueError("intent must not be empty")
    if len(intent) > 500:
        raise ValueError("intent must be no longer than 500 characters")
    if task_id is not None and (not isinstance(task_id, str) or not task_id.strip() or len(task_id) > 200):
        raise ValueError("task_id must be a non-empty string up to 200 characters")

    status = lbe_status()
    profile = lbe_workspace_profile(workspace.strip())

    result: dict[str, Any] = {
        "ok": True,
        "workspace": workspace.strip(),
        "intent": intent.strip(),
        "lifecycle": {
            "task_initiation": "Establish objective, workspace, requirements and authority.",
            "investigation": "Use current source, runtime evidence and indexed evidence before historical memory.",
            "planning": "Identify applicable guards and protected boundaries before consequential action.",
            "pre_execution": "Honor BirdEye workspace policy and the existing governed execution lifecycle.",
            "during_execution": "Preserve operation, target, receipt and idempotency evidence.",
            "after_execution": "Compare observed effects with requirements; do not infer completion from exit code.",
            "failure_recovery": "Review the failure signature and evidence before retrying.",
            "completion": "Required evidence must be independently verified before task closure.",
        },
        "authority": status["authority"],
        "source_revision": status["source_revision"],
        "package_status": "loaded",
        "profile": profile["profile"],
        "guard_catalog": profile["guard_catalog"],
        "historical_memory": status["memory_archive"],
        "read_only": True,
    }
    if task_id:
        try:
            from source.mcp import mcp_server as bird

            digest = bird._active_project_ledger().task_continuity_digest(task_id.strip())
            result["task_continuity"] = digest
        except (OSError, ValueError, PermissionError, GovernanceError, sqlite3.Error) as exc:
            result["task_continuity"] = {
                "ok": False,
                "task_id": task_id.strip(),
                "reason": str(exc),
            }
    return result


def lbe_capabilities() -> dict[str, Any]:
    """Return the complete current LBE operation catalog through the one MCP tool."""
    status = lbe_status()
    operations = []
    for name in lbe_operations():
        operations.append({
            "operation": name,
            "required_arguments": sorted(
                set(_LBE_OPERATIONS[name][1])
            ),
            "optional_arguments": sorted(
                set(_LBE_OPERATIONS[name][2])
            ),
            "read_only": True,
        })
    return {
        "ok": True,
        "interface": "lbe",
        "source_revision": status["source_revision"],
        "operations": operations,
        "authority": status["authority"],
        "read_only": True,
        "historical_only_operations": ["memory"],
    }



def lbe_audit(
    workspace: str | None = None,
    intent: str = "audit",
) -> dict[str, Any]:
    """Read-only evidence-driven audit composing existing LBE inspection views."""
    status = lbe_status()
    caps = lbe_capabilities()
    result: dict[str, Any] = {
        "ok": True,
        "operation": "audit",
        "read_only": True,
        "status": status,
        "capabilities": caps.get("operations", []),
        "source_revision": status.get("source_revision"),
        "authority": status.get("authority"),
        "workspace_profile": None,
        "lifecycle_context": None,
        "warnings": [],
    }
    if workspace and str(workspace).strip():
        ws = str(workspace).strip()
        try:
            result["workspace_profile"] = lbe_workspace_profile(ws)
        except Exception as exc:
            result["warnings"].append(f"workspace_profile unavailable: {exc}")
        try:
            result["lifecycle_context"] = lbe_lifecycle_context(ws, intent)
        except Exception as exc:
            result["warnings"].append(f"lifecycle_context unavailable: {exc}")
    return result

# One agent-facing LBE entry point. Each operation maps to one of the read-only
# projections above; the argument contract is enforced here so the single MCP
# tool fails closed instead of accepting free-form parameters.
_LBE_OPERATIONS: dict[str, tuple[Any, tuple[str, ...], tuple[str, ...]]] = {
    "status": (lbe_status, (), ()),
    "capabilities": (lbe_capabilities, (), ()),
    "context": (lbe_lifecycle_context, ("workspace", "intent"), ("task_id",)),
    "profile": (lbe_workspace_profile, ("workspace",), ()),
    "evidence": (
        lbe_evidence_search,
        ("workspace", "query"),
        ("max_results",),
    ),
    "guard": (lbe_guard_run, ("workspace", "problem", "guard_id"), ("max_results",)),
    "memory": (lbe_memory_search, ("query",), ("validation_status", "limit")),
    "audit": (lbe_audit, (), ("workspace", "intent")),
}


def lbe_operations() -> list[str]:
    return sorted(_LBE_OPERATIONS)


def invoke(operation: str, params: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(operation, str) or operation not in _LBE_OPERATIONS:
        raise GovernanceError(
            "lbe operation must be one of: " + ", ".join(lbe_operations())
        )
    if not isinstance(params, dict):
        raise GovernanceError("lbe parameters must be a JSON object")
    handler, required, optional = _LBE_OPERATIONS[operation]
    supplied = {key: value for key, value in params.items() if key != "operation"}
    allowed = set(required) | set(optional)
    unknown = sorted(set(supplied) - allowed)
    if unknown:
        raise GovernanceError(
            f"lbe {operation} does not accept: {', '.join(unknown)}"
        )
    missing = [name for name in required if name not in supplied]
    if missing:
        raise GovernanceError(f"lbe {operation} requires: {', '.join(missing)}")
    return handler(**supplied)
