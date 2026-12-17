"""Run MAIN's actual HTTP module against a disposable installation and sources."""
import asyncio
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import psutil
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from tools.smoke_birdeye_http import _payload

ROOT = Path(__file__).resolve().parents[1]


def stage(root):
    root.mkdir()
    for pattern in ("*.py", "source/**/*.py", "ui/control_center.*", "ui/control_modules/*.js", "config/governance.json",
                    "config/managed_child_ports.json", "tools/smoke*.py", "lbe_system/*.py",
                    "lbe_system/source-manifest.json", "lbe_system/source/*.py",
                    "lbe_system/source/lbe_guard_inspector/**/*.py", "lbe_system/source/rules/**/*.py",
                    "lbe_system/source/schemas/*.*"):
        for src in ROOT.glob(pattern):
            dest = root / src.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            assert src.read_bytes() == dest.read_bytes()
    for name, data in (("config", {"schema_version": 2, "roots": [], "ssh_targets": []}),
                       ("eye_workspace", {"roots": []}), ("eye_memory", {"root": None}),
                       ("eye_skills", {"root": None}),
                       ("governance", {
                           "allowed_read_paths": ["."],
                           "allowed_commands": [
                               ["python", "--version"], ["python", "-c"], ["python", "-m", "pytest"],
                               ["git", "status"], ["git", "diff"], ["git", "log"],
                           ],
                           "mutation_commands": [["git", "add"], ["git", "commit"]],
                           "blocked_commands": ["cmd /c", "bash -c", "sh -c"],
                           "require_clean_base_hash": True,
                           "store_only_verified_repairs": True,
                       })):
        (root / "config" / (name + ".json")).write_text(json.dumps(data))


def request(base, route, data=None):
    req = urllib.request.Request(base + route, headers={"Origin": base, "Content-Type": "application/json"},
                                 data=json.dumps(data).encode() if data is not None else None)
    with urllib.request.urlopen(req, timeout=12) as response:
        return json.load(response)


def change(base, action, name, **values):
    route = "/control/api/registry"
    revision = request(base, route)["revision"]
    result = request(base, route, dict(action=action, id=name, revision=revision, **values))
    assert result["ok"] and result["audit_saved"]


@contextmanager
def server(root):
    env = dict(os.environ, BIRDEYE_HTTP_HOST="127.0.0.1", BIRDEYE_HTTP_PORT="0",
               PYTHONDONTWRITEBYTECODE="1")
    for key in ("BIRDEYE_HTTP_TOKEN", "BIRDEYE_STATE_ROOT", "BIRDEYE_LOCAL_STATE_ROOT", "BIRDEYE_EYE_DATA_DIR", "PYTHONPATH", "LBE_DATABASE"):
        env.pop(key, None)
    cmd = [sys.executable, "-B", "-m", "http_mcp_server"]
    with (root / "launch.log").open("ab") as log:
        proc = subprocess.Popen(cmd, cwd=root, env=env, stdout=log, stderr=log,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + 25
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    record = json.loads((root / "state/http_endpoint.json").read_text())
                    owner = record["pid"]
                    if owner == proc.pid or owner in [p.pid for p in psutil.Process(proc.pid).children(recursive=True)]:
                        base = record["url"].removesuffix("/mcp")
                        if request(base, "/health")["ok"]:
                            break
                except (OSError, ValueError):
                    pass
                time.sleep(.1)
            else:
                raise AssertionError((root / "launch.log").read_text(errors="replace")[-650:])
            print("Bound", record["port"], "PID", owner)
            assert request(base, "/control/api/snapshot")["transport"]["url"] == record["url"]
            yield base, env, cmd, owner
        finally:
            if proc.poll() is None:
                children = psutil.Process(proc.pid).children(recursive=True)
                for child in reversed(children):
                    if child.is_running():
                        child.terminate()
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=8)
                assert not psutil.wait_procs(children, timeout=5)[1]


