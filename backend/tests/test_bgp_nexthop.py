"""BGP NEXT_HOP handling: RFC 4271 §5.1.3 and §9.1.2.1, RFC 4456 §10 (sim only).

ext (AS 65001) -- r1 (AS 65000) -- r2 (AS 65000) [-- r3 for the reflector case].
r1 learns 203.0.113.0/24 from ext with NEXT_HOP 10.0.1.1 (ext's address).
"""
from __future__ import annotations

from ipaddress import IPv4Address, IPv4Network

from engine.netstack import Network
from engine.netstack.protocols.bgp import BgpProcess
from engine.netstack.routing import Router

PFX = IPv4Network("203.0.113.0/24")
EXT_NH = "10.0.1.1"


def _link(net, a, an, aip, b, bn, bip):
    net.connect(f"{a.name}-{b.name}", net.add_iface(a, an, [aip]), net.add_iface(b, bn, [bip]))


def _lab(r2_route_to_ext: bool, nhs: bool = False, reflector: bool = False):
    net = Network(seed=71)
    ext, r1, r2 = (net.add_device(Router(n)) for n in ("ext", "r1", "r2"))
    _link(net, ext, "eth0", "10.0.1.1/30", r1, "eth0", "10.0.1.2/30")
    _link(net, r1, "eth1", "10.0.12.1/30", r2, "eth0", "10.0.12.2/30")
    net.add_iface(ext, "lo0", ["203.0.113.1/24"])
    pe = BgpProcess(ext, asn=65001, router_id="1.1.1.1", keepalive_interval=1.0, hold_time=9.0)
    pe.add_neighbor("10.0.1.2", 65000)
    pe.advertise_network(str(PFX))
    p1 = BgpProcess(r1, asn=65000, router_id="2.2.2.2", keepalive_interval=1.0, hold_time=9.0)
    p1.add_neighbor("10.0.1.1", 65001)
    p1.add_neighbor("10.0.12.2", 65000, next_hop_self=nhs, rr_client=reflector)
    p2 = BgpProcess(r2, asn=65000, router_id="3.3.3.3", keepalive_interval=1.0, hold_time=9.0)
    p2.add_neighbor("10.0.12.1", 65000)
    ext.add_static_route("10.0.12.0/30", "10.0.1.2")      # return path for pings from r2
    if r2_route_to_ext:
        r2.add_static_route("10.0.1.0/30", "10.0.12.1")   # the "IGP" route to the eBGP next hop
    return net, p2


def _nh(p: BgpProcess) -> str:
    return next(iter(p.peers.values())).rib_in[PFX].next_hop


def test_ebgp_next_hop_kept_toward_ibgp_by_default_5_1_3():
    net, p2 = _lab(r2_route_to_ext=True)
    net.run(until=20.0)
    assert _nh(p2) == EXT_NH
    route = next(r for r in net.devices["r2"].routes if r.prefix == PFX)
    assert route.source == "ibgp" and route.next_hop == IPv4Address(EXT_NH)
    # forwarding resolves the iBGP next hop recursively through the static route
    assert net.ping("r2", "203.0.113.1", count=2).received == 2


def test_next_hop_self_rewrites_toward_ibgp():
    net, p2 = _lab(r2_route_to_ext=False, nhs=True)
    net.run(until=20.0)
    assert _nh(p2) == "10.0.12.1"
    assert any(r.prefix == PFX for r in net.devices["r2"].routes)


def test_unresolvable_next_hop_is_excluded_9_1_2_1():
    """No route to 10.0.1.1 on r2: the path stays in Adj-RIB-In but is not
    installed; once a route appears the decision is re-run (next-hop tracking)."""
    net, p2 = _lab(r2_route_to_ext=False)
    net.run(until=20.0)
    assert _nh(p2) == EXT_NH
    assert PFX not in p2.best_paths()
    assert not any(r.prefix == PFX for r in net.devices["r2"].routes)
    net.devices["r2"].add_static_route("10.0.1.0/30", "10.0.12.1")
    net.run(until=30.0)
    assert any(r.prefix == PFX for r in net.devices["r2"].routes)


def test_reflector_never_changes_next_hop_rfc4456_10():
    """r2 is a reflector with clients r1 (toward ext) and r3; the reflected
    route reaches r3 with ext's NEXT_HOP even though r2 has next-hop-self
    toward r3 (it only applies to eBGP-learned routes)."""
    net = Network(seed=72)
    ext, r1, r2, r3 = (net.add_device(Router(n)) for n in ("ext", "r1", "r2", "r3"))
    _link(net, ext, "eth0", "10.0.1.1/30", r1, "eth0", "10.0.1.2/30")
    _link(net, r1, "eth1", "10.0.12.1/30", r2, "eth0", "10.0.12.2/30")
    _link(net, r2, "eth1", "10.0.23.1/30", r3, "eth0", "10.0.23.2/30")
    pe = BgpProcess(ext, asn=65001, router_id="1.1.1.1", keepalive_interval=1.0, hold_time=9.0)
    pe.add_neighbor("10.0.1.2", 65000)
    pe.advertise_network(str(PFX))
    p1 = BgpProcess(r1, asn=65000, router_id="2.2.2.2", keepalive_interval=1.0, hold_time=9.0)
    p1.add_neighbor("10.0.1.1", 65001)
    p1.add_neighbor("10.0.12.2", 65000)
    rr = BgpProcess(r2, asn=65000, router_id="3.3.3.3", keepalive_interval=1.0, hold_time=9.0)
    rr.add_neighbor("10.0.12.1", 65000, rr_client=True)
    rr.add_neighbor("10.0.23.2", 65000, rr_client=True, next_hop_self=True)
    p3 = BgpProcess(r3, asn=65000, router_id="4.4.4.4", keepalive_interval=1.0, hold_time=9.0)
    p3.add_neighbor("10.0.23.1", 65000)
    r2.add_static_route("10.0.1.0/30", "10.0.12.1")
    r3.add_static_route("10.0.1.0/30", "10.0.23.1")
    net.run(until=25.0)
    assert _nh(p3) == EXT_NH
    assert p3.peers[IPv4Address("10.0.23.1")].rib_in[PFX].originator == "2.2.2.2"
