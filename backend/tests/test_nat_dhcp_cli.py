"""RC22 F-05: NAT (PAT) and DHCP typed at the vendor consoles drive the engine's existing NAT44 / DHCP server."""
from __future__ import annotations

from ipaddress import ip_address

from app.models import Interface, Link, Node, Project, Topology
from app.services.netlab import build_network
from engine.netstack.cli import CliSession


def _node(i, name, kind, nos, ifaces, **kw):
    return Node(id=f"n{i}", project_id="p", name=name, kind=kind, nos=nos, **kw,
                interfaces=[Interface(id=f"n{i}-{p}", node_id=f"n{i}", name=p, ip=ip) for p, ip in ifaces])


def _lab(nos, lan, wan):
    """host -- gw(lan, wan) -- isp"""
    nodes = [
        _node(0, "pc", "host", "forgeos", [("eth0", [])]),
        _node(1, "gw", "router", nos, [(lan, ["192.168.88.1/24"]), (wan, ["203.0.113.2/30"])]),
        _node(2, "isp", "router", "forgeos", [("eth0", ["203.0.113.1/30"])]),
    ]
    link = lambda i, a, b: Link(id=f"l{i}", project_id="p", a_iface=a, b_iface=b)
    links = [link(0, "n0-eth0", f"n1-{lan}"), link(1, f"n1-{wan}", "n2-eth0")]
    return build_network(Topology(project=Project(id="p", name="p"), nodes=nodes, links=links))


def _run(s, *lines):
    for line in lines:
        out = s.execute(line)
        assert not out.startswith(("%", "bad", "expected", "syntax")), (line, out)


def _check(net):
    gw, pc = net.find_device("gw"), net.find_device("pc")
    assert gw.nat_outside and gw.nat_inside
    net.start()
    pc.dhcp_discover(net)
    net.run_for(10)
    lease = pc.interfaces["eth0"].ips
    assert lease and str(lease[0].ip).startswith("192.168.88.") and int(lease[0].ip.packed[-1]) >= 100, lease
    ident = pc.ping(net, ip_address("203.0.113.1"), count=2, interval=0.5)
    net.run_for(10)
    assert net.pings[ident].received == 2, net.pings[ident]
    assert gw.nat_rows(), "the ping must have been translated"


def test_routeros_masquerade_and_dhcp_server():
    net = _lab("routeros", "ether1", "ether2")
    s = CliSession(net, net.find_device("gw"))
    _run(s, "/ip firewall nat add chain=srcnat action=masquerade out-interface=ether2",
         "/ip pool add name=lan ranges=192.168.88.100-192.168.88.200",
         "/ip dhcp-server add name=d1 interface=ether1 address-pool=lan",
         "/ip dhcp-server network add address=192.168.88.0/24 gateway=192.168.88.1")
    assert "masquerade" in s.execute("/ip firewall nat print")
    _check(net)


def test_ios_pat_overload_and_dhcp_pool():
    net = _lab("ios", "Gi0/0", "Gi0/1")
    s = CliSession(net, net.find_device("gw"))
    _run(s, "enable", "conf t", "interface Gi0/0", "ip nat inside", "exit", "interface Gi0/1", "ip nat outside", "exit",
         "access-list 1 permit 192.168.88.0 0.0.0.255", "ip nat inside source list 1 interface Gi0/1 overload",
         "ip dhcp excluded-address 192.168.88.1 192.168.88.99", "ip dhcp pool LAN",
         "network 192.168.88.0 255.255.255.0", "default-router 192.168.88.1", "dns-server 8.8.8.8", "end")
    _check(net)


def test_console_nat_and_dhcp_survive_a_lab_rebuild():
    from app.services import cliwriteback

    net = _lab("routeros", "ether1", "ether2")
    gw = net.find_device("gw")
    s = CliSession(net, gw)
    _run(s, "/ip firewall nat add chain=srcnat action=masquerade out-interface=ether2",
         "/ip pool add name=lan ranges=192.168.88.100-192.168.88.200",
         "/ip dhcp-server add name=d1 interface=ether1 address-pool=lan")
    topo = Topology(project=Project(id="p", name="p"), nodes=[
        _node(1, "gw", "router", "routeros", [("ether1", ["192.168.88.1/24"]), ("ether2", ["203.0.113.2/30"])])])
    patch = cliwriteback.node_patch(topo.nodes[0], gw, s)
    assert patch["intent"]["nat"] == {"inside": ["ether1"], "outside": "ether2"}
    topo.nodes[0] = topo.nodes[0].model_copy(update={"intent": patch["intent"]})
    again = build_network(topo).find_device("gw")
    assert again.nat_outside == "ether2" and again.dhcp_pools[0].range_start == 100
