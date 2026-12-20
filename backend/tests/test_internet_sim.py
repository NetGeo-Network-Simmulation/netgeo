"""Spike: one Router can stand in for "the internet" (ISP + public sites + public DNS) in the simulator.

Sites are loopback addresses of the ISP router, in the documentation blocks of RFC 5737. If these pass, a Cloud node
in mode ``internet`` needs no new engine code, only a builder in ``netlab.build_network``.
"""
from __future__ import annotations

from ipaddress import IPv4Address

import pytest

from engine.netstack import Network
from engine.netstack.device import Host
from engine.netstack.routing import Router
from engine.netstack.tcp import ESTABLISHED

SITES = {"example.com": "203.0.113.10", "web.example.net": "203.0.113.20"}
PUBLIC_DNS = "192.0.2.53"  # off the WAN subnet: reached through the router, not by ARP


def _internet() -> tuple[Network, Host, Router]:
    net = Network(seed=7)
    isp = net.add_device(Router("internet"))
    pc = net.add_device(Host("pc"))
    net.connect("wan", net.add_iface(pc, "eth0", ["198.51.100.2/24"]), net.add_iface(isp, "eth0", ["198.51.100.1/24"]))
    pc.default_gateway = IPv4Address("198.51.100.1")
    pc.dns_server = IPv4Address(PUBLIC_DNS)
    for n, (name, ip) in enumerate(SITES.items()):
        net.add_iface(isp, f"lo{n}", [f"{ip}/32"]).virtual = True
        isp.dns_zone[name] = IPv4Address(ip)
    net.add_iface(isp, "lo9", [f"{PUBLIC_DNS}/32"]).virtual = True
    isp.tcp_listen(80)
    return net, pc, isp


def test_every_site_and_the_public_dns_answer_ping():
    net, _, _ = _internet()
    for ip in (*SITES.values(), PUBLIC_DNS):
        report = net.ping("pc", ip, count=2)
        assert report.received == 2, ip


def test_public_dns_resolves_the_sites_and_says_nxdomain():
    net, pc, _ = _internet()
    net.start()
    got: dict = {}
    for name in (*SITES, "nowhere.invalid"):
        pc.resolve(net, name, callback=lambda ans, name=name: got.__setitem__(name, ans))
    net.run_for(5.0)
    assert got == {"example.com": IPv4Address("203.0.113.10"), "web.example.net": IPv4Address("203.0.113.20"),
                   "nowhere.invalid": None}


def test_tcp_to_a_site_completes_the_handshake_and_a_closed_port_is_refused():
    net, pc, _ = _internet()
    net.start()
    ok = pc.tcp_connect(net, IPv4Address("203.0.113.10"), 80)
    refused = pc.tcp_connect(net, IPv4Address("203.0.113.10"), 8080)
    net.run_for(5.0)
    assert ok.state == ESTABLISHED
    assert refused.state != ESTABLISHED and refused.close_reason == "rst"


def test_a_private_lab_reaches_the_internet_only_through_nat():
    net, _, isp = _internet()
    lab = net.add_device(Router("lab-gw"))
    host = net.add_device(Host("lab-pc"))
    net.connect("lan", net.add_iface(host, "eth0", ["192.168.1.10/24"]), net.add_iface(lab, "eth0", ["192.168.1.1/24"]))
    net.connect("up", net.add_iface(lab, "eth1", ["192.0.2.10/30"]), net.add_iface(isp, "eth1", ["192.0.2.9/30"]))
    host.default_gateway = IPv4Address("192.168.1.1")
    lab.add_static_route("0.0.0.0/0", "192.0.2.9")
    assert net.ping("lab-pc", "203.0.113.10", count=1).received == 0  # the ISP has no way back to 192.168.1.0/24
    lab.enable_nat(["eth0"], "eth1")
    assert net.ping("lab-pc", "203.0.113.10", count=1).received == 1


@pytest.mark.parametrize("ip", ["203.0.113.10", PUBLIC_DNS])
def test_ping_reports_a_round_trip_time(ip):
    net, _, _ = _internet()
    report = net.ping("pc", ip, count=1)
    assert report.received == 1 and report.rtts_ms and report.rtts_ms[0] > 0


def _cloud_lab(mode, internet=None):
    from app.models import Interface, Link, Node, Project, Topology
    from app.services.netlab import build_network

    def n(nid, kind, intent=None, ips=()):
        return Node(id=nid, project_id="p", name=nid, kind=kind, intent=intent or {},
                    interfaces=[Interface(id=f"{nid}-i", node_id=nid, name="eth0", ip=list(ips))])

    topo = Topology(
        project=Project(id="p", name="p"),
        nodes=[n("net", "cloud", {"uplink": {"mode": mode}, "internet": internet or {}}), n("pc", "host", ips=["198.51.100.2/30"])],
        links=[Link(id="l", project_id="p", a_iface="net-i", b_iface="pc-i")])
    net = build_network(topo)
    net.find_device("pc").default_gateway = IPv4Address("198.51.100.1")
    net.find_device("pc").dns_server = IPv4Address("192.0.2.53")
    return net


def test_a_cloud_in_internet_mode_is_the_isp():
    net = _cloud_lab("internet")
    assert net.ping("pc", "203.0.113.10", count=1).received == 1
    assert net.ping("pc", "192.0.2.53", count=1).received == 1
    pc, got = net.find_device("pc"), []
    pc.resolve(net, "example.com", callback=got.append)
    net.run_for(5.0)
    assert got == [IPv4Address("203.0.113.10")]


