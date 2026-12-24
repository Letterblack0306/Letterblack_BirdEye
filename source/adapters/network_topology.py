"""Network, Connectivity and Machine Topology Contract validator & evidence helper.

Separates three distinct authorities without creating a parallel config store:
  1. Configured topology (host-owned ``config/config.json`` + ``config/managed_child_ports.json``)
  2. Software manifest (``verify.py`` / ``INSTALLATION_MANIFEST.json``)
  3. Observed connectivity evidence (live reachability, actual hostname identity,
     permissions, latency, and failures).

Configured topology NEVER implies live reachability.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

INLINE_SECRET_KEY_RE = re.compile(
    r"(pass(word|phrase)?|secret|api[_-]?key|private[_-]?key|auth[_-]?token|bearer|credential)",
    re.IGNORECASE,
)
PRIVATE_KEY_HEADER = "-----BEGIN " + "PRIVATE KEY-----"
RSA_KEY_HEADER = "-----BEGIN " + "RSA PRIVATE KEY-----"
OPENSSH_KEY_HEADER = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"


def _scan_inline_secrets(obj: Any, path: str, issues: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = str(k)
            full = f"{path}.{key}" if path else key
            if INLINE_SECRET_KEY_RE.search(key):
                issues.append(f"inline credential field forbidden in network config: {full}")
            _scan_inline_secrets(v, full, issues)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _scan_inline_secrets(item, f"{path}[{idx}]", issues)
    elif isinstance(obj, str):
        if any(hdr in obj for hdr in (PRIVATE_KEY_HEADER, RSA_KEY_HEADER, OPENSSH_KEY_HEADER)):
            issues.append(f"inline private key material forbidden in network config: {path}")


def validate_network_topology(
    config: dict[str, Any],
    managed_ports: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate configured machine identities, aliases, SSH routes, workspace mappings, and ports.

    Returns ``{"ok": bool, "authority": "configured_topology", "verified_live": False, ...}``.
    """
    issues: list[str] = []
    if not isinstance(config, dict):
        return {
            "ok": False,
            "authority": "configured_topology",
            "verified_live": False,
            "issues": ["config must be a JSON object"],
        }

    _scan_inline_secrets(config, "", issues)

    machines = config.get("machines") or []
    ssh_targets = config.get("ssh_targets") or []
    roots = config.get("roots") or []
    if not isinstance(machines, list):
        issues.append("machines must be a list")
        machines = []
    if not isinstance(ssh_targets, list):
        issues.append("ssh_targets must be a list")
        ssh_targets = []
    if not isinstance(roots, list):
        issues.append("roots must be a list")
        roots = []

    # 1. Validate SSH targets & collect target IDs
    target_by_id: dict[str, dict[str, Any]] = {}
    for idx, t in enumerate(ssh_targets):
        if not isinstance(t, dict):
            issues.append(f"ssh_targets[{idx}] must be an object")
            continue
        tid = str(t.get("id") or "").strip()
        if not tid:
            issues.append(f"ssh_targets[{idx}] missing id")
            continue
        if tid in target_by_id:
            issues.append(f"duplicate ssh_target id: {tid}")
        target_by_id[tid] = t
        if not str(t.get("host") or "").strip():
            issues.append(f"ssh_target '{tid}' missing host")
        if not str(t.get("user") or "").strip():
            issues.append(f"ssh_target '{tid}' missing user")
        port = t.get("port", 22)
        if not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535):
            issues.append(f"ssh_target '{tid}' has invalid port: {port!r}")

    # 2. Validate machines, canonical IDs, unique aliases, and route references
    machine_by_id: dict[str, dict[str, Any]] = {}
    alias_owner: dict[str, str] = {}
    for idx, m in enumerate(machines):
        if not isinstance(m, dict):
            issues.append(f"machines[{idx}] must be an object")
            continue
        mid = str(m.get("id") or "").strip()
        if not mid:
            issues.append(f"machines[{idx}] missing id")
            continue
        mid_key = mid.casefold()
        if mid_key in machine_by_id:
            issues.append(f"duplicate machine id: {mid}")
        machine_by_id[mid_key] = m
        if not str(m.get("hostname") or "").strip():
            issues.append(f"machine '{mid}' missing hostname")

        # Alias uniqueness across machines
        aliases = [mid] + [str(a).strip() for a in (m.get("aliases") or []) if str(a).strip()]
        seen_local: set[str] = set()
        for al in aliases:
            al_key = al.casefold()
            if al_key in seen_local:
                continue
            seen_local.add(al_key)
            prev = alias_owner.get(al_key)
            if prev is not None and prev != mid_key:
                issues.append(f"conflicting machine alias '{al}' claimed by both '{prev}' and '{mid}'")
            else:
                alias_owner[al_key] = mid_key

        # Check ssh_target_id and authority_contract route references
        ssh_tid = str(m.get("ssh_target_id") or "").strip()
        if ssh_tid and ssh_tid not in target_by_id:
            issues.append(f"machine '{mid}' references unknown ssh_target_id '{ssh_tid}'")

        ac = m.get("authority_contract")
        if isinstance(ac, dict):
            primary_tid = str(ac.get("primary_target_id") or "").strip()
            if primary_tid and primary_tid not in target_by_id:
                issues.append(f"machine '{mid}' primary_target_id '{primary_tid}' not found in ssh_targets")
            for fb_tid in ac.get("fallback_target_ids") or []:
                fb_str = str(fb_tid).strip()
                if fb_str and fb_str not in target_by_id:
                    issues.append(f"machine '{mid}' fallback_target_id '{fb_str}' not found in ssh_targets")
                if fb_str and fb_str == primary_tid:
                    issues.append(f"machine '{mid}' lists '{fb_str}' as both primary and fallback")

    # 3. Validate ssh_target back-references to machines
    for tid, t in target_by_id.items():
        cmid = str(t.get("canonical_machine_id") or "").strip()
        if cmid and cmid.casefold() not in machine_by_id:
            issues.append(f"ssh_target '{tid}' references unknown canonical_machine_id '{cmid}'")
        fb_for = str(t.get("fallback_for") or "").strip()
        if fb_for and fb_for.casefold() not in machine_by_id:
            issues.append(f"ssh_target '{tid}' fallback_for '{fb_for}' is not a registered machine")

    # 4. Validate ssh:// roots reference known machines
    for r in roots:
        if not isinstance(r, dict):
            continue
        raw_path = str(r.get("path") or "").strip()
        if raw_path.lower().startswith("ssh://"):
            cmid = str(r.get("canonical_machine_id") or r.get("remote_id") or r.get("id") or "").strip()
            if cmid and machine_by_id and cmid.casefold() not in alias_owner:
                issues.append(f"ssh root '{r.get('id')}' references unknown machine '{cmid}'")

    # 5. Validate managed_child_ports / services port assignments if supplied
    ports_cfg = managed_ports if isinstance(managed_ports, dict) else (
        config.get("services") if isinstance(config.get("services"), dict) else None
    )
    if isinstance(ports_cfg, dict):
        front_door = ports_cfg.get("front_door")
        if front_door is not None:
            if not isinstance(front_door, int) or isinstance(front_door, bool) or not (1 <= front_door <= 65535):
                issues.append(f"invalid front_door port: {front_door!r}")
        rng = ports_cfg.get("reserved_range")
        lo = hi = None
        if isinstance(rng, list) and len(rng) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in rng):
            lo, hi = rng[0], rng[1]
            if lo < 1 or hi > 65535 or lo > hi:
                issues.append(f"invalid reserved_range: {rng!r}")
        elif rng is not None:
            issues.append(f"invalid reserved_range format: {rng!r}")
        used_ports: dict[int, str] = {}
        if isinstance(front_door, int) and not isinstance(front_door, bool):
            used_ports[front_door] = "front_door"
        for svc_name, svc_port in (ports_cfg.get("services") or {}).items():
            if not isinstance(svc_port, int) or isinstance(svc_port, bool) or not (1 <= svc_port <= 65535):
                issues.append(f"service '{svc_name}' has invalid port: {svc_port!r}")
                continue
            if svc_port in used_ports:
                issues.append(f"port conflict on {svc_port}: '{used_ports[svc_port]}' and '{svc_name}'")
            else:
                used_ports[svc_port] = str(svc_name)
            if lo is not None and hi is not None and not (lo <= svc_port <= hi):
                issues.append(f"service '{svc_name}' port {svc_port} outside reserved_range [{lo}, {hi}]")

    return {
        "ok": not issues,
        "authority": "configured_topology",
        "verified_live": False,
        "machine_count": len(machine_by_id),
        "ssh_target_count": len(target_by_id),
        "issues": issues,
    }


