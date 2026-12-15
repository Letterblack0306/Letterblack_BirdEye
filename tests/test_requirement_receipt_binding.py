import hashlib
import json
from pathlib import Path
import sys

from workspace_bridge import RunRequest, run_command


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