async def exercise(base, root, phase):
    async with streamable_http_client(base + "/mcp") as streams:
        async with ClientSession(*streams[:2]) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            assert {"skills", "workspace_run", "memory_recall", "lbe"} <= names
            async def call(name, **args):
                return _payload(await session.call_tool(name, args))
            if phase == "empty":
                assert not (await call("birdeye_roots"))["roots"]
                assert not (await call("memory_recall", query="orchid"))["ok"]
                assert not (await call("skills", operation="catalog"))["results"]
                assert not (await call("workspace_run", workspace="example", argv=["python","--version"]))["ok"]
                return
            async def search(word, count):
                for _ in range(30):
                    result = await call("birdeye_search", query=word, roots="example")
                    if result.get("result_count") == count:
                        return result["results"]
                    await asyncio.sleep(.2)
                raise AssertionError((word, result.get("outcome"), result.get("message")))
            workspace = root.parent / "project"
            await search("orchid742", 1)
            assert (await call("workspace_identity", workspace="example"))["ok"]
            assert (await call("memory_recall", query="orchid742"))["count"] == 1
            assert (await call("memory_search", query="nonsense477"))["count"] == 0
            for method in ("timeline","conversation"):
                assert (await call("memory_"+method,conversation_id="c1"))["count"] == 2
            for method in ("message","sources","related"):
                result = await call("memory_"+method,conversation_id="c1",node_id="one")
                assert result["count"] == 1 and result["results"][0]["source_shard"] == "chat"
            assert (await call("skills",operation="catalog",query="code"))["total"] == 1
            assert "orchid742" in (await call("skills",operation="fetch",rel="code-proof/SKILL.md"))["content"]
            assert not (await call("skills",operation="fetch",rel="missing.md"))["ok"]
            args = dict(workspace="example", argv=[sys.executable,"-c","open('proof.txt','a').write('x')"],
                        idempotency_key="acceptance-marker")
            effect = await call("workspace_run", **args)
            assert effect["ok"] and effect["authority"]["decision"] == "ALLOW", effect.get("message")
            assert (workspace/"proof.txt").read_text() == "x"
            receipt = json.loads(Path(effect["execution_history"]["receipt_path"]).read_text())
            assert receipt["authority"]["authority"] == "embedded-lbe"
            if phase == "restart":
                assert effect["idempotent_replay"]
                return
            # The independent verifier must catch an exit-zero incomplete task.
            incomplete = await call("workspace_run", workspace="example", requirement_id="expected-file",
                                    argv=[sys.executable, "-c", "pass"])
            assert incomplete["exit_code"] == 0 and not (workspace / "expected.txt").exists()
            assert incomplete["evaluation"]["status"] == "UNVERIFIED"
            assert incomplete["evaluation"]["task_requirement_id"] == "expected-file"
            assert not incomplete["reconciliation"]["performed"]
            assert incomplete["requirement_evaluation"]["status"] == "NOT WORKING"
            sequence = await call("workspace_run_sequence", workspace="example",
                                  commands=[{"argv": [sys.executable, "--version"]}],
                                  idempotency_key="unverified-sequence")
            assert sequence["sequence_status"] == "unverified", sequence
            assert not sequence["commands"][0]["reconciliation"]["performed"]
            stored = json.loads(Path(sequence["execution_history"]["receipt_path"]).read_text())
            assert stored["overall_evidence"] == "UNVERIFIED"
            assert stored["evaluation"]["status"] == "UNVERIFIED"
            denied = await call("workspace_run", workspace="example",argv=["cmd.exe","/c","echo failure > blocked"])
            assert not denied["ok"] and not (workspace/"blocked").exists()
            file = workspace / "changed.md"
            file.write_text("dawn31142")
            await search("dawn31142",1)
            file.write_text("delta47392")
            await search("delta47392",1)
            await search("dawn31142",0)
            renamed = file.rename(workspace/"renamed.md")
            for _ in range(25):
                if (await search("delta47392",1))[0]["path"].endswith("renamed.md"):
                    break
                await asyncio.sleep(.2)
            else:
                raise AssertionError("rename did not reach projection")
            renamed.unlink()
            await search("delta47392",0)


