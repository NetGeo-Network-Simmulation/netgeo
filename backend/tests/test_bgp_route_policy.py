"""BGP route policy (sim only): prefix-list ge/le, route-map match/set, RFC 8212.

Standards: RFC 4271 §9.1 (policy feeds the Decision Process: local-pref (a),
AS-path length (b), MED (d)), §5.1.5 (LOCAL_PREF never sent to eBGP), RFC 1997
communities (NO_EXPORT / NO_ADVERTISE), RFC 8092 large communities, RFC 8212 §2
(eBGP default-deny without policy, vendor default per NOS).

Topology: hub (AS 65000) dual-homed to up1 (65001) and up2 (65002), both
originating PFX; every path attribute ties unless a policy changes it, and the
final tie-break is router-id (up1 1.1.1.1 wins by default).
"""
from __future__ import annotations

from ipaddress import IPv4Address, IPv4Network

import pytest

from engine.netstack import Network
from engine.netstack.protocols.bgp import (
    BgpProcess,
    PrefixRule,
    RouteMap,
    RouteMapEntry,
    check_community,
)
from engine.netstack.routing import Router

PFX = "203.0.113.0/24"
UP1, UP2 = IPv4Address("10.0.1.1"), IPv4Address("10.0.2.1")


def _link(net, a, an, aip, b, bn, bip):
    net.connect(f"{a.name}-{b.name}", net.add_iface(a, an, [aip]), net.add_iface(b, bn, [bip]))


def _lab(hub_kw=None, up1_kw=None, up2_kw=None, up1_comms=(), extra_pfx=(), hub_nos="forgeos", hub_proc_kw=None):
    net = Network(seed=81)
    hub = net.add_device(Router("hub", nos=hub_nos))
    up1, up2 = net.add_device(Router("up1")), net.add_device(Router("up2"))
    _link(net, hub, "eth0", "10.0.1.2/30", up1, "eth0", "10.0.1.1/30")
    _link(net, hub, "eth1", "10.0.2.2/30", up2, "eth0", "10.0.2.1/30")
    ph = BgpProcess(hub, asn=65000, router_id="9.9.9.9", keepalive_interval=1.0, **(hub_proc_kw or {}))
    ph.add_neighbor(str(UP1), 65001, **(hub_kw or {}).get("up1", {}))
    ph.add_neighbor(str(UP2), 65002, **(hub_kw or {}).get("up2", {}))
    p1 = BgpProcess(up1, asn=65001, router_id="1.1.1.1", keepalive_interval=1.0)
    p1.add_neighbor("10.0.1.2", 65000, **(up1_kw or {}))
    p1.advertise_network(PFX, communities=up1_comms)
    for x in extra_pfx:
        p1.advertise_network(x)
    p2 = BgpProcess(up2, asn=65002, router_id="2.2.2.2", keepalive_interval=1.0)
    p2.add_neighbor("10.0.2.2", 65000, **(up2_kw or {}))
    p2.advertise_network(PFX)
    net.run(until=20.0)
    return net, ph


def _best(ph: BgpProcess, pfx: str = PFX):
    return ph.best_paths().get(IPv4Network(pfx))


def test_default_tie_breaks_on_router_id():
    _net, ph = _lab()
    assert _best(ph)[1] == UP1


def test_route_map_in_set_local_pref_wins_9_1_2_2_a():
    rm = RouteMap((RouteMapEntry(set_local_pref=200),))
    _net, ph = _lab(hub_kw={"up2": {"route_map_in": rm}})
    attrs, peer = _best(ph)
    assert peer == UP2 and attrs.local_pref == 200


def test_route_map_out_as_path_prepend_loses_9_1_2_2_b():
    rm = RouteMap((RouteMapEntry(set_as_path_prepend=(65001, 65001)),))
    _net, ph = _lab(up1_kw={"route_map_out": rm})
    assert _best(ph)[1] == UP2
    up1_path = ph.peers[UP1].rib_in[IPv4Network(PFX)].as_path
    assert up1_path == (65001, 65001, 65001)


def test_match_community_then_set_local_pref_rfc1997():
    rm = RouteMap((
        RouteMapEntry(match_community=("65001:300",), set_local_pref=50),
        RouteMapEntry(seq=20),                               # permit everything else
    ))
    _net, ph = _lab(hub_kw={"up1": {"route_map_in": rm}}, up1_comms=("65001:300",))
    _attrs, peer = _best(ph)
    assert peer == UP2
    assert ph.peers[UP1].rib_in[IPv4Network(PFX)].local_pref == 50


