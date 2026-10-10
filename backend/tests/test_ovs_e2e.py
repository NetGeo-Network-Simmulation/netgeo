"""N-4 proof: two real FRR nodes ping through a real OVS switch, via the lab API.

Skipped unless rootless podman is reachable AND the local OVS image has been
built (packaging/nos/ovs/README.md) — never on Windows. Kept out of the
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
from engine.emulation.podman_adaptor import CONTAINER_PREFIX, socket_reachable

pytestmark = pytest.mark.podman


def _ovs_image_built() -> bool:
    if sys.platform == "win32" or not shutil.which("podman"):
        return False
    return subprocess.run(["podman", "image", "exists", KINDS["ovs"].image], check=False).returncode == 0


@pytest.fixture(autouse=True)
def _release_lease():
    yield
    get_emul_lab_manager().release_lease()


async def _node(client, pid, name, kind, nos, ports):
    body = {"project_id": pid, "name": name, "kind": kind, "nos": nos, "mode": "emul",
            "interfaces": [{"id": "", "node_id": "", "name": p, "ip": []} for p in ports]}
    resp = await client.post("/api/nodes", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.skipif(not socket_reachable(), reason="podman.socket unreachable")
@pytest.mark.skipif(not _ovs_image_built(), reason="local OVS image not built (packaging/nos/ovs)")
async def test_two_frr_nodes_ping_across_ovs_switch(client):
    pid = (await client.post("/api/projects", json={"name": "OvsE2E"})).json()["id"]
    r1 = await _node(client, pid, "r1", "router", "frr", ["eth1"])
    r2 = await _node(client, pid, "r2", "router", "frr", ["eth1"])
    sw = await _node(client, pid, "sw", "switch", "ovs", ["p1", "p2"])
    for router, port in ((r1, 0), (r2, 1)):
        link = await client.post("/api/links", json={
            "project_id": pid, "a_iface": router["interfaces"][0]["id"], "b_iface": sw["interfaces"][port]["id"]})
        assert link.status_code == 201, link.text
    try:
        # Both routers got an address in one shared segment subnet at wire
        # time; only L2 forwarding through br0 can make this succeed.
        result = {}
        for _ in range(5):  # first frames can be lost while ARP and the MAC table settle
            resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r1", "dst": "r2", "count": 3})
            assert resp.status_code == 200, resp.text
            result = resp.json()
            if result["received"]:
                break
        assert result["received"] >= 1 and result["path"] == "emulation", result
        ports = (await asyncio.to_thread(
            subprocess.run,
            ["podman", "exec", f"{CONTAINER_PREFIX}{sw['id']}", "ovs-vsctl", "list-ports", "br0"],
            capture_output=True, text=True, check=True)).stdout.split()
        assert len(ports) == 2, ports  # one br0 port per wired link
    finally:
        await client.delete(f"/api/projects/{pid}")
