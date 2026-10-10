"""BIRD proof: a real FRR node and a real BIRD node ping each other, via the lab API.

Skipped unless rootless podman is reachable AND the local BIRD image has been
built (packaging/nos/bird/README.md) — never on Windows. Kept out of the
required ``podman-smoke`` step (it has its own non-blocking CI step) until it
has gone green on a Linux runner.
"""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys

import pytest

from app.services.emul_lab import get_emul_lab_manager
from engine.emulation.kinds import KINDS
from engine.emulation.podman_adaptor import (
    BIRD_SOCKET,
    CONTAINER_PREFIX,
    socket_reachable,
)

pytestmark = pytest.mark.podman


def _bird_image_built() -> bool:
    if sys.platform == "win32" or not shutil.which("podman"):
        return False
    return subprocess.run(["podman", "image", "exists", KINDS["bird"].image], check=False).returncode == 0


@pytest.fixture(autouse=True)
def _release_lease():
    yield
    get_emul_lab_manager().release_lease()


async def _router(client, pid, name, nos):
    body = {"project_id": pid, "name": name, "kind": "router", "nos": nos, "mode": "emul",
            "interfaces": [{"id": "", "node_id": "", "name": "eth1", "ip": []}]}
    resp = await client.post("/api/nodes", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.skipif(sys.platform == "win32", reason="rootless Podman is Linux-only")
@pytest.mark.skipif(not socket_reachable(), reason="podman.socket unreachable")
@pytest.mark.skipif(not _bird_image_built(), reason="local BIRD image not built (packaging/nos/bird)")
async def test_frr_and_bird_ping_each_other(client):
    pid = (await client.post("/api/projects", json={"name": "BirdE2E"})).json()["id"]
    frr = await _router(client, pid, "f1", "frr")
    bird = await _router(client, pid, "b1", "bird")
    link = await client.post("/api/links", json={
        "project_id": pid, "a_iface": frr["interfaces"][0]["id"], "b_iface": bird["interfaces"][0]["id"]})
    assert link.status_code == 201, link.text
    try:
        for src, dst in (("f1", "b1"), ("b1", "f1")):
            result = {}
            for _ in range(5):  # first frames can be lost while ARP settles
                resp = await client.post(f"/api/lab/{pid}/ping", json={"src": src, "dst": dst, "count": 3})
                assert resp.status_code == 200, resp.text
                result = resp.json()
                if result["received"]:
                    break
            assert result["received"] >= 1 and result["path"] == "emulation", (src, dst, result)
        # birdc answers on the pinned control socket
        out = (await asyncio.to_thread(
            subprocess.run,
            ["podman", "exec", f"{CONTAINER_PREFIX}{bird['id']}", "birdc", "-s", BIRD_SOCKET, "show", "status"],
            capture_output=True, text=True, check=True)).stdout
        assert "BIRD" in out and "Router ID" in out, out
    finally:
        await client.delete(f"/api/projects/{pid}")
