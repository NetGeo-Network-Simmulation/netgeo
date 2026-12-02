"""RC22 F-02: VLAN + SVI on a multilayer switch (C9300, IOS-XE) with an access switch and two hosts."""
from __future__ import annotations

from app.models import Interface, Link, Node, Project, Topology
from app.services.netlab import build_network
from engine.netstack.cli import CliSession
from engine.netstack.l3switch import L3Switch
from engine.netstack.switching import Switch


def _node(i, name, kind, nos, ifaces, **kw):
    return Node(
        id=f"n{i}", project_id="p", name=name, kind=kind, nos=nos,
        interfaces=[Interface(id=f"n{i}-{p}", node_id=f"n{i}", name=p, ip=ip) for p, ip in ifaces], **kw,
    )


def _lab(access_vlan_on_eos=True):
    vl = {"eth1": {"mode": "access", "vlan": 10}, "eth2": {"mode": "access", "vlan": 10}, "eth0": {"mode": "trunk"}}
    nodes = [
        _node(0, "sw-core", "switch", "ios", [("Gi1/0/1", []), ("Gi1/0/2", [])], device_type_id="switches:cisco-c9300-48p-access"),
        _node(1, "acc", "switch", "eos", [("eth0", []), ("eth1", []), ("eth2", [])], intent={"vlans": vl if access_vlan_on_eos else {}}),
        _node(2, "h1", "host", "forgeos", [("eth0", ["192.168.10.11/24"])], intent={"gateway": "192.168.10.1"}),
        _node(3, "h2", "host", "forgeos", [("eth0", ["192.168.10.12/24"])], intent={"gateway": "192.168.10.1"}),
    ]
    link = lambda i, a, b: Link(id=f"l{i}", project_id="p", a_iface=a, b_iface=b)
    links = [link(0, "n0-Gi1/0/2", "n1-eth0"), link(1, "n1-eth1", "n2-eth0"), link(2, "n1-eth2", "n3-eth0")]
    return build_network(Topology(project=Project(id="p", name="p"), nodes=nodes, links=links))


def _ping(net, src, dst):
    net.start()
    h = net.find_device(src)
    ident = h.ping(net, __import__("ipaddress").ip_address(dst), count=2, interval=0.5)
    net.run_for(10)
    return net.pings[ident]


def test_svi_up_vlan_membership_and_golden_pings():
    net = _lab()
    core = net.find_device("sw-core")
    assert isinstance(core, L3Switch) and isinstance(net.find_device("acc"), Switch)
    s = CliSession(net, core)
    for line in ("enable", "conf t", "vlan 10", "exit", "interface vlan10", "ip address 192.168.10.1 255.255.255.0",
                 "no shutdown", "exit", "interface Gi1/0/2", "switchport mode trunk", "end"):
        assert not s.execute(line).startswith("%"), line
    net.start()
    net.run_for(40)  # STP forward delay
    assert "Vlan10" in core.interfaces and core.interfaces["Vlan10"].is_up
    brief = [ln for ln in s.execute("show ip interface brief").splitlines() if ln.startswith("Vlan10")]
    assert brief and brief[0].split()[-2:] == ["up", "up"], brief
    assert "% Not a switch" not in s.execute("show mac address-table")
    gw = _ping(net, "h1", "192.168.10.1")
    assert gw.received == 2, gw
    peer = _ping(net, "h1", "192.168.10.12")
    assert peer.received == 2, peer
    vlans = s.execute("show vlan brief")
    assert "Gi1/0/1" in vlans and "Vl10" not in vlans
    assert "Gi1/0/2" in s.execute("show mac address-table")
