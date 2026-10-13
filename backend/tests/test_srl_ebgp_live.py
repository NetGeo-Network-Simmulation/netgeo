"""Two Nokia SR Linux nodes and one FRR exchanging routes over eBGP, configs from config-gen.

    frr1 (AS 65010) --- srl1 (AS 65001) --- srl2 (AS 65002)

Every config is rendered by ``configgen.render`` from a node's interfaces and intent; the lab is
wired through ``PodmanAdaptor.wire_link`` (SR Linux ports become ``e1-N``, hot-plugged once it is up,
the FRR side gets TX checksum offload off) and the configs go in through ``push_config``.

Two FRR things are worked around here, and are NOT SR Linux issues (see the report of this slice):
the stock FRR image runs no bgpd until ``/etc/frr/daemons`` says so, and FRR leaves the implicit
``neighbor .. activate`` out of ``running-config`` so the push's verification would fail on it.

Needs rootless podman, the FRR image and the user's own SR Linux image (srl_live_support); the
lab takes ~3 GB of RAM (2 x 0.7 GB steady, 1.5 GB each while booting). Heavy: marked oracle, so
the `-m podman` smoke gate does not pick it up.
"""
from __future__ import annotations

import asyncio
import json
import re
import time

import pytest

from app.models import Interface, Node
from app.services import configgen
from engine.emulation.ip_alloc import link_subnet
from engine.emulation.podman_adaptor import CONTAINER_PREFIX, PodmanAdaptor
from engine.model import InterfaceModel, LinkModel
from engine.netstack.device import Device
from tests.srl_live_support import remove_lab, skip_no_srl, srl_image_id
from tests.test_oracle_bgp import _DAEMONS_BGP_ON
from tests.test_oracle_ospf import _put_text

pytestmark = [pytest.mark.oracle, skip_no_srl]

NOS = {"ebgp-frr1": "frr", "ebgp-srl1": "srl", "ebgp-srl2": "srl"}
ASN = {"ebgp-frr1": 65010, "ebgp-srl1": 65001, "ebgp-srl2": 65002}
LOOPBACK = {"ebgp-frr1": "203.0.113.1/24", "ebgp-srl1": "10.255.0.1/32", "ebgp-srl2": "10.255.0.2/32"}
# (link id, node a, its port, node b, its port); a takes the first address of the link /29, b the second.
LINKS = [("ebgp-l1", "ebgp-frr1", "eth1", "ebgp-srl1", "ethernet-1/1"),
         ("ebgp-l2", "ebgp-srl1", "ethernet-1/2", "ebgp-srl2", "ethernet-1/1")]


def _node(node_id: str) -> Node:
    """The node as the topology would hold it: its loopback and one port per link, plus a BGP intent."""
    interfaces = [("lo" if NOS[node_id] == "frr" else "system0", LOOPBACK[node_id])]
    neighbors = []
    for link_id, a, a_port, b, b_port in LINKS:
        ip_a, ip_b = link_subnet(link_id)[2:]
        if node_id == a:
            interfaces.append((a_port, f"{ip_a}/29"))
            neighbors.append({"ip": ip_b, "remote_as": ASN[b]})
        if node_id == b:
            interfaces.append((b_port, f"{ip_b}/29"))
            neighbors.append({"ip": ip_a, "remote_as": ASN[a]})
    loopback = LOOPBACK[node_id].split("/")[0]
    bgp = {"asn": ASN[node_id], "router_id": loopback, "neighbors": neighbors,
           "networks": ["203.0.113.0/24"] if NOS[node_id] == "frr" else []}
    return Node(id=node_id, project_id="p", name=node_id, kind="router", nos=NOS[node_id],
                interfaces=[Interface(id=f"{node_id}:{name}", node_id=node_id, name=name, ip=[ip])
                            for name, ip in interfaces],
                intent={"bgp": bgp})


async def _build(adaptor: PodmanAdaptor) -> dict[str, float]:
    started = time.monotonic()
    for node_id, nos in NOS.items():
        await adaptor.spawn(Device(name=node_id, node_id=node_id, nos=nos, mode="emul"))
        if nos == "srl":  # one SR Linux boots at a time: two at once on a busy VM can fail their own first commit
            await asyncio.to_thread(adaptor._srl_wait_ready, adaptor._owned_container(node_id, kind="srl"))
    frr = adaptor._get_client().containers.get(f"{CONTAINER_PREFIX}ebgp-frr1")
    _put_text(frr, "/etc/frr", "daemons", _DAEMONS_BGP_ON)
    frr.restart(timeout=5)

    nodes = {n: _node(n) for n in NOS}
    for link_id, a, a_port, b, b_port in LINKS:
        names = {a: configgen.native_names(nodes[a])[f"{a}:{a_port}"], b: configgen.native_names(nodes[b])[f"{b}:{b_port}"]}
        await adaptor.wire_link(LinkModel(id=link_id, a_iface=f"{link_id}:a", b_iface=f"{link_id}:b"),
                                InterfaceModel(id=f"{link_id}:a", node_id=a, name=names[a]),
                                InterfaceModel(id=f"{link_id}:b", node_id=b, name=names[b]))
    wired = time.monotonic() - started

    # FRR first: its push restarts the container, which gives eth1 a new MAC, and SR Linux keeps the
    # old one in its (permanent) ARP entry for hours. One node at a time also keeps the VM steadier.
    for node_id in ("ebgp-frr1", "ebgp-srl1", "ebgp-srl2"):
        config = configgen.render(nodes[node_id], NOS[node_id])
        if NOS[node_id] == "frr":
            config = "\n".join(ln for ln in config.splitlines() if not ln.endswith(" activate")) + "\n"
        assert (await adaptor.push_config(node_id, config))["applied"]
        if NOS[node_id] == "frr":
            await asyncio.to_thread(_drop_stale_frr_address, adaptor)
    return {"wired_s": wired, "pushed_s": time.monotonic() - started}


