"""Read-only workspaces must not be changed through run_command."""
import json, shutil, subprocess
from pathlib import Path
import pytest
from source.workspace.workspace_bridge import RunRequest, _is_read_only_command, run_command

READ = ["hostname", "git status", "git.exe status", "git branch --list", "git worktree list"]
MODIFY = ["dir", "cmd.exe /c dir", "python -c print(1)", "git add sample.txt", "git commit -m x",
          "git branch new-branch", "git worktree add t", "git diff --output=a", "git show --output=a HEAD",
          "cmd.exe /c mkdir s", "python -m pytest", "git branch -D x", "git branch --delete --force x",
          "git worktree remove wt", "git grep -Ocat x", "./git status",
          "git -c core.pager=cat status", "git -c core.fsmonitor=echo status",
          "sed -n '1e id'", "git branch --set-upstream-to=origin/main"]

@pytest.mark.parametrize("command", READ)
def test_read(command):
    assert _is_read_only_command(tuple(command.split()))

@pytest.mark.parametrize("command", MODIFY)
def test_modify(command):
    assert not _is_read_only_command(tuple(command.split()))

def _git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *a],
                          capture_output=True, text=True, check=True).stdout

def _setup(tmp_path, monkeypatch):
    for k in ("BIRDEYE_LOCAL_STATE_ROOT", "BIRDEYE_STATE_ROOT", "BIRDEYE_EPHEMERAL_EXECUTION", "BIRDEYE_EXECUTION_CLIENT"):
        monkeypatch.delenv(k, raising=False)
    repo = tmp_path / "repo"; repo.mkdir(); (tmp_path / "config").mkdir()
    _git(repo, "init", "-q", "-b", "main"); (repo / "a.txt").write_text("1\n")
    _git(repo, "add", "."); _git(repo, "commit", "-qm", "base")
    _git(repo, "branch", "victim"); _git(repo, "worktree", "add", "-q", str(repo / "wt"))
    config = tmp_path / "config" / "config.json"
    config.write_text(json.dumps({"state_dir": str(tmp_path / "state"),
        "roots": [{"id": "ro", "path": str(repo), "permission": "read_only"}]}))
    shutil.copy(Path(__file__).parents[1] / "config" / "governance.json", config.parent)
    return repo, config

def _snapshot(repo):
    return _git(repo, "branch"), _git(repo, "worktree", "list"), (repo / "o.txt").exists(), _git(repo, "diff", "--cached")

@pytest.mark.parametrize("command", ["git add a.txt", "git branch -D victim", "git branch --delete --force victim",
    "git branch newbranch", "git worktree remove wt", "git diff --output=o.txt"])
def test_read_only_workspace_is_unchanged(command, tmp_path, monkeypatch):
    repo, config = _setup(tmp_path, monkeypatch)
    before = _snapshot(repo)
    with pytest.raises(Exception, match="LBE (DENY|ESCALATE)"):
        run_command(RunRequest(workspace="ro", argv=tuple(command.split())), config)
    assert _snapshot(repo) == before

def test_status_still_runs(tmp_path, monkeypatch):
    _, config = _setup(tmp_path, monkeypatch)
    assert run_command(RunRequest(workspace="ro", argv=("git", "status")), config)["exit_code"] == 0


@pytest.mark.parametrize("argv", [("git", "grep", "-n", "-E", "pattern", "--", "source"), ("git", "grep", "-F", "pattern")])
def test_safe_search_forms(argv):
    assert _is_read_only_command(argv)

@pytest.mark.parametrize("argv", [("git", "diff", "--out=result"), ("git", "diff", "--ext-diff"), ("git", "show", "--textconv"), ("git", "grep", "-Ocat", "pattern", "--", "source")])
def test_unsafe_helper_forms(argv):
    assert not _is_read_only_command(argv)

def test_denial_has_actionable_recovery(tmp_path, monkeypatch):
    _, config = _setup(tmp_path, monkeypatch)
    with pytest.raises(Exception, match="LBE (DENY|ESCALATE)") as exc:
        run_command(RunRequest(workspace="ro", argv=("git", "branch", "-D", "victim")), config)
    assert "recovery: None" not in str(exc.value)
    assert "operation" in str(exc.value)
    assert "receipt" in str(exc.value)


@pytest.mark.parametrize("argv", [("ls", "-la", "."), ("sed", "-n", "1,20p", "file.py")])
def test_read_only_inspection(argv):
    assert _is_read_only_command(argv)

@pytest.mark.parametrize("argv", [("ls", "--output=x"), ("sed", "-i", "s/a/b/", "file"), ("sed", "-n", "1w output", "file"), ("sed", "-n", "1e id", "file"), ("rm", "file"), ("sh", "-c", "ls > output"), ("git", "-C", ".", "branch", "-D", "old")])
def test_mutating_inspection_variants(argv):
    assert not _is_read_only_command(argv)