def test_a_cloud_in_any_other_mode_stays_a_plain_switch():
    net = _cloud_lab("nat")
    assert net.ping("pc", "203.0.113.10", count=1).received == 0


def test_a_lab_pc_gets_its_address_gateway_and_dns_from_the_isp():
    net = _cloud_lab("internet")
    pc = net.find_device("pc")
    pc.interfaces["eth0"].ips.clear()
    pc.default_gateway = pc.dns_server = None
    net.start()
    pc.dhcp_discover(net)
    net.run_for(3.0)
    assert [str(i) for i in pc.interfaces["eth0"].ips] == ["198.51.100.2/30"]
    assert pc.default_gateway == IPv4Address("198.51.100.1") and pc.dns_server == IPv4Address("192.0.2.53")
    assert net.ping("pc", "203.0.113.20", count=1).received == 1


def test_uplink_latency_adds_to_the_round_trip():
    base = _cloud_lab("internet").ping("pc", "203.0.113.10", count=2).rtts_ms[1]
    slow = _cloud_lab("internet", {"latency_ms": 40}).ping("pc", "203.0.113.10", count=2).rtts_ms[1]
    assert 75 < slow - base < 85  # 40 ms each way


def test_uplink_down_and_total_loss_cut_the_internet_and_junk_is_ignored():
    assert _cloud_lab("internet", {"down": True}).ping("pc", "203.0.113.10", count=1).received == 0
    assert _cloud_lab("internet", {"loss_pct": 100}).ping("pc", "203.0.113.10", count=2).received == 0
    assert _cloud_lab("internet", {"latency_ms": "abc", "loss_pct": None}).ping("pc", "203.0.113.10", count=1).received == 1


@pytest.mark.parametrize("sites", [{"typo.example": "203.0.113.999"}, {"x": None}, {"wan.example": "198.51.100.1"}, ["junk"], "junk"])
def test_a_bad_site_is_skipped_and_never_breaks_the_lab(sites):
    net = _cloud_lab("internet", {"sites": sites})
    assert net.ping("pc", "203.0.113.10", count=1).received == 1


def test_an_own_site_answers_by_name():
    net = _cloud_lab("internet", {"sites": {"Shop.Example": "203.0.113.30"}})
    got = []
    net.find_device("pc").resolve(net, "shop.example", callback=got.append)
    net.run_for(5.0)
    assert got == [IPv4Address("203.0.113.30")] and net.ping("pc", "203.0.113.30", count=1).received == 1


def test_the_addresses_everybody_pings_first_exist():
    net = _cloud_lab("internet")
    assert net.ping("pc", "8.8.8.8", count=1).received == 1 and net.ping("pc", "1.1.1.1", count=1).received == 1


def test_a_cloud_with_more_ports_than_the_pool_still_builds():
    from app.models import Interface, Node, Project, Topology
    from app.services.netlab import build_network

    ports = [Interface(id=f"i{k}", node_id="net", name=f"eth{k}") for k in range(70)]
    node = Node(id="net", project_id="p", name="net", kind="cloud", intent={"uplink": {"mode": "internet"}}, interfaces=ports)
    isp = build_network(Topology(project=Project(id="p", name="p"), nodes=[node])).find_device("net")
    assert str(isp.interfaces["eth63"].ips[0]) == "198.51.100.253/30" and not isp.interfaces["eth64"].ips


async def test_console_wizard_and_rebuild_with_an_internet_cloud(client):
    """The whole way a user goes: cable a router and a PC to the Cloud, let the wizard address them, NAT on the router."""
    from tests.test_rc24_l2l3 import _lab

    lab = await _lab(client)
    eth = lambda k: {"id": "", "node_id": "", "name": f"eth{k}", "type": "eth", "ip": []}
    await lab.node("inet", kind="cloud", intent={"uplink": {"mode": "internet"}}, interfaces=[eth(0), eth(1)])
    await lab.node("gw", "routers:cisco-c8235-e-g2-access")
    await lab.node("pc", kind="host", interfaces=[eth(0)])
    await lab.node("lan", kind="host", interfaces=[eth(0)])
    await lab.link("inet", "eth0", "gw", "TwoPointFiveGigE0/0/1")
    await lab.link("inet", "eth1", "pc", "eth0")
    await lab.link("gw", "TwoPointFiveGigE0/0/2", "lan", "eth0")
    assert (await client.post(f"/api/lab/{lab.pid}/auto-address", json={})).status_code == 200
    assert await lab.ping("pc", "8.8.8.8") == 3                       # on the Cloud itself: address and gateway from the wizard
    assert "198.51.100.2" in await lab.cli("gw", "show ip interface brief", ok=False)
    assert await lab.ping("lan", "8.8.8.8") == 0                      # private, no NAT: no way back
    await lab.cli("gw", "enable", "configure terminal", "ip route 0.0.0.0 0.0.0.0 198.51.100.1",
                  "access-list 1 permit any", "interface TwoPointFiveGigE0/0/1", "ip nat outside", "exit",
                  "interface TwoPointFiveGigE0/0/2", "ip nat inside", "exit",
                  "ip nat inside source list 1 interface TwoPointFiveGigE0/0/1 overload", "end")
    assert await lab.ping("lan", "8.8.8.8") == 3
    await lab.cli("inet", "show ip route", ok=False)                  # its console must not write the sites into the project
    node = (await client.get(f"/api/nodes/{lab.nodes['inet']['id']}")).json()
    assert "virtual_ifaces" not in node["intent"] and node["interfaces"][0]["ip"] == []
    await lab.restart()
    assert await lab.ping("lan", "8.8.8.8") == 3