def test_match_as_path_regex_deny():
    rm = RouteMap((RouteMapEntry(action="deny", match_as_path="_65002$"), RouteMapEntry(seq=20)))
    _net, ph = _lab(hub_kw={"up2": {"route_map_in": rm}, "up1": {"route_map_in": rm}})
    assert IPv4Network(PFX) not in ph.peers[UP2].rib_in
    assert IPv4Network(PFX) in ph.peers[UP1].rib_in


def test_route_map_implicit_deny_and_prefix_list_ge_le():
    """match prefix-list 198.51.0.0/16 ge 24 le 24: only the /24 passes, then
    the route map's implicit deny drops everything else (PFX included)."""
    pl = (PrefixRule("permit", IPv4Network("198.51.0.0/16"), ge=24, le=24),)
    rm = RouteMap((RouteMapEntry(match_prefix_list=pl),))
    _net, ph = _lab(hub_kw={"up1": {"route_map_in": rm}}, extra_pfx=("198.51.100.0/24", "198.51.0.0/16"))
    assert set(ph.peers[UP1].rib_in) == {IPv4Network("198.51.100.0/24")}


def test_set_med_and_community_replace_vs_additive():
    rm_add = RouteMap((RouteMapEntry(set_community=("65001:1",), community_additive=True, set_med=7),))
    _net, ph = _lab(up1_kw={"route_map_out": rm_add}, up1_comms=("65001:9",))
    a = ph.peers[UP1].rib_in[IPv4Network(PFX)]
    assert a.communities == ("65001:9", "65001:1") and a.med == 7
    rm_rep = RouteMap((RouteMapEntry(set_community=("65001:1:2",)),))   # RFC 8092 large community
    _net, ph = _lab(up1_kw={"route_map_out": rm_rep}, up1_comms=("65001:9",))
    assert ph.peers[UP1].rib_in[IPv4Network(PFX)].communities == ("65001:1:2",)


def test_local_pref_set_outbound_is_not_sent_to_ebgp_5_1_5():
    rm = RouteMap((RouteMapEntry(set_local_pref=500),))
    _net, ph = _lab(up1_kw={"route_map_out": rm})
    assert ph.peers[UP1].rib_in[IPv4Network(PFX)].local_pref == 100


def test_no_advertise_is_never_advertised_rfc1997():
    rm = RouteMap((RouteMapEntry(set_community=("no-advertise",)),))
    net, ph = _lab(hub_kw={"up1": {"route_map_in": rm}})
    # hub keeps it but does not pass it to up2
    up2 = next(p for p in net.devices["up2"].processes if p.proto == "bgp")
    assert IPv4Network(PFX) in ph.peers[UP1].rib_in
    assert all(a.as_path != (65000, 65001) for a in up2.peers[IPv4Address("10.0.2.2")].rib_in.values())


def test_rfc8212_default_deny_without_policy():
    _net, ph = _lab(hub_proc_kw={"ebgp_requires_policy": True})
    assert not ph.peers[UP1].rib_in and not ph.peers[UP2].rib_in
    pl = (PrefixRule("permit", IPv4Network("0.0.0.0/0"), le=32),)
    _net, ph = _lab(hub_proc_kw={"ebgp_requires_policy": True}, hub_kw={"up2": {"prefix_list_in": pl}})
    assert not ph.peers[UP1].rib_in and IPv4Network(PFX) in ph.peers[UP2].rib_in


def test_rfc8212_is_opt_in_matching_rendered_vendor_defaults():
    """IOS-XR's deny is modelled by its console dialect; frr.j2 renders
    ``no bgp ebgp-requires-policy``; the others accept by default."""
    for nos in ("ios", "iosxr", "eos", "junos", "nxos", "frr", "forgeos"):
        assert not BgpProcess(Router(nos, nos=nos), asn=1).ebgp_requires_policy


def test_route_map_parse_from_intent_and_validation():
    rm = RouteMap.parse([
        {"seq": 10, "action": "permit", "match": {"prefix_list": "PL", "community": ["65000:1"]},
         "set": {"local_pref": 150, "as_path_prepend": [65000]}},
    ], {"PL": [{"action": "permit", "prefix": "10.0.0.0/8", "le": 24}]})
    e = rm.entries[0]
    assert e.set_local_pref == 150 and e.match_prefix_list[0].le == 24
    with pytest.raises(ValueError):
        check_community("70000:1")
    with pytest.raises(ValueError):
        RouteMap.parse([{"action": "maybe"}])
