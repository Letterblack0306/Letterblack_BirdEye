"""Automated commit & push gate for proven-working BirdEye changes.

Enforces four mechanical gates before creating a commit or pushing:
1. Explicit file scope (rejects secret-type files; never sweeps unrelated dirty files).
2. Real test execution (--test-cmd must exit 0; never trusts a self-declared claim).
3. Optional live service health check (--verify-service on Linux/Oracle).
4. Pre-commit secret-pattern scan matching .git/hooks/pre-push (never uses --no-verify).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Sequence

SECRET_FILE_RE = re.compile(r"(^|/)(auth\.json|\.env(\..*)?|.*\.pem|.*\.key)$", re.IGNORECASE)
SECRET_LINE_RE = re.compile(
    r'(api[_-]?key|secret|token|password|bearer|private[_ -]?key)["\' ]*[:=]["\' ]*[A-Za-z0-9_\-]{16,}'
    r'|sk-[A-Za-z0-9]{16,}'
    r'|ghp_[A-Za-z0-9]{20,}'
    r'|AKIA[0-9A-Z]{12,}'
    r'|-----BEGIN [A-Z ]*PRIVATE KEY-----',
    re.IGNORECASE,
)


def _run(argv: Sequence[str], *, cwd: Path, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        shell=False,
    )


def _check_secret_diff(diff_text: str) -> list[str]:
    hits: list[str] = []
    current_file = "<unknown>"
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:]
            continue
        if line.startswith("+") and not line.startswith("+++"):
            if SECRET_LINE_RE.search(line[1:]):
                hits.append(current_file)
    return hits


def publish_proven(
    *,
    repo: Path,
    files: Sequence[str],
    message: str,
    test_cmd: str,
    verify_service: str | None = None,
    push: bool = False,
    remote: str = "origin",
    dry_run: bool = False,
) -> dict:
    repo = repo.resolve()
    cleaned_files = [f.strip().replace("\\", "/") for f in files if f and f.strip()]
    if not cleaned_files:
        return {"ok": False, "proven": False, "error": "NO_FILES_SPECIFIED", "reason": "At least one scoped file is required."}
    if not message.strip():
        return {"ok": False, "proven": False, "error": "EMPTY_COMMIT_MESSAGE", "reason": "Commit message is required."}
    if not test_cmd.strip():
        return {"ok": False, "proven": False, "error": "TEST_CMD_REQUIRED", "reason": "A verification test command is required to prove working state."}

    try:
        from tools.birdeye_gate import _is_forbidden_commit_path
    except Exception:
        _is_forbidden_commit_path = lambda _p: False  # noqa: E731

    forbidden_files = [
        f for f in cleaned_files
        if SECRET_FILE_RE.search(f) or _is_forbidden_commit_path(f)
    ]
    if forbidden_files:
        return {
            "ok": False,
            "proven": False,
            "error": "FORBIDDEN_SECRET_FILE",
            "files": forbidden_files,
            "reason": f"Refused to stage forbidden/secret file(s): {', '.join(forbidden_files)}",
        }

    # Gate 1: Run verification tests.
    test_argv = shlex.split(test_cmd, posix=(os.name != "nt"))
    test_proc = _run(test_argv, cwd=repo, timeout=300)
    if test_proc.returncode != 0:
        return {
            "ok": False,
            "proven": False,
            "error": "TESTS_FAILED",
            "test_cmd": test_cmd,
            "test_exit_code": test_proc.returncode,
            "test_stdout_tail": test_proc.stdout[-800:],
            "test_stderr_tail": test_proc.stderr[-800:],
            "reason": f"Verification command failed with exit code {test_proc.returncode}; commit/push aborted.",
        }

    # Gate 2: Optional live service health check.
    if verify_service:
        if os.name == "nt":
            return {
                "ok": False,
                "proven": False,
                "error": "SERVICE_CHECK_UNSUPPORTED_OS",
                "reason": "--verify-service requires Linux systemd host.",
            }
        svc = _run(["systemctl", "is-active", verify_service], cwd=repo, timeout=15)
        if svc.returncode != 0 or svc.stdout.strip() != "active":
            return {
                "ok": False,
                "proven": False,
                "error": "SERVICE_NOT_ACTIVE",
                "service": verify_service,
                "service_state": svc.stdout.strip() or svc.stderr.strip(),
                "reason": f"Service {verify_service} is not active.",
            }

    # Determine current branch.
    branch_proc = _run(["git", "-c", "safe.directory=*", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo, timeout=15)
    if branch_proc.returncode != 0:
        return {"ok": False, "proven": False, "error": "GIT_BRANCH_ERROR", "reason": branch_proc.stderr.strip()}
    branch = branch_proc.stdout.strip()
    if branch == "HEAD":
        return {"ok": False, "proven": False, "error": "DETACHED_HEAD", "reason": "Refusing to publish from detached HEAD."}

    # Gate 3: Stage ONLY scoped files and scan staged diff for secrets before committing.
    git_base = ["git", "-c", "safe.directory=*"]
    add_proc = _run([*git_base, "add", "--", *cleaned_files], cwd=repo, timeout=30)
    if add_proc.returncode != 0:
        return {"ok": False, "proven": False, "error": "GIT_ADD_FAILED", "reason": add_proc.stderr.strip()}

    diff_proc = _run([*git_base, "diff", "--cached", "-U0", "--", *cleaned_files], cwd=repo, timeout=30)
    if not diff_proc.stdout.strip():
        _run([*git_base, "reset", "HEAD", "--", *cleaned_files], cwd=repo, timeout=15)
        return {"ok": False, "proven": True, "error": "NOTHING_TO_COMMIT", "reason": "No staged changes in the specified files."}

    secret_hits = _check_secret_diff(diff_proc.stdout)
    if secret_hits:
        _run([*git_base, "reset", "HEAD", "--", *cleaned_files], cwd=repo, timeout=15)
        return {
            "ok": False,
            "proven": False,
            "error": "SECRET_PATTERN_BLOCKED",
            "files": sorted(set(secret_hits)),
            "reason": f"Blocked {len(secret_hits)} added line(s) matching secret pattern (values hidden).",
        }

    if dry_run:
        _run([*git_base, "reset", "HEAD", "--", *cleaned_files], cwd=repo, timeout=15)
        return {
            "ok": True,
            "proven": True,
            "dry_run": True,
            "branch": branch,
            "files": cleaned_files,
            "test_cmd": test_cmd,
            "test_exit_code": 0,
            "pushed": False,
        }

    # Gate 4: Commit ONLY the explicitly listed files with verification trailer.
    full_message = f"{message.strip()}\n\nProven-Verification: {test_cmd} (exit 0)"
    commit_proc = _run([*git_base, "commit", "-m", full_message, "--only", "--", *cleaned_files], cwd=repo, timeout=30)
    if commit_proc.returncode != 0:
        return {
            "ok": False,
            "proven": True,
            "error": "GIT_COMMIT_FAILED",
            "reason": commit_proc.stderr.strip() or commit_proc.stdout.strip(),
        }

    sha_proc = _run([*git_base, "rev-parse", "--short", "HEAD"], cwd=repo, timeout=15)
    commit_sha = sha_proc.stdout.strip()

    pushed = False
    push_error = None
    if push:
        push_proc = _run([*git_base, "push", remote, branch], cwd=repo, timeout=120)
        if push_proc.returncode == 0:
            pushed = True
        else:
            push_error = push_proc.stderr.strip() or push_proc.stdout.strip()

    return {
        "ok": pushed if push else True,
        "proven": True,
        "branch": branch,
        "commit_sha": commit_sha,
        "files": cleaned_files,
        "test_cmd": test_cmd,
        "test_exit_code": 0,
        "pushed": pushed,
        "push_error": push_error,
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Commit and optionally push only proven-working changes.")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--message", "-m", required=True)
    ap.add_argument("--files", nargs="+", required=True)
    ap.add_argument("--test-cmd", required=True)
    ap.add_argument("--verify-service", default=None)
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    result = publish_proven(
        repo=Path(args.repo),
        files=args.files,
        message=args.message,
        test_cmd=args.test_cmd,
        verify_service=args.verify_service,
        push=args.push,
        remote=args.remote,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
