"""Execution-evidence identities for BirdEye governed commands.

Implements the DOCUMENTED requirement alongside the existing workspace
receipt SHA:

  COMMAND_HASH              what was requested (normalized argv)
  DIFF_STATE_SHA256_BEFORE  exact local Git change state observed before
  DIFF_STATE_SHA256_AFTER   exact local Git change state observed after
  EXECUTION_EVIDENCE_SHA256 identity of this complete observed execution

Also separates PREEXISTING changed paths from COMMAND_INTRODUCED paths so a
PASS verdict with side effects is surfaced instead of hidden.

All functions are read-only against the workspace.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import os
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

_MAX_UNTRACKED_FILES = 500
_MAX_UNTRACKED_FILE_BYTES = 16 * 1024 * 1024  # 16 MiB per-file streaming cap
_MAX_TOTAL_HASH_BYTES = 64 * 1024 * 1024      # 64 MiB total streaming budget per capture
_HASH_CHUNK_BYTES = 65_536
_UNTRACKED_BUDGET_SECONDS = 5.0
_MAX_RECEIPT_PATHS = 100  # display cap only; hashes and diffs use the full sets


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_file_streaming(
    file_path: Path,
    *,
    max_bytes: int,
    deadline: float | None = None,
) -> tuple[str, int]:
    """Stream-hash a regular file in bounded chunks without loading it into memory."""
    size = file_path.stat().st_size
    if size > max_bytes:
        return "TOO_LARGE", 0
    digest = hashlib.sha256()
    total = 0
    with file_path.open("rb") as handle:
        while True:
            if deadline is not None and time.monotonic() > deadline:
                return "NOT_CAPTURED", total
            chunk = handle.read(_HASH_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                return "TOO_LARGE", total
            digest.update(chunk)
    return digest.hexdigest(), total


def _sha256_text(text: str) -> str:
    return _sha256(text.encode("utf-8"))


def _canonical_sha256(value: Any) -> str:
    return _sha256_text(json.dumps(value, sort_keys=True, ensure_ascii=False))


class EvidenceCaptureError(RuntimeError):
    """Git evidence could not be observed completely."""


def _git(root: Path, *args: str, timeout: int = 30) -> tuple[int, str]:
    proc = None
    try:
        popen_kwargs: dict[str, Any] = {
            "cwd": str(root),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "shell": False,
            "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
        }
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(["git", "-C", str(root), *args], **popen_kwargs)
        stdout, _ = proc.communicate(timeout=timeout)
        return proc.returncode, stdout
    except subprocess.TimeoutExpired as exc:
        if proc is not None:
            _kill_tree(proc)
            try:
                proc.communicate(timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                pass
        raise EvidenceCaptureError(f"git {args[0]} timed out after {timeout}s") from exc
    except OSError as exc:
        raise EvidenceCaptureError(f"git {args[0]} could not run: {exc}") from exc


def _required_git(root: Path, *args: str) -> str:
    code, output = _git(root, *args)
    if code != 0:
        raise EvidenceCaptureError(f"git {args[0]} failed with exit code {code}")
    return output


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill a subprocess and its descendant tree on Windows and POSIX."""
    if proc.poll() is not None:
        return
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    elif os.name != "nt":
        import signal
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def is_git_repository(root: Path) -> bool:
    code, out = _git(root, "rev-parse", "--is-inside-work-tree")
    return code == 0 and out.strip() == "true"


def _changed_paths(root: Path) -> list[str]:
    out = _required_git(root, "status", "--porcelain", "-uall", "-z")
    entries = out.split("\0")
    paths: list[str] = []
    idx = 0
    while idx < len(entries):
        entry = entries[idx]
        idx += 1
        if len(entry) < 4:
            continue
        status = entry[:2]
        path = entry[3:]
        if path:
            paths.append(path)
        # In porcelain -z, renames/copies emit a second NUL-terminated original path.
        if ("R" in status or "C" in status) and idx < len(entries):
            idx += 1
    return paths


def capture_diff_state(root: Path) -> dict[str, Any]:
    """Capture Git state, or explicitly mark incomplete evidence unverified."""
    try:
        return _capture_diff_state(root)
    except (EvidenceCaptureError, OSError, subprocess.TimeoutExpired) as exc:
        return {
            "is_repository": True,
            "verified": False,
            "error": f"EVIDENCE_CAPTURE_FAILED: {exc}",
            "changed_paths": [],
        }