def resolve_machine_routes(config: dict[str, Any], machine_id: str) -> list[dict[str, Any]]:
    """Return ordered [primary, ...fallbacks] configured SSH routes for ``machine_id``.

    Purely declarative (configured topology); never implies live reachability.
    """
    key = str(machine_id or "").strip().casefold()
    if not key or not isinstance(config, dict):
        return []
    machines = [m for m in (config.get("machines") or []) if isinstance(m, dict)]
    target_by_id = {
        str(t.get("id") or "").strip(): t
        for t in (config.get("ssh_targets") or [])
        if isinstance(t, dict) and str(t.get("id") or "").strip()
    }
    matched = None
    for m in machines:
        names = {str(m.get("id") or "").strip().casefold()}
        names.update(str(a).strip().casefold() for a in (m.get("aliases") or []) if str(a).strip())
        if key in names:
            matched = m
            break
    if matched is None:
        return []

    ordered_ids: list[str] = []
    ac = matched.get("authority_contract")
    if isinstance(ac, dict):
        primary = str(ac.get("primary_target_id") or "").strip()
        if primary:
            ordered_ids.append(primary)
        for fb in ac.get("fallback_target_ids") or []:
            fb_s = str(fb).strip()
            if fb_s and fb_s not in ordered_ids:
                ordered_ids.append(fb_s)
    ssh_tid = str(matched.get("ssh_target_id") or "").strip()
    if ssh_tid and ssh_tid not in ordered_ids:
        ordered_ids.insert(0, ssh_tid)

    routes: list[dict[str, Any]] = []
    for idx, tid in enumerate(ordered_ids):
        t = target_by_id.get(tid)
        if t is None:
            continue
        routes.append({
            "route_id": tid,
            "role": "primary" if idx == 0 else "fallback",
            "host": t.get("host"),
            "port": t.get("port", 22),
            "transport": t.get("transport") or "ssh",
            "expected_hostname": t.get("expected_hostname") or matched.get("hostname"),
            "authority": "configured_topology",
            "verified_live": False,
        })
    return routes


def build_connectivity_evidence(
    machine_id: str,
    route_id: str,
    *,
    reachable: bool,
    actual_hostname: str | None = None,
    expected_hostname: str | None = None,
    permission: str | None = None,
    latency_ms: float | None = None,
    service_status: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Construct an observed connectivity evidence record distinct from configured topology."""
    exp = (expected_hostname or "").strip()
    act = (actual_hostname or "").strip()
    identity_verified = bool(reachable and act and (not exp or act.casefold() == exp.casefold()))
    identity_mismatch = bool(reachable and act and exp and act.casefold() != exp.casefold())
    effective_ok = bool(reachable and not identity_mismatch and not error)
    return {
        "authority": "observed_connectivity_evidence",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "machine_id": str(machine_id),
        "route_id": str(route_id),
        "reachable": bool(reachable),
        "expected_hostname": exp or None,
        "actual_hostname": act or None,
        "identity_verified": identity_verified,
        "identity_mismatch": identity_mismatch,
        "permission": permission,
        "latency_ms": latency_ms,
        "service_status": service_status,
        "error": error or ("hostname_identity_mismatch" if identity_mismatch else None),
        "status": "WORKING" if effective_ok else "NOT WORKING",
    }