def _drop_stale_frr_address(adaptor: PodmanAdaptor) -> None:
    """The FRR push restarts the container and podman hands eth1 a new address, which becomes its
    primary one: FRR would then open eBGP from it and SR Linux, which only knows the configured
    neighbor address, would refuse. A podman/FRR-push quirk, not an SR Linux one (see the report):
    drop the extra address so the configured one is the source, and restart the sessions."""
    frr = adaptor._get_client().containers.get(f"{CONTAINER_PREFIX}ebgp-frr1")
    frr.reload()
    podman_ip = frr.attrs["NetworkSettings"]["Networks"]["netgeo-link-ebgp-l1"]["IPAddress"]
    if podman_ip != link_subnet("ebgp-l1")[2]:
        interface = adaptor._interface_by_address(frr, podman_ip)
        assert frr.exec_run(["ip", "addr", "del", f"{podman_ip}/29", "dev", interface])[0] == 0
        frr.exec_run(["vtysh", "-c", "clear bgp *"])


@pytest.fixture(scope="module")
def lab():
    adaptor = PodmanAdaptor(project_id="srl-ebgp", lab_id="a", lease_guard=lambda: True,
                            ram_budget_mb=5000, image_overrides={"srl": srl_image_id()})
    try:
        yield adaptor, asyncio.run(_build(adaptor))
    finally:
        remove_lab(list(NOS), [link[0] for link in LINKS])


async def _vtysh_json(adaptor, command: str) -> dict:
    out = await adaptor.command("ebgp-frr1", command)  # the console merges stderr into the text
    return json.loads(out[out.index("{"):])


async def _frr_peers(adaptor) -> dict:
    return (await _vtysh_json(adaptor, "show bgp summary json")).get("ipv4Unicast", {}).get("peers", {})


async def _until(check, what: str, timeout: float = 180.0):
    deadline = time.monotonic() + timeout
    while True:
        if result := await check():
            return result
        assert time.monotonic() < deadline, f"{what} not reached in {timeout:.0f} s"
        await asyncio.sleep(3)


async def test_every_session_is_established(lab):
    adaptor, timings = lab
    print(f"RESULT ebgp wired_s={timings['wired_s']:.1f} pushed_s={timings['pushed_s']:.1f}")

    async def frr_up():
        peers = await _frr_peers(adaptor)
        return peers if peers and all(p["state"] == "Established" for p in peers.values()) else None

    peers = await _until(frr_up, "FRR session to srl1")
    assert [p["remoteAs"] for p in peers.values()] == [65001]

    async def srl_up(node_id, count):
        out = await adaptor.command(node_id, "show network-instance default protocols bgp neighbor")
        return out if len(re.findall(r"\| established ", out)) == count else None

    await _until(lambda: srl_up("ebgp-srl1", 2), "srl1 sessions to frr1 and srl2")
    await _until(lambda: srl_up("ebgp-srl2", 1), "srl2 session to srl1")


async def test_frr_learns_the_far_sr_linux_loopback_through_both_hops(lab):
    adaptor, _ = lab

    async def learned():
        rib = (await _vtysh_json(adaptor, "show ip bgp json")).get("routes", {})
        return rib if "10.255.0.2/32" in rib else None

    rib = await _until(learned, "srl2's loopback at frr1")
    assert rib["10.255.0.2/32"][0]["path"] == "65001 65002"
    assert rib["10.255.0.2/32"][0]["nexthops"][0]["ip"] == link_subnet("ebgp-l1")[3]  # srl1's side of the link


async def test_sr_linux_learns_the_frr_prefix_with_the_full_as_path(lab):
    adaptor, _ = lab

    async def learned():
        out = await adaptor.command("ebgp-srl2", "show network-instance default protocols bgp routes ipv4 prefix 203.0.113.0/24")
        return out if "Best" in out else None

    out = await _until(learned, "203.0.113.0/24 at srl2")
    assert "[65001, 65010]" in out
    assert f"neighbor {link_subnet('ebgp-l2')[2]}" in out  # learned from srl1


async def test_traffic_crosses_both_sr_linux_hops_in_both_directions(lab):
    """Loopback to loopback, so the packets carry no link address: a flow that starts from a link
    address and leaves its /29 is rewritten by netavark's masquerade on the link bridge (the WSL kernel
    loads br_netfilter), which is why ``adaptor.ping`` from frr1 to srl2 gets no reply."""
    adaptor, _ = lab
    frr = adaptor._owned_container("ebgp-frr1", kind="frr")
    srl2 = adaptor._owned_container("ebgp-srl2", kind="srl")

    def received(out: str) -> int:
        return int(re.search(r"(\d+) (?:packets )?received", out).group(1))

    code, out = adaptor._exec(frr, ["ping", "-I", "203.0.113.1", "-c", "4", "-W", "2", "10.255.0.2"])
    assert received(out) >= 3, out  # frr1 -> srl1 -> srl2
    code, out = adaptor._exec(srl2, ["ip", "netns", "exec", "srbase-default",
                                     "ping", "-I", "10.255.0.2", "-c", "4", "-W", "2", "203.0.113.1"])
    assert received(out) >= 3, out  # srl2 -> srl1 -> frr1, from SR Linux's own routing namespace
