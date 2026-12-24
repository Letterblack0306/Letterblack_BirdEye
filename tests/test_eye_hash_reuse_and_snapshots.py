"""Tests for EYES SHA-256 hash reuse and runner-owned Workspace Snapshot & Session Evidence."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from source.indexing import eye_database, workspace_snapshot


def _setup_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    ws = tmp_path / "demo_ws"
    ws.mkdir()
    (ws / "alpha.py").write_text("print('alpha')\n", encoding="utf-8")
    (ws / "beta.txt").write_text("beta content\n", encoding="utf-8")

    eye_dir = tmp_path / "eye_Databa"
    eye_dir.mkdir()
    state_dir = tmp_path / "state"
    state_dir.mkdir()

    cfg = {
        "schema_version": 2,
        "roots": [
            {
                "id": "demo",
                "path": str(ws),
                "class": "workspace",
                "enabled": True,
                "index": True,
            }
        ],
    }
    monkeypatch.setattr(eye_database, "EYE_DATA_DIR", eye_dir)
    monkeypatch.setattr(eye_database, "load_config", lambda: cfg)
    monkeypatch.setenv("BIRDEYE_EPHEMERAL_EXECUTION", "1")
    return ws, state_dir


def test_eye_reuses_verified_sha256_without_rereading_unchanged_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _ws, _state_dir = _setup_workspace(tmp_path, monkeypatch)

    # Initial sync hashes both files
    res1 = eye_database.sync_all(roots={"demo"})
    assert res1["ok"] is True
    assert res1["rehashed"]["workspace"] == 2
    assert res1["reused_hashes"]["workspace"] == 0

    # Second sync must NOT invoke _hash_file or _file_features for unchanged files
    hash_calls: list[Path] = []
    orig_hash = eye_database._hash_file

    def tracked_hash(path: Path, max_bytes: int = 5_000_000):
        hash_calls.append(path)
        return orig_hash(path, max_bytes)

    monkeypatch.setattr(eye_database, "_hash_file", tracked_hash)

    res2 = eye_database.sync_all(roots={"demo"})
    assert res2["ok"] is True
    assert res2["reused_hashes"]["workspace"] == 2
    assert res2["rehashed"]["workspace"] == 0
    assert hash_calls == []

    # Periodic full verification (force_rehash=True) rehashes all files even when stat is unchanged
    res3 = eye_database.sync_all(roots={"demo"}, force_rehash=True)
    assert res3["ok"] is True
    assert res3["rehashed"]["workspace"] == 2
    assert res3["reused_hashes"]["workspace"] == 0
    assert len(hash_calls) == 2


def test_workspace_snapshot_handover_delta_and_retention_of_five(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ws, state_dir = _setup_workspace(tmp_path, monkeypatch)

    # Agent A enters registered workspace -> Snapshot #1 created
    watcher_calls: list[str] = []
    snap1 = workspace_snapshot.capture_or_verify_workspace_snapshot(
        "demo",
        task_id="task-a",
        agent="AgentA",
        state_root=state_dir,
        ensure_watcher=lambda wid: (watcher_calls.append(wid) or {"status": "running"}),
    )
    assert snap1["ok"] is True
    assert snap1["status"] == "snapshot_created"
    assert snap1["sequence"] == 1
    assert snap1["file_count"] == 2
    assert watcher_calls == ["demo"]

    # Re-entering with no file changes reuses Snapshot #1 and reuses EYES hashes
    snap1_again = workspace_snapshot.capture_or_verify_workspace_snapshot(
        "demo",
        task_id="task-a-2",
        agent="AgentA",
        state_root=state_dir,
    )
    assert snap1_again["ok"] is True
    assert snap1_again["status"] == "snapshot_reused"
    assert snap1_again["sequence"] == 1
    assert snap1_again["reconciliation"]["reused_hashes"] == 2
    assert snap1_again["reconciliation"]["rehashed"] == 0
    assert snap1_again["changes_since_previous"]["workspace_changed"] is False

    # Agent A adds gamma.md, modifies alpha.py, deletes beta.txt
    time.sleep(0.02)
    (ws / "gamma.md").write_text("# gamma\n", encoding="utf-8")
    (ws / "alpha.py").write_text("print('alpha v2')\n", encoding="utf-8")
    (ws / "beta.txt").unlink()

    # Agent B enters -> Snapshot #2 created with exact handover delta
    snap2 = workspace_snapshot.capture_or_verify_workspace_snapshot(
        "demo",
        task_id="task-b",
        agent="AgentB",
        state_root=state_dir,
    )
    assert snap2["ok"] is True
    assert snap2["status"] == "snapshot_created"
    assert snap2["sequence"] == 2
    delta = snap2["changes_since_previous"]
    assert delta["previous_agent"] == "AgentA"
    assert delta["previous_task_id"] == "task-a"
    assert delta["added"] == ["gamma.md"]
    assert delta["modified"] == ["alpha.py"]
    assert delta["deleted"] == ["beta.txt"]

    # Create 5 more distinct snapshots -> rolling retention keeps only last 5
    for idx in range(3, 8):
        time.sleep(0.01)
        (ws / f"step_{idx}.txt").write_text(f"step {idx}\n", encoding="utf-8")
        res = workspace_snapshot.capture_or_verify_workspace_snapshot(
            "demo", task_id=f"task-{idx}", agent="AgentB", state_root=state_dir
        )
        assert res["sequence"] == idx

    retained = workspace_snapshot.list_workspace_snapshots("demo", state_root=state_dir)
    assert len(retained) == workspace_snapshot.MAX_SNAPSHOTS_PER_WORKSPACE == 5
    assert [r["sequence"] for r in retained] == [3, 4, 5, 6, 7]


def test_unregistered_workspace_and_watcher_failure_fail_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _ws, state_dir = _setup_workspace(tmp_path, monkeypatch)

    unreg = workspace_snapshot.capture_or_verify_workspace_snapshot(
        "not-registered", state_root=state_dir
    )
    assert unreg["ok"] is False
    assert unreg["status"] == "unregistered_workspace"
    assert unreg["reconciled"] is False

    def broken_watcher(_wid: str):
        raise RuntimeError("watcher daemon unavailable")

    failed = workspace_snapshot.capture_or_verify_workspace_snapshot(
        "demo", state_root=state_dir, ensure_watcher=broken_watcher
    )
    assert failed["ok"] is False
    assert failed["status"] == "watcher_start_failed"
    assert failed["reconciled"] is False


def test_large_file_same_size_rewrite_with_restored_timestamp_is_detected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ws, state_dir = _setup_workspace(tmp_path, monkeypatch)
    big = ws / "large_asset.bin"
    # 6 MB file (> 5 MB EYES cutoff)
    big.write_bytes(b"A" * 6_000_000)
    orig_stat = big.stat()

    snap1 = workspace_snapshot.capture_or_verify_workspace_snapshot("demo", state_root=state_dir)
    assert snap1["ok"] is True
    assert snap1["skipped_summary"]["too_large"] == 1

    # Rewrite 6 MB completely with the EXACT same size AND restore the original mtime/atime
    big.write_bytes(b"B" * 6_000_000)
    import os as _os
    _os.utime(big, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))

    snap2 = workspace_snapshot.capture_or_verify_workspace_snapshot("demo", state_root=state_dir)
    assert snap2["ok"] is True
    assert snap2["status"] == "snapshot_created"
    assert "large_asset.bin" in snap2["changes_since_previous"]["modified"]


def test_periodic_full_verify_readonly_snapshot_and_session_end_phase(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ws, state_dir = _setup_workspace(tmp_path, monkeypatch)

    # Create 5 snapshots so sequence 5 triggers automatic periodic_full_verify on the next call
    for idx in range(1, 6):
        (ws / f"p_{idx}.txt").write_text(f"v{idx}\n", encoding="utf-8")
        res = workspace_snapshot.capture_or_verify_workspace_snapshot(
            "demo", task_id=f"t-{idx}", agent="AgentA", phase="session_start", state_root=state_dir
        )
        assert res["sequence"] == idx
        # Snapshot file is hardened read-only (no write bits)
        snap_path = Path(res["snapshot_path"])
        assert (snap_path.stat().st_mode & 0o222) == 0

    # End-of-session snapshot after sequence 5 triggers periodic_full_verify automatically
    end_snap = workspace_snapshot.capture_or_verify_workspace_snapshot(
        "demo", task_id="t-5", agent="AgentA", phase="session_end", force_new=True, state_root=state_dir
    )
    assert end_snap["ok"] is True
    assert end_snap["phase"] == "session_end"
    assert end_snap["reconciliation"]["periodic_full_verify"] is True
    assert end_snap["reconciliation"]["force_rehash"] is True
    assert end_snap["reconciliation"]["watcher"]["status"] != "not_checked"
    assert workspace_snapshot.is_protected_snapshot_path(end_snap["snapshot_path"], state_root=state_dir) is True


def test_session_change_receipt_compares_opening_to_closing_including_large_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ws, state_dir = _setup_workspace(tmp_path, monkeypatch)
    big = ws / "video_stub.bin"
    big.write_bytes(b"X" * 6_000_000)

    # 1. Opening snapshot at session_start
    opening = workspace_snapshot.capture_or_verify_workspace_snapshot(
        "demo", task_id="task-z", agent="AgentA", phase="session_start", state_root=state_dir
    )
    assert opening["ok"] is True

    # 2. Intermediate pre_run snapshot after adding a file
    (ws / "added_mid.py").write_text("x = 1\n", encoding="utf-8")
    mid = workspace_snapshot.capture_or_verify_workspace_snapshot(
        "demo", task_id="task-z", agent="AgentA", phase="pre_run", state_root=state_dir
    )
    assert mid["ok"] is True

    # 3. Rewrite 6 MB file (same size) and delete beta.txt before closing
    big.write_bytes(b"Y" * 6_000_000)
    (ws / "beta.txt").unlink()

    closing = workspace_snapshot.capture_or_verify_workspace_snapshot(
        "demo", task_id="task-z", agent="AgentA", phase="session_end", force_rehash=True, force_new=True, state_root=state_dir
    )
    receipt = workspace_snapshot.build_session_change_receipt("demo", "task-z", closing, state_root=state_dir)

    assert receipt["ok"] is True
    assert receipt["runner_verified"] is True
    assert receipt["proof_complete"] is True
    assert receipt["large_files_covered"] is True
    assert receipt["opening_snapshot_id"] == opening["snapshot_id"]
    assert receipt["closing_snapshot_id"] == closing["snapshot_id"]
    assert receipt["added"] == ["added_mid.py"]
    assert receipt["modified"] == ["video_stub.bin"]
    assert receipt["deleted"] == ["beta.txt"]
    assert len(receipt["receipt_sha256"]) == 64
