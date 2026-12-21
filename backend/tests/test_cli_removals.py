"""What a console takes away leaves the simulation too, and stays away after Stop/Play (sweep over every dialect)."""
import pytest

from app.models.schemas import Interface, Link, Node, Project, Topology
from app.services import netlab
from app.services.cliwriteback import node_patch


def _cisco(port, lo, lo_ip="ip address 10.8.8.8 255.255.255.255", ip="ip address 10.1.0.1 255.255.255.0", no_ip="no ip address",
           no_lo=None, route="ip route 10.50.0.0 255.255.0.0 10.1.0.2", pre=(), end=("end",)):
    conf = ("configure terminal",)
    return (port, (*conf, f"interface {port}", *pre, ip, "no shutdown", "exit", f"interface {lo}", lo_ip, "exit", route, *end),
            (*conf, f"interface {port}", "shutdown", *end),
            (*conf, f"interface {port}", "no shutdown", no_ip, "exit", *(no_lo or (f"no interface {lo}",)), f"no {route}", *end))


def _wrap(first, last, *blocks):
    return tuple((first, *b, *last) for b in blocks)


DIALECTS = {
    "ios": _cisco("GigabitEthernet0/0", "Loopback7"),
    "eos": _cisco("Ethernet1", "Loopback7", pre=("no switchport",)),
    "nxos": _cisco("Ethernet1/1", "loopback7", pre=("no switchport",), route="ip route 10.50.0.0/16 10.1.0.2"),
    "zxr-os": _cisco("gei-0/1/0/1", "loopback7"),
    "frr": _cisco("eth0", "lo", "ip address 10.8.8.8/32", "ip address 10.1.0.1/24", "no ip address 10.1.0.1/24",
                  ("interface lo", "no ip address 10.8.8.8/32", "exit"), "ip route 10.50.0.0/16 10.1.0.2"),
    "vrp": ("GigabitEthernet0/0/1", *_wrap("system-view", ("return",),
            ("interface GigabitEthernet0/0/1", "ip address 10.1.0.1 24", "quit", "interface LoopBack7", "ip address 10.8.8.8 32", "quit",
             "ip route-static 10.50.0.0 16 10.1.0.2"),
            ("interface GigabitEthernet0/0/1", "shutdown"),
            ("interface GigabitEthernet0/0/1", "undo shutdown", "undo ip address", "quit", "undo interface LoopBack7",
             "undo ip route-static 10.50.0.0 16 10.1.0.2"))),
    "junos": ("ge-0/0/0", *_wrap("configure", ("commit", "exit"),
              ("set interfaces ge-0/0/0 unit 0 family inet address 10.1.0.1/24", "set interfaces lo0 unit 0 family inet address 10.8.8.8/32",
               "set routing-options static route 10.50.0.0/16 next-hop 10.1.0.2"),
              ("set interfaces ge-0/0/0 disable",),
              ("delete interfaces ge-0/0/0", "delete interfaces lo0", "delete routing-options static route 10.50.0.0/16"))),
    "routeros": ("ether1", ("/ip address add address=10.1.0.1/24 interface=ether1", "/interface bridge add name=lo7",
                            "/ip address add address=10.8.8.8/32 interface=lo7", "/ip route add dst-address=10.50.0.0/16 gateway=10.1.0.2"),
                 ("/interface disable ether1",),
                 ("/interface enable ether1", "/ip address remove [find interface=lo7]", "/interface bridge remove lo7",
                  "/ip address remove [find interface=ether1]", "/ip route remove [find dst-address=10.50.0.0/16]")),
}


def _lab(*nodes, links=()):
    return netlab.LabManager().get(Topology(project=Project(id="p", name="x"), nodes=list(nodes), links=list(links)))


def _node(nos, port, nid="r", kind="router", other=None, **kw):
    return Node(id=nid, project_id="p", name=nid.upper(), kind=kind, nos=nos, **kw,
                interfaces=[Interface(id=f"{nid}0", node_id=nid, name=port), Interface(id=f"{nid}1", node_id=nid, name=other or port[:-1] + "9")])


def _state(s, port):
    dev = s.device
    return (sorted(str(ip) for i in dev.interfaces.values() for ip in i.ips), dev.interfaces[port].enabled,
            [(str(r.prefix), str(r.next_hop)) for r in dev.routes if r.source == "static"])


@pytest.mark.parametrize("nos", DIALECTS)
def test_edits_and_their_removal_reach_the_sim_and_survive_a_rebuild(nos):
    port, add, down, undo = DIALECTS[nos]
    node = _node(nos, port)
    s = _lab(node).session_for("r")
    s.execute("enable") if nos in ("ios", "eos", "zxr-os") else None
    full = ["10.1.0.1/24", "10.8.8.8/32"], [("10.50.0.0/16", "10.1.0.2")]
    for block, want in ((add, (full[0], True, full[1])), (down, (full[0], False, full[1])), (undo, ([], True, []))):
        for line in block:
            s.execute(line)
        assert _state(s, port) == want
        again = _lab(node.model_copy(update=node_patch(node, s.device, s) or {})).session_for("r")
        assert _state(again, port) == want


