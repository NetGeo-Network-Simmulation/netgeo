"""B2: e2e bench against the uvicorn app (no `launcher.py engine --port 0` on this base).

Measures: cold start (spawn -> /api/health 200), REST seeding of N nodes + chain links, WS /ws/topology
snapshot latency and size, ping/pong round-trip rate. Needs the backend venv (websockets).
usage (from backend/): python ../tools/bench/e2e.py [N=150]
"""
from __future__ import annotations

import asyncio
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import websockets

BACKEND = Path(__file__).resolve().parents[2] / "backend"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 150
PW = "bench-" + os.urandom(6).hex()  # throwaway, in-memory instance only


def main() -> None:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    tmp = tempfile.mkdtemp()
    env = {**os.environ, "NETGEO_ADMIN_PASSWORD": PW, "NETGEO_AUTH_STORE": "", "NETGEO_STATE_STORE": "",
           "NETGEO_IMAGES_STORE": "", "NETGEO_PREFS_STORE": "", "NETGEO_AUTO_UPDATE_CHECK": "0", "HOME": tmp}
    t0 = time.perf_counter()
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
                         cwd=BACKEND, env=env)
    try:
        c = http.client.HTTPConnection("127.0.0.1", port)
        while True:
            try:
                c.request("GET", "/api/health")
                if c.getresponse().read() is not None:
                    break
            except OSError:
                time.sleep(0.05)
                c = http.client.HTTPConnection("127.0.0.1", port)
            if time.perf_counter() - t0 > 60:
                raise SystemExit("cold start > 60 s")
        out = {"cold_start_s": round(time.perf_counter() - t0, 2), "nodes": N}

        def call(method, path, body=None, tok=None):
            h = {"Content-Type": "application/json", **({"Authorization": f"Bearer {tok}"} if tok else {})}
            c.request(method, path, json.dumps(body) if body is not None else None, h)
            r = c.getresponse()
            d = json.loads(r.read() or b"null")
            assert r.status < 300, (path, r.status, d)
            return d

        tok = call("POST", "/api/auth/login", {"username": "admin", "password": PW})["access_token"]
        pid = call("POST", "/api/projects", {"name": "bench"}, tok)["id"]
        t1 = time.perf_counter()
        ids = [call("POST", "/api/nodes", {"project_id": pid, "name": f"r{i}"}, tok)["id"] for i in range(N)]
        for a, b in zip(ids, ids[1:]):
            call("POST", "/api/links", {"project_id": pid, "a_iface": a, "b_iface": b}, tok)
        out["seed_rest_s"] = round(time.perf_counter() - t1, 2)
        out["seed_req_per_s"] = round((2 * N - 1) / out["seed_rest_s"])

        async def ws():
            async with websockets.connect(f"ws://127.0.0.1:{port}/ws/topology?project={pid}&token={tok}",
                                          max_size=None) as w:
                t = time.perf_counter()
                snap = await w.recv()
                out["ws_snapshot_ms"] = round((time.perf_counter() - t) * 1000, 1)
                out["ws_snapshot_kb"] = round(len(snap) / 1024, 1)
                await w.recv()  # wireless.plan
                n, t = 2000, time.perf_counter()
                for _ in range(n):
                    await w.send("ping")
                    assert await w.recv() == "pong"
                out["ws_pingpong_per_s"] = round(n / (time.perf_counter() - t))

        asyncio.run(ws())
        print(json.dumps(out))
    finally:
        p.terminate()
        p.wait(10)


main()