async def interrupted(base, workspace, owner=None):
    code = ("import os,time;open('partial.txt','a').write('x');"
            "open('running.pid','w').write(str(os.getpid()));time.sleep(30)")
    args = dict(workspace="example",argv=[sys.executable,"-c",code],
                idempotency_key="interrupted-main")
    async with streamable_http_client(base + "/mcp") as streams:
        async with ClientSession(*streams[:2]) as session:
            await session.initialize()
            if owner is None:
                result = _payload(await session.call_tool("workspace_run",args))
                assert result["error"] == "ReplayOutcomeUnknown"
                assert (workspace/"partial.txt").read_text() == "x"
                return
            task = asyncio.create_task(session.call_tool("workspace_run",args))
            try:
                for _ in range(100):
                    if (workspace/"running.pid").exists() and (workspace/"running.pid").stat().st_size:
                        break
                    await asyncio.sleep(.05)
                child = psutil.Process(int((workspace/"running.pid").read_text()))
                parent = psutil.Process(owner)
                assert parent in child.parents()
                parent.terminate()
                child.wait(timeout=6)
                assert (workspace/"partial.txt").read_text() == "x"
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)


def test_disposable_http_lifecycle(tmp_path):
    root = tmp_path / "runtime"
    stage(root)
    project, memory, skills = [tmp_path / n for n in ("project","memory","skills")]
    for folder in (project, memory, skills/"code-proof/references"):
        folder.mkdir(parents=True)
    (project/"README.md").write_text("orchid742")
    (skills/"code-proof/SKILL.md").write_text("---\nname: code-proof\ndescription: Local code checks.\n---\norchid742")
    (skills/"code-proof/references/check.md").write_text("local")
    source = tmp_path / "chat.jsonl"
    source.write_text("\n".join(json.dumps(dict(conversation_id=c, node_id=n,content_text=t))
        for c,n,t in [("c1","one","orchid742 amber"),("c1","two","delta"),("c2","three","amber")]))
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    with server(root) as (base, env, cmd, pid):
        asyncio.run(exercise(base, root, "empty"))
        with socket.socket() as other:
            other.bind(("127.0.0.1",0))
            other.listen()
            port = other.getsockname()[1]
            occupied = subprocess.run(cmd,cwd=root,env=dict(env,BIRDEYE_HTTP_PORT=str(port)),
                                      capture_output=True,timeout=15)
            assert occupied.returncode and b"Cannot bind" in occupied.stderr
            with socket.create_connection(("127.0.0.1",port),timeout=2):
                pass
        assert psutil.pid_exists(pid)
        for name, kind, folder in [("example","workspace",project),("memory","memory",memory),("skills","knowledge",skills)]:
            change(base,"add_root",name,path=str(folder),permission="write_allowed",**{"class":kind})
        change(base,"add_source","chat",path=str(source),root_id="memory")
    with server(root) as (base, env, cmd, pid):
        asyncio.run(exercise(base, root, "active"))
        for script in ("smoke_birdeye_http.py", "smoke_agent_skills_http.py"):
            check = subprocess.run([sys.executable,"tools/"+script],cwd=root,env=env,
                                   capture_output=True,timeout=45)
            assert check.returncode == 0, check.stderr[-550:]
            assert b"PASS" in check.stdout
        if os.name == "nt":
            try:
                asyncio.run(interrupted(base, project, pid))
            except ExceptionGroup as exc:
                # Closing a real transport mid-request may propagate a disconnect.
                import httpx
                _, unexpected = exc.split((httpx.TransportError, ConnectionError))
                if unexpected:
                    raise unexpected
            assert not psutil.pid_exists(int((project/"running.pid").read_text()))
    with server(root) as (base, env, cmd, pid):
        if os.name == "nt":
            asyncio.run(interrupted(base, project))
        asyncio.run(exercise(base, root, "restart"))
        change(base,"remove_source","chat",root_id="memory")
        for name in ("memory","skills","example"):
            change(base,"remove_root",name)
    with server(root) as (base, env, cmd, pid):
        asyncio.run(exercise(base, root, "empty"))
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
    assert (project/"proof.txt").read_text() == "x"


