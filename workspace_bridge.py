from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence


COMMENT_PREFIX = "/birdeye "
DEFAULT_TIMEOUT_SECONDS = 120
MAX_TIMEOUT_SECONDS = 300
MAX_OUTPUT_CHARS = 60_000
CIRCUIT_FAILURE_THRESHOLD = 2


class BridgeError(RuntimeError):
    pass


@dataclass(frozen=True)
class Workspace:
    name: str
    path: Path
    permission: str = "read_only"


@dataclass(frozen=True)
class DiagnosticRequest:
    workspace: str
    operation: str
    args: tuple[str, ...] = ()
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    request_id: str | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "DiagnosticRequest":
        allowed = {"workspace", "operation", "args", "timeout_seconds", "request_id"}
        extra = sorted(set(value) - allowed)
        if extra:
            raise BridgeError(f"Unsupported request fields: {', '.join(extra)}")

        workspace = _required_text(value.get("workspace"), "workspace")
        operation = _required_text(value.get("operation"), "operation")

        raw_args = value.get("args", [])
        if not isinstance(raw_args, list) or not all(isinstance(item, str) for item in raw_args):
            raise BridgeError("args must be an array of strings")

        timeout = int(value.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
        if timeout < 1 or timeout > MAX_TIMEOUT_SECONDS:
            raise BridgeError(f"timeout_seconds must be between 1 and {MAX_TIMEOUT_SECONDS}")

        request_id = value.get("request_id")
        if request_id is not None:
            request_id = _required_text(request_id, "request_id")

        return cls(
            workspace=workspace,
            operation=operation,
            args=tuple(raw_args),
            timeout_seconds=timeout,
            request_id=request_id,
        )


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_request_from_comment(comment: str) -> DiagnosticRequest:
    if not isinstance(comment, str) or not comment.startswith(COMMENT_PREFIX):
        raise BridgeError(f"Comment must start with {COMMENT_PREFIX!r}")
    payload = comment[len(COMMENT_PREFIX):].strip()
    try:
        value = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise BridgeError(f"Invalid request JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise BridgeError("Request JSON must be an object")
    return DiagnosticRequest.from_mapping(value)


def load_request_file(path: Path) -> DiagnosticRequest:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise BridgeError(f"Request file does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise BridgeError(f"Invalid request JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise BridgeError("Request JSON must be an object")
    return DiagnosticRequest.from_mapping(value)


def load_workspaces(config_path: Path) -> tuple[Workspace, ...]:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise BridgeError(f"BirdEye config not found: {config_path}") from exc
    except json.JSONDecodeError as exc:
        raise BridgeError(f"Invalid BirdEye config JSON: {exc}") from exc

    # The active BirdEye registry uses ``roots`` with ``id`` fields. Keep
    # accepting the older ``knowledge_roots``/``name`` shape for compatibility.
    roots = config.get("roots")
    root_name_key = "id"
    if roots is None:
        roots = config.get("knowledge_roots")
        root_name_key = "name"
    if not isinstance(roots, list):
        raise BridgeError("BirdEye config roots or knowledge_roots must be a list")

    result: list[Workspace] = []
    seen_names: set[str] = set()
    seen_paths: set[str] = set()
    for item in roots:
        if not isinstance(item, dict):
            raise BridgeError("Each root entry must be an object")
        if (item.get("enabled", True) is not True
                or item.get("class", item.get("root_class", "workspace")) != "workspace"
                or item.get("root_class", "workspace") != "workspace"):
            continue
        name = _required_text(item.get(root_name_key), f"{root_name_key}").strip().lower()
        raw_path = _required_text(item.get("path"), f"roots[{name}].path")
        path = Path(raw_path).expanduser().resolve()
        # Unrelated roots may live on drives not present on this machine
        # (removable/mapped drives). They must not block execution in the
        # requested workspace; existence is enforced in resolve_workspace.
        path_key = str(path).casefold()
        if name in seen_names:
            raise BridgeError(f"Duplicate workspace name: {name}")
        if path_key in seen_paths:
            raise BridgeError(f"Duplicate workspace path: {path}")
        seen_names.add(name)
        seen_paths.add(path_key)
        result.append(Workspace(name=name, path=path, permission=item.get("permission", "read_only")))
    return tuple(result)


def resolve_workspace(config_path: Path, name: str) -> Workspace:
    """Resolve an explicitly registered workspace ID for local execution."""
    normalized = name.strip().lower()
    workspaces = load_workspaces(config_path)
    for workspace in workspaces:
        if workspace.name == normalized:
            if not workspace.path.is_dir():
                raise BridgeError(f"Registered workspace does not exist: {workspace.path}")
            return workspace

    available = ", ".join(item.name for item in workspaces)
    raise BridgeError(
        f"Unknown or unregistered workspace {name!r}. Add its directory in "
        f"Control Center > Configuration. Registered workspaces: {available or 'none'}"
    )


def _validate_relative_target(value: str) -> None:
    if not value:
        raise BridgeError("Empty argument is not allowed")
    normalized = value.replace("\\", "/")
    if re.match(r"^[A-Za-z]:/", normalized) or normalized.startswith("/") or normalized.startswith("//"):
        raise BridgeError(f"Absolute paths are not allowed: {value}")
    if any(part == ".." for part in normalized.split("/")):
        raise BridgeError(f"Parent traversal is not allowed: {value}")


def build_command(request: DiagnosticRequest) -> list[str]:
    op = request.operation
    args = list(request.args)

    fixed: dict[str, list[str]] = {
        "git.status": ["git", "status", "--short", "--branch"],
        "git.head": ["git", "rev-parse", "HEAD"],
        "git.branch": ["git", "branch", "--show-current"],
        "git.diff-check": ["git", "diff", "--check"],
        "git.diff-stat": ["git", "diff", "--stat"],
        "git.worktree-list": ["git", "worktree", "list"],
    }
    if op in fixed:
        if args:
            raise BridgeError(f"{op} does not accept args")
        return fixed[op]

    if op == "pytest":
        allowed_flags = {"-q", "-v", "-x", "-s", "--lf", "--ff"}
        command = [sys.executable, "-m", "pytest"]
        index = 0
        while index < len(args):
            arg = args[index]
            if arg in allowed_flags or re.fullmatch(r"--maxfail=\d+", arg):
                command.append(arg)
                index += 1
                continue
            if arg in {"-k", "-m"}:
                if index + 1 >= len(args):
                    raise BridgeError(f"{arg} requires a value")
                expression = args[index + 1]
                if not expression.strip() or len(expression) > 500:
                    raise BridgeError(f"Invalid {arg} expression")
                command.extend([arg, expression])
                index += 2
                continue
            _validate_relative_target(arg.split("::", 1)[0])
            command.append(arg)
            index += 1
        return command

    raise BridgeError(
        "Unsupported operation. Allowed operations: "
        "git.status, git.head, git.branch, git.diff-check, git.diff-stat, "
        "git.worktree-list, pytest"
    )


def _workspace_process(argv, *, cwd, timeout):
    """Confine the lifetime of a local command and its children to one job."""
    allowed = {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "TEMP", "TMP",
               "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
               "PROGRAMFILES(X86)", "HOME", "LANG", "LC_ALL", "NUMBER_OF_PROCESSORS"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", GIT_TERMINAL_PROMPT="0")
    options = dict(cwd=cwd, shell=False, env=env, stdin=subprocess.DEVNULL,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                   encoding="utf-8", errors="replace")
    if os.name != "nt":
        return subprocess.run(argv, timeout=timeout, **options)

    import psutil
    import win32api
    import win32con
    import win32job
    import win32process

    job = win32job.CreateJobObject(None, "")
    proc = None
    try:
        info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
        proc = subprocess.Popen(argv, creationflags=subprocess.CREATE_NO_WINDOW |
                                win32process.CREATE_SUSPENDED, **options)
        handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE,
                                      False, proc.pid)
        try:
            win32job.AssignProcessToJobObject(job, handle)
        finally:
            win32api.CloseHandle(handle)
        psutil.Process(proc.pid).resume()
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            win32job.TerminateJobObject(job, 1)
            exc.output, exc.stderr = proc.communicate(timeout=5)
            raise
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)
    finally:
        win32api.CloseHandle(job)
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def execute(request: DiagnosticRequest, config_path: Path) -> dict[str, Any]:
    workspace = resolve_workspace(config_path, request.workspace)
    command = build_command(request)
    request_id = request.request_id or f"bd-{uuid.uuid4()}"
    started_at = utc_now()
    started = time.monotonic()

    def runner(_gate: dict[str, Any]) -> dict[str, Any]:
        try:
            completed = _workspace_process(command, cwd=workspace.path, timeout=request.timeout_seconds)
            return {"exit_code": completed.returncode, "stdout": completed.stdout,
                    "stderr": completed.stderr, "timed_out": False}
        except subprocess.TimeoutExpired as exc:
            return {"exit_code": None, "stdout": _coerce_output(exc.stdout),
                    "stderr": _coerce_output(exc.stderr), "timed_out": True}

    gate, payload = _governed_execute(
        config_path,
        workspace,
        tuple(command),
        runner=runner,
        timeout_seconds=request.timeout_seconds,
        operation_id=request_id,
    )

    return {
        "request_id": request_id,
        "started_at": started_at,
        "completed_at": utc_now(),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "workspace": workspace.name,
        "workspace_root": str(workspace.path),
        "operation": request.operation,
        "authority": gate,
        "argv": command,
        "timeout_seconds": request.timeout_seconds,
        "timed_out": payload.get("timed_out", False),
        "exit_code": payload.get("exit_code"),
        "stdout": _truncate(payload.get("stdout", "")),
        "stderr": _truncate(payload.get("stderr", "")),
        "read_only_intent": not gate["mutation"],
    }


def _coerce_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _truncate(value: str) -> str:
    if len(value) <= MAX_OUTPUT_CHARS:
        return value
    omitted = len(value) - MAX_OUTPUT_CHARS
    return value[:MAX_OUTPUT_CHARS] + f"\n...[truncated {omitted} chars]"




# ---------------------------------------------------------------------------
# Command execution policy and journaling
# ---------------------------------------------------------------------------

_SHELL_WRAPPERS = frozenset({"powershell", "pwsh", "cmd", "bash", "sh", "wsl"})
_DANGEROUS_EXECUTABLES = frozenset({"reg", "diskpart", "bcdedit", "format", "shutdown", "restart-computer", "net", "sc"})
_DESTRUCTIVE_GIT_OPERATIONS = frozenset({"reset", "clean", "checkout", "restore", "push"})
_DESTRUCTIVE_GIT_FLAGS = frozenset({"--hard", "-fd", "-fdx", "--force", "-f", "--source"})
_SECRET_GLOBS = ("**/.env", "**/.env.*", "**/credentials*", "**/secrets*", "**/*.p12", "**/*.pfx", "**/*.key", "**/*.pem")
_READ_DIAGNOSTIC_PREFIXES = {
    ("git",): {"status", "diff", "log", "show", "branch", "rev-parse", "ls-files", "grep", "worktree", "fetch"},
    ("python",): {"--version"},
    ("python", "-m"): {"pytest", "unittest"},
}
_ALLOWED_PYTHON_MODULES = {"pytest", "unittest", "pip"}

def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BridgeError(f"{field} must be a non-empty string")
    return value.strip()



@dataclass(frozen=True)
class RunRequest:
    workspace: str
    argv: tuple[str, ...]
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    request_id: str | None = None
    task_id: str | None = None
    requirement_id: str | None = None
    intent: str | None = None
    capability: str | None = None
    context_evidence: dict[str, Any] | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "RunRequest":
        allowed = {"workspace", "argv", "timeout_seconds", "request_id", "task_id", "requirement_id", "intent", "capability", "context_evidence"}
        extra = sorted(set(value) - allowed)
        if extra:
            raise BridgeError(f"Unsupported request fields: {', '.join(extra)}")
        workspace = _required_text(value.get("workspace"), "workspace")
        raw_argv = value.get("argv")
        if not isinstance(raw_argv, list) or not raw_argv:
            raise BridgeError("argv must be a non-empty array")
        if not all(isinstance(item, str) for item in raw_argv):
            raise BridgeError("argv must be an array of strings")
        timeout = int(value.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
        if timeout < 1 or timeout > MAX_TIMEOUT_SECONDS:
            raise BridgeError(f"timeout_seconds must be between 1 and {MAX_TIMEOUT_SECONDS}")
        request_id = value.get("request_id")
        if request_id is not None:
            request_id = _required_text(request_id, "request_id")
        task_id = value.get("task_id")
        if task_id is not None:
            task_id = _required_text(task_id, "task_id")
        requirement_id = value.get("requirement_id")
        if requirement_id is not None:
            requirement_id = _required_text(requirement_id, "requirement_id")
        intent = value.get("intent")
        if intent is not None:
            intent = _required_text(intent, "intent")
        capability = value.get("capability")
        if capability is not None:
            capability = _required_text(capability, "capability")
        context_evidence = value.get("context_evidence")
        if context_evidence is not None and not isinstance(context_evidence, dict):
            raise BridgeError("context_evidence must be an object")
        return cls(workspace=workspace, argv=tuple(raw_argv), timeout_seconds=timeout, request_id=request_id,
                   task_id=task_id, requirement_id=requirement_id, intent=intent, capability=capability,
                   context_evidence=context_evidence)


@dataclass(frozen=True)
class RunSequenceStep:
    argv: tuple[str, ...]
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    step_id: str | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "RunSequenceStep":
        allowed = {"argv", "timeout_seconds", "step_id"}
        extra = sorted(set(value) - allowed)
        if extra:
            raise BridgeError(f"Unsupported step fields: {', '.join(extra)}")
        raw_argv = value.get("argv")
        if not isinstance(raw_argv, list) or not raw_argv:
            raise BridgeError("step.argv must be a non-empty array")
        if not all(isinstance(item, str) for item in raw_argv):
            raise BridgeError("step.argv must be an array of strings")
        timeout = int(value.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
        if timeout < 1 or timeout > MAX_TIMEOUT_SECONDS:
            raise BridgeError(f"step.timeout_seconds must be between 1 and {MAX_TIMEOUT_SECONDS}")
        step_id = value.get("step_id")
        if step_id is not None:
            step_id = _required_text(step_id, "step_id")
        return cls(argv=tuple(raw_argv), timeout_seconds=timeout, step_id=step_id)


@dataclass(frozen=True)
class RunSequenceRequest:
    workspace: str
    commands: tuple[RunSequenceStep, ...]
    stop_on_failure: bool = True
    request_id: str | None = None
    task_id: str | None = None
    requirement_id: str | None = None
    intent: str | None = None
    capability: str | None = None
    context_evidence: dict[str, Any] | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "RunSequenceRequest":
        allowed = {"workspace", "commands", "stop_on_failure", "request_id", "task_id", "requirement_id", "intent", "capability", "context_evidence"}
        extra = sorted(set(value) - allowed)
        if extra:
            raise BridgeError(f"Unsupported request fields: {', '.join(extra)}")
        workspace = _required_text(value.get("workspace"), "workspace")
        raw_commands = value.get("commands")
        if not isinstance(raw_commands, list) or not raw_commands:
            raise BridgeError("commands must be a non-empty array")
        commands = tuple(RunSequenceStep.from_mapping(item) for item in raw_commands)
        stop_on_failure = bool(value.get("stop_on_failure", True))
        request_id = value.get("request_id")
        if request_id is not None:
            request_id = _required_text(request_id, "request_id")
        task_id = value.get("task_id")
        if task_id is not None:
            task_id = _required_text(task_id, "task_id")
        requirement_id = value.get("requirement_id")
        if requirement_id is not None:
            requirement_id = _required_text(requirement_id, "requirement_id")
        intent = value.get("intent")
        if intent is not None:
            intent = _required_text(intent, "intent")
        capability = value.get("capability")
        if capability is not None:
            capability = _required_text(capability, "capability")
        context_evidence = value.get("context_evidence")
        if context_evidence is not None and not isinstance(context_evidence, dict):
            raise BridgeError("context_evidence must be an object")
        return cls(workspace=workspace, commands=commands, stop_on_failure=stop_on_failure, request_id=request_id,
                   task_id=task_id, requirement_id=requirement_id, intent=intent, capability=capability,
                   context_evidence=context_evidence)


def _is_shell_wrapper(argv: tuple[str, ...]) -> bool:
    if not argv:
        return False
    return Path(argv[0]).name.lower() in _SHELL_WRAPPERS


def _is_dangerous_command(argv: tuple[str, ...]) -> tuple[bool, str]:
    if not argv:
        return False, ""
    executable = Path(argv[0]).name.lower()
    if executable in _DANGEROUS_EXECUTABLES:
        return True, f"dangerous executable: {executable}"
    if executable == "git":
        joined = " ".join(a.lower() for a in argv[1:])
        for pattern in (
            "reset --hard",
            "clean -fd",
            "clean -fdx",
            "checkout --",
            "restore .",
            "restore --source",
            "push --force",
            "push -f",
            "branch -d",
            "reflog expire",
        ):
            if pattern in joined:
                return True, f"destructive git: {' '.join(argv)}"
    return False, ""


def _path_escapes_workspace(workspace_path: Path, value: str) -> bool:
    if not value:
        return False
    normalized = value.replace("\\", "/")
    if re.match(r"^[A-Za-z]:/", normalized) or normalized.startswith("/") or normalized.startswith("//"):
        return True
    if any(part == ".." for part in normalized.split("/")):
        return True
    try:
        resolved_ws = workspace_path.resolve()
        candidate = (resolved_ws / value).resolve()
        candidate.relative_to(resolved_ws)
    except (ValueError, OSError):
        return True
    return False


def _redact_secret(value: str) -> str:
    base = Path(value).name.lower()
    if base in {".env"} or base.endswith(".env"):
        return "***REDACTED***"
    for pattern in _SECRET_GLOBS:
        stripped = pattern.replace("**/", "").lower()
        if fnmatch.fnmatch(base, stripped):
            return "***REDACTED***"
    return value

def _git_head(workspace_path: Path) -> tuple[str | None, bool]:
    try:
        completed = subprocess.run(
            ["git", "-C", str(workspace_path), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (subprocess.TimeoutExpired, OSError):
        return None, False
    if completed.returncode != 0:
        return None, False
    return completed.stdout.strip() or None, True


def _load_project_scripts(workspace_path: Path) -> dict[str, list[str]]:
    scripts: dict[str, list[str]] = {}
    package_json = workspace_path / "package.json"
    if package_json.is_file():
        try:
            data = json.loads(package_json.read_text(encoding="utf-8-sig"))
            raw = data.get("scripts", {})
            if isinstance(raw, dict):
                scripts = {k: ["npm.cmd", "run", k] for k in raw.keys() if isinstance(k, str)}
        except (json.JSONDecodeError, OSError):
            pass
    return scripts


def _command_allowed(argv: tuple[str, ...], workspace_path: Path) -> tuple[bool, str]:
    """Validate transport shape only; runtime authority decides whether execution may proceed.

    This is intentionally not an application allowlist. BirdEye accepts a direct
    argv vector for any executable and keeps shell=False. Capability/authority
    checks happen separately in _governed_execute().
    """
    if not argv:
        return False, "empty command"
    if not isinstance(argv[0], str) or not argv[0].strip():
        return False, "empty executable"
    if any("\x00" in arg for arg in argv):
        return False, "NUL byte in argv"
    return True, "generic direct argv execution"


def _is_read_only_command(argv: tuple[str, ...]) -> bool:
    """Return True only for the narrow compatibility set that needs no execute capability."""
    if not argv:
        return False
    executable = Path(argv[0]).name.lower()
    if executable == "git" and len(argv) > 1:
        return argv[1].lower() in {
            "status", "diff", "log", "show", "branch", "rev-parse", "ls-files", "grep", "worktree"
        }
    if executable in {"python", "python.exe", "python3"}:
        if len(argv) == 2 and argv[1] == "--version":
            return True
        if len(argv) > 2 and argv[1] == "-m" and argv[2].lower() in {"pytest", "unittest"}:
            return True
    if executable in {"node", "node.exe", "node.cmd", "npm", "npm.cmd", "npm.exe"}:
        return len(argv) == 2 and argv[1] == "--version"
    return False

def _journal_path(config_path: Path) -> Path:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        state_dir = Path(config.get("state_dir", "state"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        state_dir = Path("state")
    if not state_dir.is_absolute():
        state_dir = config_path.resolve().parent / state_dir
    return state_dir / "workspace_journal.jsonl"


def _append_journal(
    config_path: Path,
    *,
    workspace: str,
    task_id: str | None,
    argv: tuple[str, ...],
    exit_code: int | None,
    duration: float,
    head_before: str | None,
    head_after: str | None,
    classification: str,
    timed_out: bool = False,
    error: str | None = None,
    receipt_id: str | None = None,
) -> None:
    path = _journal_path(config_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "timestamp": utc_now(),
            "workspace": workspace,
            "task_id": task_id,
            "argv": [_redact_secret(arg) for arg in argv],
            "exit_code": exit_code,
            "duration": round(duration, 3),
            "timed_out": timed_out,
            "head_before": head_before,
            "head_after": head_after,
            "classification": classification,
            "error": error,
            "receipt_id": receipt_id,
        }
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _read_journal(config_path: Path, *, limit: int = 200) -> list[dict[str, Any]]:
    path = _journal_path(config_path)
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        pass
    return records[-limit:]


def _circuit_path(config_path: Path) -> Path:
    """Return the durable, workspace-local circuit state path."""
    return _journal_path(config_path).with_name("workspace_circuits.json")


def _intent_for(argv: tuple[str, ...], explicit: str | None = None) -> str:
    if explicit:
        return explicit.strip().lower()
    return " ".join(argv[:3]).strip().lower()


def _failure_class(result: dict[str, Any]) -> str | None:
    if result.get("timed_out"):
        return "timeout"
    exit_code = result.get("exit_code")
    if exit_code not in (None, 0):
        return "process_failure"
    if result.get("ok") is False:
        return "execution_failure"
    return None


def _load_circuits(config_path: Path) -> dict[str, dict[str, Any]]:
    try:
        value = json.loads(_circuit_path(config_path).read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_circuits(config_path: Path, circuits: dict[str, dict[str, Any]]) -> None:
    path = _circuit_path(config_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(circuits, sort_keys=True, indent=2), encoding="utf-8")
        temporary.replace(path)
    except OSError:
        # Execution must not become unsafe merely because telemetry storage is unavailable.
        pass


def _authority_inputs(
    config_path: Path,
    workspace: Workspace,
    argv: tuple[str, ...],
    *,
    capability: str | None = None,
) -> dict[str, Any]:
    """Derive authority inputs from the registered root. Caller metadata grants nothing.

    This only derives the facts the LBE clone needs. It never decides authority;
    the decision belongs to the clone's orchestrator in ``_governed_execute``.
    """
    from lbe_system.integration import _ensure_lbe_import_path
    _ensure_lbe_import_path()
    from lbe_guard_inspector.runtime.mode_controller import ModeRequest, resolve_mode

    current = resolve_workspace(config_path, workspace.name)
    if current != workspace:
        raise BridgeError("Workspace registration changed during execution")
    # Only the running interpreter's version probe is intrinsically read-only.
    probe = (len(argv) == 2 and argv[1] == "--version"
             and Path(argv[0]).is_absolute()
             and Path(argv[0]).resolve() == Path(sys.executable).resolve())
    required = "inspect" if probe else "modify"
    permission = current.permission
    writable = permission == "write_allowed"
    mode = resolve_mode(ModeRequest(
        intent="inspect_workspace" if probe else "modify",
        permission="write_allowed" if writable else "read_only",
        workspace_root=str(current.path),
        runtime_policy="development" if writable else "audit",
    ))
    normalized = (Path(argv[0]).stem.lower(), *argv[1:])
    dangerous, _ = _is_dangerous_command(normalized)
    # Reject explicit external paths before dispatch. This does not sandbox
    # code executed inside a trusted write-enabled workspace.
    external_path = False
    for argument in argv[1:]:
        value = argument.partition("=")[2] if argument.startswith("-") and "=" in argument else argument
        candidate = Path(value)
        if candidate.is_absolute() or ".." in candidate.parts or "/" in value or "\\" in value:
            try:
                if not (current.path / candidate).resolve().is_relative_to(current.path):
                    external_path = True
            except (OSError, ValueError, RuntimeError):
                external_path = True
    return {
        "workspace": current,
        "probe": probe,
        "required": required,
        "mode": mode,
        "writable": writable,
        "dangerous": dangerous,
        "external_path": external_path,
        "explicitly_forbidden": bool(
            dangerous
            or external_path
            or _is_shell_wrapper(normalized)
            or permission not in ("read_only", "audit_only", "write_allowed")
        ),
        "intent_scope_conflict": bool(
            not probe and capability in ("inspect", "search", "read_only")
        ),
    }


def _governed_execute(
    config_path: Path,
    workspace: Workspace,
    argv: tuple[str, ...],
    *,
    runner: Any,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    task_id: str | None = None,
    capability: str | None = None,
    operation_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Authorize and execute one workspace command through the LBE clone.

    ``workspace_run`` and every other workspace execution route must enter here.
    The clone's ``GovernedToolOrchestrator`` resolves authorization, enforces the
    registered-tool catalog and returns a receipt. The subprocess runner is only
    reachable from inside an authorized handler, so a denied request cannot
    execute. ``runner`` receives the derived gate so it can observe ``mutation``.
    """
    from lbe_system.integration import _ensure_lbe_import_path
    _ensure_lbe_import_path()
    from lbe_guard_inspector.runtime.tool_orchestration import (
        GovernedToolOrchestrator,
        ToolAccessClass,
        ToolExecutionContext,
        ToolExecutionResult,
        ToolRegistry,
        ToolRequest,
        ToolRiskClass,
        ToolReceiptStatus,
        ToolSpec,
    )

    inputs = _authority_inputs(config_path, workspace, argv, capability=capability)
    required = inputs["required"]
    tool_id = f"workspace.{required}"
    gate: dict[str, Any] = {
        "authority": "embedded-lbe",
        "decision": None,
        "workspace": inputs["workspace"].name,
        "mode": inputs["mode"].mode,
        "capability": required,
        "mutation": not inputs["probe"],
        "reason": None,
        "dispatch": "governed-tool-orchestrator",
        "tool_id": tool_id,
        "receipt_id": None,
        "status": None,
        "error_code": None,
    }
    payload: dict[str, Any] = {}

    def handler(request: ToolRequest) -> ToolExecutionResult:
        payload.update(runner(gate))
        return ToolExecutionResult(
            output={
                "tool_id": request.tool_id,
                "exit_code": payload.get("exit_code"),
                "timed_out": payload.get("timed_out"),
            },
            evidence=(
                {
                    "ref": f"workspace:{request.operation_id}",
                    "source_type": "runtime",
                    "verified": True,
                    "tool_id": request.tool_id,
                    "argv": list(argv),
                    "metadata": {
                        "operation_id": request.operation_id,
                        "workspace": gate["workspace"],
                    },
                },
            ),
        )

    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            tool_id=tool_id,
            capability=required,
            required_arguments=("argv", "timeout_seconds"),
            access_class=ToolAccessClass.WRITE if required == "modify" else ToolAccessClass.READ,
            risk_class=ToolRiskClass.MEDIUM if required == "modify" else ToolRiskClass.LOW,
            timeout_seconds=float(min(max(timeout_seconds, 1), MAX_TIMEOUT_SECONDS)),
            preconditions=("registered workspace root", "shell=false", "cwd is the workspace root"),
            expected_evidence=("argv", "exit code"),
            failure_modes=("process timeout", "process spawn failure"),
        ),
        handler,
    )
    orchestrator = GovernedToolOrchestrator(
        registry=registry,
        state_db=Path(__file__).resolve().parent / "state" / "lbe_mutation_ledger.sqlite3",
    )
    receipt = orchestrator.invoke(
        ToolRequest(
            operation_id=operation_id or f"ws-{uuid.uuid4().hex}",
            tool_id=tool_id,
            arguments={"argv": list(argv), "timeout_seconds": timeout_seconds},
            context=ToolExecutionContext(
                mode_decision=inputs["mode"],
                workspace_id=inputs["workspace"].name,
                workspace_root=inputs["workspace"].path,
                configured_root_id=inputs["workspace"].name,
                explicitly_forbidden=inputs["explicitly_forbidden"],
                intent_scope_conflict=inputs["intent_scope_conflict"],
                destructive=inputs["dangerous"],
                task_id=task_id,
            ),
        )
    )

    verdict = (
        receipt.authorization.verdict.value
        if receipt.authorization is not None
        else receipt.status.value
    )
    gate["decision"] = verdict
    gate["reason"] = receipt.error_message or (
        receipt.authorization.rationale if receipt.authorization is not None else None
    )
    gate["receipt_id"] = receipt.receipt_id
    gate["status"] = receipt.status.value
    gate["error_code"] = receipt.error_code
    _append_journal(config_path, workspace=gate["workspace"], task_id=task_id,
                    argv=(required,), exit_code=None, duration=0,
                    head_before=None, head_after=None,
                    classification="LBE_" + verdict, error=gate["reason"],
                    receipt_id=receipt.receipt_id)
    if receipt.status is not ToolReceiptStatus.EXECUTED:
        raise BridgeError(
            f"LBE {verdict}: {gate['reason']} (receipt {receipt.receipt_id})"
        )
    return gate, payload

def _record_circuit_result(config_path: Path, gate: dict[str, Any], result: dict[str, Any]) -> None:
    failure_class = _failure_class(result)
    if not failure_class:
        # A successful execution is new evidence and clears only this intent.
        circuits = _load_circuits(config_path)
        if gate.get("circuit_key") in circuits:
            circuits.pop(gate["circuit_key"], None)
            _save_circuits(config_path, circuits)
        return
    circuits = _load_circuits(config_path)
    key = gate.get("circuit_key")
    previous = circuits.get(key, {})
    count = int(previous.get("count", 0)) + 1 if previous.get("failure_class") == failure_class else 1
    circuits[key] = {
        "count": count,
        "failure_class": failure_class,
        "tripped": count >= CIRCUIT_FAILURE_THRESHOLD,
        "last_failure_at": utc_now(),
        "evidence_hash": gate.get("evidence_hash"),
    }
    _save_circuits(config_path, circuits)



def _is_mutating_command(argv: tuple[str, ...]) -> bool:
    if not argv or len(argv) < 2:
        return False
    exe = Path(argv[0]).name.lower()
    if exe == "git":
        return argv[1].lower() in {
            "add", "commit", "fetch", "pull", "merge", "rebase",
            "push", "reset", "clean", "checkout", "restore"
        }
    if exe in {"npm", "npm.cmd"}:
        return argv[1].lower() in {"install", "ci"}
    if exe in {"python", "python.exe", "python3"}:
        if argv[1:3] == ["-m", "pip"]:
            return any(a == "install" for a in argv[3:])
    return False


def _execute_argv(
    workspace: Workspace,
    argv: tuple[str, ...],
    timeout_seconds: int,
    config_path: Path,
    task_id: str | None = None,
    capture_mutation: bool = False,
    history: Any = None,
) -> dict[str, Any]:
    from execution_evidence import build_execution_receipt, capture_diff_state, empty_diff_state

    started_at = utc_now()
    started = time.monotonic()
    head_before = None
    head_after = None
    head_ok = False

    if capture_mutation:
        head_before, head_ok = _git_head(workspace.path)

    diff_before = capture_diff_state(workspace.path)
    if history is not None and diff_before.get("verified", True) and diff_before.get("is_repository"):
        history.emit("git.before_evidence",
                     diff_state_sha256=diff_before["diff_state_sha256"],
                     head=diff_before["head"],
                     changed_path_count=len(diff_before["changed_paths"]))
    try:
        completed = _workspace_process(list(argv), cwd=workspace.path, timeout=timeout_seconds)
        exit_code: int | None = completed.returncode
        stdout = completed.stdout
        stderr = completed.stderr
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        exit_code = None
        stdout = _coerce_output(exc.stdout)
        stderr = _coerce_output(exc.stderr)
        timed_out = True

    elapsed = round(time.monotonic() - started, 3)

    if capture_mutation and head_ok:
        head_after, _ = _git_head(workspace.path)

    classification = "diagnostic"
    if exit_code == 0:
        classification = "success"
    elif exit_code is not None:
        classification = "failed"
    elif timed_out:
        classification = "timeout"

    result = {
        "ok": exit_code == 0 and not timed_out,
        "workspace": workspace.name,
        "cwd": f"<workspace:{workspace.name}>",
        "argv": list(argv),
        "timeout_seconds": timeout_seconds,
        "started_at": started_at,
        "completed_at": utc_now(),
        "elapsed_seconds": elapsed,
        "timed_out": timed_out,
        "exit_code": exit_code,
        "stdout": _truncate(stdout),
        "stderr": _truncate(stderr),
        "classification": classification,
    }

    if capture_mutation:
        result["before"] = {"head": head_before, "head_available": head_ok}
        result["after"] = {"head": head_after, "head_available": head_ok and head_after is not None}

    try:
        diff_after = capture_diff_state(workspace.path)
        if history is not None:
            history.emit("command.completed",
                         argv=list(argv),
                         exit_code=exit_code,
                         timed_out=timed_out,
                         stdout_sha256=hashlib.sha256((stdout or "").encode("utf-8")).hexdigest(),
                         stderr_sha256=hashlib.sha256((stderr or "").encode("utf-8")).hexdigest())
            if diff_after.get("verified", True) and diff_after.get("is_repository"):
                history.emit("git.after_evidence",
                             diff_state_sha256=diff_after["diff_state_sha256"],
                             head=diff_after["head"],
                             changed_path_count=len(diff_after["changed_paths"]))
        result["execution_evidence"] = build_execution_receipt(
            root=workspace.path,
            argv=argv,
            exit_code=exit_code,
            timed_out=timed_out,
            stdout=stdout or "",
            stderr=stderr or "",
            started_at=started_at,
            completed_at=result["completed_at"],
            elapsed_seconds=elapsed,
            before=diff_before if diff_before.get("is_repository") else empty_diff_state(),
            after=diff_after if diff_after.get("is_repository") else empty_diff_state(),
        )
    except (OSError, ValueError, TimeoutError) as exc:
        result["execution_evidence"] = {
            "evidence_status": "UNVERIFIED",
            "overall_evidence": "UNVERIFIED",
            "error": f"EVIDENCE_CAPTURE_FAILED: {exc}",
        }

    _append_journal(
        config_path,
        workspace=workspace.name,
        task_id=task_id,
        argv=argv,
        exit_code=exit_code,
        duration=elapsed,
        head_before=head_before,
        head_after=head_after,
        classification=classification,
        timed_out=timed_out,
        error=None if exit_code == 0 else f"exit code {exit_code}",
    )

    return result


def run_command(request: RunRequest, config_path: Path) -> dict[str, Any]:
    workspace = resolve_workspace(config_path, request.workspace)
    workspace_path = workspace.path.resolve()

    allowed, reason = _command_allowed(request.argv, workspace_path)
    if not allowed:
        raise BridgeError(
            f"WORKSPACE_COMMAND_BLOCKED\n\nWorkspace: {request.workspace}\n"
            f"Requested argv: {request.argv}\nPolicy rule: command-policy\n"
            f"Reason: {reason}\nSafe alternative: use a diagnostic or project-defined command"
        )

    from execution_evidence import ExecutionHistory
    history = ExecutionHistory(Path(__file__).resolve().parent / "state", workspace.name, request.argv)

    def runner(gate: dict[str, Any]) -> dict[str, Any]:
        return _execute_argv(
            workspace=workspace,
            argv=request.argv,
            timeout_seconds=request.timeout_seconds,
            config_path=config_path,
            task_id=request.task_id,
            capture_mutation=gate["mutation"],
            history=history,
        )

    gate, result = _governed_execute(
        config_path,
        workspace,
        request.argv,
        runner=runner,
        timeout_seconds=request.timeout_seconds,
        task_id=request.task_id,
        capability=request.capability,
        operation_id=request.request_id,
    )
    result["authority"] = gate
    result["reconciliation"] = {
        "performed": (result.get("execution_evidence") or {}).get("evidence_status") == "VERIFIED",
        "source": "runtime",
        "changed": bool((result.get("execution_evidence") or {}).get("workspace_changed_by_command", False)),
    }
    evidence = result.get("execution_evidence") or {}
    if "command_hash" in evidence:
        result["execution_history"] = history.finalize(
            Path(__file__).resolve().parent / "state", {**evidence, "authority": gate, "task_id": request.task_id, "requirement_id": request.requirement_id}
        )
    return result


def run_sequence(request: RunSequenceRequest, config_path: Path) -> dict[str, Any]:
    workspace = resolve_workspace(config_path, request.workspace)
    workspace_path = workspace.path.resolve()

    results: list[dict[str, Any]] = []
    stopped_at: int | None = None
    history: Any = None

    for index, step in enumerate(request.commands, start=1):
        allowed, reason = _command_allowed(step.argv, workspace_path)
        if not allowed:
            raise BridgeError(
                f"WORKSPACE_COMMAND_BLOCKED\n\nWorkspace: {request.workspace}\n"
                f"Requested argv: {step.argv}\nPolicy rule: command-policy\n"
                f"Reason: {reason}\nSafe alternative: use a diagnostic or project-defined command"
            )

        if history is None:
            from execution_evidence import ExecutionHistory
            history = ExecutionHistory(Path(__file__).resolve().parent / "state", workspace.name, step.argv)

        def runner(gate: dict[str, Any], step: RunSequenceStep = step) -> dict[str, Any]:
            return _execute_argv(
                workspace=workspace,
                argv=step.argv,
                timeout_seconds=step.timeout_seconds,
                config_path=config_path,
                task_id=request.task_id,
                capture_mutation=gate["mutation"],
                history=history,
            )

        gate, step_result = _governed_execute(
            config_path,
            workspace,
            step.argv,
            runner=runner,
            timeout_seconds=step.timeout_seconds,
            task_id=request.task_id,
            capability=request.capability,
            operation_id=f"{request.request_id or 'seq'}-{index}",
        )
        step_result["index"] = index
        step_result["step_id"] = step.step_id
        step_result["authority"] = gate
        step_result["reconciliation"] = {
            "performed": isinstance(step_result.get("execution_evidence"), dict),
            "source": "runtime",
            "changed": bool((step_result.get("execution_evidence") or {}).get("workspace_changed_by_command", False)),
        }
        results.append(step_result)

        if step_result.get("exit_code", 0) != 0 or step_result.get("timed_out"):
            if request.stop_on_failure:
                stopped_at = index
                break

    status = "completed" if stopped_at is None else "failed"

    response = {
        "status": status,
        "workspace": workspace.name,
        "cwd": f"<workspace:{workspace.name}>",
        "stop_on_failure": request.stop_on_failure,
        "stopped_at": stopped_at,
        "commands": results,
    }

    if history is not None:
        last_evidence = next(
            (r.get("execution_evidence") for r in reversed(results)
             if isinstance(r.get("execution_evidence"), dict) and "command_hash" in r["execution_evidence"]),
            None,
        )
        if last_evidence:
            response["execution_history"] = history.finalize(
                Path(__file__).resolve().parent / "state", {**last_evidence, "decisions": [r["authority"] for r in results], "task_id": request.task_id, "requirement_id": request.requirement_id}
            )
    return response


def command_history(config_path: Path, *, limit: int = 50, workspace: str | None = None) -> dict[str, Any]:
    records = _read_journal(config_path, limit=limit)
    if workspace is not None:
        workspace = workspace.strip().lower()
        records = [r for r in records if r.get("workspace", "").lower() == workspace]
    return {
        "count": len(records),
        "records": records,
    }

def main() -> None:
    parser = argparse.ArgumentParser(description="BirdEye workspace-scoped diagnostic command bridge")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--comment")
    source.add_argument("--request-file", type=Path)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(os.environ.get("BIRDEYE_CONFIG_PATH", "config.json")),
        help="BirdEye config containing registered knowledge_roots",
    )
    parser.add_argument("--result", type=Path)
    args = parser.parse_args()

    try:
        request = load_request_from_comment(args.comment) if args.comment else load_request_file(args.request_file)
        result = execute(request, args.config.expanduser().resolve())
        exit_code = 0
    except BridgeError as exc:
        result = {
            "request_id": None,
            "completed_at": utc_now(),
            "error": type(exc).__name__,
            "message": str(exc),
        }
        exit_code = 2
    except Exception as exc:  # defensive bridge boundary
        result = {
            "request_id": None,
            "completed_at": utc_now(),
            "error": type(exc).__name__,
            "message": str(exc),
        }
        exit_code = 1

    rendered = json.dumps(result, indent=2, ensure_ascii=False)
    if args.result:
        args.result.parent.mkdir(parents=True, exist_ok=True)
        args.result.write_text(rendered, encoding="utf-8")
    print(rendered)
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
