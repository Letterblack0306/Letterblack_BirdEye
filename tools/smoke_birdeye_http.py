#!/usr/bin/env python
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from contextlib import asynccontextmanager
from typing import Any


@asynccontextmanager
async def _http_client(headers: dict[str, str]):
    import httpx

    client = httpx.AsyncClient(headers=headers, timeout=60.0)
    try:
        yield client
    finally:
        await client.aclose()


def _payload(result: Any) -> dict[str, Any]:
    for attr in ("structured_content", "structuredContent"):
        value = getattr(result, attr, None)
        if isinstance(value, dict):
            return value
    for part in getattr(result, "content", []) or []:
        text = getattr(part, "text", None)
        if not text:
            continue
        try:
            value = json.loads(text)
        except Exception:
            continue
        if isinstance(value, dict):
            return value
    raise RuntimeError(f"tool result did not contain JSON: {result!r}")


def local_endpoint() -> str:
    state = Path(os.environ.get("BIRDEYE_STATE_ROOT", Path(__file__).resolve().parents[1] / "state"))
    try:
        record = json.loads((state / "http_endpoint.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        port = int(os.environ.get("BIRDEYE_HTTP_PORT", "8766"))
        if not 1 <= port <= 65535:
            raise RuntimeError("Start BirdEye before discovering its assigned port")
        return f"http://127.0.0.1:{port}/mcp"
    url = urlsplit(record["url"])
    if (url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost", "::1")
            or url.path != "/mcp" or url.username or url.password or url.query or url.fragment
            or not url.port or url.port != record["port"]):
        raise RuntimeError("Invalid local BirdEye endpoint record")
    import psutil
    process = psutil.Process(record["pid"])
    if not any(c.status == psutil.CONN_LISTEN and c.laddr.port == url.port
               for c in process.net_connections(kind="tcp")):
        raise RuntimeError("BirdEye endpoint record is stale or startup is incomplete")
    return url.geturl()


async def run() -> None:
    parser = argparse.ArgumentParser(
        description="End-to-end smoke for the canonical full BirdEye HTTP MCP endpoint."
    )
    parser.add_argument("--url")
    args = parser.parse_args()
    args.url = args.url or local_endpoint()

    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    required = {
        "birdeye_status",
        "birdeye_roots",
        "birdeye_search",
        "birdeye_inspect",
        "knowledge_route",
        "knowledge_read",
        "memory_recall",
        "skills",
        "workspace_identity",
        "revision_status",
        "workspace_run",
        "workspace_run_sequence",
    }

    token = os.environ.get("BIRDEYE_HTTP_TOKEN", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    async with _http_client(headers) as client:
        async with streamable_http_client(args.url, http_client=client) as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()

                listed = await session.list_tools()
                names = {tool.name for tool in listed.tools}
                missing = sorted(required - names)
                if missing:
                    raise RuntimeError("tools/list missing: " + ",".join(missing))

                status = _payload(await session.call_tool("birdeye_status", {}))
                if status.get("ok") is not True:
                    raise RuntimeError(f"birdeye_status failed: {status}")

    print("BIRDEYE_HTTP_SMOKE=PASS")
    print("ENDPOINT=" + args.url)
    print("TOOLS_PRESENT=" + ",".join(sorted(required)))


if __name__ == "__main__":
    asyncio.run(run())
