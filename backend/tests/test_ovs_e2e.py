"""N-4 proof: two real FRR nodes talk through a real OVS switch container.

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
from uuid import uuid4

import pytest

from engine.emulation.kinds import KINDS
from engine.emulation.podman_adaptor import (
    CONTAINER_PREFIX,
    PodmanAdaptor,
    socket_reachable,
)
from engine.model import InterfaceModel, LinkModel
from engine.netstack.device import Device

pytestmark = pytest.mark.podman


def _ovs_image_built() -> bool:
    if sys.platform == "win32" or not shutil.which("podman"):
        return False
    return subprocess.run(["podman", "image", "exists", KINDS["ovs"].image], check=False).returncode == 0


@pytest.mark.skipif(not socket_reachable(), reason="podman.socket unreachable")
@pytest.mark.skipif(not _ovs_image_built(), reason="local OVS image not built (packaging/nos/ovs)")
async def test_two_frr_nodes_ping_across_ovs_switch():
    sfx = uuid4().hex[:8]
    r1, r2, sw = f"r1-{sfx}", f"r2-{sfx}", f"sw-{sfx}"
    l1, l2 = f"l1-{sfx}", f"l2-{sfx}"
    adaptor = PodmanAdaptor(project_id=f"ovs-{sfx}", lab_id="e2e", lease_guard=lambda: True)
    try:
        for node_id, nos in ((r1, "frr"), (r2, "frr"), (sw, "ovs")):
            await adaptor.spawn(Device(name=node_id, node_id=node_id, nos=nos, mode="emul"))
        for link_id, a, b in ((l1, r1, sw), (l2, r2, sw)):
            await adaptor.wire_link(
                LinkModel(id=link_id, a_iface=f"{link_id}-a", b_iface=f"{link_id}-b"),
                InterfaceModel(id=f"{link_id}-a", node_id=a, name="eth1"),
                InterfaceModel(id=f"{link_id}-b", node_id=b, name="eth1"),
            )

        client = adaptor._get_client()
        _, ports = adaptor._exec(client.containers.get(f"{CONTAINER_PREFIX}{sw}"),
                                 ["ovs-vsctl", "list-ports", "br0"])
        assert len(ports.split()) == 2, ports  # one br0 port per wired link

        # Each link is its own /29; put both FRR ends on one shared subnet so
        # only L2 forwarding through the switch can make the ping succeed.
        for node_id, link_id, address in ((r1, l1, "192.0.2.1/24"), (r2, l2, "192.0.2.2/24")):
            iface = adaptor.capture_interface(node_id, link_id)
            code, out = adaptor._exec(client.containers.get(f"{CONTAINER_PREFIX}{node_id}"),
                                      ["ip", "addr", "add", address, "dev", iface])
            assert code == 0, out

        result = {}
        for _ in range(5):  # first frames can be lost while ARP and the MAC table settle
            result = await adaptor.ping(r1, "192.0.2.2", count=3)
            if result["received"]:
                break
            await asyncio.sleep(1)
        assert result["received"] >= 1, result
    finally:
        for link_id in (l1, l2):
            await adaptor.destroy_link(link_id)
        for node_id in (r1, r2, sw):
            await adaptor.destroy(node_id)