def test_http_git_reconciliation_and_replay(tmp_path):
    root, project = tmp_path / "runtime", tmp_path / "project"
    stage(root)
    project.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "-c", "user.name=BirdEye", "-c", "user.email=test@example.invalid",
                    "commit", "-q", "--allow-empty", "-m", "fixture"], cwd=project, check=True)
    with server(root) as (base, *_):
        change(base, "add_root", "example", path=str(project), permission="write_allowed",
               **{"class": "workspace"})

    async def exercise_sequence(url):
        async with streamable_http_client(url + "/mcp") as streams:
            async with ClientSession(*streams[:2]) as session:
                await session.initialize()
                return _payload(await session.call_tool("workspace_run_sequence", {
                    "workspace": "example", "task_id": "LET-113", "requirement_id": "expected-file",
                    "idempotency_key": "evaluate-observed-write",
                    "commands": [{"argv": [sys.executable, "-c", "open('effect','a').write('x')"]},
                                 {"argv": [sys.executable, "--version"]}],
                }))

    with server(root) as (base, *_):
        empty = request(base, "/control/api/history?root=example")
        assert empty["records"] == [] and empty["source"].endswith("receipt.json")
        first = asyncio.run(exercise_sequence(base))
        assert first["evaluation"]["status"] == "PASS", first
        assert first["requirement_evaluation"]["status"] == "NOT WORKING"
        assert (project / "effect").read_text() == "x"
        assert not (project / "expected-file").exists()
        assert [s["reconciliation"]["changed"] for s in first["commands"]] == [True, False]
        history = first["execution_history"]
        listed = request(base, "/control/api/history?root=example")
        assert [r["execution_id"] for r in listed["records"]] == [history["execution_id"]]
        data = request(base, "/control/api/receipt?id=" + history["execution_id"])
        assert data["receipt"]["overall_evidence"] == "REVIEW"
        assert data["receipt"]["receipt_sha256"] == history["receipt_sha256"]
        assert data["receipt"]["evaluation"] == first["evaluation"]
        assert len([e for e in data["events"] if e["event"] == "execution.evaluated"]) == 2
    with server(root) as (base, *_):
        replay = asyncio.run(exercise_sequence(base))
        assert replay["idempotent_replay"]
        assert replay["execution_history"] == history
        assert (project / "effect").read_text() == "x"


