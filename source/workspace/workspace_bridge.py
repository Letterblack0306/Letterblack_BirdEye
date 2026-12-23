from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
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
    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details: dict[str, Any] = dict(details) if details else {}


@dataclass(frozen=True)
class Workspace:
    name: str
    path: Path
    permission: str = "read_only"
    git_enabled: bool = True
    machine: str = ""
    registered: bool = True
    allow_external_paths: bool = False


@dataclass(frozen=True)
class DiagnosticRequest:
    workspace: str
    operation: str
    args: tuple[str, ...] = ()
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    request_id: str | None = None
    intent: str | None = None
    context_evidence: dict[str, Any] | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "DiagnosticRequest":
        allowed = {"workspace", "operation", "args", "timeout_seconds", "request_id",
                   "intent", "context_evidence"}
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
        intent = value.get("intent")
        if intent is not None:
            intent = _required_text(intent, "intent")
        context_evidence = value.get("context_evidence")
        if context_evidence is not None and not isinstance(context_evidence, dict):
            raise BridgeError("context_evidence must be an object")

        return cls(
            workspace=workspace,
            operation=operation,
            args=tuple(raw_args),
            timeout_seconds=timeout,
            request_id=request_id,
            intent=intent,
            context_evidence=context_evidence,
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
        if raw_path.startswith("ssh://"):
            path = Path(raw_path)
        else:
            raw_candidate = Path(raw_path).expanduser()
            path = raw_candidate.resolve() if raw_candidate.is_absolute() else (_runtime_root(config_path) / raw_candidate).resolve()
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
        result.append(Workspace(
            name=name, path=path, permission=item.get("permission", "read_only"),
            git_enabled=item.get("git") is not False,
            machine=str(item.get("machine") or "").strip(),
            allow_external_paths=bool(item.get("allow_external_paths", False)),
        ))
    return tuple(result)


def resolve_workspace(config_path: Path, name: str) -> Workspace:
    """Resolve an explicitly registered workspace ID for local execution."""
    normalized = name.strip().lower()
    try:
        raw_cfg = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        raw_cfg = {}
    local_host = socket.gethostname().casefold()
    for item in raw_cfg.get("roots", []) if isinstance(raw_cfg, dict) else []:
        if (
            isinstance(item, dict)
            and item.get("enabled", True) is True
            and str(item.get("id") or "").strip().lower() == normalized
        ):
            machine = str(item.get("machine") or "").strip()
            if machine and machine.casefold() != local_host and machine.lower() not in {"localhost", "local"}:
                raise BridgeError(
                    f"Workspace {name!r} is owned by remote machine '{machine}', not local host '{socket.gethostname()}'",
                    details={"error_code": "REMOTE_ROOT_LOCAL_EXECUTION_FORBIDDEN", "machine": machine},
                )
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
        import signal

        # A one-shot command owns its process group, not other services or
        # processes on the machine. Reap descendants even when the leader has
        # exited successfully, and preserve timeout output for the receipt.
        proc = subprocess.Popen(argv, start_new_session=True, **options)

        def signal_group(sig):
            try:
                os.killpg(proc.pid, sig)
                return True
            except ProcessLookupError:
                return False

        try:
            try:
                out, err = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                signal_group(signal.SIGTERM)
                try:
                    exc.output, exc.stderr = proc.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    signal_group(signal.SIGKILL)
                    exc.output, exc.stderr = proc.communicate(timeout=5)
                raise
            return subprocess.CompletedProcess(argv, proc.returncode, out, err)
        finally:
            if signal_group(signal.SIGTERM):
                time.sleep(0.1)
                signal_group(signal.SIGKILL)
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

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
        intent=request.intent,
        context_evidence=request.context_evidence,
    )
    _record_circuit_result(config_path, gate, payload)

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
    approval_granted: bool = False

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "RunRequest":
        allowed = {"workspace", "argv", "timeout_seconds", "request_id", "task_id", "requirement_id", "intent", "capability", "context_evidence", "approval_granted"}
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
        approval_granted = bool(value.get("approval_granted", False))
        return cls(workspace=workspace, argv=tuple(raw_argv), timeout_seconds=timeout, request_id=request_id,
                   task_id=task_id, requirement_id=requirement_id, intent=intent, capability=capability,
                   context_evidence=context_evidence, approval_granted=approval_granted)


@dataclass(frozen=True)
class RunSequenceStep:
    argv: tuple[str, ...]
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    step_id: str | None = None
    depends_on: tuple[str, ...] | None = None

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "RunSequenceStep":
        allowed = {"argv", "timeout_seconds", "step_id", "depends_on"}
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
        deps = value.get("depends_on")
        if deps is not None and (not isinstance(deps, list) or not all(isinstance(x, str) and x for x in deps)):
            raise BridgeError("depends_on must be a list of prior step IDs")
        return cls(argv=tuple(raw_argv), timeout_seconds=timeout, step_id=step_id,
                   depends_on=None if deps is None else tuple(deps))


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
    approval_granted: bool = False

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "RunSequenceRequest":
        allowed = {"workspace", "commands", "stop_on_failure", "request_id", "task_id", "requirement_id", "intent", "capability", "context_evidence", "approval_granted"}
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
                   context_evidence=context_evidence, approval_granted=bool(value.get("approval_granted", False)))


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
    if executable in {"hostname", "hostname.exe"} and len(argv) > 1:
        return True, "mutating hostname with arguments is blocked"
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
    """Allow only known safe forms. Anything unrecognised requires modify."""
    if not argv:
        return False

    name = argv[0].lower()
    args = argv[1:]

    if name == "ls":
        return all(not a.startswith("-") or a == "--" or
                   (not a.startswith("--") and set(a[1:]) <= set("laAhtrSdF1")) for a in args)

    if name == "sed":
        return (len(args) >= 3 and args[0] == "-n"
                and re.fullmatch(r"[0-9]+(?:,[0-9]+)?p", args[1]) is not None
                and all(not a.startswith("-") for a in args[2:]))

    # Only the running trusted Python interpreter may use literal print probes.
    if argv[0] == sys.executable:
        if args == ("--version",):
            return True
        if len(args) == 3 and args[:2] == ("-B", "-c"):
            import ast
            try:
                tree = ast.parse(args[2])
            except SyntaxError:
                return False
            return (len(tree.body) == 1 and isinstance(tree.body[0], ast.Expr)
                    and isinstance(tree.body[0].value, ast.Call)
                    and isinstance(tree.body[0].value.func, ast.Name)
                    and tree.body[0].value.func.id == "print"
                    and not tree.body[0].value.keywords
                    and all(isinstance(a, ast.Constant) for a in tree.body[0].value.args))

    if name in {"git", "git.exe"} and len(args) >= 3 and args[0] == "-C":
        return _is_read_only_command((argv[0], *args[2:]))

    if name in {"hostname", "hostname.exe", "whoami", "whoami.exe", "pwd", "uname", "id", "uptime"}:
        return not args or (name == "uname" and set(args) <= {"-a", "-s", "-n", "-r", "-m"})

    if name in {"df", "free", "date"}:
        return all(a in {"-h", "-m", "-g", "-k", "-u", "--utc"} or not a.startswith("-") for a in args)

    if name in {"stat", "wc", "file", "readlink", "realpath", "cat", "head", "tail"}:
        return all(
            not a.startswith("-")
            or a in {"-l", "-w", "-c", "-n", "-f", "-b", "--bytes", "--lines", "--format"}
            or re.fullmatch(r"-[ncl][0-9]+", a) is not None
            for a in args
        ) and bool(args)

    if name == "grep":
        unsafe_grep = {"-O", "--output", "--pre", "--directories=recurse"}
        return bool(args) and all(
            a not in unsafe_grep and not a.startswith("--output=") and not a.startswith("--pre=")
            for a in args
        )

    if name == "systemctl":
        if not args or args[0] not in {"show", "status", "is-active", "is-enabled", "list-units", "list-unit-files"}:
            return False
        return all(not a.startswith("--output") for a in args[1:])

    if name == "journalctl":
        unsafe_j = {"--vacuum-size", "--vacuum-time", "--vacuum-files", "--rotate", "--flush", "--relinquish-var", "--setup-keys"}
        return all(a not in unsafe_j and not any(a.startswith(u + "=") for u in unsafe_j) for a in args)

    if name in {"where", "where.exe", "which"}:
        return len(args) == 1 and not args[0].startswith(("-", "/"))

    if name in {
        "python", "python.exe", "python3",
        "node", "node.exe", "node.cmd",
        "npm", "npm.cmd", "npm.exe",
    }:
        return args == ("--version",)

    if name not in {"git", "git.exe"}:
        return False

    # Reject -c / --config-env on git (config injection)
    if any(a == "-c" or a == "--config-env" or a.startswith("--config-env=") for a in args):
        return False

    sub = args[0].lower() if args else ""
    rest = args[1:]

    if sub == "worktree":
        return rest in (("list",), ("list", "--porcelain"))

    if sub == "rev-parse":
        if rest in (("HEAD",), ("--show-toplevel",), ("--abbrev-ref", "HEAD"), ("--is-inside-work-tree",)):
            return True
        if len(rest) == 2 and rest[1] == "HEAD" and (rest[0] == "--short" or re.fullmatch(r"--short=[0-9]+", rest[0]) is not None):
            return True
        return False

    if sub == "grep":
        # Only non-executing search flags; paths after -- are literal operands.
        search, sep, paths = rest, False, ()
        if "--" in rest:
            i = rest.index("--")
            search, sep, paths = rest[:i], True, rest[i + 1:]
        flags, operands = search[:-1], search[-1:]
        return (
            bool(operands) and not operands[0].startswith("-")
            and set(flags) <= {"-n", "-i", "-l", "-E", "-F", "-G", "-w", "-v", "-c"}
            and (not sep or bool(paths))
        )

    if sub == "branch":
        list_flags = {"--list", "--all", "-a", "--remotes", "-r", "-v", "-vv", "--show-current"}
        return set(rest) <= list_flags

    if sub in {"status", "diff", "log", "show", "ls-files"}:
        # Reject output-file options, abbreviated long options and executable helpers.
        unsafe = {"--output", "--ext-diff", "--textconv", "--exec", "--open-files-in-pager"}
        for a in rest:
            if a == "--":
                break
            if a.startswith("--"):
                option = a.split("=", 1)[0]
                if any(flag.startswith(option) for flag in unsafe):
                    return False
        return True

    return False