def _capture_diff_state(root: Path) -> dict[str, Any]:
    """Deterministic canonical local-diff identity for a Git worktree."""
    if not is_git_repository(root):
        return {"is_repository": False}

    head = _required_git(root, "rev-parse", "HEAD")
    branch_out = _required_git(root, "rev-parse", "--abbrev-ref", "HEAD")
    unstaged = _required_git(root, "diff", "--no-ext-diff")
    staged = _required_git(root, "diff", "--cached", "--no-ext-diff")

    untracked: list[dict[str, str]] = []
    truncated = False
    # Stream the NUL-delimited listing so Unicode filenames are lossless and a huge
    # untracked set (e.g. a home-directory repo) cannot stall capture.
    deadline = time.monotonic() + _UNTRACKED_BUDGET_SECONDS
    proc = None
    try:
        proc = subprocess.Popen(
            ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "-z"],
            cwd=str(root),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        lines: list[str] = []
        # git may emit nothing until its walk completes; a timer enforces the budget.
        killer = threading.Timer(_UNTRACKED_BUDGET_SECONDS, _kill_tree, args=(proc,))
        killer.daemon = True
        killer.start()
        pending = b""
        while True:
            chunk = proc.stdout.read(8192)  # type: ignore[union-attr]
            if not chunk:
                break
            pending += chunk
            parts = pending.split(b"\0")
            pending = parts.pop()
            for raw_entry in parts:
                if not raw_entry:
                    continue
                if len(lines) >= _MAX_UNTRACKED_FILES or time.monotonic() > deadline:
                    truncated = True
                    break
                lines.append(raw_entry.decode("utf-8", errors="surrogateescape"))
            if truncated:
                break
        if pending and not truncated:
            if len(lines) >= _MAX_UNTRACKED_FILES or time.monotonic() > deadline:
                truncated = True
            else:
                lines.append(pending.decode("utf-8", errors="surrogateescape"))
        killer.cancel()
        if proc.poll() is None:
            proc.wait(timeout=5)
        if proc.returncode not in (0, None) and not truncated:
            truncated = True  # killed by budget timer or git error: listing incomplete
    except (OSError, subprocess.TimeoutExpired):
        lines = []
        truncated = True
    finally:
        if proc is not None:
            if proc.poll() is None:
                _kill_tree(proc)
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            if proc.stdout:
                proc.stdout.close()
    hash_budget = _MAX_TOTAL_HASH_BYTES
    hash_deadline = time.monotonic() + _UNTRACKED_BUDGET_SECONDS
    untracked_hash_cache: dict[str, str] = {}
    for path in lines:
        file_path = root / path
        try:
            cap = min(hash_budget, _MAX_UNTRACKED_FILE_BYTES)
            digest, consumed = _hash_file_streaming(
                file_path,
                max_bytes=cap,
                deadline=hash_deadline,
            )
            hash_budget = max(0, hash_budget - consumed)
            untracked.append({"path": path, "sha256": digest})
            untracked_hash_cache[path] = digest
        except OSError:
            untracked.append({"path": path, "sha256": "UNREADABLE"})
            untracked_hash_cache[path] = "UNREADABLE"
    incomplete = truncated or any(
        item["sha256"] in {"UNREADABLE", "TOO_LARGE", "NOT_CAPTURED"}
        for item in untracked
    )
    # Observe dirty regular files without following symlinks or escaping the root.
    dirty_hashes = {}
    paths = _required_git(root, "diff", "--name-only", "-z", "HEAD").split("\0")
    paths = sorted(set(filter(None, paths)) | {item["path"] for item in untracked})
    budget = _MAX_TOTAL_HASH_BYTES
    root_resolved = root.resolve()
    for rel in paths[:_MAX_UNTRACKED_FILES]:
        path = root / rel
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(root_resolved):
                dirty_hashes[rel] = "UNSUPPORTED_PATH"
            elif not path.exists():
                dirty_hashes[rel] = "ABSENT"
            elif not path.is_file():
                dirty_hashes[rel] = "NOT_CAPTURED"
            elif rel in untracked_hash_cache and untracked_hash_cache[rel] not in {"TOO_LARGE", "NOT_CAPTURED"}:
                dirty_hashes[rel] = untracked_hash_cache[rel]
            else:
                cap = min(budget, _MAX_UNTRACKED_FILE_BYTES)
                digest, consumed = _hash_file_streaming(
                    path,
                    max_bytes=cap,
                    deadline=hash_deadline,
                )
                budget = max(0, budget - consumed)
                dirty_hashes[rel] = "NOT_CAPTURED" if digest == "TOO_LARGE" else digest
        except OSError:
            dirty_hashes[rel] = "UNREADABLE"
    canonical = {
        "head": head.strip(),
        "unstaged_patch_sha256": _sha256_text(unstaged),
        "staged_patch_sha256": _sha256_text(staged),
        "untracked": sorted(untracked, key=lambda item: item["path"]),
        "untracked_truncated": truncated,
    }
    return {
        "is_repository": True,
        "verified": not incomplete,
        "error": "Incomplete untracked file capture" if incomplete else None,
        "head": canonical["head"],
        "branch": branch_out.strip() or None,
        "changed_paths": _changed_paths(root),
        "dirty_file_sha256": dirty_hashes,
        "dirty_file_hashes_truncated": len(paths) > _MAX_UNTRACKED_FILES,
        "unstaged_patch_sha256": canonical["unstaged_patch_sha256"],
        "staged_patch_sha256": canonical["staged_patch_sha256"],
        "untracked_count": len(canonical["untracked"]),
        "untracked_truncated": truncated,
        "diff_state_sha256": _canonical_sha256(canonical),
    }


