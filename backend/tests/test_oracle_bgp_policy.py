"""Oracle: BGP route policy, sim vs real FRR (harness in ORACLE_HARNESS.md).

Same topology on both sides — hub (65000) dual-homed to up1 (65001) and up2
(65002), both originating PFX — and only the RFC-mandated outcome is compared:
which neighbor's path is FRR's ``bestpath.overall`` / the sim's ``best_paths()``,
or which prefixes survive. Without policy every attribute ties and router-id
decides (``bgp bestpath compare-routerid``: up1 1.1.1.1), so each policy below
must flip the result to up2 to pass.

- route-map ``match community`` (RFC 1997) + ``set local-preference``: RFC 4271 §9.1.2.2(a)
- route-map ``set as-path prepend`` outbound: §9.1.2.2(b)
- route-map ``match as-path`` regex deny: §9.1.1 (policy before the Decision Process)
- prefix-list ``ge``/``le`` inside a route-map: only the /24 survives
- RFC 8212 §2: ``bgp ebgp-requires-policy`` with no policy accepts nothing
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import time
from ipaddress import IPv4Address, IPv4Network

import pytest

from engine.emulation.podman_adaptor import CONTAINER_PREFIX, PodmanAdaptor
from engine.netstack import Network
from engine.netstack.protocols.bgp import (
    BgpProcess,
    PrefixRule,
    RouteMap,
    RouteMapEntry,
)
from engine.netstack.routing import Router
from tests.test_oracle_bgp import (
    PFX,
    _frr_bgp_best_nexthop,
    _push_bgp_conf,
    _spawn_and_wire_bgp,
    skip_no_podman,
)
from tests.test_oracle_ospf import _iface_for_ip

pytestmark = pytest.mark.oracle

CASES = ("comm", "prep", "aspath", "plist", "r8212")


@pytest.fixture
def pol_cluster():
    a = PodmanAdaptor()
    client = a._get_client()
    try:
        yield a, client
    finally:
        for c in CASES:   # containers first, so no network is still in use when removed
            for node in ("hub", "up1", "up2"):
                subprocess.run(["podman", "rm", "-f", f"{CONTAINER_PREFIX}oracle-pol-{c}-{node}"],
                               capture_output=True, check=False)
            for side in ("up1", "up2"):
                subprocess.run(["podman", "network", "rm", "-f", f"netgeo-link-oracle-pol-{c}-hub-{side}"],
                               capture_output=True, check=False)


async def _frr_triangle(a, client, case: str, hub_rm=(), hub_nrm=(), up1_rm=(), up1_nrm=(), up1_net_rm=None,
                        up1_extra=()):
    n = {k: f"oracle-pol-{case}-{k}" for k in ("hub", "up1", "up2")}
    links = [(f"oracle-pol-{case}-hub-{s}", n["hub"], n[s]) for s in ("up1", "up2")]
    containers, ips = await _spawn_and_wire_bgp(a, client, {n["hub"]: 65000, n["up1"]: 65001, n["up2"]: 65002},
                                                links)
    h1, u1 = ips[links[0][0]]
    h2, u2 = ips[links[1][0]]
    c = {k: containers[v] for k, v in n.items()}
    nrm_hub = tuple((u1 if peer == "up1" else u2, d, rm) for peer, d, rm in hub_nrm)
    _push_bgp_conf(c["hub"], "hub", 65000, "9.9.9.9",
                   [(_iface_for_ip(c["hub"], h1), h1), (_iface_for_ip(c["hub"], h2), h2)],
                   [(u1, 65001), (u2, 65002)], [], route_maps=hub_rm, neighbor_route_maps=nrm_hub)
    _push_bgp_conf(c["up1"], "up1", 65001, "1.1.1.1", [(_iface_for_ip(c["up1"], u1), u1)], [(h1, 65000)],
                   [PFX, *up1_extra], route_maps=up1_rm,
                   neighbor_route_maps=tuple((h1, d, rm) for d, rm in up1_nrm),
                   network_route_maps={PFX: up1_net_rm} if up1_net_rm else None)
    _push_bgp_conf(c["up2"], "up2", 65002, "2.2.2.2", [(_iface_for_ip(c["up2"], u2), u2)], [(h2, 65000)], [PFX])
    return c, u1, u2


def _sim(hub_up1=None, hub_up2=None, up1_out=None, up1_comms=(), up1_extra=(), hub_kw=None):
    net = Network(seed=91)
    hub, up1, up2 = (net.add_device(Router(x)) for x in ("hub", "up1", "up2"))
    net.connect("a", net.add_iface(hub, "eth0", ["10.0.1.2/30"]), net.add_iface(up1, "eth0", ["10.0.1.1/30"]))
    net.connect("b", net.add_iface(hub, "eth1", ["10.0.2.2/30"]), net.add_iface(up2, "eth0", ["10.0.2.1/30"]))
    ph = BgpProcess(hub, asn=65000, router_id="9.9.9.9", keepalive_interval=1.0, **(hub_kw or {}))
    ph.add_neighbor("10.0.1.1", 65001, **(hub_up1 or {}))
    ph.add_neighbor("10.0.2.1", 65002, **(hub_up2 or {}))
    p1 = BgpProcess(up1, asn=65001, router_id="1.1.1.1", keepalive_interval=1.0)
    p1.add_neighbor("10.0.1.2", 65000, route_map_out=up1_out)
    p1.advertise_network(PFX, communities=up1_comms)
    for x in up1_extra:
        p1.advertise_network(x)
    p2 = BgpProcess(up2, asn=65002, router_id="2.2.2.2", keepalive_interval=1.0)
    p2.add_neighbor("10.0.2.2", 65000)
    p2.advertise_network(PFX)
    net.run(until=20.0)
    return ph


def _sim_best(ph) -> str | None:
    b = ph.best_paths().get(IPv4Network(PFX))
    return {"10.0.1.1": "up1", "10.0.2.1": "up2"}.get(str(b[1])) if b else None


def _frr_json(container, cmd: str) -> dict:
    _ec, (out, _err) = container.exec_run(["vtysh", "-c", cmd], demux=True)
    return json.loads((out or b"").decode() or "{}")


@skip_no_podman
async def test_oracle_policy_match_community_set_local_pref(pol_cluster):
    c, _u1, u2 = await _frr_triangle(
        *pol_cluster, "comm",
        hub_rm=("bgp community-list standard C300 seq 5 permit 65001:300",
                "route-map LOW permit 10", " match community C300", " set local-preference 50",
                "route-map LOW permit 20", "!"),
        hub_nrm=(("up1", "in", "LOW"),),
        up1_rm=("route-map TAG permit 10", " set community 65001:300", "!"), up1_net_rm="TAG")
    assert _frr_bgp_best_nexthop(c["hub"], PFX) == u2
    rm = RouteMap((RouteMapEntry(match_community=("65001:300",), set_local_pref=50), RouteMapEntry(seq=20)))
    assert _sim_best(_sim(hub_up1={"route_map_in": rm}, up1_comms=("65001:300",))) == "up2"


@skip_no_podman
async def test_oracle_policy_as_path_prepend_out(pol_cluster):
    c, _u1, u2 = await _frr_triangle(
        *pol_cluster, "prep",
        up1_rm=("route-map PREP permit 10", " set as-path prepend 65001 65001", "!"),
        up1_nrm=(("out", "PREP"),))
    assert _frr_bgp_best_nexthop(c["hub"], PFX) == u2
    assert _sim_best(_sim(up1_out=RouteMap((RouteMapEntry(set_as_path_prepend=(65001, 65001)),)))) == "up2"


@skip_no_podman
async def test_oracle_policy_match_as_path_regex_deny(pol_cluster):
    c, _u1, u2 = await _frr_triangle(
        *pol_cluster, "aspath",
        hub_rm=("bgp as-path access-list A1 seq 5 permit _65001$",
                "route-map NO1 deny 10", " match as-path A1", "route-map NO1 permit 20", "!"),
        hub_nrm=(("up1", "in", "NO1"),))
    assert _frr_bgp_best_nexthop(c["hub"], PFX, expected_paths=1) == u2
    rm = RouteMap((RouteMapEntry(action="deny", match_as_path="_65001$"), RouteMapEntry(seq=20)))
    assert _sim_best(_sim(hub_up1={"route_map_in": rm})) == "up2"


@skip_no_podman
async def test_oracle_policy_prefix_list_ge_le(pol_cluster):
    extra = ("198.51.100.0/24", "198.51.0.0/16")
    c, u1, _u2 = await _frr_triangle(
        *pol_cluster, "plist",
        hub_rm=("ip prefix-list PL seq 5 permit 198.51.0.0/16 ge 24 le 24",
                "route-map ONLY24 permit 10", " match ip address prefix-list PL", "!"),
        hub_nrm=(("up1", "in", "ONLY24"),), up1_extra=extra)
    deadline, frr = time.monotonic() + 20, set()
    while time.monotonic() < deadline:
        routes = _frr_json(c["hub"], "show ip bgp json").get("routes", {})
        frr = {p for p, paths in routes.items() if any(x.get("peerId") == u1 for x in paths)}
        if frr:
            break
        await asyncio.sleep(1)
    pl = (PrefixRule("permit", IPv4Network("198.51.0.0/16"), ge=24, le=24),)
    ph = _sim(hub_up1={"route_map_in": RouteMap((RouteMapEntry(match_prefix_list=pl),))}, up1_extra=extra)
    sim = {str(p) for p in ph.peers[IPv4Address("10.0.1.1")].rib_in}
    assert frr == sim == {"198.51.100.0/24"}


@skip_no_podman
async def test_oracle_rfc8212_ebgp_requires_policy(pol_cluster):
    c, u1, u2 = await _frr_triangle(*pol_cluster, "r8212")
    c["hub"].exec_run(["vtysh", "-c", "conf t", "-c", "router bgp 65000", "-c", "bgp ebgp-requires-policy"])
    c["hub"].exec_run(["vtysh", "-c", "clear bgp * soft"])
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        peers = _frr_json(c["hub"], "show bgp ipv4 unicast summary json").get("peers", {})
        if all(peers.get(ip, {}).get("state") == "Established" for ip in (u1, u2)):
            break
        await asyncio.sleep(1)
    await asyncio.sleep(5)
    assert not _frr_json(c["hub"], f"show ip bgp {PFX} json").get("paths")
    assert _sim_best(_sim(hub_kw={"ebgp_requires_policy": True})) is None
