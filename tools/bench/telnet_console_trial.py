"""Measure the v1.4 Telnet console prototype against the WebSocket console.

Run from the repository root:

    .venv/bin/python tools/bench/telnet_console_trial.py --nodes 10,50

The script starts the real FastAPI app under uvicorn on loopback, creates
isolated in-memory projects, then reports 100-command latency and listener
memory/CPU. It never writes the developer's NetGeo state.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import statistics
import sys
import tempfile
import time
from pathlib import Path

import httpx
import psutil
import uvicorn
import websockets

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

_tmp = tempfile.mkdtemp(prefix="netgeo-telnet-bench-")
os.environ["NETGEO_AUTH_STORE"] = ""
os.environ["NETGEO_STATE_STORE"] = ""
os.environ["NETGEO_PREFS_STORE"] = ""
os.environ["NETGEO_OFFLINE_MAP_PATH"] = ""
os.environ["NETGEO_RUNTIME_CONFIG"] = str(Path(_tmp) / "runtime.json")
os.environ["NETGEO_TELNET_CONSOLE"] = "1"

from app.core import security as sec
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.services.telnet_console import get_telnet_console_manager

USER = "bench"
PASSWORD = "BenchPass123!"


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    index = round((len(ordered) - 1) * pct)
    return ordered[index]


def _summary(values_ms: list[float]) -> dict:
    return {
        "p50_ms": round(statistics.median(values_ms), 3),
        "p95_ms": round(_percentile(values_ms, 0.95), 3),
        "min_ms": round(min(values_ms), 3),
        "max_ms": round(max(values_ms), 3),
    }


async def _wait_until(reader: asyncio.StreamReader, marker: bytes, timeout: float = 5.0) -> bytes:
    data = bytearray()
    while marker not in data:
        data.extend(await asyncio.wait_for(reader.read(4096), timeout))
    return bytes(data)


async def _telnet_command(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    command: str,
    prompt: bytes,
) -> None:
    writer.write(command.encode() + b"\r\n")
    await writer.drain()
    await _wait_until(reader, prompt)


async def _make_nodes(client: httpx.AsyncClient, count: int, label: str) -> tuple[str, list[dict]]:
    pid = (await client.post("/api/projects", json={"name": label})).json()["id"]
    nodes = []
    for index in range(count):
        response = await client.post(
            "/api/nodes",
            json={
                "project_id": pid,
                "name": f"R{index + 1}",
                "kind": "router",
                "nos": "ios",
                "interfaces": [{"id": "", "node_id": "", "name": "eth0", "ip": []}],
            },
        )
        response.raise_for_status()
        nodes.append(response.json())
    return pid, nodes


async def _latency(base_url: str, token: str, client: httpx.AsyncClient, count: int) -> dict:
    pid, nodes = await _make_nodes(client, 1, "telnet-latency")
    node = nodes[0]
    port_row = (await client.get(f"/api/lab/{pid}/telnet")).json()["nodes"][0]
    prompt = f"{node['name']}#".encode()

    reader, writer = await asyncio.open_connection(port_row["host"], port_row["port"])
    await _wait_until(reader, f"{node['name']}>".encode())
    await _telnet_command(reader, writer, "enable", prompt)
    telnet_ms = []
    for _ in range(count):
        started = time.perf_counter()
        await _telnet_command(reader, writer, "show version", prompt)
        telnet_ms.append((time.perf_counter() - started) * 1000)
    writer.close()
    await writer.wait_closed()

    ws_url = f"ws://127.0.0.1:{base_url.rsplit(':', 1)[1]}/ws/console/{node['id']}?token={token}"
    async with websockets.connect(ws_url) as ws:
        banner = json.loads(await ws.recv())
        assert banner["type"] == "banner", banner
        await ws.send(json.dumps({"type": "input", "data": "enable"}))
        enabled = json.loads(await ws.recv())
        assert enabled["type"] == "output", enabled
        web_ms = []
        for _ in range(count):
            started = time.perf_counter()
            await ws.send(json.dumps({"type": "input", "data": "show version"}))
            response = json.loads(await ws.recv())
            assert response["type"] == "output", response
            web_ms.append((time.perf_counter() - started) * 1000)

    await client.delete(f"/api/projects/{pid}")
    return {
        "commands": count,
        "web_console_ws": _summary(web_ms),
        "telnet_loopback": _summary(telnet_ms),
    }


async def _listener_load(client: httpx.AsyncClient, count: int) -> dict:
    process = psutil.Process()
    pid, _nodes = await _make_nodes(client, count, f"telnet-{count}-nodes")
    before = process.memory_info().rss
    cpu_before = process.cpu_percent(interval=None)
    started = time.perf_counter()
    response = await client.get(f"/api/lab/{pid}/telnet")
    response.raise_for_status()
    start_seconds = time.perf_counter() - started
    after = process.memory_info().rss
    idle_cpu = process.cpu_percent(interval=1.0)
    rows = response.json()["nodes"]
    assert len(rows) == count
    assert all(row["host"] == "127.0.0.1" for row in rows)
    assert len({row["port"] for row in rows}) == count
    await client.delete(f"/api/projects/{pid}")
    return {
        "nodes": count,
        "listeners": len(rows),
        "start_s": round(start_seconds, 3),
        "rss_delta_mb": round((after - before) / (1024 * 1024), 2),
        "idle_cpu_pct_one_second": round(max(0.0, idle_cpu - cpu_before), 2),
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--commands", type=int, default=100)
    parser.add_argument("--nodes", default="10,50")
    args = parser.parse_args()

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    sec.init_admin_user(USER, PASSWORD)
    token = create_access_token(
        sub=USER,
        role="admin",
        secret=get_settings().SECRET_KEY,
        expires_in=3600,
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    base_url = f"http://127.0.0.1:{port}"
    try:
        get_telnet_console_manager().attach_loop(asyncio.get_running_loop())
        async with httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30.0,
        ) as client:
            out = {
                "python": sys.version.split()[0],
                "host": "127.0.0.1",
                "latency": await _latency(base_url, token, client, args.commands),
                "listeners": [
                    await _listener_load(client, int(value.strip()))
                    for value in args.nodes.split(",")
                    if value.strip()
                ],
            }
            print(json.dumps(out, indent=2))
    finally:
        await get_telnet_console_manager().close_all()
        server.should_exit = True
        await task


if __name__ == "__main__":
    asyncio.run(main())