def empty_diff_state() -> dict[str, Any]:
    return {
        "is_repository": False,
        "verified": False,
        "error": "No Git worktree evidence available",
        "head": None,
        "branch": None,
        "changed_paths": [],
        "diff_state_sha256": _sha256_text("non-repository"),
    }


def build_execution_receipt(
    *,
    root: Path,
    argv: Sequence[str],
    exit_code: int | None,
    timed_out: bool,
    stdout: str,
    stderr: str,
    started_at: str,
    completed_at: str,
    elapsed_seconds: float,
    before: dict[str, Any],
    after: dict[str, Any],
) -> dict[str, Any]:
    """Build the full before/after execution evidence receipt."""
    before_paths = set(before.get("changed_paths") or [])
    after_paths = set(after.get("changed_paths") or [])
    introduced = sorted(after_paths - before_paths)
    removed = sorted(before_paths - after_paths)

    command_hash = _canonical_sha256({"argv": list(argv)})
    stdout_sha = _sha256_text(stdout)
    stderr_sha = _sha256_text(stderr)
    observed_change = (
        before.get("diff_state_sha256") != after.get("diff_state_sha256")
        or bool(introduced)
        or bool(removed)
    )
    changed_by_command = observed_change

    evidence_verified = all(
        state.get("verified") is True and state.get("is_repository") is True
        and not state.get("error") and not state.get("untracked_truncated")
        and bool(state.get("head")) and bool(state.get("diff_state_sha256"))
        for state in (before, after)
    )
    canonical_receipt = {
        "evidence_status": "VERIFIED" if evidence_verified else "UNVERIFIED",
        "evidence_errors": [state["error"] for state in (before, after) if state.get("error")],
        "command_hash": command_hash,
        "argv": list(argv),
        "exit_code": exit_code,
        "timed_out": timed_out,
        "stdout_sha256": stdout_sha,
        "stderr_sha256": stderr_sha,
        "started_at": started_at,
        "completed_at": completed_at,
        "elapsed_seconds": elapsed_seconds,
        "before": {k: before.get(k) for k in ("head", "branch", "diff_state_sha256", "dirty_file_sha256", "dirty_file_hashes_truncated")},
        "after": {k: after.get(k) for k in ("head", "branch", "diff_state_sha256", "dirty_file_sha256", "dirty_file_hashes_truncated")},
        "workspace_changed_by_command": changed_by_command,
        "command_introduced_paths": introduced,
        "command_removed_paths": removed,
    }

    return {
        **canonical_receipt,
        "preexisting_changed_paths": sorted(before_paths)[:_MAX_RECEIPT_PATHS],
        "preexisting_changed_paths_count": len(before_paths),
        "changed_paths_after": sorted(after_paths)[:_MAX_RECEIPT_PATHS],
        "changed_paths_after_count": len(after_paths),
        "workspace_changed_during_execution": observed_change,
        "observed_introduced_paths": introduced,
        "observed_removed_paths": removed,
        "mutation_attribution": "observed_unattributed" if observed_change else "none_observed",
        "concurrent_dirty_state_detected": bool(before_paths),
        **(
            {
                "mutation_attribution_note": (
                    "Before/after Git snapshots establish only that the workspace changed during "
                    "the execution window, not causal attribution to this command; concurrent edits may be present."
                ),
                **(
                    {
                        "concurrent_change_warning": (
                            f"Workspace already had {len(before_paths)} preexisting dirty path(s) before execution "
                            f"and changed during the window; verify which changes belong to this command vs concurrent edits."
                        )
                    }
                    if before_paths
                    else {}
                ),
            }
            if observed_change
            else {}
        ),
        "overall_evidence": (
            "UNVERIFIED" if not evidence_verified
            else "FAILED" if timed_out or exit_code != 0
            else "REVIEW" if changed_by_command
            else "PROVEN"
        ),
        "execution_evidence_sha256": _canonical_sha256(canonical_receipt),
    }


