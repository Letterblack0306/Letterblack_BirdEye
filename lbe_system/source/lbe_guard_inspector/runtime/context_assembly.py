"""Deterministic provider-facing context assembly for R6D.

This module composes already-owned runtime inputs. It does not retrieve,
authorize, execute, validate completion, or create persistent context state.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence


def assemble_reasoning_context(
    *,
    request_context: Sequence[Mapping[str, Any]] = (),
    indexed_reference_evidence: Sequence[Mapping[str, Any]] = (),
    current_workspace_evidence: Sequence[Mapping[str, Any]] = (),
) -> tuple[Mapping[str, Any], ...]:
    """Compose bounded context in deterministic authority-preserving order.

    Caller/session context is preserved first and validated indexed reference
    evidence is appended after it. Guard relevance remains in the existing
    ``ReasoningRequest.approved_guard_ids`` field rather than being duplicated
    into reference context. Returned entries are shallow copies so assembly
    cannot mutate source records.
    """
    assembled: list[Mapping[str, Any]] = []

    for item in request_context:
        assembled.append(_copy_mapping(item, "request_context"))

    # A current workspace hash supersedes an older index snapshot for the same
    # workspace and file. Historical evidence remains available in the package
    # for audit/contradiction reporting, but is not sent as current reasoning truth.
    current_hashes: dict[tuple[str, str], str] = {}
    for item in current_workspace_evidence:
        workspace = item.get("workspace_id")
        path = (item.get("metadata") or {}).get("relative_path") or item.get("path")
        value = item.get("hash")
        if workspace and path and value:
            current_hashes[(str(workspace), _normalized_path(str(path)))] = str(value)

    for item in indexed_reference_evidence:
        evidence = _copy_mapping(item, "indexed_reference_evidence")
        workspace = evidence.get("workspace_id")
        path = evidence.get("path")
        old_hash = evidence.get("hash")
        if workspace and path and old_hash:
            normalized = _normalized_path(str(path))
            matches = (
                current_hash
                for (current_workspace, relative), current_hash in current_hashes.items()
                if current_workspace == str(workspace)
                and (normalized == relative or normalized.endswith("/" + relative))
            )
            if any(current_hash != str(old_hash) for current_hash in matches):
                # The current workspace evidence takes precedence; never promote
                # the stale snippet to the provider's reference context.
                continue
        if evidence.get("metadata", {}).get("freshness") in {"stale", "changed", "invalid"}:
            continue
        assembled.append(evidence)

    return tuple(assembled)


def _copy_mapping(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{field} entries must be mappings")
    return dict(value)


def _normalized_path(value: str) -> str:
    return value.replace("\\", "/").strip("/").lower()
