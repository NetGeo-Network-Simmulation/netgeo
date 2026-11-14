"""NAT-1/NAT-2/DNS64-1: binding timers and port pool per IETF BCPs.

RFC 6146 §4 (NAT64 UDP 5 min, TCP est 2h04, trans 4 min, ICMP 60 s),
RFC 4787 REQ-5, RFC 5382 REQ-5, RFC 5508 REQ-1 (NAT44), RFC 6052 §3.1.
"""
from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address

import pytest

from engine.netstack import Network
from engine.netstack.device import Host
from engine.netstack.frames import PROTO_UDP, Ipv4Packet, Ipv6Packet, UdpSegment
from engine.netstack.routing import (
    NAT_PORT_MIN,
    NAT_TCP_ESTABLISHED_TIMEOUT,
    NAT_TCP_TRANSITORY_TIMEOUT,
    NAT_UDP_TIMEOUT,
    NatBinding,
    Router,
    _nat64_embed,
    _nat_timeout,
    _tcp_established,
    nat64_wkp_allowed,
)
from engine.netstack.frames import TcpSegment


def test_timer_values_match_rfcs():
    assert NAT_UDP_TIMEOUT == 300.0 and NAT_UDP_TIMEOUT >= 120.0       # RFC 6146 §4 / RFC 4787 REQ-5
    assert NAT_TCP_ESTABLISHED_TIMEOUT == 2 * 3600 + 4 * 60            # RFC 5382 REQ-5
    assert NAT_TCP_TRANSITORY_TIMEOUT == 240.0
    assert _nat_timeout("icmp", False) == 60.0                         # RFC 5508 REQ-1
    assert _nat_timeout("tcp", True) == 7440.0 and _nat_timeout("tcp", False) == 240.0


def test_tcp_established_transitions():
    assert _tcp_established(TcpSegment(flags="SYN"), False, False) is False
    assert _tcp_established(TcpSegment(flags="SYN-ACK"), True, False) is True
    assert _tcp_established(TcpSegment(flags="FIN"), False, True) is False
    assert _tcp_established(TcpSegment(flags="RST"), True, True) is False


def _nat44() -> tuple[Network, Host, Router, Host]:
    net = Network(seed=6)
    pc = net.add_device(Host("pc"))
    gw = net.add_device(Router("gw"))
    server = net.add_device(Host("server"))
    net.connect("lan", net.add_iface(pc, "eth0", ["192.168.1.10/24"]),
                net.add_iface(gw, "eth0", ["192.168.1.1/24"]))
    net.connect("wan", net.add_iface(gw, "eth1", ["203.0.113.2/30"]),
                net.add_iface(server, "eth0", ["203.0.113.1/30"]))
    pc.default_gateway = IPv4Address("192.168.1.1")
    gw.enable_nat(inside=["eth0"], outside="eth1")
    return net, pc, gw, server


def _udp(pc, net, sport):
    pc.send_ip(net, Ipv4Packet(src=IPv4Address("192.168.1.10"), dst=IPv4Address("203.0.113.1"),
                               proto=PROTO_UDP, payload=UdpSegment(src_port=sport, dst_port=9, payload_len=4)))


def test_nat44_udp_binding_expires_after_idle_timeout_and_refreshes():
    net, pc, gw, _ = _nat44()
    net.start()
    _udp(pc, net, 5000)
    net.run_for(1.0)
    assert len(gw.nat_rows()) == 1
    net.run_for(NAT_UDP_TIMEOUT - 50)
    _udp(pc, net, 5000)                      # refresh restarts the idle clock
    net.run_for(NAT_UDP_TIMEOUT - 50)
    _udp(pc, net, 6000)                      # next outbound sweeps expired state
    net.run_for(1.0)
    assert [r["inside"] for r in gw.nat_rows()] == ["192.168.1.10:5000", "192.168.1.10:6000"]
    net.run_for(NAT_UDP_TIMEOUT + 1)
    _udp(pc, net, 7000)
    net.run_for(1.0)
    assert [r["inside"] for r in gw.nat_rows()] == ["192.168.1.10:7000"]


def test_nat44_port_allocation_wraps_in_valid_range_and_skips_used():
    _, _, gw, _ = _nat44()
    gw._nat_next_key = 65534
    keys = [gw._nat_alloc_key("udp") for _ in range(3)]
    assert keys == [65535, NAT_PORT_MIN, NAT_PORT_MIN + 1]
    assert all(NAT_PORT_MIN <= k <= 65535 for k in keys)
    gw._nat_bindings.append(NatBinding(IPv4Address("192.168.1.10"), 1, IPv4Address("203.0.113.2"),
                                       NAT_PORT_MIN + 2, "udp"))
    assert gw._nat_alloc_key("udp") == NAT_PORT_MIN + 3   # used key skipped
    assert gw._nat_alloc_key("tcp") == NAT_PORT_MIN + 4   # other proto not affected by the skip


def test_nat44_pool_exhaustion_returns_none():
    _, _, gw, _ = _nat44()
    gw._nat_bindings = [NatBinding(IPv4Address("192.168.1.10"), k, IPv4Address("203.0.113.2"), k, "udp")
                        for k in range(NAT_PORT_MIN, 65536)]
    assert gw._nat_alloc_key("udp") is None


def test_nat64_udp_binding_lives_5_minutes_not_60s():
    from tests.test_nat64 import _nat64_topology

    net, pc, gw, _ = _nat64_topology()
    net.start()
    pc.send_ip6(net, Ipv6Packet(src=IPv6Address("fd00:1::10"),
                                dst=_nat64_embed(IPv4Address("203.0.113.1")), proto=PROTO_UDP,
                                payload=UdpSegment(src_port=40000, dst_port=9999, payload_len=4)))
    net.run_for(2.0)
    net.run_for(200.0)
    assert len(gw.nat64_rows()) == 1          # old flat 60 s timer would have expired it
    net.run_for(NAT_UDP_TIMEOUT)
    assert gw.nat64_rows() == []


def test_wkp_rejects_non_global_v4_rfc6052():
    for a in ("10.1.2.3", "192.168.1.50", "172.16.0.1", "100.64.0.1", "127.0.0.1", "169.254.1.1"):
        assert not nat64_wkp_allowed(IPv4Address(a)), a
    for a in ("203.0.113.1", "192.0.2.33", "8.8.8.8"):
        assert nat64_wkp_allowed(IPv4Address(a)), a


def test_dns64_does_not_synthesize_wkp_for_private_a_record():
    _, _, gw, _ = _nat44()
    gw.enable_dns64()
    gw.dns_zone["priv.lab"] = IPv4Address("10.0.0.5")
    gw.dns_zone["pub.lab"] = IPv4Address("203.0.113.9")
    assert gw._dns_answer("priv.lab", "AAAA") == (None, "noerror")   # NODATA
    assert gw._dns_answer("pub.lab", "AAAA")[0] == "64:ff9b::cb00:7109"
