"""Client adapter for querying configured shared Project Memory plans via MCP."""
from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse


_DEFAULT_TIMEOUT_SECONDS = float(os.environ.get("BIRDEYE_SHARED_MEMORY_TIMEOUT", "30.0"))


def parse_shared_memory_endpoint(raw_url: str | None, raw_key: str | None = None) -> tuple[str | None, str | None]:
    """Split an optional URL#key share string into a sanitized base URL and secret key."""
    text = str(raw_url or "").strip()
    key = str(raw_key or "").strip() or None
    if not text:
        return None, key
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None, key
    if parsed.fragment and not key:
        key = parsed.fragment.strip() or None
    sanitized = urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, parsed.query, ""))
    return sanitized, key


def _safe_state_config(state_dir: Path | None, rel_or_name: Any) -> dict[str, Any]:
    if state_dir is None or not isinstance(rel_or_name, str) or not rel_or_name.strip():
        return {}
    try:
        base = state_dir.expanduser().resolve()
        candidate = (base / rel_or_name.strip()).resolve()
        if not candidate.is_relative_to(base) or not candidate.is_file():
            return {}
        data = json.loads(candidate.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, UnicodeDecodeError, ValueError):
        return {}


def resolve_remote_memory_source(
    source: dict[str, Any],
    *,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Resolve endpoint and credential dynamically from env, runtime state file, or config object."""
    endpoint_env = str(source.get("endpoint_env") or "BIRDEYE_SHARED_MEMORY_URL").strip()
    key_env = str(source.get("key_env") or "BIRDEYE_SHARED_MEMORY_KEY").strip()
    state_cfg = _safe_state_config(state_dir, source.get("state_config"))

    raw_url = os.environ.get(endpoint_env) or state_cfg.get("url") or source.get("url")
    raw_key = os.environ.get(key_env) or state_cfg.get("key") or source.get("key")
    base_url, secret_key = parse_shared_memory_endpoint(raw_url, raw_key)
    header_name = str(source.get("key_header") or state_cfg.get("key_header") or "X-Memory-Key").strip() or "X-Memory-Key"
    configured = bool(base_url and secret_key)
    return {
        "id": str(source.get("id") or "project-memory-plans"),
        "kind": "remote-mcp-memory",
        "source_category": str(source.get("source_category") or "project-memory-plans"),
        "source_class": str(source.get("source_class") or "project-plans"),
        "agent": str(source.get("agent") or "project-memory"),
        "url": base_url,
        "key": secret_key,
        "key_header": header_name,
        "configured": configured,
        "status": "READY" if configured else "UNCONFIGURED",
    }


def _mcp_tool_call(
    resolved: dict[str, Any],
    tool_name: str,
    arguments: dict[str, Any],
    *,
    timeout: float = _DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    url = resolved.get("url")
    key = resolved.get("key")
    header_name = str(resolved.get("key_header") or "X-Memory-Key")
    if not url or not key:
        return {"ok": False, "error": "Shared Project Memory endpoint is unconfigured"}
    payload = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool_name, "arguments": arguments}}
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            header_name: key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(2_000_000).decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    try:
        rpc = json.loads(raw)
    except ValueError:
        return {"ok": False, "error": "Invalid JSON-RPC response from shared memory endpoint"}
    if isinstance(rpc, dict) and rpc.get("error"):
        err = rpc["error"]
        msg = err.get("message") if isinstance(err, dict) else str(err)
        return {"ok": False, "error": f"RPC error: {msg}"}
    result = rpc.get("result") if isinstance(rpc, dict) else None
    content = result.get("content") if isinstance(result, dict) else None
    if isinstance(content, list) and content:
        text = content[0].get("text") if isinstance(content[0], dict) else None
        if isinstance(text, str):
            try:
                return {"ok": True, "payload": json.loads(text)}
            except ValueError:
                return {"ok": True, "payload": {"raw_text": text}}
    return {"ok": True, "payload": result if isinstance(result, dict) else {}}


def _query_terms(text: str) -> set[str]:
    return {tok for tok in "".join(ch.lower() if ch.isalnum() else " " for ch in str(text)).split() if tok}


def search_shared_memory_plans(
    resolved: dict[str, Any],
    query: str,
    *,
    limit: int = 10,
    scope: str = "all",
    timeout: float = _DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Query a configured remote MCP memory service via search_memory and normalize hits."""
    q_clean = str(query or "").strip()
    if not q_clean:
        return {"ok": True, "hits": []}
    resp = _mcp_tool_call(
        resolved,
        "search_memory",
        {"query": q_clean[:500], "scope": scope if scope in {"all", "marked"} else "all"},
        timeout=timeout,
    )
    if not resp.get("ok"):
        return resp
    payload = resp.get("payload") or {}
    matches = payload.get("matches") if isinstance(payload, dict) else []
    if not isinstance(matches, list):
        return {"ok": True, "hits": []}

    sid = str(resolved.get("id") or "project-memory-plans")
    base_url = str(resolved.get("url") or "")
    q_low = q_clean.casefold()
    terms = _query_terms(q_clean)
    hits: list[dict[str, Any]] = []
    for item in matches:
        if not isinstance(item, dict):
            continue
        rec_id = str(item.get("id") or "").strip()
        passage = str(item.get("passage") or item.get("text") or "").strip()
        if not passage:
            continue
        raw_title = str(item.get("title") or "Plan record").strip()
        locator = str(item.get("locator") or "").strip()
        full_title = f"[{sid}] {raw_title}" + (f" — {locator}" if locator else "")
        src_url = str(item.get("url") or "").strip()
        safe_source = src_url or (f"{base_url}#record={rec_id}" if rec_id and base_url else locator or sid)
        # Never preserve secret keys in returned URLs if a fragment happened to be non-record.
        if base_url and safe_source.startswith(base_url) and "#record=" not in safe_source:
            safe_source, _ = parse_shared_memory_endpoint(safe_source)
            safe_source = safe_source or base_url

        hay = f"{full_title} {passage}".casefold()
        hay_terms = _query_terms(hay)
        overlap = len(hay_terms & terms) / max(1, (len(hay_terms) * len(terms)) ** 0.5) if terms and hay_terms else 0.0
        exact = 1.0 if q_low in hay else 0.0
        title_hit = 1.0 if q_low in full_title.casefold() else 0.0
        score = max(0.25, exact + overlap + title_hit)
        digest = hashlib.sha256(passage.encode("utf-8")).hexdigest()
        hits.append({
            "namespace": "memory",
            "conversation_id": f"project-memory-{rec_id[:16]}" if rec_id else sid,
            "node_id": rec_id or digest,
            "source_path": safe_source,
            "title": full_title,
            "role": "assistant",
            "content_type": "text",
            "content_text": passage,
            "create_time_iso": None,
            "is_reasoning": 0,
            "source_shard": sid,
            "authority": "project-memory-plans",
            "content_hash": digest,
            "session_context": {
                "source_category": str(resolved.get("source_category") or "project-memory-plans"),
                "source_class": str(resolved.get("source_class") or "project-plans"),
                "locator": locator or None,
                "status": item.get("status"),
                "record_id": rec_id or None,
                "project_association": "PLAN",
            },
            "score": round(score, 6),
        })
    hits.sort(key=lambda r: float(r.get("score") or 0.0), reverse=True)
    return {"ok": True, "hits": hits[: max(1, limit)]}


def fetch_shared_memory_plan(
    resolved: dict[str, Any],
    record_id: str,
    *,
    timeout: float = _DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Fetch a single complete Project Memory record via get_history_record."""
    rec = str(record_id or "").strip()
    if not rec:
        return {"ok": False, "error": "Record ID is required"}
    resp = _mcp_tool_call(resolved, "get_history_record", {"id": rec}, timeout=timeout)
    if not resp.get("ok"):
        return resp
    payload = resp.get("payload") or {}
    if not isinstance(payload, dict):
        return {"ok": False, "error": "Unexpected shared record payload"}
    sid = str(resolved.get("id") or "project-memory-plans")
    base_url = str(resolved.get("url") or "")
    text = str(payload.get("passage") or payload.get("content") or payload.get("text") or json.dumps(payload, ensure_ascii=False))
    title = str(payload.get("title") or payload.get("locator") or "Plan record").strip()
    locator = str(payload.get("locator") or "").strip()
    return {
        "ok": True,
        "record": {
            "namespace": "memory",
            "conversation_id": f"project-memory-{rec[:16]}",
            "node_id": rec,
            "source_path": str(payload.get("url") or (f"{base_url}#record={rec}" if base_url else locator or sid)),
            "title": f"[{sid}] {title}" + (f" — {locator}" if locator and locator not in title else ""),
            "role": "assistant",
            "content_type": "text",
            "content_text": text,
            "create_time_iso": payload.get("created_at"),
            "is_reasoning": 0,
            "source_shard": sid,
            "authority": "project-memory-plans",
            "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "session_context": {
                "source_category": str(resolved.get("source_category") or "project-memory-plans"),
                "source_class": str(resolved.get("source_class") or "project-plans"),
                "locator": locator or None,
                "status": payload.get("status"),
                "record_id": rec,
                "project_association": "PLAN",
            },
        },
    }
