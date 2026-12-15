from pathlib import Path

from project_ledger import ProjectLedger


def test_record_owed_resolve_and_publication_gate(tmp_path: Path):
    ledger = ProjectLedger(tmp_path)

    recorded = ledger.record_task(
        task_id="task-local",
        title="Complete BirdEye local acceptance",
        workspace="BirdEye",
        requirements=["Verify restart", "Preserve source"],
        evidence={"health": "ok"},
    )
    assert recorded["ok"] is True

    blocked = ledger.publication_gate(target="project-memory", evidence={"status": "pending"})
    assert blocked["ready"] is True

    owed = ledger.owe(
        task_id="task-local",
        area="Project Memory",
        description="Publish verified acceptance evidence",
        evidence={"backend": "offline"},
    )
    assert owed["ok"] is True

    blocked = ledger.publication_gate(target="project-memory", evidence={"status": "blocked"})
    assert blocked["ready"] is False
    assert blocked["open_owed_count"] == 1

    resolved = ledger.resolve_owed(
        owed_id=owed["owed_id"],
        evidence={"backend": "connected", "readback": "verified"},
    )
    assert resolved["ok"] is True

    ready = ledger.publication_gate(target="project-memory", evidence={"status": "published"})
    assert ready["ready"] is True

    status = ledger.status(task_id="task-local")
    assert status["task_count"] == 1
    assert status["open_owed_count"] == 0
    assert status["owed_items"][0]["status"] == "resolved"