def test_frr_edits_an_interface_the_config_already_had():
    node = _node("frr", "eth0", intent={"static_routes": [{"prefix": "10.50.0.0/16", "next_hop": "10.1.0.2"}]})
    node.interfaces[0].ip = ["10.1.0.1/24"]
    s = _lab(node).session_for("r")
    for line in ("configure terminal", "interface eth0", "no ip address 10.1.0.1/24", "ip address 10.1.0.9/24", "ip address 10.1.0.10/24",
                 "exit", "no ip route 10.50.0.0/16 10.1.0.2", "hostname EDGE", "router ospf", "network 10.1.0.0/24 area 0", "exit"):
        assert s.execute(line) == "", line
    assert _state(s, "eth0") == (["10.1.0.10/24", "10.1.0.9/24"], True, []) and s.prompt.startswith("EDGE(config")
    assert "Invalid" in s.execute("no ip route 10.99.0.0/16 10.1.0.2")
    assert s.execute("no router ospf") == "" and "network 10.1.0.0/24" not in s.execute("do show running-config") + s.runcfg.text()
    assert s.runcfg.text().count("hostname ") == 1


def test_srlinux_configuration_survives_a_rebuild():
    node = _node("srl", "ethernet-1/1")
    s = _lab(node).session_for("r")
    for line in ("enter candidate", "set / system name host-name LEAF1", "commit now"):
        s.execute(line)
    assert _lab(node.model_copy(update=node_patch(node, s.device, s))).session_for("r").prompt == "A:LEAF1#"


SVI = {
    "ios": ("switches:cisco-c9300-48p-access", "GigabitEthernet1/0/1", "GigabitEthernet1/0/2", "Vlan10",
            ("enable", "configure terminal", "ip routing", "vlan 10", "vlan 20", "exit", "interface Vlan10", "ip address 10.10.0.1 255.255.255.0",
             "no shutdown", "interface Vlan20", "ip address 10.20.0.1 255.255.255.0", "no shutdown", "interface GigabitEthernet1/0/1",
             "switchport access vlan 10", "interface GigabitEthernet1/0/2", "switchport access vlan 20", "end"),
            ("enable", "configure terminal", "no interface Vlan10", "end")),
    "vrp": ("switches:huawei-s5735-l48t4s-a-v2", "GigabitEthernet0/0/1", "GigabitEthernet0/0/2", "Vlanif10",
            ("system-view", "vlan batch 10 20", "interface Vlanif10", "ip address 10.10.0.1 24", "quit", "interface Vlanif20", "ip address 10.20.0.1 24",
             "quit", "interface GigabitEthernet0/0/1", "port link-type access", "port default vlan 10", "quit", "interface GigabitEthernet0/0/2",
             "port link-type access", "port default vlan 20", "return"),
            ("system-view", "undo interface Vlanif10", "return")),
    "junos": ("switches:juniper-ex4400-48p", "ge-0/0/0", "ge-0/0/1", "irb.10",
              ("configure", "set vlans V10 vlan-id 10", "set vlans V10 l3-interface irb.10", "set vlans V20 vlan-id 20", "set vlans V20 l3-interface irb.20",
               "set interfaces irb unit 10 family inet address 10.10.0.1/24", "set interfaces irb unit 20 family inet address 10.20.0.1/24",
               "set interfaces ge-0/0/0 unit 0 family ethernet-switching vlan members V10",
               "set interfaces ge-0/0/1 unit 0 family ethernet-switching vlan members V20", "commit", "exit"),
              ("configure", "delete interfaces irb unit 10", "commit", "exit")),
}


@pytest.mark.parametrize("nos", SVI)
def test_vlan_interfaces_route_between_vlans_until_they_are_removed(nos):
    model, p1, p2, svi, add, undo = SVI[nos]
    sw = _node(nos, p1, "sw", "switch", p2, device_type_id=model)
    hosts = [Node(id=h, project_id="p", name=h.upper(), kind="host", intent={"gateway": f"{net}.1"},
                  interfaces=[Interface(id=f"{h}0", node_id=h, name="eth0", ip=[f"{net}.2/24"])]) for h, net in (("a", "10.10.0"), ("b", "10.20.0"))]
    links = [Link(id="1", project_id="p", a_iface="a0", b_iface="sw0"), Link(id="2", project_id="p", a_iface="b0", b_iface="sw1")]
    lab = _lab(sw, *hosts, links=links)
    s = lab.session_for("sw")
    for line in add:
        s.execute(line)
    lab.net.run_for(60)
    assert lab.net.ping("A", "10.20.0.2", count=3).as_dict()["received"] >= 2
    lab = _lab(sw.model_copy(update=node_patch(sw, s.device, s)), *hosts, links=links)
    s = lab.session_for("sw")
    lab.net.run_for(60)
    assert lab.net.ping("A", "10.20.0.2", count=3).as_dict()["received"] >= 2
    for line in undo:
        s.execute(line)
    assert svi not in s.device.interfaces and not any(str(r.prefix) == "10.10.0.0/24" for r in s.device.routes)
    assert lab.net.ping("A", "10.20.0.2", count=2).as_dict()["received"] == 0
