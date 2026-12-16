import hashlib
import json
from pathlib import Path
import sys

from source.workspace.workspace_bridge import RunRequest, run_command


def test_receipt_and_event_history(local_workspace):
    _, cfg = local_workspace
    request = RunRequest("project", (sys.executable, "--version"),
                         task_id="task", requirement_id="version")
    result = run_command(request, cfg)
    assert result["exit_code"] == 0 and "Python" in result["stdout"]
    history = result["execution_history"]
    receipt = json.loads(Path(history["receipt_path"]).read_text(encoding="utf8"))
    assert (receipt["task_id"], receipt["requirement_id"]) == ("task", "version")
    digest = receipt.pop("receipt_sha256")
    data = json.dumps(receipt, sort_keys=True, ensure_ascii=False).encode()
    assert hashlib.sha256(data).hexdigest() == digest == history["receipt_sha256"]
    events = Path(history["events_path"]).read_bytes()
    assert hashlib.sha256(events).hexdigest() == history["event_history_sha256"]
    assert len(events.splitlines()) == history["event_count"]


def test_execution_auto_binds_active_ledger_task_and_completes_lifecycle(local_workspace):
    import subprocess
    from source.core.project_ledger import ProjectLedger
    from source.mcp import mcp_server as bird

    root, cfg = local_workspace
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(
        ["git", "-c", "user.name=BirdEye", "-c", "user.email=t@e.invalid", "commit", "-q", "--allow-empty", "-m", "init"],
        cwd=root,
        check=True,
    )
    state_dir = cfg.parent / "state"
    ledger = ProjectLedger(state_dir)
    recorded = ledger.record_task(task_id="job-active", title="Active job", workspace="project")
    assert recorded["ok"] is True

    # Execution without explicit task_id binds automatically to the active in_progress task for the workspace.
    res = bird.invoke("workspace_run", {"workspace": "project", "argv": [sys.executable, "--version"]})
    assert res["ok"] is True
    assert res["task_id"] == "job-active"
    assert res["ledger_recorded"] is True
    persisted = json.loads(Path(res["execution_history"]["receipt_path"]).read_text(encoding="utf-8"))
    assert persisted["task_id"] == "job-active"

    completed = ledger.complete_task(task_id="job-active", summary="Done", target="project")
    assert completed["ok"] is True
    assert completed["status"] == "completed"
    status = ledger.status(task_id="job-active")
    assert status["tasks"][0]["status"] == "completed"
    assert len(status["publication_receipts"]) == 1
    assert any(e["kind"] == "execution.recorded" for e in status["events"])
    assert any(e["kind"] == "task.completed" for e in status["events"])
