"""Product push_config on stock FRR (ospfd=no in the image) reaches OSPF Full, and exec leaves no conmon.

Offline tests cover the daemon enabling and the quota wording; the live test needs rootless podman and the
pinned FRR image already local (never pulled) and skips cleanly otherwise.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import time
from unittest.mock import Mock

import pytest

from engine.emulation.ip_alloc import link_subnet
from engine.emulation.kinds import KINDS
from engine.emulation.podman_adaptor import (
    CONTAINER_PREFIX,
    LINK_NETWORK_PREFIX,
    PodmanAdaptor,
    QuotaExceeded,
    socket_reachable,
)
from engine.model import InterfaceModel, LinkModel
from engine.netstack.device import Device

NODES, LINK = ("pc-a", "pc-b"), "pushcfg-l1"
skip_no_frr = pytest.mark.skipif(
    not (socket_reachable() and PodmanAdaptor()._get_client().images.exists(KINDS["frr"].image)),
    reason="no rootless podman, or the FRR image is not in its local store")


def test_enable_daemons_from_config_sections():
    calls = []
    container = Mock()
    container.exec_run.side_effect = lambda argv, demux=True: (calls.append(argv), (0, (b"", b"")))[1]
    PodmanAdaptor._enable_daemons(container, "hostname r\nrouter ospf\n a\nrouter bgp 65000 vrf X\nmpls ldp\nrouter ospf6\n")
    sed = [c[2] for c in calls if c[0] == "sed"]
    assert sed == [f"s/^{d}=no/{d}=yes/" for d in ("bgpd", "ldpd", "ospf6d", "ospfd")]


def test_quota_message_names_the_knob(monkeypatch):
    adaptor = PodmanAdaptor(project_id="p", max_nodes_per_project=0, ram_budget_mb=1)
    client = Mock()
    client.containers.list.return_value = []
    with pytest.raises(QuotaExceeded, match="raise MAX_EMUL_NODES_PER_PROJECT in the server environment"):
        adaptor._check_quota(client, 96)


def _exec_conmons() -> set[int]:  # exec-session conmons (they carry the `container cleanup --exec` exit command)
    out = set()
    for d in os.scandir("/proc"):
        try:
            with open(f"{d.path}/cmdline", "rb") as f:
                a = f.read()
        except OSError:
            continue
        if a.startswith(b"/usr/bin/conmon") and b"\0--exec\0" in a:
            out.add(int(d.name))
    return out


def _iface_for(container, ip: str) -> str:
    for _ in range(20):
        out = PodmanAdaptor._exec(container, ["sh", "-c", f"ip -o -4 addr show | grep ' {ip}/'"])[1]
        if out.strip():
            return out.split()[1]
        time.sleep(0.3)
    raise RuntimeError(f"no interface carries {ip}")


def _conf(host: str, rid: str, iface: str) -> str:
    return (f"frr defaults traditional\nhostname {host}\n!\ninterface {iface}\n ip ospf dead-interval 4\n"  # FRR prints dead before hello and the push verifies in order
            f" ip ospf hello-interval 1\n!\nrouter ospf\n ospf router-id {rid}\n network {link_subnet(LINK)[0]} area 0\n!\n")


@skip_no_frr
def test_push_config_enables_ospfd_and_leaves_no_exec_conmon():
    adaptor = PodmanAdaptor(project_id="pushcfg", lab_id="a", lease_guard=lambda: True)
    client = adaptor._get_client()

    def clean():
        for n in NODES:
            subprocess.run(["podman", "rm", "-f", f"{CONTAINER_PREFIX}{n}"], capture_output=True, check=False)
        subprocess.run(["podman", "network", "rm", "-f", f"{LINK_NETWORK_PREFIX}{LINK}"], capture_output=True, check=False)

    async def run() -> int:
        for n in NODES:
            await adaptor.spawn(Device(name=n, node_id=n, nos="frr", mode="emul"))
        await adaptor.wire_link(LinkModel(id=LINK, a_iface="a", b_iface="b"),
                                InterfaceModel(id="a", node_id=NODES[0], name="ethX"),
                                InterfaceModel(id="b", node_id=NODES[1], name="ethX"))
        _, _, ip_a, ip_b = link_subnet(LINK)
        boxes = {n: client.containers.get(f"{CONTAINER_PREFIX}{n}") for n in NODES}
        for i, (n, ip) in enumerate(zip(NODES, (ip_a, ip_b))):
            await adaptor.push_config(n, _conf(n, f"10.255.9.{i + 1}", _iface_for(boxes[n], ip.split("/")[0])))
        for _ in range(60):
            out = "".join(PodmanAdaptor._exec(boxes[n], ["vtysh", "-c", "show ip ospf neighbor"])[1] for n in NODES)
            if out.count("Full/") >= 2:
                return out.count("Full/")
            await asyncio.sleep(2)
        return 0

    clean()
    before = _exec_conmons()
    try:
        assert asyncio.run(run()) >= 2
        time.sleep(1)
        assert not _exec_conmons() - before
    finally:
        clean()