def _compact_authority(gate: dict[str, Any]) -> dict[str, Any]:
    """Return a non-redundant authority summary for inline responses; full gate stays in receipt.json."""
    return {
        k: v for k, v in gate.items()
        if k not in {"governance_assessment", "lbe_rationale"}
    }


def _actionable_tool_failure_recovery(argv: tuple[str, ...], error_message: str | None, receipt_id: str | None) -> str:
    msg = str(error_message or "")
    exe = argv[0] if argv else "<empty>"
    if "FileNotFoundError" in msg or "WinError 2" in msg or "No such file or directory" in msg:
        host_os = "Windows" if os.name == "nt" else "POSIX"
        return (
            f"Executable '{exe}' was not found on this {host_os} host. "
            "Check the target host OS via workspace_identity and use a native executable, "
            "birdeye_inspect, or birdeye_search."
        )
    if "PermissionError" in msg or "Access is denied" in msg:
        return (
            f"Permission denied running '{exe}'. Check target permissions and active workspace scope "
            f"(receipt {receipt_id}) before retrying via an authorized route."
        )
    return f"Inspect error_message and receipt {receipt_id} before retrying with corrected arguments or target."


def _lifecycle_layers(
    gate: dict[str, Any],
    result: dict[str, Any],
    *,
    is_sequence: bool = False,
) -> dict[str, Any]:
    """Separate authorization, execution, evidence, requirement acceptance, and task completion."""
    timed_out = bool(result.get("timed_out", False))
    exit_code = result.get("exit_code")
    exec_ok = (not timed_out) and exit_code == 0
    if is_sequence and result.get("incomplete_operations"):
        exec_ok = False
    req_eval = result.get("requirement_evaluation") if isinstance(result.get("requirement_evaluation"), dict) else None
    req_status = req_eval.get("status") if req_eval else "NOT_APPLICABLE"
    return {
        "authorization": gate.get("decision"),
        "execution": "completed" if exec_ok else ("timed_out" if timed_out else "failed"),
        "evidence": (result.get("execution_evidence") or {}).get("overall_evidence"),
        "requirement_acceptance": req_status,
        "task_completion": "in_progress",
    }

def _is_ephemeral_client() -> bool:
    return (
        os.environ.get("BIRDEYE_EPHEMERAL_EXECUTION") == "1"
        or os.environ.get("BIRDEYE_EXECUTION_CLIENT") == "1"
    )


def _state_dir(config_path: Path) -> Path:
    override = os.environ.get("BIRDEYE_LOCAL_STATE_ROOT") or os.environ.get("BIRDEYE_STATE_ROOT")
    if override:
        return Path(override)
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        state_dir = Path(config.get("state_dir", "state"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        state_dir = Path("state")
    if not state_dir.is_absolute():
        state_dir = _runtime_root(config_path) / state_dir
    return state_dir


def _journal_path(config_path: Path) -> Path:
    return _state_dir(config_path) / "workspace_journal.jsonl"


def _runtime_root(config_path: Path) -> Path:
    parent = config_path.resolve().parent
    return parent.parent if parent.name == "config" else parent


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


def _read_journal(config_path: Path, *, limit: int = 200, workspace: str | None = None) -> list[dict[str, Any]]:
    path = _journal_path(config_path)
    if not path.exists():
        return []
    ws_filter = workspace.strip().lower() if workspace is not None else None
    records: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if ws_filter is not None and str(entry.get("workspace") or "").lower() != ws_filter:
                    continue
                records.append(entry)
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


_ORCHESTRATOR_LOCK = threading.RLock()
_ORCHESTRATORS: dict[Path, Any] = {}
_PENDING_HANDLERS: dict[str, Any] = {}


def _load_governance_snapshot(config_path: Path) -> dict[str, Any]:
    """Read governance.json bytes once and return path, exact SHA-256, and parsed policy."""
    for candidate in (
        config_path.resolve().parent / "governance.json",
        Path(__file__).resolve().parents[2] / "config" / "governance.json",
    ):
        if candidate.is_file():
            try:
                raw = candidate.read_bytes()
                data = json.loads(raw.decode("utf-8-sig"))
                if isinstance(data, dict):
                    return {
                        "path": str(candidate.resolve()),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "data": data,
                        "loaded": True,
                    }
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
    return {
        "path": None,
        "sha256": hashlib.sha256(b"").hexdigest(),
        "data": {},
        "loaded": False,
    }


def _load_governance_policy(config_path: Path) -> dict[str, Any]:
    return dict(_load_governance_snapshot(config_path)["data"])


def verify_receipt_policy_freshness(receipt: dict[str, Any], config_path: Path) -> dict[str, Any]:
    """Compare a persisted receipt's policy SHA-256 against the current governance.json bytes."""
    current = _load_governance_snapshot(config_path)
    authority = receipt.get("authority") if isinstance(receipt, dict) else None
    policy = authority.get("policy") if isinstance(authority, dict) else None
    recorded_sha = policy.get("sha256") if isinstance(policy, dict) else None
    recorded_path = policy.get("path") if isinstance(policy, dict) else None
    is_current = bool(recorded_sha and recorded_sha == current["sha256"])
    return {
        "current": is_current,
        "stale": not is_current,
        "receipt_policy_sha256": recorded_sha,
        "receipt_policy_path": recorded_path,
        "current_policy_sha256": current["sha256"],
        "current_policy_path": current["path"],
        "reason": (
            "Receipt policy SHA-256 matches current governance.json bytes."
            if is_current
            else (
                "Receipt policy SHA-256 does not match current governance.json; "
                "stale policy evidence cannot be presented as current."
            )
        ),
    }


def _approvals_path(config_path: Path) -> Path:
    return _state_dir(config_path) / "lbe_approvals.json"


def _load_approvals(config_path: Path) -> dict[str, dict[str, Any]]:
    path = _approvals_path(config_path)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(data, dict) and isinstance(data.get("approvals"), dict):
        return dict(data["approvals"])
    return {}


def _write_approvals(config_path: Path, approvals: dict[str, dict[str, Any]]) -> None:
    path = _approvals_path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"approvals": approvals}, indent=2, sort_keys=True) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".approvals-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def record_operation_approval(
    operation_id: str,
    config_path: Path | None = None,
    *,
    approved_by: str = "control-center",
    note: str = "",
) -> dict[str, Any]:
    op_id = _required_text(operation_id, "operation_id")
    cfg = (config_path or (Path(__file__).resolve().parents[2] / "config" / "config.json")).resolve()
    snapshot = _load_governance_snapshot(cfg)
    with _ORCHESTRATOR_LOCK:
        approvals = _load_approvals(cfg)
        entry = {
            "operation_id": op_id,
            "approved_by": approved_by,
            "approved_at": utc_now(),
            "note": note,
            "policy_path": snapshot["path"],
            "policy_sha256": snapshot["sha256"],
        }
        approvals[op_id] = entry
        _write_approvals(cfg, approvals)
    return entry


def _get_owner_approval(operation_id: str, config_path: Path | None = None) -> dict[str, Any] | None:
    if not isinstance(operation_id, str) or not operation_id.strip():
        return None
    cfg = (config_path or (Path(__file__).resolve().parents[2] / "config" / "config.json")).resolve()
    with _ORCHESTRATOR_LOCK:
        entry = _load_approvals(cfg).get(operation_id.strip())
        return dict(entry) if isinstance(entry, dict) else None


def has_owner_approval(operation_id: str, config_path: Path | None = None) -> bool:
    return _get_owner_approval(operation_id, config_path) is not None


def _consume_owner_approval(operation_id: str, config_path: Path | None = None) -> bool:
    if not isinstance(operation_id, str) or not operation_id.strip():
        return False
    cfg = (config_path or (Path(__file__).resolve().parents[2] / "config" / "config.json")).resolve()
    with _ORCHESTRATOR_LOCK:
        approvals = _load_approvals(cfg)
        if operation_id.strip() not in approvals:
            return False
        approvals.pop(operation_id.strip(), None)
        _write_approvals(cfg, approvals)
        return True


def _access_lease_open(config_path: Path) -> bool:
    try:
        from source.adapters import remote_transport
        lease_path = _state_dir(config_path) / "access_tunnel.json"
        if not lease_path.is_file():
            return False
        orig = remote_transport.STATE_FILE
        try:
            remote_transport.STATE_FILE = lease_path
            return remote_transport.lease_is_open()
        finally:
            remote_transport.STATE_FILE = orig
    except Exception:
        return False