def test_http_approved_task_acceptance(tmp_path):
    root, project = tmp_path / "runtime", tmp_path / "project"
    stage(root)
    project.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    subprocess.run(["git", "-c", "user.name=BirdEye", "-c", "user.email=test@example.invalid",
                    "commit", "-q", "--allow-empty", "-m", "fixture"], cwd=project, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=project, text=True).strip()
    expected = hashlib.sha256(b"proof").hexdigest()

    async def call(base, tool, **args):
        async with streamable_http_client(base + "/mcp") as streams:
            async with ClientSession(*streams[:2]) as session:
                await session.initialize()
                return _payload(await session.call_tool(tool, args))

    with server(root) as (base, *_):
        change(base, "add_root", "example", path=str(project), permission="write_allowed",
               **{"class": "workspace"})
        task = asyncio.run(call(base, "ledger_record", task_id="example-task", title="fixture",
                                workspace="example", requirements=["proof"], evidence={"acceptance": {
                                    "root": str(project.resolve()), "source_revision": head,
                                    "artifacts": {"proof": {"path": "proof", "sha256": expected}}}}))
    policy = root / "config/governance.json"
    data = json.loads(policy.read_text(encoding="utf-8-sig"))
    # Substitute only the OS public key lookup in this isolated subprocess.
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    signer = Ed25519PrivateKey.generate()
    anchor = signer.public_key().public_bytes_raw()
    module = root / "source/core/project_ledger.py"
    with module.open("a", encoding="utf8") as f:
        f.write(f"\n_owner_public_key = lambda: {anchor!r}\n")
    event = task["event"]
    message = json.dumps(["BirdEye/task-approval/v1", event["event_id"], event["payload_sha256"]],
                         separators=(",", ":")).encode()
    data["task_owner_signatures"] = {"example-task": signer.sign(message).hex()}
    policy.write_text(json.dumps(data))
    args = dict(workspace="example", task_id="example-task", requirement_id="proof",
                idempotency_key="approved-effect",
                commands=[{"argv": [sys.executable, "-c", "open('proof','wb').write(b'proof')"]}])
    with server(root) as (base, *_):
        result = asyncio.run(call(base, "workspace_run_sequence", **args))
        assert result["requirement_evaluation"]["status"] == "WORKING", result
        assert (project / "proof").read_bytes() == b"proof"
        history = result["execution_history"]
        stored = request(base, "/control/api/receipt?id=" + history["execution_id"])
        receipt = stored["receipt"]
        assert receipt["decisions"][0]["authority"] == "embedded-lbe"
        assert receipt["requirement_evaluation"] == result["requirement_evaluation"]
        assert receipt["requirement_evaluation"]["requirements"][0]["after"] == expected
        assert receipt["requirement_evaluation"]["completion_gate"]["satisfied_requirement_ids"] == ["proof"]
        assert receipt["requirement_evaluation"]["completion_gate"]["status"] == "WORKING"
        assert {"task.admitted", "task.evaluated"} <= {e["event"] for e in stored["events"]}
        digest = receipt.pop("receipt_sha256")
        assert digest == hashlib.sha256(json.dumps(receipt, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    (project / "proof").write_bytes(b"changed")
    with server(root) as (base, *_):
        replay = asyncio.run(call(base, "workspace_run_sequence", **args))
        assert replay["idempotent_replay"] and replay["requirement_evaluation"]["status"] == "NOT WORKING"
        assert (project / "proof").read_bytes() == b"changed"


def test_http_concurrent_registration_and_dirty_branch(tmp_path):
    """LET-24. Two clients race on one revision, then retry after readback."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from urllib.error import HTTPError

    root = tmp_path / "runtime"
    stage(root)
    names = ("alpha", "beta")
    for name in names:
        project = tmp_path / name
        project.mkdir()
        subprocess.run(["git", "init", "-q", "-b", name], cwd=project, check=True)
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                        "commit", "--allow-empty", "-qm", "base"], cwd=project, check=True)
        (project / "draft.md").write_text(name + " pending")
    route = "/control/api/registry"
    with server(root) as (base, *_):
        revision = request(base, route)["revision"]
        barrier = Barrier(2)

        def register(name):
            barrier.wait(timeout=10)
            try:
                saved = request(base, route, {"action": "add_root", "id": name, "class": "workspace",
                                              "path": str(tmp_path / name), "revision": revision})
                assert saved["ok"] and saved["audit_saved"]
                return True
            except HTTPError as exc:
                with exc:
                    assert exc.code == 409 and json.load(exc)["conflict"]
                return False

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(register, names))
        assert sorted(results) == [False, True]
        winner, retry = names[results.index(True)], names[results.index(False)]
        current = request(base, route)
        assert [r["id"] for r in current["roots"]] == [winner]
        change(base, "add_root", retry, path=str(tmp_path / retry), **{"class": "workspace"})
        final = request(base, route)

    async def observe(url):
        async with streamable_http_client(url + "/mcp") as streams:
            async with ClientSession(*streams[:2]) as session:
                await session.initialize()
                for name in names:
                    found = _payload(await session.call_tool("workspace_identity", {"workspace": name}))
                    assert found["git"]["branch"] == name and found["git"]["dirty"]
                    assert Path(found["workspace_root"]).samefile(tmp_path / name)

    with server(root) as (base, *_):
        assert request(base, route) == final
        asyncio.run(observe(base))
    audit = [json.loads(line) for line in (root / "state/config_changes.jsonl").read_text().splitlines()]
    assert [(a["id"], a["sha256_before"], a["sha256_after"], a["effect_verified"]) for a in audit] == [
        (winner, revision, current["revision"], True), (retry, current["revision"], final["revision"], True)]
    for name in names:
        assert (tmp_path / name / "draft.md").read_text() == name + " pending"