def _inspection_output(root: Path, argv: list[str], host: str) -> str | None:
    """Recompute supported observations. Never trust a caller's read-only label."""
    import ast

    if argv in (["hostname"], ["hostname.exe"]):
        return host
    if len(argv) == 2 and argv[1] == "--version":
        import platform
        import sys
        if argv[0] in {"python", "python.exe", "python3", sys.executable}:
            return "Python " + platform.python_version()
    if argv == ["pwd"]:
        return str(root)
    if (len(argv) != 4 or argv[0] not in {"python", "python3", "python.exe"}
            or argv[1:3] != ["-B", "-c"] or len(argv[3]) > 2048):
        return None
    code = ast.parse(argv[3])
    if ast.dump(code) == ast.dump(ast.parse(
            "import os,socket; print(socket.gethostname(),os.getcwd())")):
        return f"{host} {root}"
    # Accept only a literal file operand in this exact digest observation.
    template = ast.parse(
        "import pathlib,hashlib,socket; p=pathlib.Path(''); "
        "print(socket.gethostname(),hashlib.sha256(p.read_bytes()).hexdigest())")
    if len(code.body) != 3 or not isinstance(code.body[1], ast.Assign):
        return None
    call = code.body[1].value
    if not isinstance(call, ast.Call) or len(call.args) != 1:
        return None
    operand = call.args[0]
    if not isinstance(operand, ast.Constant) or not isinstance(operand.value, str):
        return None
    template.body[1].value.args[0] = operand
    if ast.dump(code) != ast.dump(template):
        return None
    path = (root / operand.value).resolve(strict=True)
    source = Path(__file__).resolve().parents[1]
    if not (path.is_relative_to(root) or path.is_relative_to(source)):
        return None
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        return None
    return f"{host} {_sha256(path.read_bytes())}"


def _verify_inspection(root, result, stdout, stderr, machine, intent):
    import socket

    host = socket.gethostname()
    if (not machine or host.casefold() != machine.casefold() or not intent
            or result["exit_code"] != 0 or result["timed_out"] or stderr):
        return False
    expected = _inspection_output(root, result["argv"], host)
    if expected is None or stdout not in (expected + "\n", expected + "\r\n"):
        return False
    evidence = result["execution_evidence"]
    rebuilt = build_execution_receipt(
        root=root, argv=result["argv"], stdout=stdout, stderr=stderr,
        before=empty_diff_state(), after=empty_diff_state(),
        **{k: result[k] for k in ("exit_code", "timed_out", "started_at",
                                  "completed_at", "elapsed_seconds")})
    if rebuilt != evidence:
        return False
    binding = {"host": host, "workspace": result["workspace"], "intent": intent,
               "observation_sha256": evidence["execution_evidence_sha256"]}
    evidence.update(inspection=binding, evidence_status="VERIFIED", evidence_errors=[],
                    overall_evidence="PROVEN", execution_evidence_sha256=_canonical_sha256(binding))
    return True


def _verify_non_git_command(result: dict[str, Any], stdout: str, stderr: str, machine: str, intent: str) -> bool:
    import socket

    host = socket.gethostname()
    if (not machine or host.casefold() != machine.casefold() or not intent
            or result["exit_code"] != 0 or result["timed_out"]):
        return False
    evidence = result["execution_evidence"]
    rebuilt = build_execution_receipt(
        root=Path("."), argv=result["argv"], stdout=stdout, stderr=stderr,
        before=empty_diff_state(), after=empty_diff_state(),
        **{k: result[k] for k in ("exit_code", "timed_out", "started_at",
                                  "completed_at", "elapsed_seconds")})
    if rebuilt != evidence:
        return False
    binding = {"host": host, "workspace": result["workspace"], "intent": intent,
               "command_hash": evidence["command_hash"],
               "stdout_sha256": evidence["stdout_sha256"],
               "stderr_sha256": evidence["stderr_sha256"],
               "observation_sha256": evidence["execution_evidence_sha256"]}
    evidence.update(non_git_verification=binding, evidence_status="VERIFIED", evidence_errors=[],
                    overall_evidence="PROVEN", execution_evidence_sha256=_canonical_sha256(binding))
    return True


