"""Tests for BirdEye Network, Connectivity and Machine Topology Contract."""
from __future__ import annotations

import json
from pathlib import Path

from source.adapters.network_topology import (
    build_connectivity_evidence,
    resolve_machine_routes,
    validate_network_topology,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_portable_network_template_passes_validation_with_zero_owner_leakage():
    tpl_path = REPO_ROOT / "config" / "templates" / "network.example.json"
    schema_path = REPO_ROOT / "config" / "schemas" / "network.schema.json"
    assert tpl_path.is_file()
    assert schema_path.is_file()

    raw = tpl_path.read_text(encoding="utf-8")
    # Ensure no owner-specific environment details leak into portable template
    for forbidden in ("10.78.0.", "Letterblack", "LetterBlack_Min", "prave", "agent.letterblack.net"):
        assert forbidden.lower() not in raw.lower()

    tpl = json.loads(raw)
    res = validate_network_topology(tpl)
    assert res["ok"] is True, res
    assert res["authority"] == "configured_topology"
    assert res["verified_live"] is False
    assert res["machine_count"] == 2
    assert res["ssh_target_count"] == 3


def test_route_resolution_orders_primary_then_fallback():
    tpl = json.loads((REPO_ROOT / "config" / "templates" / "network.example.json").read_text(encoding="utf-8"))
    routes = resolve_machine_routes(tpl, "workstation-b")
    assert len(routes) == 2
    assert routes[0]["route_id"] == "workstation-b-primary"
    assert routes[0]["role"] == "primary"
    assert routes[0]["verified_live"] is False
    assert routes[1]["route_id"] == "workstation-b-lan-fallback"
    assert routes[1]["role"] == "fallback"


def test_detects_alias_collision_stale_targets_and_port_conflicts():
    bad_cfg = {
        "schema_version": 2,
        "machines": [
            {
                "id": "node-a",
                "hostname": "NODE-A",
                "aliases": ["shared-alias"],
                "ssh_target_id": "missing-target",
                "authority_contract": {
                    "primary_target_id": "t1",
                    "fallback_target_ids": ["t1", "ghost-fallback"],
                },
            },
            {
                "id": "node-b",
                "hostname": "NODE-B",
                "aliases": ["shared-alias"],
            },
        ],
        "ssh_targets": [
            {"id": "t1", "host": "192.0.2.1", "user": "op", "port": 70000, "canonical_machine_id": "no-such-node"},
        ],
        "roots": [
            {"id": "orphan-root", "path": "ssh://orphan-node", "canonical_machine_id": "orphan-node"},
        ],
    }
    bad_ports = {
        "front_door": 8766,
        "reserved_range": [8767, 8799],
        "services": {"svc-a": 8766, "svc-b": 9999},
    }
    res = validate_network_topology(bad_cfg, managed_ports=bad_ports)
    assert res["ok"] is False
    joined = "\n".join(res["issues"])
    assert "conflicting machine alias 'shared-alias'" in joined
    assert "unknown ssh_target_id 'missing-target'" in joined
    assert "both primary and fallback" in joined
    assert "ghost-fallback" in joined
    assert "invalid port: 70000" in joined
    assert "unknown canonical_machine_id 'no-such-node'" in joined
    assert "unknown machine 'orphan-node'" in joined
    assert "port conflict on 8766" in joined
    assert "outside reserved_range" in joined


def test_rejects_inline_credentials_in_network_config():
    cfg_with_cred = {
        "schema_version": 2,
        "machines": [{"id": "n1", "hostname": "N1"}],
        "ssh_targets": [
            {"id": "t1", "host": "192.0.2.5", "user": "op", "port": 22, "password": "val"},
        ],
    }
    res = validate_network_topology(cfg_with_cred)
    assert res["ok"] is False
    assert any("inline credential field forbidden" in i for i in res["issues"])


def test_observed_connectivity_evidence_distinguishes_reachability_and_identity():
    # Reachable + verified identity -> WORKING
    ok_ev = build_connectivity_evidence(
        "workstation-a",
        "workstation-a-primary",
        reachable=True,
        actual_hostname="EXAMPLE-WORKSTATION-A",
        expected_hostname="EXAMPLE-WORKSTATION-A",
        permission="write_allowed",
        latency_ms=42.5,
        service_status="running",
    )
    assert ok_ev["authority"] == "observed_connectivity_evidence"
    assert ok_ev["status"] == "WORKING"
    assert ok_ev["identity_verified"] is True
    assert ok_ev["identity_mismatch"] is False

    # Wrong host identity -> NOT WORKING even when reachable
    mismatch_ev = build_connectivity_evidence(
        "workstation-a",
        "workstation-a-primary",
        reachable=True,
        actual_hostname="WRONG-HOST",
        expected_hostname="EXAMPLE-WORKSTATION-A",
    )
    assert mismatch_ev["status"] == "NOT WORKING"
    assert mismatch_ev["identity_mismatch"] is True
    assert mismatch_ev["error"] == "hostname_identity_mismatch"

    # Unreachable host -> NOT WORKING with explicit error
    down_ev = build_connectivity_evidence(
        "workstation-b",
        "workstation-b-primary",
        reachable=False,
        expected_hostname="EXAMPLE-WORKSTATION-B",
        error="connection timed out",
    )
    assert down_ev["status"] == "NOT WORKING"
    assert down_ev["reachable"] is False
    assert down_ev["identity_verified"] is False


def test_eye_query_memory_candidates_derive_dynamically_from_config():
    from source.indexing.eye_query import _windows_memory_candidates_for_config

    tpl = json.loads((REPO_ROOT / "config" / "templates" / "network.example.json").read_text(encoding="utf-8"))
    candidates = _windows_memory_candidates_for_config(tpl)
    assert "workstation-a" in candidates
    assert "workstation-b" in candidates
    assert any(path == r"C:\Users\operator\.codex\sessions" for _, path in candidates["workstation-a"])
    assert all("Letterblack" not in path and "prave" not in path for rows in candidates.values() for _, path in rows)
