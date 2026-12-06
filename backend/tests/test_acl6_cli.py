"""IPv6 ACLs from the console, per dialect (RFC 8200 §3 Next Header; RFC 4443 §2.1 /
RFC 4861 §4 ICMPv6 types).

The IPv6 ACL lives in ``Router.acl6_in``/``acl6_out``: it filters IPv6 only, never IPv4.
Dialect defaults differ on purpose (see ``engine/netstack/cli/acl6.py``): IOS-XE adds
the implicit ``permit icmp any any nd-na`` / ``nd-ns`` before its implicit deny, EOS
and JunOS do not.
"""
from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address, IPv6Network

from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.cli.acl6 import junos_term, parse_ace
from engine.netstack.device import Host
from engine.netstack.frames import (
    PROTO_TCP,
    PROTO_UDP,
    Ipv6Packet,
    TcpSegment,
    UdpSegment,
)
from engine.netstack.routing import AclRule, Router

A, B = "2001:db8:a::10", "2001:db8:b::10"


def _lab(nos: str, ifname: str, if_b: str = "x2"):
    """a -- r(nos) -- b, dual-stack; ``ifname`` faces a, ``if_b`` faces b."""
    net = Network(seed=61)
    a, b = net.add_device(Host("a")), net.add_device(Host("b"))
    r = net.add_device(Router("r", nos=nos))
    net.connect("la", net.add_iface(a, "eth0", ["10.0.1.10/24", f"{A}/64"]),
                net.add_iface(r, ifname, ["10.0.1.1/24", "2001:db8:a::1/64"]))
    net.connect("lb", net.add_iface(b, "eth0", ["10.0.2.10/24", f"{B}/64"]),
                net.add_iface(r, if_b, ["10.0.2.1/24", "2001:db8:b::1/64"]))
    a.default_gateway, b.default_gateway = IPv4Address("10.0.1.1"), IPv4Address("10.0.2.1")
    a.default_gateway6, b.default_gateway6 = IPv6Address("2001:db8:a::1"), IPv6Address("2001:db8:b::1")
    return net, a, r


def _cli(net, r, *cmds: str) -> CliSession:
    s = CliSession(net, r)
    for c in cmds:
        out = s.execute(c)
        assert "%" not in out and "error" not in out.lower(), (c, out)
    return s


def _pkt(proto: int, payload) -> Ipv6Packet:
    return Ipv6Packet(src=IPv6Address(A), dst=IPv6Address(B), proto=proto, payload=payload)


# ----- engine ------------------------------------------------------------------
def test_rule_matches_src_port_and_next_header_number():
    tcp = _pkt(PROTO_TCP, TcpSegment(src_port=1234, dst_port=22))
    udp = _pkt(PROTO_UDP, UdpSegment(src_port=1234, dst_port=22))
    assert AclRule("deny", "6", src6=IPv6Network("::/0"), dst_port=22).matches(tcp)
    assert not AclRule("deny", "6", src6=IPv6Network("::/0"), dst_port=22).matches(udp)
    assert AclRule("deny", "tcp", src6=IPv6Network("::/0"), src_port=1234).matches(tcp)
    assert not AclRule("deny", "tcp", src6=IPv6Network("::/0"), src_port=999).matches(tcp)


def test_parse_ace_shapes():
    r = parse_ace(["10", "permit", "tcp", "2001:db8::/32", "eq", "1234", "host", "2001:db8:b::10", "eq", "ssh"])
    assert (r.action, r.proto, r.src6, r.src_port, r.dst6, r.dst_port) == (
        "permit", "tcp", IPv6Network("2001:db8::/32"), 1234, IPv6Network(f"{B}/128"), 22)
    r = parse_ace(["deny", "icmp", "any", "any", "nd-ns"])
    assert (r.proto, r.icmp_type, r.src6) == ("icmpv6", 135, IPv6Network("::/0"))
    assert parse_ace(["permit", "tcp", "any", "any", "range", "1", "100"]) is None   # operator not modelled
    assert parse_ace(["remark", "hi"]) is None


def test_junos_term_expands_multi_valued_from():
    rules = junos_term({"source-address": ["2001:db8:1::/48", "2001:db8:2::/48"],
                        "next-header": ["tcp", "udp"], "destination-port": ["53"]}, "deny")
    assert len(rules) == 4 and {r.proto for r in rules} == {"tcp", "udp"}
    assert junos_term({"flow-label": ["5"]}, "deny") == []


