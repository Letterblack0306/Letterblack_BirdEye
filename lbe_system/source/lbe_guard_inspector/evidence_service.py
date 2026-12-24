from __future__ import annotations

import hashlib
import heapq
import fnmatch
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from agent import Context, GovernanceError, matches_any, path_allowed, search_workspace

from .contracts import validate_contract


_EXCLUDED_CLASSIFICATIONS = {
    "backup",
    "archive",
    "generated",
    "development_copy",
    "vendor",
}

_DEFAULT_EXTENSIONS = {
    ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".py", ".ps1",
    ".json", ".jsonl", ".md", ".html", ".htm", ".xml", ".css", ".txt",
    ".yml", ".yaml", ".toml", ".ini", ".bat", ".cmd", ".sh",
}

_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "has", "have", "in", "is", "it", "of", "on", "or", "return",
    "returns", "that", "the", "this", "to", "was", "were", "with",
    "after", "before",
}


class EvidenceService:
    """Build typed evidence packages from indexed and current-workspace evidence."""

    def __init__(
        self,
        *,
        indexed_search: Callable[..., dict[str, Any]] | None = None,
        context_loader: Callable[[], Context] | None = None,
    ) -> None:
        # The existing governed BirdEye MCP integration can supply this read-only
        # search result. No second index, credentials, or network transport lives
        # in EvidenceService; ordinary LBE workspace search remains the fallback.
        self._indexed_search = indexed_search
        self._context_loader = context_loader or Context.load

    def build_evidence_package(
        self,
        *,
        task_id: str,
        query: str,
        workspace_id: str | None = None,
        workspace_root: str | None = None,
        max_results: int = 10,
        extensions: list[str] | None = None,
        roots: list[str] | None = None,
        include_excluded: bool = False,
        retrieval_mode: str = "diagnostic",
        rule_id: str | None = None,
        path_patterns: list[str] | None = None,
        evidence_requirements: list[str] | None = None,
    ) -> dict[str, Any]:
        query = query.strip()
        if not query:
            raise ValueError("query must not be empty")
        if retrieval_mode not in {"diagnostic", "guard", "investigation"}:
            raise ValueError("retrieval_mode must be diagnostic, guard, or investigation")
        if retrieval_mode == "guard":
            if not workspace_id or not workspace_root or not rule_id:
                raise ValueError("guard mode requires workspace_id, workspace_root, and rule_id")
            if not path_patterns:
                raise ValueError("guard mode requires explicit path_patterns")

        max_results = max(1, min(int(max_results), 200))
        ctx = self._context_loader()

        search_result: dict[str, Any] | None = None
        bird_search_issue: str | None = None
        mapped_evidence: list[dict[str, Any]] = []
        if retrieval_mode != "guard":
            if self._indexed_search is None:
                search_result = search_workspace(
                    ctx,
                    query,
                    max_results=max_results,
                    extensions=extensions,
                    roots=roots,
                )
            else:
                try:
                    search_result = self._indexed_search(
                        query=query,
                        max_results=max_results,
                        extensions=extensions,
                        roots=roots,
                        verify_freshness=True,
                    )
                    if not search_result.get("search_completed", False):
                        bird_search_issue = str(
                            search_result.get("message")
                            or search_result.get("error")
                            or "BirdEye search incomplete"
                        )
                except (OSError, TimeoutError, RuntimeError, ValueError) as exc:
                    bird_search_issue = f"{type(exc).__name__}: {exc}"
                if bird_search_issue is not None:
                    # Never use partial/stale indexed search as audit truth, and
                    # never block independent live-workspace investigation.
                    search_result = {
                        "search_completed": True,
                        "outcome": "partial_source_unavailable",
                        "results": [],
                    }
            if not search_result.get("search_completed", False):
                raise RuntimeError(
                    search_result.get("message")
                    or search_result.get("error")
                    or "Search did not complete."
                )
            mapped_evidence = [
                self._map_index_result(item)
                for item in search_result.get("results", [])
            ]
            if self._indexed_search is not None and workspace_root and workspace_id:
                # BirdEye machine-qualified index root IDs and LBE's workspace ID
                # are different namespaces. Only bridge them on an exact physical
                # source-root match; never guess workspace ownership from a name.
                target = Path(workspace_root).resolve()
                for original, mapped in zip(search_result.get("results", []), mapped_evidence):
                    source_root = original.get("source_root")
                    if source_root and Path(source_root).resolve() == target:
                        mapped["workspace_id"] = workspace_id
                        mapped["metadata"]["birdeye_root"] = original.get("root")

        excluded_evidence = [
            item
            for item in mapped_evidence
            if item["classification"] in _EXCLUDED_CLASSIFICATIONS
        ]

        if include_excluded:
            indexed_evidence = mapped_evidence
        else:
            indexed_evidence = [
                item
                for item in mapped_evidence
                if item["classification"] not in _EXCLUDED_CLASSIFICATIONS
            ]

        for item in indexed_evidence:
            item["metadata"]["authority_filter"] = {
                "include_excluded": include_excluded,
                "excluded_result_count": len(excluded_evidence),
                "excluded_classifications": sorted(_EXCLUDED_CLASSIFICATIONS),
            }

        workspace_evidence: list[dict[str, Any]] = []
        if workspace_root:
            if retrieval_mode == "guard":
                workspace_evidence = self._collect_guard_evidence(
                    ctx=ctx,
                    workspace_root=workspace_root,
                    workspace_id=workspace_id,
                    rule_id=rule_id,
                    path_patterns=path_patterns or [],
                    extensions=extensions,
                    include_excluded=include_excluded,
                    evidence_requirements=evidence_requirements or [],
                )
            else:
                workspace_evidence = self._search_current_workspace(
                    ctx=ctx,
                    workspace_root=workspace_root,
                    workspace_id=workspace_id,
                    query=query,
                    max_results=max_results,
                    extensions=extensions,
                    include_excluded=include_excluded,
                )

        gaps: list[str] = []
        if bird_search_issue is not None:
            gaps.append("BirdEye indexed evidence unavailable: " + bird_search_issue[:240])
        if search_result is not None:
            outcome = search_result.get("outcome")
            if outcome == "scope_empty":
                gaps.append("No indexed files matched the requested search scope.")
            elif outcome == "no_matches":
                gaps.append("Indexed files were scanned, but no content matched the query.")

        if not workspace_root:
            gaps.append(
                "Current workspace evidence was not supplied; workspace PASS/FAIL is not permitted."
            )
        elif not workspace_evidence:
            gaps.append("No current workspace evidence satisfied the retrieval requirements.")

        contradictions = self._detect_contradictions(
            indexed_evidence, workspace_evidence
        )

        package = {
            "package_id": f"ep-{uuid.uuid4()}",
            "task_id": task_id,
            "query": query,
            "workspace_id": workspace_id,
            "indexed_reference_evidence": indexed_evidence,
            "current_workspace_evidence": workspace_evidence,
            "validation_evidence": [],
            "contradictions": contradictions,
            "missing_evidence": gaps,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

        return validate_contract("evidence_package", package)

    def _collect_guard_evidence(
        self,
        *,
        ctx: Context,
        workspace_root: str,
        workspace_id: str,
        rule_id: str | None = None,
        path_patterns: list[str],
        extensions: list[str] | None,
        include_excluded: bool,
        evidence_requirements: list[str],
    ) -> list[dict[str, Any]]:
        root = Path(workspace_root).expanduser().resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Workspace root does not exist or is not a directory: {root}")
        configured_root_obj = self._configured_parent_root_obj(ctx, root)
        if configured_root_obj is None:
            raise GovernanceError(f"Workspace root is outside configured knowledge roots: {root}")
        configured_root = configured_root_obj.name
        allowed_extensions = {
            value.lower() if value.startswith(".") else f".{value.lower()}"
            for value in (extensions or sorted(_DEFAULT_EXTENSIONS))
        }
        normalized_patterns = [pattern.replace("\\", "/").strip("/") for pattern in path_patterns]
        # Explicit single-path workspace.read requests must fail closed with the same
        # governance.json read restrictions as agent.inspect_file, even when the file's
        # suffix (e.g. .env or .key) is outside _DEFAULT_EXTENSIONS.
        if rule_id == "workspace.read":
            for pattern in normalized_patterns:
                if not any(ch in pattern for ch in "*?["):
                    explicit_candidate = (root / pattern).resolve(strict=False)
                    denial = self._read_policy_denial_reason(
                        ctx=ctx,
                        configured_root=configured_root_obj,
                        candidate=explicit_candidate,
                        workspace_relative=pattern,
                    )
                    if denial is not None:
                        raise GovernanceError(denial)
        evidence: list[dict[str, Any]] = []
        for path in sorted(root.rglob("*"), key=lambda item: item.as_posix().lower()):
            if not path.is_file() or path.suffix.lower() not in allowed_extensions:
                continue
            relative = path.relative_to(root).as_posix()
            if not any(fnmatch.fnmatchcase(relative, pattern) for pattern in normalized_patterns):
                continue
            denial = self._read_policy_denial_reason(
                ctx=ctx,
                configured_root=configured_root_obj,
                candidate=path,
                workspace_relative=relative,
            )
            if denial is not None:
                if rule_id == "workspace.read":
                    raise GovernanceError(denial)
                continue
            classification = _classify_path(relative)
            # Guard mode is driven by explicit approved paths.  A required
            # canonical artifact (for example `.lbe/module-registry.json`) is
            # evidence even when broad diagnostic retrieval would classify it
            # as generated and omit it.
            try:
                raw = path.read_bytes()
            except (OSError, PermissionError):
                continue
            content = raw.decode("utf-8", errors="ignore")
            evidence.append({
                "ref": f"workspace:{workspace_id}:{relative}",
                "source_type": "workspace",
                "record_id": None,
                "workspace_id": workspace_id,
                "path": str(path),
                "hash": hashlib.sha256(raw).hexdigest(),
                "line_start": 1 if content else None,
                "line_end": 1 if content else None,
                "snippet": content[:400] or None,
                "score": None,
                "matched_terms": [],
                "exact_phrase": None,
                "authority": 2,
                "verified": True,
                "classification": "current_workspace",
                "metadata": {
                    "configured_root": configured_root,
                    "workspace_root": str(root),
                    "relative_path": relative,
                    "retrieval_source": "guard_exact_path_patterns",
                    "path_patterns": normalized_patterns,
                    "evidence_requirements": list(evidence_requirements),
                    "read_only": True,
                },
            })
        return evidence

    @staticmethod
    def _detect_contradictions(
        indexed_evidence: list[dict[str, Any]],
        workspace_evidence: list[dict[str, Any]],
    ) -> list[str]:
        """Detect stale-index contradictions between indexed and workspace evidence.

        A contradiction is recorded when an indexed evidence item and a current
        workspace evidence item belong to the **same workspace**, refer to the
        **same file path**, but report different non-null content hashes.  This
        signals that the indexed knowledge may be stale relative to the live
        workspace, which a downstream guard must know before it can issue a
        verdict.

        Workspace scoping is enforced via ``workspace_id`` on both evidence
        items.  Items whose ``workspace_id`` is missing (``None`` / empty) are
        skipped — workspace identity is never guessed.

        Path matching is deliberately conservative: the workspace relative path
        must be a separator-boundary suffix of (or equal to) the indexed path.
        """
        def _norm(value: str | None) -> str:
            if not value:
                return ""
            return value.replace("\\", "/").strip("/").lower()

        workspace_by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for item in workspace_evidence:
            ws_id = item.get("workspace_id")
            if not ws_id:
                continue
            metadata = item.get("metadata") or {}
            rel = _norm(metadata.get("relative_path")) or _norm(item.get("path"))
            if rel:
                workspace_by_key.setdefault((ws_id, rel), []).append(item)

        contradictions: list[str] = []
        seen: set[tuple[str, str]] = set()

        for idx in indexed_evidence:
            idx_hash = idx.get("hash")
            idx_path = _norm(idx.get("path"))
            idx_ws_id = idx.get("workspace_id")
            if not idx_hash or not idx_path:
                continue
            # Missing workspace identity on indexed side — cannot scope; skip.
            if not idx_ws_id:
                continue

            for (ws_id, rel), ws_items in workspace_by_key.items():
                # Only compare evidence that belongs to the same workspace.
                if idx_ws_id != ws_id:
                    continue
                same_path = idx_path == rel or idx_path.endswith("/" + rel)
                if not same_path:
                    continue

                idx_ref = idx.get("ref", "")
                for ws in ws_items:
                    ws_hash = ws.get("hash")
                    if not ws_hash or ws_hash == idx_hash:
                        continue
                    ws_ref = ws.get("ref", "")
                    key = (idx_ref, ws_ref)
                    if key in seen:
                        continue
                    seen.add(key)
                    contradictions.append(
                        "Indexed evidence '{iref}' and current workspace evidence "
                        "'{wref}' refer to the same path '{rel}' in the same "
                        "workspace '{wsid}' but report different "
                        "content hashes ('{ih}' vs '{wh}'); the indexed record may be "
                        "stale.".format(
                            iref=idx_ref,
                            wref=ws_ref,
                            rel=rel,
                            wsid=ws_id,
                            ih=idx_hash,
                            wh=ws_hash,
                        )
                    )

        contradictions.sort()
        return contradictions

    def _search_current_workspace(
        self,
        *,
        ctx: Context,
        workspace_root: str,
        workspace_id: str | None,
        query: str,
        max_results: int,
        extensions: list[str] | None,
        include_excluded: bool,
    ) -> list[dict[str, Any]]:
        root = Path(workspace_root).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            raise FileNotFoundError(f"Workspace root does not exist or is not a directory: {root}")

        configured_root_obj = self._configured_parent_root_obj(ctx, root)
        if configured_root_obj is None:
            raise GovernanceError(
                f"Workspace root is outside configured knowledge roots: {root}"
            )
        configured_root = configured_root_obj.name

        allowed_extensions = {
            value.lower() if value.startswith(".") else f".{value.lower()}"
            for value in (extensions or sorted(_DEFAULT_EXTENSIONS))
        }
        max_bytes = int(ctx.config.get("max_file_bytes", 5_000_000))
        query_lower = query.lower()
        raw_terms = re.findall(r"[a-z0-9_.$/-]+", query_lower)
        terms = [
            term for term in raw_terms
            if term not in _STOP_WORDS and len(term) > 2
        ] or raw_terms
        required = 1 if len(terms) == 1 else 2

        candidates: list[tuple[int, int, dict[str, Any]]] = []
        serial = 0

        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in allowed_extensions:
                continue

            relative = path.relative_to(root).as_posix()
            if self._read_policy_denial_reason(
                ctx=ctx,
                configured_root=configured_root_obj,
                candidate=path,
                workspace_relative=relative,
            ) is not None:
                continue
            classification = _classify_path(relative)
            if (
                not include_excluded
                and classification in _EXCLUDED_CLASSIFICATIONS
            ):
                continue

            try:
                size = path.stat().st_size
            except OSError:
                continue
            if size > max_bytes:
                continue

            try:
                raw = path.read_bytes()
                content = raw.decode("utf-8", errors="ignore")
            except (OSError, PermissionError):
                continue

            relative_lower = relative.lower()
            content_lower = content.lower()
            exact_path = query_lower in relative_lower
            exact_content = query_lower in content_lower
            filename_matches = sum(term in relative_lower for term in terms)
            content_matches = sum(term in content_lower for term in terms)
            matched = max(filename_matches, content_matches)

            if not exact_path and not exact_content and matched < required:
                continue

            score = (500 if exact_path else 0) + (400 if exact_content else 0)
            score += filename_matches * 60 + content_matches * 35
            if terms and matched == len(terms):
                score += 120

            # Apply workspace penalty matching agent._classify_source taxonomy
            penalty = _workspace_penalty(classification)
            penalized_score = score - penalty

            snippet, line_number = _extract_snippet(content, query_lower, terms)
            digest = hashlib.sha256(raw).hexdigest()

            item = {
                "ref": f"workspace:{workspace_id or root.name}:{relative}",
                "source_type": "workspace",
                "record_id": None,
                "workspace_id": workspace_id or root.name,
                "path": str(path),
                "hash": digest,
                "line_start": line_number,
                "line_end": line_number,
                "snippet": snippet,
                "score": float(penalized_score),
                "matched_terms": [
                    term
                    for term in terms
                    if term in relative_lower or term in content_lower
                ],
                "exact_phrase": exact_path or exact_content,
                "authority": 2,
                "verified": True,
                "classification": "current_workspace",
                "metadata": {
                    "configured_root": configured_root,
                    "workspace_root": str(root),
                    "relative_path": relative,
                    "size": size,
                    "retrieval_source": "bounded_workspace_scan",
                    "read_only": True,
                },
            }

            serial += 1
            entry = (penalized_score, serial, item)
            limit = max_results * 4
            if len(candidates) < limit:
                heapq.heappush(candidates, entry)
            elif penalized_score > candidates[0][0]:
                heapq.heapreplace(candidates, entry)

        ordered = [
            entry[2]
            for entry in sorted(
                candidates,
                key=lambda entry: (-entry[0], entry[2]["path"].lower()),
            )
        ]

        results: list[dict[str, Any]] = []
        seen_hashes: set[str] = set()
        for item in ordered:
            digest = str(item["hash"])
            if digest in seen_hashes:
                continue
            seen_hashes.add(digest)
            results.append(item)
            if len(results) >= max_results:
                break
        return results

    @staticmethod
    def _configured_parent_root_obj(ctx: Context, workspace: Path) -> Any | None:
        for configured in ctx.roots:
            configured_path = Path(configured.path).resolve()
            try:
                workspace.relative_to(configured_path)
                return configured
            except ValueError:
                continue
        return None

    @classmethod
    def _configured_parent_root(cls, ctx: Context, workspace: Path) -> str | None:
        configured = cls._configured_parent_root_obj(ctx, workspace)
        return configured.name if configured is not None else None

    @staticmethod
    def _read_policy_denial_reason(
        *,
        ctx: Context,
        configured_root: Any,
        candidate: Path,
        workspace_relative: str,
    ) -> str | None:
        """Enforce the canonical governance.json read restrictions owned by agent.py."""
        governance = getattr(ctx, "governance", None) or {}
        forbidden = list(governance.get("forbidden_globs", []))
        allowed = list(governance.get("allowed_read_paths", ["."]))
        try:
            configured_path = Path(configured_root.path).resolve()
            rel_to_configured = candidate.resolve(strict=False).relative_to(configured_path).as_posix()
        except (ValueError, OSError):
            return f"Read path escapes configured knowledge root: {workspace_relative}"
        virtual = f"{configured_root.name}/{rel_to_configured}"
        if (
            matches_any(virtual, forbidden)
            or matches_any(rel_to_configured, forbidden)
            or matches_any(workspace_relative, forbidden)
        ):
            return f"Read blocked by forbidden pattern: {virtual}"
        if not path_allowed(rel_to_configured, allowed):
            return f"Read path not allowlisted: {virtual}"
        return None

    @staticmethod
    def _map_index_result(item: dict[str, Any]) -> dict[str, Any]:
        root = str(item.get("root") or "")
        path = str(item.get("path") or "")
        line = item.get("line")
        snippet = item.get("snippet") or None
        classification = _classify_path(path)

        matched = item.get("matched_terms")
        if isinstance(matched, int):
            matched_terms = [f"matched_term_count:{matched}"]
        elif isinstance(matched, list):
            matched_terms = [str(value) for value in matched]
        else:
            matched_terms = []

        return {
            "ref": f"index:{root}:{path}",
            "source_type": "index",
            "record_id": None,
            "workspace_id": root or None,
            "path": path or None,
            "hash": item.get("sha256"),
            "line_start": int(line) if isinstance(line, int) and line > 0 else None,
            "line_end": int(line) if isinstance(line, int) and line > 0 else None,
            "snippet": snippet,
            "score": float(item.get("score", 0)),
            "matched_terms": matched_terms,
            "exact_phrase": bool(item.get("exact_phrase", False)),
            "authority": _authority_for(classification),
            "verified": False,
            "classification": classification,
            "metadata": {
                "root": root,
                "size": item.get("size"),
                "retrieval_source": (
                    "birdeye.search" if item.get("index_owner") == "Oracle"
                    else "agent.search_workspace"
                ),
                "index_owner": item.get("index_owner"),
                "machine": item.get("machine"),
                "source_root": item.get("source_root"),
                "source_physical_path": item.get("source_physical_path"),
                "observed_at": item.get("observed_at"),
                "source_class": item.get("source_class"),
                "root_class": item.get("root_class"),
                "freshness": item.get("freshness"),
                "live_hash_verified": bool(item.get("live_hash_verified", False)),
                "read_only": True,
            },
        }


def _extract_snippet(
    content: str,
    query_lower: str,
    terms: list[str],
) -> tuple[str | None, int | None]:
    if not content:
        return None, None

    lines = content.splitlines()
    best_index = 0
    best_score = -1

    for index, line in enumerate(lines):
        lower = line.lower()
        line_score = (200 if query_lower in lower else 0)
        line_score += sum(20 for term in terms if term in lower)
        if line_score > best_score:
            best_score = line_score
            best_index = index

    snippet = "\n".join(
        lines[max(0, best_index - 2):min(len(lines), best_index + 3)]
    )[:1200]
    return snippet or None, best_index + 1


def _workspace_penalty(classification: str) -> int:
    """Return a retrieval-time penalty matching agent._classify_source taxonomy."""
    penalties = {
        "generated": 100,
        "vendor": 120,
        "archive": 150,
        "backup": 150,
        "development_copy": 200,
    }
    return penalties.get(classification, 0)


def _classify_path(path: str) -> str:
    normalized = "/" + path.lower().replace("\\", "/").strip("/") + "/"

    if "/archive/" in normalized or "/old/" in normalized:
        return "archive"
    if "/backup/" in normalized or "/backups/" in normalized:
        return "backup"
    if any(
        token in normalized
        for token in ("/dist/", "/build/", "/release/", "/vendor/")
    ):
        return "generated"
    if "/.cep-dev/" in normalized:
        return "development_copy"
    if "/node_modules/" in normalized:
        return "vendor"
    if "/tests/" in normalized or "/test/" in normalized:
        return "test"
    return "indexed_reference"


def _authority_for(classification: str) -> int:
    if classification in _EXCLUDED_CLASSIFICATIONS:
        return 8
    if classification == "test":
        return 6
    return 6