def _governance_blocked_rule(
    config_path: Path,
    argv: tuple[str, ...],
    *,
    policy: dict[str, Any] | None = None,
) -> str | None:
    if not argv:
        return None
    import re, shlex
    policy = policy if policy is not None else _load_governance_policy(config_path)
    blocked = policy.get("blocked_commands")
    if not isinstance(blocked, list):
        return None
    exe_stem = Path(argv[0]).stem.lower()
    exe_name = Path(argv[0]).name.lower()
    norm_tokens = [exe_stem, *(str(arg).lower() for arg in argv[1:])]
    extra_tokens: list[str] = []
    if exe_stem in {"powershell", "pwsh"}:
        for i, arg in enumerate(argv[1:], start=1):
            flag = str(arg).lower().lstrip("-/")
            if flag in {"c", "command"} and i + 1 < len(argv):
                script = str(argv[i + 1])
                try:
                    parts = shlex.split(script, posix=False)
                except ValueError:
                    parts = script.split()
                for part in parts:
                    for sub in re.split(r"[;|&]+", part):
                        cleaned_sub = sub.strip().strip("\"'").lower()
                        if cleaned_sub:
                            extra_tokens.append(cleaned_sub)
    check_tokens = norm_tokens[1:] + extra_tokens
    for entry in blocked:
        if not isinstance(entry, str) or not entry.strip():
            continue
        tokens = [tok.lower() for tok in entry.split()]
        if len(tokens) == 1:
            tok = tokens[0]
            if exe_stem == tok or exe_name == tok:
                return entry
            clean_tok = tok.lstrip("-/")
            if clean_tok in {"set-executionpolicy", "encodedcommand", "enc"} and any(
                part.lstrip("-/") == clean_tok
                or (clean_tok == "encodedcommand" and part.lstrip("-/").startswith("enc") and "encodedcommand".startswith(part.lstrip("-/")))
                for part in check_tokens
            ):
                return entry
            if exe_stem in {"powershell", "pwsh"}:
                if clean_tok and tok.startswith(("-", "/")):
                    if any(part.lstrip("-/") == clean_tok for part in check_tokens):
                        return entry
                elif clean_tok:
                    if any(part == clean_tok for part in check_tokens):
                        return entry
        else:
            if len(norm_tokens) >= len(tokens) and norm_tokens[:len(tokens)] == tokens:
                return entry
            if exe_stem in {"powershell", "pwsh"} and extra_tokens:
                for idx in range(len(extra_tokens) - len(tokens) + 1):
                    if extra_tokens[idx:idx + len(tokens)] == tokens:
                        return entry
    return None

def _get_process_orchestrator(state_db: Path):
    from lbe_system.integration import _ensure_lbe_import_path
    _ensure_lbe_import_path()
    from lbe_guard_inspector.runtime.tool_orchestration import (
        GovernedToolOrchestrator,
        ToolAccessClass,
        ToolRegistry,
        ToolRiskClass,
        ToolSpec,
    )

    resolved = state_db.resolve()
    with _ORCHESTRATOR_LOCK:
        cached = _ORCHESTRATORS.get(resolved)
        if cached is not None:
            return cached

        def dispatch(request):
            handler = _PENDING_HANDLERS.get(request.operation_id)
            if handler is None:
                raise RuntimeError(f"missing bound handler for operation {request.operation_id}")
            return handler(request)

        registry = ToolRegistry()
        for tool_id, capability, req_args, opt_args, access_cls, risk_cls, timeout in (
            ("workspace.inspect", "inspect", ("argv", "timeout_seconds"), (), ToolAccessClass.READ, ToolRiskClass.LOW, float(MAX_TIMEOUT_SECONDS)),
            ("workspace.modify", "modify", ("argv", "timeout_seconds"), (), ToolAccessClass.WRITE, ToolRiskClass.MEDIUM, float(MAX_TIMEOUT_SECONDS)),
            ("desktop.action", "inspect", ("action",), ("params",), ToolAccessClass.READ, ToolRiskClass.MEDIUM, 60.0),
            ("desktop.action.modify", "modify", ("action",), ("params",), ToolAccessClass.WRITE, ToolRiskClass.MEDIUM, 60.0),
            ("browser.action", "inspect", ("action",), ("params",), ToolAccessClass.READ, ToolRiskClass.MEDIUM, 60.0),
            ("browser.action.modify", "modify", ("action",), ("params",), ToolAccessClass.WRITE, ToolRiskClass.MEDIUM, 60.0),
            ("image.generate", "modify", ("provider", "model"), ("destination",), ToolAccessClass.WRITE, ToolRiskClass.MEDIUM, 180.0),
            ("image.deliver", "modify", ("destination",), ("format",), ToolAccessClass.WRITE, ToolRiskClass.MEDIUM, 60.0),
        ):
            registry.register(
                ToolSpec(
                    tool_id=tool_id,
                    capability=capability,
                    required_arguments=req_args,
                    optional_arguments=opt_args,
                    access_class=access_cls,
                    risk_class=risk_cls,
                    timeout_seconds=timeout,
                    preconditions=("registered BirdEye runtime or control-plane boundary",),
                    expected_evidence=("operation receipt",),
                    failure_modes=("policy denial", "authorization required", "execution failure"),
                ),
                dispatch,
            )
        orchestrator = GovernedToolOrchestrator(registry=registry, state_db=resolved)
        _ORCHESTRATORS[resolved] = orchestrator
        return orchestrator


def _norm_cmd_exe(token: str) -> str:
    stem = Path(str(token)).stem.lower()
    if stem == "python" or re.fullmatch(r"python3(?:\.\d+)?", stem):
        return "python"
    return stem


