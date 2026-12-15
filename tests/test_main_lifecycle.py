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
    for pattern in ("*.py", "control_center.*", "control_modules/*.js", "governance.json",
                    "managed_child_ports.json", "tools/smoke*.py", "lbe_system/*.py",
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
                       ("eye_skills", {"root": None})):
        (root / (name + ".json")).write_text(json.dumps(data))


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
    for key in ("BIRDEYE_HTTP_TOKEN", "BIRDEYE_STATE_ROOT", "PYTHONPATH", "LBE_DATABASE"):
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
            assert {"skills", "workspace_run", "memory_recall", "lbe_guard_run"} <= names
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
            from evaluation_contract import summarize
            incomplete = await call("workspace_run",workspace="example",argv=[sys.executable,"-c","pass"])
            assert incomplete["exit_code"] == 0 and not (workspace / "expected.txt").exists()
            assert summarize([], ["expected-file"])["status"] == "UNVERIFIED"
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