def evaluate_execution(root: Path, result: dict[str, Any], *, evaluation_id: str,
                       requirement_id: str | None, before_state: dict[str, Any],
                       stdout: str, stderr: str, git_enabled: bool = True,
                       machine: str = "", intent: str = "") -> dict[str, Any]:
    """Check observed execution only. A project requirement needs its own acceptance proof."""
    from source.evidence.evaluation_contract import validate_result

    evidence = result["execution_evidence"]
    observed = {}
    reason = (evidence.get("error") or "; ".join(evidence.get("evidence_errors") or [])
              or "Missing or incomplete workspace evidence")
    verified = False
    inspection = False
    non_git_verified = False
    if git_enabled is False and not requirement_id and before_state.get("is_repository") is False:
        try:
            inspection = _verify_inspection(root, result, stdout, stderr, machine, intent)
        except (KeyError, TypeError, ValueError, OSError, SyntaxError, RecursionError):
            inspection = False
    if not inspection and git_enabled is False and before_state == {"is_repository": False} and requirement_id != "revision":
        try:
            non_git_verified = _verify_non_git_command(result, stdout, stderr, machine, intent)
        except (KeyError, TypeError, ValueError, OSError, RecursionError):
            non_git_verified = False
    if inspection:
        verified = True
        reason = "Host and independently recomputed inspection output matched"
    elif non_git_verified:
        verified = True
        reason = "Command, host, and output hashes verified in non-Git workspace"
    elif evidence.get("evidence_status") == "VERIFIED":
        try:
            # Re-read the target independently of the command and receipt producer.
            observed = capture_diff_state(root)
            after = evidence["after"]
            before = evidence["before"]
            canonical = {key: evidence[key] for key in (
                "evidence_status", "evidence_errors", "command_hash", "argv", "exit_code",
                "timed_out", "stdout_sha256", "stderr_sha256", "started_at", "completed_at",
                "elapsed_seconds", "before", "after", "workspace_changed_by_command",
                "command_introduced_paths", "command_removed_paths",
            )}
            verified = (
                _canonical_sha256(canonical) == evidence["execution_evidence_sha256"]
                and not evidence["evidence_errors"] and not evidence.get("error")
                and all(evidence[k] == result[k] for k in (
                    "argv", "exit_code", "timed_out", "started_at", "completed_at", "elapsed_seconds"))
                and evidence["command_hash"] == _canonical_sha256({"argv": result["argv"]})
                and evidence["stdout_sha256"] == _sha256_text(stdout)
                and evidence["stderr_sha256"] == _sha256_text(stderr)
                and before_state.get("verified") is True
                and all(before[key] == before_state.get(key) for key in ("head", "branch", "diff_state_sha256", "dirty_file_sha256", "dirty_file_hashes_truncated"))
                and observed.get("verified") is True and observed.get("is_repository") is True
                and not observed.get("error") and not observed.get("untracked_truncated")
                and all(state.get("head") and state.get("diff_state_sha256") for state in (before, after))
                and all(after[key] == observed.get(key) for key in ("head", "branch", "diff_state_sha256", "dirty_file_sha256", "dirty_file_hashes_truncated"))
                and evidence["workspace_changed_by_command"] is (
                    before["diff_state_sha256"] != after["diff_state_sha256"]
                    or set(before_state["changed_paths"]) != set(observed["changed_paths"]))
                and evidence["overall_evidence"] == (
                    "FAILED" if result["timed_out"] or result["exit_code"] != 0 else
                    "REVIEW" if evidence["workspace_changed_by_command"] else "PROVEN")
            )
            reason = "Workspace observation matched" if verified else "Receipt or workspace changed"
        except (KeyError, TypeError, ValueError, OSError, EvidenceCaptureError, subprocess.TimeoutExpired) as exc:
            reason = f"Cannot verify receipt against workspace: {exc}"
    failed = result["timed_out"] or result["exit_code"] != 0
    status = "FAIL" if failed else "PASS" if verified else "UNVERIFIED"
    return validate_result({
        "schema_version": "1", "evaluation_id": evaluation_id,
        "project_id": result["workspace"], "requirement_id": "runtime.command_observation",
        "task_requirement_id": requirement_id,
        "runner": "execution_evidence", "scope": "host_and_output" if (inspection or non_git_verified) else "command_and_git_observation",
        "source_revision": observed.get("head") or "unavailable",
        "status": status, "reconciled": verified,
        "reason": ("Command failed or timed out. " if failed else "") + reason,
        "evidence": [
            {"kind": "execution_receipt", "reference": evidence["execution_evidence_sha256"]},
            ({"kind": "output_sha256", "reference": evidence["stdout_sha256"]} if (inspection or non_git_verified)
             else {"kind": "git_state", "reference": observed["diff_state_sha256"]}),
        ] if verified else [],
    })


def _read_ledger_task_mode(state: Path, task_id: str) -> tuple[bool, str | None, list[str]]:
    """Read-only lookup of whether a ledger task is a contract or execution-tracking task."""
    from contextlib import closing

    db_path = state / "project_ledger.sqlite3"
    if not db_path.is_file():
        return False, None, []
    try:
        uri = db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT owner, requirements_json, evidence_json FROM tasks WHERE task_id=?",
                (task_id,),
            ).fetchone()
    except (OSError, sqlite3.Error, ValueError):
        return False, None, []
    if row is None:
        return False, None, []
    try:
        requirements = json.loads(str(row["requirements_json"] or "[]"))
        evidence = json.loads(str(row["evidence_json"] or "{}"))
    except (TypeError, ValueError):
        return True, "contract", []
    if not isinstance(requirements, list):
        requirements = []
    if not isinstance(evidence, dict):
        evidence = {}
    is_contract = (
        evidence.get("task_mode") == "contract"
        or bool(requirements)
        or "acceptance" in evidence
        or bool(row["owner"])
    )
    req_ids = [r for r in requirements if isinstance(r, str) and r.strip()]
    return True, ("contract" if is_contract else "execution_tracking"), req_ids


