"""OSPFv2 Hello parameter checks, RFC 2328 §10.5 (sim only).

A received Hello is dropped (no neighbor, no adjacency) when HelloInterval or
RouterDeadInterval differ from the receiving interface's, and — on broadcast
and NBMA networks only — when the Network Mask differs. Point-to-point links
skip the mask check.
"""
from __future__ import annotations

from engine.netstack import Network
from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.routing import Router
from engine.netstack.switching import Switch


def _pair(ip_a="10.0.0.1/30", ip_b="10.0.0.2/30", lan=False, a_kw=None, b_kw=None):
    net = Network(seed=101)
    a, b = net.add_device(Router("a")), net.add_device(Router("b"))
    if lan:
        sw = net.add_device(Switch("sw", stp_enabled=False))
        net.connect("la", net.add_iface(a, "eth0", [ip_a]), net.add_iface(sw, "p1"))
        net.connect("lb", net.add_iface(b, "eth0", [ip_b]), net.add_iface(sw, "p2"))
    else:
        net.connect("l", net.add_iface(a, "eth0", [ip_a]), net.add_iface(b, "eth0", [ip_b]))
    pa = OspfProcess(a, router_id="1.1.1.1", areas={"eth0": 0}, **{"hello_interval": 1.0, **(a_kw or {})})
    OspfProcess(b, router_id="2.2.2.2", areas={"eth0": 0}, **{"hello_interval": 1.0, **(b_kw or {})})
    net.run(until=20.0)
    return net, pa


def test_matching_parameters_form_full_adjacency():
    _net, pa = _pair()
    assert [n.state for n in pa.neighbors.values()] == ["full"]


def test_hello_interval_mismatch_blocks_adjacency():
    net, pa = _pair(b_kw={"hello_interval": 2.0, "dead_interval": 4.0})
    assert not pa.neighbors
    assert net.drops.get("ospf_hello_mismatch", 0) > 0


def test_dead_interval_mismatch_blocks_adjacency():
    net, pa = _pair(b_kw={"dead_interval": 8.0})
    assert not pa.neighbors
    assert net.drops.get("ospf_hello_mismatch", 0) > 0


def test_mask_mismatch_blocks_on_broadcast():
    net, pa = _pair("10.0.0.1/24", "10.0.0.2/25", lan=True)
    assert not pa.neighbors
    assert net.drops.get("ospf_hello_mismatch", 0) > 0


def test_mask_mismatch_ignored_on_point_to_point():
    _net, pa = _pair("10.0.0.1/24", "10.0.0.2/25")
    assert [n.state for n in pa.neighbors.values()] == ["full"]


def test_stopped_process_leaves_no_routes_even_with_an_spf_queued():
    """RC6 N02: stopping/replacing the process (CLI removed or reconfigured) must drop the OSPF routes it learned."""
    net = Network(seed=102)
    a, b = net.add_device(Router("a")), net.add_device(Router("b"))
    net.connect("l", net.add_iface(a, "eth0", ["10.0.0.1/30"]), net.add_iface(b, "eth0", ["10.0.0.2/30"]))
    net.add_iface(b, "eth1", ["192.168.9.1/24"])
    pa = OspfProcess(a, router_id="1.1.1.1", areas={"eth0": 0}, hello_interval=1.0)
    OspfProcess(b, router_id="2.2.2.2", areas={"eth0": 0, "eth1": 0}, hello_interval=1.0)
    net.run(until=10.0)
    assert any(r.source == "ospf" for r in a.routes)
    pa._schedule_spf(net)
    pa.stop()
    net.run(until=20.0)
    assert not any(r.source == "ospf" for r in a.routes)


def test_no_neighbor_on_an_interface_outside_the_ospf_networks():
    """RC6 N08: Hellos arriving on an interface OSPF is not enabled on are ignored."""
    net = Network(seed=103)
    a, b = net.add_device(Router("a")), net.add_device(Router("b"))
    net.connect("l", net.add_iface(a, "eth0", ["10.0.0.1/30"]), net.add_iface(b, "eth0", ["10.0.0.2/30"]))
    pa = OspfProcess(a, router_id="1.1.1.1", ifaces=[], areas={}, hello_interval=1.0)
    OspfProcess(b, router_id="2.2.2.2", areas={"eth0": 0}, hello_interval=1.0)
    net.run(until=10.0)
    assert not pa.neighbors