# ----- IOS-XE ------------------------------------------------------------------
def test_iosxe_traffic_filter_denies_v6_echo_and_leaves_ipv4_alone():
    net, _a, r = _lab("ios", "GigabitEthernet0/0/0")
    _cli(net, r, "enable", "conf t", "ipv6 access-list NOPING",
         "deny icmp 2001:db8:a::/64 any echo-request", "permit ipv6 any any", "exit",
         "interface GigabitEthernet0/0/0", "ipv6 traffic-filter NOPING in", "end")
    assert net.ping("a", B, count=2).received == 0
    assert net.stats()["drops"].get("acl_deny_in", 0) >= 1
    assert net.ping("a", "10.0.2.10", count=2).received == 2   # IPv4 is not filtered


def test_iosxe_implicit_nd_permit_keeps_neighbor_discovery():
    """Only an SSH permit: echo hits the implicit deny, but ND NS/NA pass the
    implicit ``permit icmp any any nd-ns|nd-na`` so resolution still completes."""
    net, a, r = _lab("ios", "GigabitEthernet0/0/0")
    _cli(net, r, "enable", "conf t", "ipv6 access-list SSHONLY", "permit tcp any any eq 22", "exit",
         "interface GigabitEthernet0/0/0", "ipv6 traffic-filter SSHONLY in", "end")
    assert net.ping("a", "2001:db8:a::1", count=1).received == 0
    assert IPv6Address("2001:db8:a::1") in a.nd_cache


def test_iosxe_no_traffic_filter_removes_the_filter():
    net, _a, r = _lab("ios", "GigabitEthernet0/0/0")
    s = _cli(net, r, "enable", "conf t", "ipv6 access-list NOPING", "deny ipv6 any any", "exit",
             "interface GigabitEthernet0/0/0", "ipv6 traffic-filter NOPING in")
    assert r.acl6_in
    s.execute("no ipv6 traffic-filter NOPING in")
    assert not r.acl6_in
    assert net.ping("a", B, count=1).received == 1


def test_iosxe_show_access_lists_lists_ipv6():
    net, _a, r = _lab("ios", "GigabitEthernet0/0/0")
    s = _cli(net, r, "enable", "conf t", "ipv6 access-list V6", "permit tcp any any eq 22", "end")
    assert "IPv6 access list V6\n    permit tcp any any eq 22 sequence 10" in s.execute("show access-lists")


# ----- EOS ---------------------------------------------------------------------
def test_eos_access_group_out_and_no_implicit_nd():
    net, a, r = _lab("eos", "Ethernet1", "Ethernet2")
    _cli(net, r, "enable", "conf t", "ipv6 access-list NOB", "deny ipv6 any 2001:db8:b::/64",
         "permit ipv6 any any", "exit", "interface Ethernet2", "ipv6 access-group NOB out", "end")
    assert list(r.acl6_out) == ["Ethernet2"]
    assert net.ping("a", B, count=1).received == 0
    assert net.ping("a", "10.0.2.10", count=1).received == 1

    net, a, r = _lab("eos", "Ethernet1")
    _cli(net, r, "enable", "conf t", "ipv6 access-list SSHONLY", "permit tcp any any eq 22", "exit",
         "interface Ethernet1", "ipv6 access-group SSHONLY in", "end")
    net.ping("a", "2001:db8:a::1", count=1)
    assert IPv6Address("2001:db8:a::1") not in a.nd_cache   # no implicit ND permit on EOS


# ----- JunOS -------------------------------------------------------------------
def test_junos_inet6_filter_applies_on_commit_only():
    net, a, r = _lab("junos", "ge-0/0/0")
    s = _cli(net, r, "configure",
             "set firewall family inet6 filter F6 term nd from next-header icmp6",
             "set firewall family inet6 filter F6 term nd from icmp-type neighbor-solicit",
             "set firewall family inet6 filter F6 term nd from icmp-type neighbor-advertisement",
             "set firewall family inet6 filter F6 term nd then accept",
             "set firewall family inet6 filter F6 term noping from source-address 2001:db8:a::/64",
             "set firewall family inet6 filter F6 term noping from next-header icmp6",
             "set firewall family inet6 filter F6 term noping then discard",
             "set firewall family inet6 filter F6 term rest then accept",
             "set interfaces ge-0/0/0 unit 0 family inet6 filter input F6")
    assert not r.acl6_in                      # candidate only
    assert "commit complete" in s.execute("commit")
    assert len(r.acl6_in["ge-0/0/0"]) == 5    # 2 ND types + noping + rest + the implicit end-of-filter discard (N-66)
    assert net.ping("a", B, count=1).received == 0
    assert IPv6Address("2001:db8:a::1") in a.nd_cache
    assert net.ping("a", "10.0.2.10", count=1).received == 1
    s.execute("delete interfaces ge-0/0/0 unit 0 family inet6 filter")
    s.execute("commit")
    assert not r.acl6_in
    assert net.ping("a", B, count=1).received == 1