def task_snapshot(config: Path, state: Path, root: Path, workspace: str,
                  task_id: str | None, requirement_id: str | None, *, allow_completed: bool = False) -> dict[str, Any]:
    """Only owner-pinned ledger events may define expected effects."""
    from source.core.project_ledger import ProjectLedger

    if not task_id:
        return {"reason": "No task ID"}
    found_task, task_mode, task_requirements = _read_ledger_task_mode(state, task_id)
    if found_task and task_mode == "execution_tracking":
        return {
            "contract_applicable": False,
            "reason": "No acceptance contract is registered for this execution-tracking task",
        }
    try:
        gov_path = config.with_name("governance.json")
        if not gov_path.is_file():
            return {
                "reason": "No governance policy file available for task owner approval",
                "contract_state": "unsigned",
                "task_requirements": task_requirements,
            }
        policy = json.loads(gov_path.read_text(encoding="utf-8-sig"))
        signatures = policy.get("task_owner_signatures") if isinstance(policy, dict) else None
        signature = signatures.get(task_id) if isinstance(signatures, dict) else None
        if not isinstance(signature, str) or len(signature) != 128:
            return {
                "reason": "No owner approval signature registered for task",
                "contract_state": "unsigned",
                "task_requirements": task_requirements,
            }
        contract = ProjectLedger.approved_task(state, task_id, workspace, signature, allow_completed=allow_completed)
        checks = contract["acceptance"]
        ids = contract["requirements"]
        if (not isinstance(ids, list) or not ids or any(not isinstance(k, str) or not k.strip() for k in ids)
                or len(set(ids)) != len(ids) or (requirement_id and requirement_id not in ids)
                or set(checks) != {"root", "source_revision", "artifacts"}
                or checks["root"] != str(root.resolve())
                or not isinstance(checks["artifacts"], dict) or set(checks["artifacts"]) - set(ids)):
            return {"reason": "Task scope or acceptance coverage mismatch"}
        files = {key: _artifact_hash(root, checks["artifacts"].get(key)) for key in ids}
        observed = capture_diff_state(root)
        if not observed.get("verified") or observed.get("head") != checks["source_revision"]:
            return {"reason": "Stale revision or incomplete Git evidence"}
        return {"contract": contract, "files": files, "diff": observed["diff_state_sha256"]}
    except (ImportError, OSError, sqlite3.Error, ValueError, TypeError, KeyError, RecursionError) as exc:
        return {"reason": "Unavailable or untrusted task contract: " + type(exc).__name__}


def _artifact_hash(root: Path, check: Any) -> str:
    """Never follow links or read devices, directories or oversized artifacts."""
    import os
    import re
    import stat

    try:
        if not isinstance(check, dict):
            return "invalid"
        deletion = set(check) == {"path", "absent"} and check["absent"] is True
        if not deletion and (set(check) != {"path", "sha256"}
                             or not re.fullmatch("[0-9a-f]{64}", check["sha256"])):
            return "invalid"
        name = check["path"]
        if not isinstance(name, str):
            return "invalid"
        path = root.resolve()
        reserved = getattr(os.path, "isreserved", lambda part: Path(part).is_reserved())
        for part in name.split("/"):
            if (not part or part.endswith((" ", ".")) or part.lower() == ".git"
                    or any(c in part for c in ("\\", ":", chr(0))) or reserved(part)):
                return "invalid"
            path = path / part
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                return "invalid"
        try:
            info = path.stat()
        except FileNotFoundError:
            return "missing"
        listed = _required_git(root, "--literal-pathspecs", "ls-files", "--cached", "--others",
                               "--exclude-standard", "--", name)
        if listed.strip() != name:
            return "invalid"
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _MAX_UNTRACKED_FILE_BYTES:
            return "invalid"
        with path.open("rb") as stream:
            data = stream.read(_MAX_UNTRACKED_FILE_BYTES + 1)
        return _sha256(data) if len(data) == info.st_size and info.st_mtime_ns == path.stat().st_mtime_ns else "invalid"
    except (OSError, ValueError, TypeError, AttributeError, EvidenceCaptureError, subprocess.TimeoutExpired):
        return "invalid"


def completion_summary(evaluations: list[dict[str, Any]], requirement_id: str | None) -> dict[str, Any]:
    """Command observations cannot stand in for a project-owned acceptance result."""
    from source.evidence.evaluation_contract import summarize

    required = [ev["evaluation_id"] for ev in evaluations]
    if requirement_id:
        # A caller-supplied ID is lineage, never a trusted project verdict.
        required.append("requirement:" + requirement_id)
    return summarize(evaluations, required)


