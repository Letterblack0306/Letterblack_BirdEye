import socket
import pytest
from source.evidence import execution_evidence as ev


@pytest.mark.parametrize("case", ["valid", "host", "output", "revision", "git", "mutation",
                                  "hash", "timeout", "exit", "intent"])
def test_inspection_binding(tmp_path, case):
    host = socket.gethostname()
    argv = ["hostname"] if case != "mutation" else ["python", "-c", "print('fake')"]
    stdout = host + "\n"
    state = ev.empty_diff_state()
    fields = dict(argv=argv, exit_code=int(case == "exit"), timed_out=case == "timeout",
                  started_at="a", completed_at="b", elapsed_seconds=1)
    receipt = ev.build_execution_receipt(root=tmp_path, before=state, after=state,
                                         stdout=stdout, stderr="", **fields)
    if case == "hash":
        receipt["command_hash"] = "bad"
    evaluation = ev.evaluate_execution(
        tmp_path, dict(fields, workspace="sample", execution_evidence=receipt),
        stdout="fake" if case == "output" else stdout, stderr="", before_state=state,
        requirement_id="revision" if case == "revision" else None, evaluation_id="test",
        machine="wrong" if case == "host" else host, git_enabled=case == "git",
        intent="" if case == "intent" else "identify")
    assert (evaluation["status"] == "PASS") == (case == "valid")
    assert (receipt["overall_evidence"] == "PROVEN") == (case == "valid")


def test_oracle_denial_contract(tmp_path, monkeypatch):
    from source.adapters import machine_ssh_target as adapter
    from source.mcp import mcp_server as bird

    monkeypatch.setenv("BIRDEYE_EXECUTION_CLIENT", "1")
    monkeypatch.delenv("BIRDEYE_EPHEMERAL_EXECUTION", raising=False)

    def denied():
        adapter.validate_persistent_storage_path(tmp_path / "state")

    monkeypatch.setattr(bird, "_active_project_ledger", denied)
    result = bird.invoke("ledger_status", {})
    assert not result["ok"] and result["error"] == "PermissionError"
    assert result["rule_id"] == "oracle_only_storage_protection"
    assert result["reason"] == result["message"]
    assert result["permitted_alternative_route"] == "oracle"
    assert result["corrective_action"] and result["execution_target"]["hostname"]


def test_python_observation_patterns(tmp_path):
    import hashlib
    host = socket.gethostname()
    prefix = ["python", "-B", "-c"]
    cwd = "import os,socket; print(socket.gethostname(),os.getcwd())"
    assert ev._inspection_output(tmp_path, prefix + [cwd], host) == f"{host} {tmp_path}"
    (tmp_path / "sample").write_bytes(b"sample")
    digest = ("import pathlib,hashlib,socket; p=pathlib.Path('sample'); "
              "print(socket.gethostname(),hashlib.sha256(p.read_bytes()).hexdigest())")
    expected = hashlib.sha256(b"sample").hexdigest()
    assert ev._inspection_output(tmp_path, prefix + [digest], host) == f"{host} {expected}"
    assert ev._inspection_output(tmp_path, prefix + [digest + "; p.unlink()"], host) is None
    assert ev._inspection_output(tmp_path, prefix + [cwd + "; os.remove('sample')"], host) is None
