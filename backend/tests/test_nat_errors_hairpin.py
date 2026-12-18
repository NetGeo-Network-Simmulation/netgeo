"""NAT-3: ICMP errors about translated packets reach the inside host (RFC 5508), a port-forwarded
server answers from its published port (RFC 4787 REQ-1) and inside hosts reach each other through
the outside address (hairpinning, RFC 4787 REQ-9 / RFC 5382 REQ-8)."""
from __future__ import annotations

from ipaddress import IPv4Address

from engine.netstack import Network
from engine.netstack.device import Host
from engine.netstack.frames import PROTO_TCP, Ipv4Packet, TcpSegment
from engine.netstack.routing import Router


def _lab() -> tuple[Network, Host, Host, Router, Router, Host]:
    """pc, pc2 (lan, behind NAT gw) -- gw -- r2 -- server; gw forwards outside tcp/8080 -> pc2:80."""
    net = Network(seed=7)
    pc, pc2 = net.add_device(Host("pc")), net.add_device(Host("pc2"))
    gw, r2, server = net.add_device(Router("gw")), net.add_device(Router("r2")), net.add_device(Host("server"))
    sw_ifaces = [net.add_iface(gw, "eth0", ["192.168.1.1/24"])]
    net.connect("lan", net.add_iface(pc, "eth0", ["192.168.1.10/24"]), sw_ifaces[0])
    net.connect("lan2", net.add_iface(pc2, "eth0", ["192.168.2.20/24"]), net.add_iface(gw, "eth2", ["192.168.2.1/24"]))
    net.connect("wan", net.add_iface(gw, "eth1", ["203.0.113.2/30"]), net.add_iface(r2, "eth0", ["203.0.113.1/30"]))
    net.connect("far", net.add_iface(r2, "eth1", ["198.51.100.1/24"]), net.add_iface(server, "eth0", ["198.51.100.10/24"]))
    pc.default_gateway = IPv4Address("192.168.1.1")
    pc2.default_gateway = IPv4Address("192.168.2.1")
    server.default_gateway = IPv4Address("198.51.100.1")
    gw.add_static_route("0.0.0.0/0", "203.0.113.1")
    gw.enable_nat(inside=["eth0", "eth2"], outside="eth1", port_forwards=[("tcp", 8080, "192.168.2.20", 80)])
    net.start()
    net.run_for(1.0)
    return net, pc, pc2, gw, r2, server


def _seen(net, link, **want) -> list:
    out = []
    for r in net.capture.records(link_id=link, limit=1000):
        ip, tcp = r.layers.get("ipv4", {}), r.layers.get("tcp", {})
        if all(str({**ip, **tcp}.get(k)) == str(v) for k, v in want.items()):
            out.append(r)
    return out


def test_traceroute_through_nat_sees_hops_beyond_it():
    net, *_ = _lab()
    hops = [h["address"] for h in net.traceroute("pc", "198.51.100.10").as_dict()["hops"]]
    # Without RFC 5508 translation r2's time-exceeded died at gw and the trace stopped after hop 1.
    assert hops[:2] == ["192.168.1.1", "203.0.113.1"]
    assert hops[-1] == "198.51.100.10"


def test_forwarded_server_answers_from_the_published_port():
    net, _pc, _pc2, _gw, _r2, server = _lab()
    server.send_ip(net, Ipv4Packet(src=IPv4Address("198.51.100.10"), dst=IPv4Address("203.0.113.2"),
                                   proto=PROTO_TCP, payload=TcpSegment(src_port=51000, dst_port=8080, flags="SYN")))
    net.run_for(2.0)
    assert _seen(net, "lan2", dst="192.168.2.20", dst_port=80)
    # pc2's SYN-ACK (or RST) back to the client leaves gw from 203.0.113.2:8080, the port the client used.
    back = _seen(net, "wan", src="203.0.113.2", dst="198.51.100.10", dst_port=51000)
    assert back and all(str(r.layers["tcp"]["src_port"]) == "8080" for r in back)


def test_hairpin_inside_to_inside_through_the_outside_address():
    net, pc, *_ = _lab()
    pc.send_ip(net, Ipv4Packet(src=IPv4Address("192.168.1.10"), dst=IPv4Address("203.0.113.2"),
                               proto=PROTO_TCP, payload=TcpSegment(src_port=40000, dst_port=8080, flags="SYN")))
    net.run_for(2.0)
    hit = _seen(net, "lan2", dst="192.168.2.20", dst_port=80)
    assert hit, "hairpinned SYN never reached pc2"
    # The peer sees the sender's public mapping, never its private address, so its answer hairpins too.
    assert all(r.layers["ipv4"]["src"] == "203.0.113.2" for r in hit)
    assert _seen(net, "lan", dst="192.168.1.10", dst_port=40000, src="203.0.113.2")