def task_summary(history, request, steps, before, after):
    """Extend the command summary with independent checks from this execution only."""
    from source.evidence.evaluation_contract import summarize

    commands = [step["evaluation"] for step in steps]
    contract = before.get("contract")
    execution = history.execution_id
    context = {"scope": "task_acceptance", "task_id": request.task_id, "execution_id": execution,
               "task_closed": False,
               "failed_command_ids": [ev["evaluation_id"] for ev in commands if ev["status"] == "FAIL"]}
    if not contract or contract != after.get("contract"):
        if before.get("contract_applicable") is False:
            return {
                **context,
                "status": "NOT_APPLICABLE",
                "contract_applicable": False,
                "reason": before.get("reason", "No acceptance contract registered"),
                "outcomes": {},
                "requirements": [],
            }
        reason = before.get("reason", "Contract changed during execution")
        ids = contract["requirements"] if contract else ([request.requirement_id] if request.requirement_id else [])
        return {**context, "status": "NOT WORKING", "reason": reason,
                "outcomes": {"requirement:" + k: "NOT WORKING" for k in ids},
                "requirements": [{"requirement_id": k, "status": "NOT WORKING", "reason": reason,
                                  "audit_finding": "UNVERIFIED", "acceptance_satisfied": False}
                                 for k in ids]}

    checks = contract["acceptance"]
    revision = checks["source_revision"]
    records = []
    verified = bool(commands) and all(
        ev["status"] == "PASS" and ev["reconciled"] and ev["source_revision"] == revision
        and ev["project_id"] == request.workspace and ev["task_requirement_id"] == request.requirement_id
        and ev["evaluation_id"] == f"{execution}:{step.get('index', index)}"
        and step["execution_evidence"]["before"]["head"] == revision
        and ev["evidence"][0]["reference"] == step["execution_evidence"]["execution_evidence_sha256"]
        for index, (ev, step) in enumerate(zip(commands, steps), 1)
    )
    if verified:
        previous = before["diff"]
        for step in steps:
            observation = step["execution_evidence"]
            if observation["before"]["diff_state_sha256"] != previous:
                verified = False
            previous = observation["after"]["diff_state_sha256"]
        verified = verified and previous == after["diff"]
    for key in contract["requirements"]:
        check = checks["artifacts"].get(key)
        old, new = before["files"][key], after["files"][key]
        status = "UNVERIFIED"
        if not verified:
            reason = "Command evidence or revision mismatch"
        elif "invalid" in (old, new):
            reason = "Unsupported or unsafe artifact check"
        elif check.get("absent") is True:
            if new != "missing":
                status, reason = "FAIL", "Artifact still present"
            elif old == "missing" or before["diff"] == after["diff"]:
                reason = "No fresh removal"
            else:
                status, reason = "PASS", "Observed expected removal"
        elif new == "missing":
            reason = "Expected artifact missing"
        elif new != check["sha256"]:
            status, reason = "FAIL", "Artifact digest mismatch"
        elif old == new:
            reason = "Artifact predates execution"
        elif before["diff"] == after["diff"]:
            reason = "No verified Git change"
        else:
            status, reason = "PASS", "Observed expected artifact change"
        records.append({
            "schema_version": "1", "evaluation_id": "requirement:" + key,
            "project_id": request.workspace, "requirement_id": key, "source_revision": commands[-1]["source_revision"],
            "runner": "execution_evidence", "status": status, "reason": reason,
            "audit_finding": status,
            "before": old, "after": new, "criterion": check,
            "evidence": [{"kind": "task_contract", "reference": contract["payload_sha256"]},
                         {"kind": "execution", "reference": execution}]
                        + [item for ev in commands for item in ev["evidence"]],
        })
    # LBE matches by kind, so a passing artifact must never cover a sibling.
    from dataclasses import asdict
    from lbe_guard_inspector.runtime.completion_gate import (
        CompletionEvidence, CompletionEvidenceStatus, CompletionRequirement,
        TaskCompletionContract, evaluate_completion,
    )

    requirements = tuple(CompletionRequirement(key, "artifact:" + key) for key in contract["requirements"])
    items = [CompletionEvidence(
        evidence_id=execution + ":" + record["evaluation_id"],
        kind="artifact:" + record["requirement_id"],
        status=(CompletionEvidenceStatus.STALE if record["status"] == "UNVERIFIED"
                else CompletionEvidenceStatus(record["status"])),
        source="execution_evidence", details=record,
    ) for record in records]
    decision = evaluate_completion(contract=TaskCompletionContract(requirements),
                                   evidence=items, claimed_complete=False)
    for record in records:
        key = record["requirement_id"]
        record["status"] = ("FAIL" if key in decision.failed_requirement_ids else
                            "PASS" if key in decision.satisfied_requirement_ids else "UNVERIFIED")
    required = [ev["evaluation_id"] for ev in commands] + ["requirement:" + r.requirement_id for r in requirements]
    summary = summarize(commands + records, required)
    # Keep command diagnostics internal. Task verdicts are never raw evidence states.
    for record in records:
        record["acceptance_satisfied"] = record["status"] == "PASS"
        record["status"] = "WORKING" if record["acceptance_satisfied"] else "NOT WORKING"
    gate = {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(decision).items()}
    gate.pop("verdict")
    working = summary["status"] == "PASS" and len(records) == len(contract["requirements"])
    gate["status"] = "WORKING" if working else "NOT WORKING"
    return {**context, "status": gate["status"], "completion_gate": gate,
            "outcomes": {r["evaluation_id"]: r["status"] for r in records},
            "ledger_event_id": contract["event_id"], "requirements": records}