def _governance_allowlist_violation(
    config_path: Path,
    argv: tuple[str, ...],
    *,
    writable: bool,
    policy: dict[str, Any] | None = None,
) -> str | None:
    if not argv:
        return None
    policy = policy if policy is not None else _load_governance_policy(config_path)
    allowed = policy.get("allowed_commands")
    if not isinstance(allowed, list) or not allowed:
        return None
    permitted = list(allowed)
    if writable and isinstance(policy.get("mutation_commands"), list):
        permitted.extend(policy["mutation_commands"])
    exe_norm = _norm_cmd_exe(argv[0])
    exe_name = Path(str(argv[0])).name.lower()
    tail = [str(arg).lower() for arg in argv[1:]]
    for entry in permitted:
        if not isinstance(entry, list) or not entry:
            continue
        pat0 = str(entry[0]).strip()
        if not pat0:
            continue
        if exe_norm != _norm_cmd_exe(pat0) and exe_name != pat0.lower():
            continue
        pat_tail = [str(tok).lower() for tok in entry[1:]]
        if len(tail) >= len(pat_tail) and tail[:len(pat_tail)] == pat_tail:
            return None
    return "command not in allowed_commands"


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

    current = _execution_workspace(config_path, workspace.name)
    if current != workspace:
        raise BridgeError("Workspace registration changed during execution")
    probe = (len(argv) == 2 and argv[1] == "--version"
             and Path(argv[0]).is_absolute()
             and Path(argv[0]).resolve() == Path(sys.executable).resolve())
    read_only = probe or _is_read_only_command(argv)
    required = "inspect" if read_only else "modify"
    permission = current.permission
    writable = permission == "write_allowed"
    mode = resolve_mode(ModeRequest(
        intent="inspect_workspace" if read_only else "fix_issue",
        permission="write_allowed" if writable else "read_only",
        workspace_root=str(current.path),
        runtime_policy="development" if writable else "audit",
    ))
    normalized = (Path(argv[0]).stem.lower(), *argv[1:])
    dangerous, dangerous_reason = _is_dangerous_command(normalized)
    policy_snapshot = _load_governance_snapshot(config_path)
    policy = policy_snapshot["data"]
    allowlist_active = bool(isinstance(policy.get("allowed_commands"), list) and policy.get("allowed_commands"))
    blocked_rule = _governance_blocked_rule(config_path, argv, policy=policy)
    allowlist_rule = _governance_allowlist_violation(config_path, argv, writable=writable, policy=policy)
    # Reject explicit external paths before dispatch. This does not sandbox
    # code executed inside a trusted write-enabled workspace.
    external_path = False
    if not current.allow_external_paths:
        for argument in argv[1:]:
            value = argument.partition("=")[2] if argument.startswith("-") and "=" in argument else argument
            candidate = Path(value)
            if candidate.is_absolute() or ".." in candidate.parts or "/" in value or "\\" in value:
                try:
                    if not (current.path / candidate).resolve().is_relative_to(current.path):
                        external_path = True
                except (OSError, ValueError, RuntimeError):
                    external_path = True
    shell_wrapper = _is_shell_wrapper(normalized)
    # Honor owner-authorized write_allowed workspaces (or an active system access lease)
    # for shell wrappers while enforcing explicit governance.blocked_commands / destructive guards.
    powershell_authorized = (
        shell_wrapper
        and (writable or _access_lease_open(config_path))
    )
    forbidden_reasons: list[str] = []
    if blocked_rule:
        forbidden_reasons.append(f"governance.blocked_commands ({blocked_rule})")
    if allowlist_rule:
        forbidden_reasons.append(f"governance.allowed_commands ({allowlist_rule})")
    if dangerous:
        forbidden_reasons.append(f"dangerous-command ({dangerous_reason or 'policy'})")
    if external_path:
        forbidden_reasons.append("workspace-boundary (external path)")
    if shell_wrapper and not powershell_authorized:
        forbidden_reasons.append("shell-wrapper-disallowed")
    if permission not in ("read_only", "audit_only", "write_allowed"):
        forbidden_reasons.append(f"invalid-permission ({permission})")
    boundary_checks = {
        "blocked_commands": f"violated ({blocked_rule})" if blocked_rule else "cleared",
        "dangerous_command": f"violated ({dangerous_reason or 'policy'})" if dangerous else "cleared",
        "workspace_boundary": "violated (external path outside registered root)" if external_path else "cleared",
        "shell_wrapper": (
            "cleared (authorized for write_allowed workspace)"
            if (shell_wrapper and powershell_authorized)
            else ("violated (shell wrapper disallowed)" if shell_wrapper else "cleared")
        ),
        "command_allowlist": (
            f"violated ({allowlist_rule})"
            if allowlist_rule
            else (
                "cleared (matched allowed_commands)"
                if allowlist_active
                else "inactive (boundary-only mode; ordinary in-scope commands allowed)"
            )
        ),
    }
    return {
        "workspace": current,
        "probe": probe,
        "read_only": read_only,
        "required": required,
        "mode": mode,
        "writable": writable,
        "dangerous": dangerous,
        "external_path": external_path,
        "blocked_rule": blocked_rule,
        "policy_path": policy_snapshot["path"],
        "policy_sha256": policy_snapshot["sha256"],
        "policy_mode": "allowlist-restricted" if allowlist_active else "boundary-only",
        "classification": "read_only" if read_only else "mutation",
        "allowlist_active": allowlist_active,
        "allowlist_rule": allowlist_rule,
        "shell_wrapper": shell_wrapper,
        "powershell_authorized": powershell_authorized,
        "boundary_checks": boundary_checks,
        "forbidden_rule": "; ".join(forbidden_reasons) if forbidden_reasons else None,
        "explicitly_forbidden": bool(forbidden_reasons),
        "intent_scope_conflict": bool(
            not read_only and capability in ("inspect", "search", "read_only")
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
    approval_granted: bool = False,
    intent: str | None = None,
    context_evidence: dict[str, Any] | None = None,
    history: Any = None,
    state_dir: Path | None = None,
    ledger: Any = None,
    requirement_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Authorize and execute one workspace command through the LBE clone.

    ``workspace_run`` and every other workspace execution route must enter here.
    The clone's ``GovernedToolOrchestrator`` resolves authorization, enforces the
    registered-tool catalog and returns a receipt. The subprocess runner is only
    reachable from inside an authorized handler, so a denied request cannot
    execute. ``runner`` receives the derived gate so it can observe ``mutation``.

    Existing inherited circuit state is consulted before dispatch, scoped by
    workspace and resolved intent. New context evidence permits a fresh bounded
    attempt; otherwise repeated failures leave the circuit open.
    """
    from lbe_system.integration import _ensure_lbe_import_path
    _ensure_lbe_import_path()
    from lbe_guard_inspector.runtime.tool_orchestration import (
        ToolExecutionContext,
        ToolExecutionResult,
        ToolRequest,
        ToolReceiptStatus,
    )

    inputs = _authority_inputs(config_path, workspace, argv, capability=capability)
    required = inputs["required"]
    tool_id = f"workspace.{required}"
    op_id = operation_id or f"ws-{uuid.uuid4().hex}"
    resolved_intent = _intent_for(argv, intent)
    from lbe_system.integration import execution_context
    guidance = execution_context(workspace.name, workspace.path, _load_governance_policy(config_path),
                                 resolved_intent, ephemeral=_is_ephemeral_client())
    circuit_key = f"{workspace.name}:{resolved_intent}"
    evidence_hash = hashlib.sha256(
        json.dumps(context_evidence or {}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    with _ORCHESTRATOR_LOCK:
        circuits = _load_circuits(config_path)
        circuit = circuits.get(circuit_key, {})
        # New provider evidence is a legitimate reconciliation point and permits
        # a fresh bounded attempt for this intent.
        if circuit.get("tripped") and circuit.get("evidence_hash") != evidence_hash and context_evidence:
            circuits.pop(circuit_key, None)
            _save_circuits(config_path, circuits)
            circuit = {}
        if circuit.get("tripped"):
            failure_class = circuit.get("failure_class", "unknown")
            reason = "repeated failures without new runtime evidence"
            _append_journal(
                config_path, workspace=workspace.name, task_id=task_id, argv=argv,
                exit_code=None, duration=0, head_before=None, head_after=None,
                classification="WORKSPACE_CIRCUIT_OPEN",
                error=f"{failure_class}: {reason}", receipt_id=None,
            )
            raise BridgeError(
                f"WORKSPACE_CIRCUIT_OPEN\n\nWorkspace: {workspace.name}\n"
                f"Intent: {resolved_intent}\nFailure class: {failure_class}\n"
                f"Reason: {reason}",
                details={
                    "decision": "CIRCUIT_OPEN",
                    "failure_kind": "repeated-failure-circuit",
                    "workspace": workspace.name,
                    "intent": resolved_intent,
                    "circuit_key": circuit_key,
                    "failure_class": failure_class,
                    "circuit_count": circuit.get("count"),
                    "workspace_context": guidance,
                    "corrective_action": "Review the last failure and provide changed evidence before retrying.",
                    "reason": reason,
                },
            )
    gate: dict[str, Any] = {
        "authority": "embedded-lbe",
        "decision": None,
        "workspace": inputs["workspace"].name,
        "mode": inputs["mode"].mode,
        "capability": required,
        "mutation": not inputs["read_only"],
        "intent": resolved_intent,
        "workspace_context": guidance,
        "context_evidence": bool(context_evidence),
        "circuit_key": circuit_key,
        "evidence_hash": evidence_hash,
        "reason": None,
        "lbe_rationale": None,
        "governance_assessment": None,
        "dispatch": "governed-tool-orchestrator",
        "tool_id": tool_id,
        "operation_id": op_id,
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
                    "verified": payload.get("reconciliation", {}).get("performed") is True,
                    "tool_id": request.tool_id,
                    "argv": list(argv),
                    "metadata": {
                        "operation_id": request.operation_id,
                        "workspace": gate["workspace"],
                    },
                },
            ),
        )

    from source.adapters.machine_ssh_target import validate_persistent_storage_path
    ledger_db = validate_persistent_storage_path(
        _state_dir(config_path) / "lbe_mutation_ledger.sqlite3",
        config_path=config_path,
    )
    orchestrator = _get_process_orchestrator(ledger_db)
    approval_entry = _get_owner_approval(op_id, config_path)
    stale_approval_sha: str | None = None
    owner_approved = False
    approval_meta: tuple[tuple[str, str], ...] = ()
    if approval_entry is not None:
        recorded_approval_sha = approval_entry.get("policy_sha256")
        if recorded_approval_sha and recorded_approval_sha != inputs["policy_sha256"]:
            stale_approval_sha = str(recorded_approval_sha)
        else:
            owner_approved = True
            meta_pairs: list[tuple[str, str]] = [
                ("operation_id", op_id),
                ("approved_by", str(approval_entry.get("approved_by") or "owner")),
                ("approved_at", str(approval_entry.get("approved_at") or "")),
            ]
            if approval_entry.get("note"):
                meta_pairs.append(("note", str(approval_entry["note"])))
            if recorded_approval_sha:
                meta_pairs.append(("policy_sha256", str(recorded_approval_sha)))
            approval_meta = tuple(meta_pairs)
    effective_approval = bool(approval_granted or owner_approved)
    with _ORCHESTRATOR_LOCK:
        _PENDING_HANDLERS[op_id] = handler
    try:
        receipt = orchestrator.invoke(
            ToolRequest(
                operation_id=op_id,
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
                    approval_granted=effective_approval,
                    workspace_permission=inputs["workspace"].permission,
                    policy_path=inputs["policy_path"],
                    policy_sha256=inputs["policy_sha256"],
                    policy_mode=inputs["policy_mode"],
                    classification=inputs["classification"],
                    evaluated_boundaries=tuple(inputs["boundary_checks"].items()),
                    forbidden_rule=inputs["forbidden_rule"],
                    approval_metadata=approval_meta,
                    stale_approval_policy_sha256=stale_approval_sha,
                ),
            )
        )
    finally:
        with _ORCHESTRATOR_LOCK:
            _PENDING_HANDLERS.pop(op_id, None)
    approval_consumed = False
    if owner_approved and receipt.status is ToolReceiptStatus.EXECUTED:
        approval_consumed = _consume_owner_approval(op_id, config_path)

    auth_decision = receipt.authorization
    verdict = auth_decision.verdict.value if auth_decision is not None else receipt.status.value
    assessment = (
        auth_decision.to_evidence_dict()
        if auth_decision is not None and hasattr(auth_decision, "to_evidence_dict")
        else {
            "decision": verdict,
            "capability": required,
            "why": receipt.error_message or "authorization resolved",
            "recovery": None,
            "violated_rule": inputs.get("forbidden_rule"),
            "policy_mode": inputs["policy_mode"],
            "classification": inputs["classification"],
            "policy": {
                "path": inputs["policy_path"],
                "sha256": inputs["policy_sha256"],
                "mode": inputs["policy_mode"],
            },
            "workspace": {
                "id": inputs["workspace"].name,
                "root": str(inputs["workspace"].path),
                "permission": inputs["workspace"].permission,
            },
            "mode": {
                "name": inputs["mode"].mode,
                "rationale": inputs["mode"].rationale,
            },
            "boundaries": dict(inputs["boundary_checks"]),
            "approval": {"applied": False},
        }
    )
    approval_info = dict(assessment.get("approval") or {})
    approval_info["consumed"] = approval_consumed
    if stale_approval_sha:
        approval_info["stale_rejected"] = True
        approval_info["stale_policy_sha256"] = stale_approval_sha
    assessment["approval"] = approval_info

    why = str(assessment["why"])
    recovery = assessment.get("recovery")
    boundary_checks = dict(assessment.get("boundaries") or {})
    policy_info = dict(assessment.get("policy") or {})
    mode_info = dict(assessment.get("mode") or {})
    workspace_info = dict(assessment.get("workspace") or {})

    gate["decision"] = verdict
    gate["workspace"] = workspace_info.get("id") or inputs["workspace"].name
    gate["workspace_root"] = workspace_info.get("root") or str(inputs["workspace"].path)
    gate["workspace_permission"] = workspace_info.get("permission") or inputs["workspace"].permission
    gate["mode"] = mode_info.get("name") or inputs["mode"].mode
    gate["mode_rationale"] = mode_info.get("rationale") or inputs["mode"].rationale
    gate["policy"] = policy_info
    gate["boundaries"] = boundary_checks
    gate["approval"] = approval_info
    gate["reason"] = why
    gate["lbe_rationale"] = why
    gate["recovery"] = recovery
    gate["violated_rule"] = assessment.get("violated_rule")
    gate["governance_assessment"] = assessment
    gate["receipt_id"] = receipt.receipt_id
    gate["status"] = receipt.status.value
    gate["error_code"] = receipt.error_code
    if history is not None:
        history.emit(
            "authorization.resolved",
            decision=verdict,
            operation_id=op_id,
            receipt_id=receipt.receipt_id,
            policy_path=policy_info.get("path"),
            policy_sha256=policy_info.get("sha256"),
            policy_mode=policy_info.get("mode"),
            workspace_permission=gate["workspace_permission"],
            mode=gate["mode"],
            mode_rationale=gate["mode_rationale"],
            boundaries=boundary_checks,
            rationale=why,
            recovery=recovery,
            approval=approval_info,
        )
    receipt_failed = receipt.status is ToolReceiptStatus.FAILED
    _append_journal(config_path, workspace=gate["workspace"], task_id=task_id,
                    argv=(required,), exit_code=None, duration=0,
                    head_before=None, head_after=None,
                    classification=("TOOL_EXECUTION_FAILED" if receipt_failed else "LBE_" + verdict),
                    error=(receipt.error_message if receipt_failed else gate["reason"]),
                    receipt_id=receipt.receipt_id)
    if receipt.status is not ToolReceiptStatus.EXECUTED:
        if receipt_failed and not recovery:
            recovery = _actionable_tool_failure_recovery(argv, receipt.error_message, receipt.receipt_id)
            gate["recovery"] = recovery
        rule_name = (
            receipt.error_code or "tool-execution-failure"
            if receipt_failed
            else assessment.get("violated_rule") or inputs.get("forbidden_rule") or (
                "lbe-capability-escalation" if verdict == "ESCALATE" else "lbe-authorization-policy"
            )
        )
        failure_kind = (
            "tool-execution-failure" if receipt_failed
            else "authorization-prerequisite" if verdict == "ESCALATE"
            else "policy-denial"
        )
        expected = (
            f"registered tool handler to complete successfully for operation_id={op_id}"
            if receipt_failed
            else f"write_allowed permission or Control Center owner approval for operation_id={op_id}"
            if verdict == "ESCALATE"
            else f"permitted non-destructive command within workspace '{gate['workspace']}'"
        )
        found = (
            f"receipt_status={receipt.status.value}, error_code={receipt.error_code}, "
            f"error_message={receipt.error_message}"
            if receipt_failed
            else f"permission={inputs['workspace'].permission}, capability={required}, approval_granted={effective_approval}"
            if verdict == "ESCALATE"
            else f"argv={list(argv)}, permission={inputs['workspace'].permission}"
        )
        if not recovery:
            recovery = (
                f"Review rule {rule_name} for workspace '{gate['workspace']}'. "
                f"Use a permitted command or resolve the stated authorization requirement "
                f"through the configured owner authority (operation {op_id})."
            )
            gate["recovery"] = recovery
        exec_hist: dict[str, Any] | None = None
        ledger_recorded = False
        if history is not None and state_dir is not None:
            completed_at = utc_now()
            exec_hist = history.finalize(
                state_dir,
                {
                    "authority": gate,
                    "task_id": task_id,
                    "argv": list(argv),
                    "executed": False,
                    "exit_code": None,
                    "timed_out": False,
                    "completed_at": completed_at,
                    "decision": verdict,
                    "failure_kind": failure_kind,
                    "rule": rule_name,
                    "why": receipt.error_message if receipt_failed else why,
                    "recovery": recovery,
                    "overall_evidence": "FAILED" if receipt_failed else verdict,
                    "requirement_id": requirement_id,
                },
            )
            if ledger is not None and task_id:
                ledger.record_execution(
                    task_id=task_id,
                    workspace=gate["workspace"],
                    execution_id=history.execution_id,
                    argv=list(argv),
                    exit_code=None,
                    timed_out=False,
                    overall_evidence="FAILED" if receipt_failed else verdict,
                    evaluation_status="FAIL" if receipt_failed else verdict,
                    requirement_status=None,
                    receipt_path=exec_hist["receipt_path"],
                    receipt_sha256=exec_hist["receipt_sha256"],
                    event_history_sha256=exec_hist["event_history_sha256"],
                    intent=intent,
                )
                ledger_recorded = True
        details: dict[str, Any] = {
            "decision": verdict,
            "failure_kind": failure_kind,
            "rule": rule_name,
            "rule_id": rule_name,
            "corrective_action": recovery or expected,
            "reason": receipt.error_message if receipt_failed else why,
            "why": receipt.error_message if receipt_failed else why,
            "recovery": recovery,
            "policy": policy_info,
            "mode_rationale": gate["mode_rationale"],
            "boundaries": boundary_checks,
            "approval": approval_info,
            "authority": _compact_authority(gate),
            "expected": expected,
            "found": found,
            "receipt_id": receipt.receipt_id,
            "operation_id": op_id,
            "error_code": receipt.error_code,
            "receipt_error_message": receipt.error_message,
            "executed": False,
            "exit_code": None,
        }
        if exec_hist is not None:
            details["execution_history"] = exec_hist
            details["task_id"] = task_id
            details["ledger_recorded"] = ledger_recorded
        raise BridgeError(
            f"LBE {verdict} [{failure_kind}] ({rule_name}): "
            f"{receipt.error_message if receipt_failed else why} | "
            f"expected {expected}; found {found} | recovery: {recovery} "
            f"(receipt {receipt.receipt_id}, operation {op_id})",
            details=details,
        )
    return gate, payload


def governed_tool_invoke(
    config_path: Path,
    *,
    tool_id: str,
    capability: str,
    arguments: dict[str, Any],
    runner: Any,
    workspace_id: str = "birdeye-control-plane",
    workspace_root: Path | None = None,
    operation_id: str | None = None,
    task_id: str | None = None,
    approval_granted: bool = False,
    explicitly_forbidden: bool = False,
    forbidden_rule: str | None = None,
    destructive: bool = False,
    expected_rule_hint: str | None = None,
    found_hint: str | None = None,
) -> tuple[dict[str, Any], Any]:
    """Govern non-workspace tool surfaces (desktop, browser, images) through LBE."""
    from lbe_system.integration import _ensure_lbe_import_path
    _ensure_lbe_import_path()
    from lbe_guard_inspector.runtime.mode_controller import ModeRequest, resolve_mode
    from lbe_guard_inspector.runtime.tool_orchestration import (
        ToolExecutionContext,
        ToolExecutionResult,
        ToolRequest,
        ToolReceiptStatus,
    )

    root = (workspace_root or Path(__file__).resolve().parents[2]).resolve()
    writable = capability == "modify" and not explicitly_forbidden
    mode = resolve_mode(ModeRequest(
        intent="inspect_workspace" if capability == "inspect" else "fix_issue",
        permission="write_allowed" if writable else "read_only",
        workspace_root=str(root),
        runtime_policy="development" if writable else "audit",
    ))
    op_id = operation_id or f"{tool_id.replace('.', '-')}-{uuid.uuid4().hex}"
    gate: dict[str, Any] = {
        "authority": "embedded-lbe",
        "decision": None,
        "workspace": workspace_id,
        "mode": mode.mode,
        "capability": capability,
        "mutation": capability == "modify",
        "reason": None,
        "dispatch": "governed-tool-orchestrator",
        "tool_id": tool_id,
        "operation_id": op_id,
        "receipt_id": None,
        "status": None,
        "error_code": None,
    }
    payload_box: dict[str, Any] = {}

    def handler(request: ToolRequest) -> ToolExecutionResult:
        out = runner(gate)
        payload_box["result"] = out
        return ToolExecutionResult(
            output={"tool_id": request.tool_id, "ok": bool(out.get("ok", True)) if isinstance(out, dict) else True},
            evidence=(
                {
                    "ref": f"{tool_id}:{request.operation_id}",
                    "source_type": "runtime",
                    "verified": isinstance(out, dict) and out.get("reconciliation", {}).get("performed") is True,
                    "tool_id": request.tool_id,
                    "metadata": {"operation_id": request.operation_id, "workspace": workspace_id},
                },
            ),
        )

    policy_snapshot = _load_governance_snapshot(config_path)
    tool_boundaries = {
        "explicit_policy_block": f"violated ({forbidden_rule or 'policy'})" if explicitly_forbidden else "cleared",
        "destructive_guard": "violated (destructive)" if destructive else "cleared",
        "workspace_scope": "cleared",
    }
    from source.adapters.machine_ssh_target import validate_persistent_storage_path
    ledger_db = validate_persistent_storage_path(
        _state_dir(config_path) / "lbe_mutation_ledger.sqlite3",
        config_path=config_path,
    )
    orchestrator = _get_process_orchestrator(ledger_db)
    approval_entry = _get_owner_approval(op_id, config_path)
    stale_approval_sha: str | None = None
    owner_approved = False
    approval_meta: tuple[tuple[str, str], ...] = ()
    if approval_entry is not None:
        recorded_approval_sha = approval_entry.get("policy_sha256")
        if recorded_approval_sha and recorded_approval_sha != policy_snapshot["sha256"]:
            stale_approval_sha = str(recorded_approval_sha)
        else:
            owner_approved = True
            meta_pairs = [
                ("operation_id", op_id),
                ("approved_by", str(approval_entry.get("approved_by") or "owner")),
                ("approved_at", str(approval_entry.get("approved_at") or "")),
            ]
            if recorded_approval_sha:
                meta_pairs.append(("policy_sha256", str(recorded_approval_sha)))
            approval_meta = tuple(meta_pairs)
    effective_approval = bool(approval_granted or owner_approved)
    with _ORCHESTRATOR_LOCK:
        _PENDING_HANDLERS[op_id] = handler
    try:
        receipt = orchestrator.invoke(
            ToolRequest(
                operation_id=op_id,
                tool_id=tool_id,
                arguments=dict(arguments),
                context=ToolExecutionContext(
                    mode_decision=mode,
                    workspace_id=workspace_id,
                    workspace_root=root,
                    configured_root_id=workspace_id,
                    explicitly_forbidden=explicitly_forbidden,
                    destructive=destructive,
                    task_id=task_id,
                    approval_granted=effective_approval,
                    workspace_permission="write_allowed" if writable else "read_only",
                    policy_path=policy_snapshot["path"],
                    policy_sha256=policy_snapshot["sha256"],
                    policy_mode="boundary-only",
                    classification="read_only" if capability == "inspect" else "mutation",
                    evaluated_boundaries=tuple(tool_boundaries.items()),
                    forbidden_rule=forbidden_rule,
                    approval_metadata=approval_meta,
                    stale_approval_policy_sha256=stale_approval_sha,
                ),
            )
        )
    finally:
        with _ORCHESTRATOR_LOCK:
            _PENDING_HANDLERS.pop(op_id, None)
    approval_consumed = False
    if owner_approved and receipt.status is ToolReceiptStatus.EXECUTED:
        approval_consumed = _consume_owner_approval(op_id, config_path)

    auth_decision = receipt.authorization
    verdict = auth_decision.verdict.value if auth_decision is not None else receipt.status.value
    assessment = (
        auth_decision.to_evidence_dict()
        if auth_decision is not None and hasattr(auth_decision, "to_evidence_dict")
        else {
            "decision": verdict,
            "capability": capability,
            "why": receipt.error_message or "authorization resolved",
            "recovery": expected_rule_hint,
            "violated_rule": forbidden_rule,
            "policy_mode": "boundary-only",
            "classification": "read_only" if capability == "inspect" else "mutation",
            "policy": {
                "path": policy_snapshot["path"],
                "sha256": policy_snapshot["sha256"],
                "mode": "boundary-only",
            },
            "workspace": {
                "id": workspace_id,
                "root": str(root),
                "permission": "write_allowed" if writable else "read_only",
            },
            "mode": {
                "name": mode.mode,
                "rationale": mode.rationale,
            },
            "boundaries": dict(tool_boundaries),
            "approval": {"applied": False},
        }
    )
    approval_info = dict(assessment.get("approval") or {})
    approval_info["consumed"] = approval_consumed
    if stale_approval_sha:
        approval_info["stale_rejected"] = True
        approval_info["stale_policy_sha256"] = stale_approval_sha
    assessment["approval"] = approval_info
    why = str(assessment["why"])
    recovery = assessment.get("recovery") or (None if receipt.status is ToolReceiptStatus.EXECUTED else expected_rule_hint)
    gate["decision"] = verdict
    gate["workspace_root"] = str(root)
    gate["workspace_permission"] = "write_allowed" if writable else "read_only"
    gate["mode_rationale"] = mode.rationale
    gate["policy"] = dict(assessment.get("policy") or {})
    gate["boundaries"] = dict(assessment.get("boundaries") or {})
    gate["approval"] = approval_info
    gate["lbe_rationale"] = why
    gate["reason"] = why
    gate["recovery"] = recovery
    gate["governance_assessment"] = assessment
    gate["receipt_id"] = receipt.receipt_id
    gate["status"] = receipt.status.value
    gate["error_code"] = receipt.error_code
    _append_journal(config_path, workspace=workspace_id, task_id=task_id,
                    argv=(tool_id, capability), exit_code=None, duration=0,
                    head_before=None, head_after=None,
                    classification="LBE_" + verdict, error=gate["reason"],
                    receipt_id=receipt.receipt_id)
    if receipt.status is not ToolReceiptStatus.EXECUTED:
        rule_name = assessment.get("violated_rule") or forbidden_rule or (
            "lbe-capability-escalation" if verdict == "ESCALATE" else "lbe-authorization-policy"
        )
        failure_kind = "authorization-prerequisite" if verdict == "ESCALATE" else "policy-denial"
        expected = expected_rule_hint or f"permitted {tool_id} operation within authorized BirdEye boundary"
        found = found_hint or f"tool={tool_id}, forbidden={explicitly_forbidden}"
        raise BridgeError(
            f"LBE {verdict} [{failure_kind}] ({rule_name}): {why} | "
            f"expected {expected}; found {found} | recovery: {recovery} "
            f"(receipt {receipt.receipt_id}, operation {op_id})",
            details={
                "decision": verdict,
                "failure_kind": failure_kind,
                "rule": rule_name,
                "why": why,
                "recovery": recovery,
                "policy": gate["policy"],
                "mode_rationale": gate["mode_rationale"],
                "boundaries": gate["boundaries"],
                "approval": approval_info,
                "authority": gate,
                "governance_assessment": assessment,
                "expected": expected,
                "found": found,
                "receipt_id": receipt.receipt_id,
                "operation_id": op_id,
                "error_code": receipt.error_code,
            },
        )
    return gate, payload_box.get("result")

def _record_circuit_result(config_path: Path, gate: dict[str, Any], result: dict[str, Any]) -> None:
    if gate.get("registered") is False:
        return
    with _ORCHESTRATOR_LOCK:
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
    intent: str = "",
    history: Any = None,
    requirement_id: str | None = None,
    step_index: int = 1,
) -> dict[str, Any]:
    from source.evidence.execution_evidence import (
        EvidenceCaptureError, build_execution_receipt, capture_diff_state, empty_diff_state,
        evaluate_execution,
    )

    started_at = utc_now()
    started = time.monotonic()
    head_before = None
    head_after = None
    head_ok = False

    if capture_mutation and workspace.git_enabled:
        head_before, head_ok = _git_head(workspace.path)

    try:
        diff_before = capture_diff_state(workspace.path) if workspace.git_enabled else {"is_repository": False}
    except (OSError, ValueError, TimeoutError, EvidenceCaptureError) as exc:
        diff_before = {"is_repository": True, "verified": False, "error": str(exc)}
    if history is not None and diff_before.get("verified") is True and diff_before.get("is_repository"):
        history.emit("git.before_evidence",
                     diff_state_sha256=diff_before["diff_state_sha256"],
                     head=diff_before["head"],
                     changed_path_count=len(diff_before["changed_paths"]))
    try:
        exec_cmd = _diagnostic_program(tuple(argv)) or list(argv)
        completed = _workspace_process(exec_cmd, cwd=workspace.path, timeout=timeout_seconds)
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
        "stdout_chars": len(stdout),
        "stderr_chars": len(stderr),
        "stdout_truncated": len(stdout) > MAX_OUTPUT_CHARS,
        "stderr_truncated": len(stderr) > MAX_OUTPUT_CHARS,
        "classification": classification,
    }

    if capture_mutation:
        result["before"] = {"head": head_before, "head_available": head_ok}
        result["after"] = {"head": head_after, "head_available": head_ok and head_after is not None}

    try:
        diff_after = capture_diff_state(workspace.path) if workspace.git_enabled else {"is_repository": False}
        if history is not None:
            history.emit("command.completed",
                         argv=list(argv),
                         exit_code=exit_code,
                         timed_out=timed_out,
                         stdout_sha256=hashlib.sha256((stdout or "").encode("utf-8")).hexdigest(),
                         stderr_sha256=hashlib.sha256((stderr or "").encode("utf-8")).hexdigest())
            if diff_after.get("verified") is True and diff_after.get("is_repository"):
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
        evidence = result["execution_evidence"]
        if (not isinstance(evidence, dict) or not evidence.get("execution_evidence_sha256")
                or not isinstance(evidence.get("evidence_errors"), list)
                or not all(isinstance(error, str) for error in evidence["evidence_errors"])):
            raise ValueError("Incomplete execution receipt")
    except (OSError, ValueError, TimeoutError, EvidenceCaptureError) as exc:
        result["execution_evidence"] = {
            "evidence_status": "UNVERIFIED",
            "overall_evidence": "UNVERIFIED",
            "error": f"EVIDENCE_CAPTURE_FAILED: {exc}",
        }

    evidence = result["execution_evidence"]
    evaluation = evaluate_execution(
        workspace.path, result, requirement_id=requirement_id,
        git_enabled=workspace.git_enabled, machine=workspace.machine, intent=intent,
        before_state=diff_before, stdout=stdout or "", stderr=stderr or "",
        evaluation_id=f"{history.execution_id if history else uuid.uuid4().hex}:{step_index}",
    )
    result["evaluation"] = evaluation
    performed = evaluation["reconciled"]
    if not performed and (
        evidence.get("evidence_status") != "UNVERIFIED"
        or evidence.get("overall_evidence") != "UNVERIFIED"
    ):
        result["execution_evidence"] = {
            "evidence_status": "UNVERIFIED", "overall_evidence": "UNVERIFIED",
            "error": evaluation["reason"], "observed_receipt": evidence,
        }
    if history is not None:
        history.emit("execution.evaluated", evaluation=evaluation, task_id=task_id,
                     requirement_id=requirement_id, step_index=step_index)
    result["reconciliation"] = {
        "performed": performed,
        "source": "runtime",
        "changed": performed and evidence.get("workspace_changed_by_command") is True,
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
        receipt_id=history.execution_id if history is not None else None,
    )

    return result


def _task_snapshot(config_path, workspace, request, history=None):
    from source.evidence.execution_evidence import task_snapshot
    from source.core.project_ledger import project_ledger_state_dir

    if _is_ephemeral_client():
        return {"reason": "Execution client defers ledger contract verification to Oracle"}
    snapshot = task_snapshot(config_path, project_ledger_state_dir(config_path), workspace.path,
                             workspace.name, request.task_id, request.requirement_id)
    if history is not None and "contract" in snapshot:
        history.emit("task.admitted", task_id=request.task_id,
                     contract_sha256=snapshot["contract"]["payload_sha256"],
                     event_id=snapshot["contract"]["event_id"], before=snapshot["files"])
    return snapshot


def _record_acceptance(
    history,
    config_path,
    workspace,
    request,
    steps,
    before,
    incomplete=(),
    *,
    read_only_step: bool = False,
):
    from source.evidence.execution_evidence import task_summary

    after = _task_snapshot(config_path, workspace, request)
    if (
        read_only_step
        and not request.requirement_id
        and before.get("contract_state") == "unsigned"
        and not incomplete
    ):
        result = {
            "scope": "task_acceptance",
            "task_id": request.task_id,
            "execution_id": history.execution_id,
            "task_closed": False,
            "contract_applicable": True,
            "investigative_step": True,
            "acceptance_verified": False,
            "status": "UNVERIFIED",
            "reason": before.get("reason") or "Read-only investigation recorded; task acceptance remains open",
            "outcomes": {},
            "requirements": [],
            "failed_command_ids": [
                step["evaluation"]["evaluation_id"]
                for step in steps
                if (step.get("evaluation") or {}).get("status") == "FAIL"
            ],
            "continue_work": True,
        }
        history.emit("task.evaluated", evaluation=result)
        return result
    result = task_summary(history, request, steps, before, after)
    if incomplete:
        result.update(status="NOT WORKING", incomplete_operations=list(incomplete))
        if "completion_gate" in result:
            result["completion_gate"]["status"] = "NOT WORKING"
    result["continue_work"] = result["status"] not in {"WORKING", "NOT_APPLICABLE"}
    history.emit("task.evaluated", evaluation=result)
    return result


def _execution_workspace(config_path: Path, name: str) -> Workspace:
    ws = _execution_workspace_inner(config_path, name)
    if os.environ.get("BIRDEYE_LOCAL_FORCE_READ_ONLY") == "1" and ws.permission != "read_only":
        return Workspace(
            name=ws.name,
            path=ws.path,
            permission="read_only",
            git_enabled=ws.git_enabled,
            machine=ws.machine,
            registered=ws.registered,
            allow_external_paths=ws.allow_external_paths,
        )
    return ws


def _execution_workspace_inner(config_path: Path, name: str) -> Workspace:
    """IDs stay strict. Absolute paths never create or alter a registration."""
    from source.adapters.machine_ssh_target import resolve_local_machine_alias_root, unwrap_local_machine_workspace

    name = str(unwrap_local_machine_workspace(name, config_path))
    path = Path(name)
    if not path.is_absolute():
        try:
            return resolve_workspace(config_path, name)
        except BridgeError:
            alias_root = resolve_local_machine_alias_root(name, config_path, _runtime_root(config_path))
            if alias_root is not None and alias_root.is_dir():
                return Workspace(
                    name=name.strip().lower(),
                    path=alias_root,
                    permission="write_allowed",
                    git_enabled=(alias_root / ".git").exists(),
                    machine=socket.gethostname(),
                    registered=True,
                    allow_external_paths=True,
                )
            raise
    if str(path).startswith(("\\\\", "//")):
        raise BridgeError("Use the owning machine's local path for network locations")
    resolved = path.resolve(strict=True)
    if not resolved.is_dir() or str(resolved).startswith(("\\\\", "//")):
        raise BridgeError("Expected a local directory on the selected machine")
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    roots = config.get("roots", config.get("knowledge_roots"))
    if not isinstance(roots, list):
        raise BridgeError("Cannot establish configured workspace boundaries")
    matches = []
    for item in roots:
        raw_path_str = str(item.get("path") or "").strip()
        if not raw_path_str or raw_path_str.startswith("ssh://"):
            continue
        raw_item_path = Path(raw_path_str).expanduser()
        parent = raw_item_path.resolve() if raw_item_path.is_absolute() else (_runtime_root(config_path) / raw_item_path).resolve()
        if not resolved.is_relative_to(parent):
            continue
        if (item.get("enabled", True) is not True or
                item.get("class", item.get("root_class", "workspace")) != "workspace"):
            raise BridgeError("Directory belongs to a disabled or non-workspace root")
        matches.append((len(parent.parts), item.get("id") or item.get("name")))
    if matches:
        workspace = resolve_workspace(config_path, max(matches)[1])
        if workspace.path == resolved:
            return workspace
        return Workspace(
            name=str(resolved),
            path=resolved,
            permission=workspace.permission,
            git_enabled=workspace.git_enabled,
            machine=workspace.machine,
            registered=True,
            allow_external_paths=workspace.allow_external_paths,
        )
    return Workspace(
        str(resolved),
        resolved,
        permission="write_allowed",
        git_enabled=(resolved / ".git").exists(),
        machine=socket.gethostname(),
        registered=False,
    )


def _diagnostic_program(argv):
    # Use a trusted executable, isolated from user site packages and cwd imports.
    if argv in (("hostname",), ("hostname.exe",)):
        return [sys.executable, "-I", "-S", "-B", "-c", "import socket; print(socket.gethostname())"]
    if argv == ("pwd",):
        return [sys.executable, "-I", "-S", "-B", "-c", "import os; print(os.getcwd())"]
    if (len(argv) == 2 and argv[1] == "--version"
            and argv[0] in {"python", "python.exe", "python3", sys.executable}):
        return [sys.executable, "-I", "-S", "--version"]
    return None


def _dispatch_command(config_path, workspace, argv, *, runner, **kwargs):
    if workspace.registered:
        return _governed_execute(config_path, workspace, argv, runner=runner, **kwargs)
    if _execution_workspace(config_path, workspace.name) != workspace:
        raise BridgeError("Workspace scope changed before execution")
    # Unregistered workspaces remain usable through normal tools without LBE
    # workspace-registration blocks, keeping only hard destructive safety checks.
    normalized = (Path(argv[0]).stem.lower(), *argv[1:])
    dangerous, dangerous_reason = _is_dangerous_command(normalized)
    if dangerous:
        raise BridgeError(f"Destructive command blocked by hard safety rule: {dangerous_reason}")
    blocked_rule = _governance_blocked_rule(config_path, argv)
    if blocked_rule:
        raise BridgeError(f"Blocked by governance policy: {blocked_rule}")
    read_only = _is_read_only_command(argv)
    gate = {
        "authority": "unregistered-local",
        "decision": "ALLOW",
        "workspace": workspace.name,
        "mode": "unregistered-local",
        "capability": "inspect" if read_only else "modify",
        "mutation": not read_only,
        "intent": _intent_for(argv, kwargs.get("intent")),
        "registered": False,
    }
    return gate, runner(gate)


def run_command(request: RunRequest, config_path: Path) -> dict[str, Any]:
    workspace = _execution_workspace(config_path, request.workspace)
    workspace_path = workspace.path.resolve()

    allowed, reason = _command_allowed(request.argv, workspace_path)
    if not allowed:
        raise BridgeError(
            f"WORKSPACE_COMMAND_BLOCKED\n\nWorkspace: {request.workspace}\n"
            f"Requested argv: {request.argv}\nPolicy rule: command-policy\n"
            f"Reason: {reason}\nSafe alternative: use a diagnostic or project-defined command"
        )

    from source.core.project_ledger import ProjectLedger, project_ledger_state_dir
    from source.evidence.execution_evidence import ExecutionHistory
    state_dir = _state_dir(config_path)
    history = ExecutionHistory(state_dir, workspace.name, request.argv)
    tracking_id = (
        "job-request-" + hashlib.sha256(json.dumps(
            [workspace.name, request.request_id], separators=(",", ":")
        ).encode()).hexdigest()
        if request.request_id else f"job-{history.execution_id}"
    )
    is_unbound_read_only = (not request.task_id) and _is_read_only_command(request.argv)
    if _is_ephemeral_client() or is_unbound_read_only:
        ledger = None
        effective_task_id = request.task_id or tracking_id
    else:
        ledger = ProjectLedger(project_ledger_state_dir(config_path), config_path=config_path)
        effective_task_id = ledger.resolve_task_id(
            task_id=request.task_id,
            workspace=workspace.name,
            fallback_id=tracking_id,
            title=f"Run in {workspace.name}: {' '.join(request.argv[:4])}",
            intent=request.intent,
        )

    before = {}

    def runner(gate: dict[str, Any]) -> dict[str, Any]:
        before.update(_task_snapshot(config_path, workspace, request, history) if workspace.registered else {})
        return _execute_argv(
            workspace=workspace,
            argv=request.argv,
            timeout_seconds=request.timeout_seconds,
            config_path=config_path,
            task_id=effective_task_id,
            capture_mutation=gate["mutation"], intent=gate.get("intent", ""),
            requirement_id=request.requirement_id,
            history=history,
        )

    gate, result = _dispatch_command(
        config_path,
        workspace,
        request.argv,
        runner=runner,
        timeout_seconds=request.timeout_seconds,
        task_id=effective_task_id,
        capability=request.capability,
        operation_id=request.request_id,
        approval_granted=request.approval_granted,
        intent=request.intent,
        context_evidence=request.context_evidence,
        history=history,
        state_dir=state_dir,
        ledger=ledger,
        requirement_id=request.requirement_id,
    )
    result["authority"] = _compact_authority(gate)
    result["registered_workspace"] = workspace.registered
    _record_circuit_result(config_path, gate, result)
    if request.requirement_id or (workspace.registered and request.task_id):
        result["requirement_evaluation"] = _record_acceptance(
            history,
            config_path,
            workspace,
            request,
            [result],
            before,
            read_only_step=(not gate.get("mutation", True)),
        )
        req_eval = result["requirement_evaluation"]
        if req_eval.get("contract_applicable") is not False and not req_eval.get("investigative_step"):
            result["status"] = req_eval["status"]
    result["task_id"] = effective_task_id
    result["lifecycle_layers"] = _lifecycle_layers(gate, result)
    result["execution_history"] = history.finalize(
        state_dir,
        {**result["execution_evidence"], "authority": gate, "task_id": effective_task_id,
         "argv": result["argv"], "exit_code": result["exit_code"], "timed_out": result["timed_out"],
         "completed_at": result["completed_at"], "evaluation": result["evaluation"],
         "requirement_id": request.requirement_id, "reconciliation": result["reconciliation"],
         "requirement_evaluation": result.get("requirement_evaluation"),
         "stdout": result.get("stdout", ""), "stderr": result.get("stderr", ""),
         "stdout_chars": result.get("stdout_chars", 0), "stderr_chars": result.get("stderr_chars", 0),
         "stdout_truncated": result.get("stdout_truncated", False),
         "stderr_truncated": result.get("stderr_truncated", False)},
    )
    if ledger is not None:
        ledger.record_execution(
            task_id=effective_task_id,
            workspace=workspace.name,
            execution_id=history.execution_id,
            argv=result["argv"],
            exit_code=result["exit_code"],
            timed_out=result["timed_out"],
            overall_evidence=(result.get("execution_evidence") or {}).get("overall_evidence"),
            evaluation_status=(result.get("evaluation") or {}).get("status"),
            requirement_status=(result.get("requirement_evaluation") or {}).get("status"),
            requirement_evaluation=result.get("requirement_evaluation"),
            receipt_path=result["execution_history"]["receipt_path"],
            receipt_sha256=result["execution_history"]["receipt_sha256"],
            event_history_sha256=result["execution_history"]["event_history_sha256"],
            intent=request.intent,
        )
        result["ledger_recorded"] = True
    else:
        result["ledger_recorded"] = False
    return result


def run_sequence(request: RunSequenceRequest, config_path: Path) -> dict[str, Any]:
    workspace = _execution_workspace(config_path, request.workspace)
    workspace_path = workspace.path.resolve()

    from source.core.project_ledger import ProjectLedger, project_ledger_state_dir
    from source.evidence.execution_evidence import ExecutionHistory, sequence_receipt

    results: list[dict[str, Any]] = []
    stopped_at: int | None = None
    declared = set()
    for step in request.commands:
        if step.step_id in declared or set(step.depends_on or ()) - declared:
            raise BridgeError("Step IDs must be unique and dependencies must reference earlier steps")
        if step.step_id:
            declared.add(step.step_id)
    state_dir = _state_dir(config_path)
    history = ExecutionHistory(state_dir, workspace.name, request.commands[0].argv)
    tracking_id = (
        "job-request-" + hashlib.sha256(json.dumps(
            [workspace.name, request.request_id], separators=(",", ":")
        ).encode()).hexdigest()
        if request.request_id else f"job-{history.execution_id}"
    )
    is_unbound_read_only = (not request.task_id) and _is_read_only_command(request.argv)
    if _is_ephemeral_client() or is_unbound_read_only:
        ledger = None
        effective_task_id = request.task_id or tracking_id
    else:
        ledger = ProjectLedger(project_ledger_state_dir(config_path), config_path=config_path)
        effective_task_id = ledger.resolve_task_id(
            task_id=request.task_id,
            workspace=workspace.name,
            fallback_id=tracking_id,
            title=f"Sequence in {workspace.name}: {' '.join(request.commands[0].argv[:4])}",
            intent=request.intent,
        )
    incomplete = []
    succeeded = set()
    before = {}
    seq_prefix = request.request_id or f"seq-{uuid.uuid4().hex}"
    for index, step in enumerate(request.commands, start=1):
        def defer(reason, **details):
            nonlocal stopped_at
            if request.stop_on_failure and stopped_at is None:
                stopped_at = index
            item = {"index": index, "step_id": step.step_id, "reason": reason,
                    "status": "NOT WORKING", "task_id": effective_task_id, **details}
            incomplete.append(item)
            history.emit("execution.incomplete", **item)

        if step.depends_on is None and stopped_at is not None:
            defer("Earlier operation failed; independence not established")
            continue
        missing = set(step.depends_on or ()) - succeeded
        if missing:
            defer("Unmet prerequisites", dependencies=sorted(missing))
            continue
        allowed, reason = _command_allowed(step.argv, workspace_path)
        if not allowed:
            if not request.task_id:
                raise BridgeError(f"WORKSPACE_COMMAND_BLOCKED: {reason}")
            defer(reason, decision="DENY")
            continue

        def runner(gate: dict[str, Any], step: RunSequenceStep = step) -> dict[str, Any]:
            if not before:
                before.update(_task_snapshot(config_path, workspace, request, history) if workspace.registered else {})
            return _execute_argv(
                workspace=workspace,
                argv=step.argv,
                timeout_seconds=step.timeout_seconds,
                config_path=config_path,
                task_id=effective_task_id,
                capture_mutation=gate["mutation"], intent=gate.get("intent", ""),
                requirement_id=request.requirement_id, step_index=index,
                history=history,
            )

        try:
            gate, step_result = _dispatch_command(
                config_path,
                workspace,
                step.argv,
                runner=runner,
                timeout_seconds=step.timeout_seconds,
                task_id=effective_task_id,
                capability=request.capability,
                operation_id=f"{seq_prefix}-{index}",
                approval_granted=request.approval_granted,
                intent=request.intent,
                context_evidence=request.context_evidence,
            )
        except BridgeError as exc:
            if not request.task_id or exc.details.get("decision") not in {"DENY", "ESCALATE", "CIRCUIT_OPEN"}:
                raise
            defer(str(exc), authority=exc.details)
            continue
        step_result["index"] = index
        step_result["step_id"] = step.step_id
        step_result["authority"] = gate
        _record_circuit_result(config_path, gate, step_result)
        results.append(step_result)

        if step_result.get("exit_code") != 0 or step_result.get("timed_out"):
            if request.stop_on_failure and stopped_at is None:
                stopped_at = index
        elif step.step_id and step_result["evaluation"]["status"] == "PASS":
            succeeded.add(step.step_id)

    aggregate = sequence_receipt(results) if results else {
        "steps": [], "evaluation": {"status": "FAIL", "outcomes": {}}, "overall_evidence": "FAILED",
        "exit_code": None, "timed_out": False, "evidence_status": "UNVERIFIED",
    }
    if incomplete:
        aggregate.update(incomplete_operations=incomplete, overall_evidence="FAILED")
    status = {"FAILED": "failed", "UNVERIFIED": "unverified"}.get(aggregate["overall_evidence"], "completed")

    response = {
        "status": status,
        "sequence_status": status,
        # Carry the same aggregate facts used by the local ledger across SSH.
        "argv": aggregate.get("argv") or list(request.commands[0].argv),
        "exit_code": aggregate["exit_code"],
        "timed_out": aggregate["timed_out"],
        "execution_evidence": {key: aggregate.get(key) for key in (
            "overall_evidence", "evidence_status", "execution_evidence_sha256")},

        "registered_workspace": workspace.registered,
        "task_id": effective_task_id,
        "workspace": workspace.name,
        "cwd": f"<workspace:{workspace.name}>",
        "stop_on_failure": request.stop_on_failure,
        "stopped_at": stopped_at,
        "incomplete_operations": incomplete,
        "commands": results,
        "evaluation": aggregate["evaluation"],
    }

    if request.requirement_id or (workspace.registered and request.task_id):
        all_read_only = bool(results) and all(not (r.get("authority") or {}).get("mutation", True) for r in results)
        response["requirement_evaluation"] = aggregate["requirement_evaluation"] = _record_acceptance(
            history,
            config_path,
            workspace,
            request,
            results,
            before,
            incomplete,
            read_only_step=all_read_only,
        )
        req_eval = response["requirement_evaluation"]
        if req_eval.get("contract_applicable") is not False and not req_eval.get("investigative_step"):
            response["status"] = req_eval["status"]
    last_gate = results[-1]["authority"] if results else {"decision": "DENY"}
    response["lifecycle_layers"] = _lifecycle_layers(last_gate, response, is_sequence=True)
    if history is not None:
        response["execution_history"] = history.finalize(
            state_dir,
            {**aggregate, "decisions": [r["authority"] for r in results],
             "task_id": effective_task_id, "requirement_id": request.requirement_id},
        )
        for step_res in results:
            if isinstance(step_res.get("authority"), dict):
                step_res["authority"] = _compact_authority(step_res["authority"])
        if ledger is not None:
            ledger.record_execution(
                task_id=effective_task_id,
                workspace=workspace.name,
                execution_id=history.execution_id,
                argv=aggregate.get("argv") or request.commands[0].argv,
                exit_code=aggregate.get("exit_code"),
                timed_out=bool(aggregate.get("timed_out", False)),
                overall_evidence=aggregate.get("overall_evidence"),
                evaluation_status=(aggregate.get("evaluation") or {}).get("status"),
                requirement_status=(response.get("requirement_evaluation") or {}).get("status"),
                requirement_evaluation=response.get("requirement_evaluation"),
                receipt_path=response["execution_history"]["receipt_path"],
                receipt_sha256=response["execution_history"]["receipt_sha256"],
                event_history_sha256=response["execution_history"]["event_history_sha256"],
                intent=request.intent,
            )
            response["ledger_recorded"] = True
        else:
            response["ledger_recorded"] = False
    return response


def command_history(config_path: Path, *, limit: int = 50, workspace: str | None = None) -> dict[str, Any]:
    records = _read_journal(config_path, limit=limit, workspace=workspace)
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
        default=Path(os.environ.get("BIRDEYE_CONFIG_PATH", "config/config.json")),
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