def sequence_receipt(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Retain each observation, including failed captures and continued failures."""
    evaluations = [step["evaluation"] for step in results]
    summary = completion_summary(evaluations, None)
    steps = [{key: step[key] for key in (
        "index", "step_id", "execution_evidence", "evaluation", "reconciliation", "exit_code", "timed_out",
        "stdout", "stderr", "stdout_chars", "stderr_chars", "stdout_truncated", "stderr_truncated"
    )} for step in results]
    verified = bool(steps) and all(step["reconciliation"]["performed"] for step in steps)
    failed = next((s for s in results if s["timed_out"] or s["exit_code"] != 0), None)
    changed = any(s["reconciliation"]["changed"] for s in steps)
    return {
        "steps": steps,
        "elapsed_seconds": sum(s["elapsed_seconds"] for s in results),
        "evaluation": {**summary, "scope": "command_and_git_observation"},
        "argv": results[-1]["argv"],
        "completed_at": results[-1]["completed_at"],
        "exit_code": (failed or results[-1])["exit_code"],
        "timed_out": any(s["timed_out"] for s in steps),
        "workspace_changed_by_command": changed,
        "workspace_changed_during_execution": changed,
        "mutation_attribution": "observed_unattributed" if changed else "none_observed",
        **(
            {
                "mutation_attribution_note": (
                    "Before/after Git snapshots establish only that the workspace changed during "
                    "the execution window, not causal attribution to this sequence; concurrent edits may be present."
                )
            }
            if changed
            else {}
        ),
        "evidence_status": "VERIFIED" if verified else "UNVERIFIED",
        "overall_evidence": ("FAILED" if failed else "UNVERIFIED" if summary["status"] != "PASS"
                             else "REVIEW" if changed else "PROVEN"),
        "execution_evidence_sha256": _canonical_sha256(steps),
    }


# ---- Chronological execution history (Cline-style runtime events) ----

class ExecutionHistory:
    """Structured, ordered runtime events for one BirdEye execution.

    Events are held in memory and persisted as JSONL at finalize time:
      <state_root>/executions/<execution_id>/events.jsonl
    The persisted file's sha256 becomes event_history_sha256.
    """

    def __init__(self, state_root: Path, workspace: str, argv: Sequence[str]):
        self.execution_id = f"bird-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
        self.workspace = workspace
        self._sequence = 0
        self._events: list[dict[str, Any]] = []
        self.emit("execution.started", argv=list(argv))

    def emit(self, event: str, **payload: Any) -> dict[str, Any]:
        self._sequence += 1
        entry = {
            "execution_id": self.execution_id,
            "sequence": self._sequence,
            "event": event,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **payload,
        }
        self._events.append(entry)
        return entry

    def finalize(self, state_root: Path, receipt: dict[str, Any]) -> dict[str, Any]:
        self.emit("execution.receipt",
                  exit_code=receipt.get("exit_code"),
                  overall_evidence=receipt.get("overall_evidence"),
                  execution_evidence_sha256=receipt.get("execution_evidence_sha256"))
        out_dir = Path(state_root) / "executions" / self.execution_id
        out_dir.mkdir(parents=True, exist_ok=True)
        events_file = out_dir / "events.jsonl"
        payload = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self._events)
        events_file.write_bytes(payload.encode("utf-8"))
        receipt_file = out_dir / "receipt.json"
        event_history_sha256 = _sha256_text(payload)
        bound_receipt = {**receipt, "execution_id": self.execution_id, "workspace": self.workspace,
                         "event_history_sha256": event_history_sha256}
        bound_receipt["receipt_sha256"] = _canonical_sha256(bound_receipt)
        receipt_file.write_text(json.dumps(bound_receipt, indent=2, ensure_ascii=False), encoding="utf-8")
        return {
            "execution_id": self.execution_id,
            "events_path": str(events_file),
            "receipt_path": str(receipt_file),
            "receipt_sha256": bound_receipt["receipt_sha256"],
            "event_count": len(self._events),
            "event_history_sha256": event_history_sha256,
        }
