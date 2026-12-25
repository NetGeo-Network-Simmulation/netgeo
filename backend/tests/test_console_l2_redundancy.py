"""Port-channels, spanning-tree priority, gateway redundancy, IS-IS and passive OSPF ports typed on a non-Cisco-IOS console
change the simulation, not only the text, and survive Stop/Play."""
import pytest

from app.models.schemas import Interface, Link, Node, Project, Topology
from app.services import netlab
from app.services.cliwriteback import node_patch
from engine.netstack.lag import LagInterface


def _n(nid, nos, ports, kind="router", **kw):
    return Node(id=nid, project_id="p", name=nid.upper(), kind=kind, nos=nos,
                interfaces=[Interface(id=f"{nid}{k}", node_id=nid, name=p, ip=ip) for k, (p, ip) in enumerate(ports)], **kw)


def _lab(nodes, links):
    return netlab.LabManager().get(Topology(project=Project(id="p", name="x"), nodes=nodes,
                                            links=[Link(id=f"l{k}", project_id="p", a_iface=a, b_iface=b) for k, (a, b) in enumerate(links)]))


def _say(lab, nid, lines):
    s = lab.session_for(nid)
    return [f"{ln} -> {o}" for ln in lines if (o := s.execute(ln)).strip()], s


def _again(nodes, links, nid, s):
    """Stop/Play: the lab built from what the console session stored."""
    nodes[:] = [n.model_copy(update=node_patch(n, s.device, s) or {}) if n.id == nid else n for n in nodes]
    return _lab(nodes, links)


_IOS = ("enable", "configure terminal")
LAG = {
    "eos": (("Ethernet1", "Ethernet2"), "Port-Channel1",
            (*_IOS, "interface Port-Channel1", "switchport mode trunk", "interface Ethernet1", "channel-group 1 mode active",
             "interface Ethernet2", "channel-group 1 mode active", "end")),
    "nxos": (("Ethernet1/1", "Ethernet1/2"), "port-channel1",
             ("configure terminal", "feature lacp", "interface port-channel1", "switchport", "switchport mode trunk", "interface Ethernet1/1",
              "switchport", "channel-group 1 mode active", "interface Ethernet1/2", "switchport", "channel-group 1 mode active", "end")),
    "vrp": (("GigabitEthernet0/0/1", "GigabitEthernet0/0/2"), "Eth-Trunk1",
            ("system-view", "interface Eth-Trunk1", "mode lacp", "port link-type trunk", "port trunk allow-pass vlan all", "quit",
             "interface GigabitEthernet0/0/1", "eth-trunk 1", "quit", "interface GigabitEthernet0/0/2", "eth-trunk 1", "return")),
    "junos": (("ge-0/0/0", "ge-0/0/1"), "ae0",
              ("configure", "set chassis aggregated-devices ethernet device-count 1", "set interfaces ge-0/0/0 ether-options 802.3ad ae0",
               "set interfaces ge-0/0/1 ether-options 802.3ad ae0", "set interfaces ae0 aggregated-ether-options lacp active",
               "set interfaces ae0 unit 0 family ethernet-switching interface-mode trunk",
               "set interfaces ae0 unit 0 family ethernet-switching vlan members all", "commit", "exit")),
    "ios": (("GigabitEthernet0/1", "GigabitEthernet0/2"), "Port-channel1",
            (*_IOS, "interface Port-channel1", "switchport mode trunk", "interface GigabitEthernet0/1", "channel-group 1 mode active",
             "interface GigabitEthernet0/2", "channel-group 1 mode active", "end")),
}
OFF = {
    "eos": (*_IOS, "interface Ethernet2", "no channel-group 1", "end"),
    "nxos": ("configure terminal", "interface Ethernet1/2", "no channel-group 1", "end"),
    "vrp": ("system-view", "interface GigabitEthernet0/0/2", "undo eth-trunk", "return"),
    "junos": ("configure", "delete interfaces ge-0/0/1 ether-options 802.3ad", "commit", "exit"),
    "ios": (*_IOS, "interface GigabitEthernet0/2", "no channel-group 1", "end"),
}


@pytest.mark.parametrize("nos", LAG)
def test_a_port_channel_typed_on_any_console_bundles_with_a_cisco_switch(nos):
    ports, name, lines = LAG[nos]
    nodes = [_n("x", nos, [(p, []) for p in ports] + [("host-port", [])], "switch"),
             _n("b", "ios", [("GigabitEthernet0/1", []), ("GigabitEthernet0/2", []), ("GigabitEthernet0/3", [])], "switch"),
             _n("h", "frr", [("eth0", ["10.0.0.1/24"])], "host"), _n("k", "frr", [("eth0", ["10.0.0.2/24"])], "host")]
    links = [("x0", "b0"), ("x1", "b1"), ("x2", "h0"), ("b2", "k0")]
    lab = _lab(nodes, links)
    said_b, b = _say(lab, "b", LAG["ios"][2])
    nodes[1] = nodes[1].model_copy(update=node_patch(nodes[1], b.device, b))
    said, s = _say(lab, "x", lines)

    def check(lab, members):
        lab.net.run_for(60)
        lag = lab.session_for("x").device.interfaces.get(name)
        assert isinstance(lag, LagInterface), (said, said_b)
        assert [m.name for m in lag.active_members(lab.net.now)] == list(members), said
        assert (lag.mode, lag.vlan_mode) == ("lacp", "trunk")
        assert lab.net.ping("H", "10.0.0.2", count=3).as_dict()["received"] == 3

    check(lab, ports)
    text = list(s.runcfg.lines)
    lab = _again(nodes, links, "x", s)
    check(lab, ports)
    s = lab.session_for("x")
    assert s.runcfg.lines == text
    said, s = _say(lab, "x", OFF[nos])
    check(lab, ports[:1])  # the trunk setting outlives a change of members


@pytest.mark.parametrize(("nos", "port", "lines", "addr"), [
    ("eos", "Ethernet1", (*_IOS, "interface Ethernet1", "channel-group 1 mode on", "interface Port-Channel1", "no switchport", "ip address 10.0.0.1/24", "end"), None),
    ("ios", "GigabitEthernet0/0", (*_IOS, "interface GigabitEthernet0/0", "channel-group 1 mode on", "interface Port-channel1", "ip address 10.0.0.1 255.255.255.0", "end"), None),
])
def test_a_routed_port_channel_keeps_its_address(nos, port, lines, addr):
    nodes = [_n("x", nos, [(port, [])])]
    said, s = _say(_lab(nodes, []), "x", lines)
    for _ in range(2):
        lag = next(i for i in s.device.interfaces.values() if isinstance(i, LagInterface))
        assert [str(i) for i in lag.ips] == ["10.0.0.1/24"], said
        s = _again(nodes, [], "x", s).session_for("x")


STP = {
    "eos": ("Ethernet1", (*_IOS, "spanning-tree priority 4096", "interface Ethernet1", "spanning-tree cost 77", "end"), 4096),
    "nxos": ("Ethernet1/1", ("configure terminal", "spanning-tree vlan 1-10 priority 8192", "interface Ethernet1/1", "spanning-tree cost 77", "end"), 8192),
    "vrp": ("GigabitEthernet0/0/1", ("system-view", "stp root primary", "interface GigabitEthernet0/0/1", "stp cost 77", "return"), 0),
    "junos": ("ge-0/0/0", ("configure", "set protocols rstp bridge-priority 4k", "set protocols rstp interface ge-0/0/0 cost 77", "commit", "exit"), 4096),
}


@pytest.mark.parametrize("nos", STP)
def test_bridge_priority_and_port_cost_reach_the_bridge(nos):
    port, lines, prio = STP[nos]
    nodes = [_n("x", nos, [(port, [])], "switch")]
    said, s = _say(_lab(nodes, []), "x", lines)
    assert (s.device.priority, s.device.stp_port_cost) == (prio, {port: 77}), said
    s = _again(nodes, [], "x", s).session_for("x")
    assert (s.device.priority, s.device.stp_port_cost) == (prio, {port: 77})


def test_a_priority_from_the_inspector_survives_an_unrelated_command():
    nodes = [_n("x", "eos", [("Ethernet1", [])], "switch", intent={"stp": {"priority": 4096}})]
    _said, s = _say(_lab(nodes, []), "x", (*_IOS, "interface Ethernet1", "description uplink", "end"))
    assert s.device.priority == 4096


GW = {
    "nxos": ("Ethernet1/1", "hsrp", ("configure terminal", "feature hsrp", "interface Ethernet1/1", "hsrp version 2", "hsrp 10", "ip 10.0.0.9",
                                     "priority 120", "preempt", "end")),
    "vrp": ("GigabitEthernet0/0/1", "vrrp", ("system-view", "interface GigabitEthernet0/0/1", "vrrp vrid 10 virtual-ip 10.0.0.9",
                                             "vrrp vrid 10 priority 120", "return")),
}


@pytest.mark.parametrize("nos", GW)
def test_the_virtual_gateway_answers(nos):
    port, kind, lines = GW[nos]
    nodes = [_n("x", nos, [(port, ["10.0.0.1/24"])]), _n("h", "frr", [("eth0", ["10.0.0.2/24"])], "host")]
    links = [("x0", "h0")]
    lab = _lab(nodes, links)
    said, s = _say(lab, "x", lines)
    for _ in range(2):
        lab.net.run_for(30)
        p = next((p for p in s.device.processes if p.proto == "vrrp"), None)
        assert p is not None and (p.kind, p.vrid, p.configured_priority, p.preempt) == (kind, 10, 120, True), said
        assert lab.net.ping("H", "10.0.0.9", count=2).as_dict()["received"] == 2
        lab = _again(nodes, links, "x", s)
        s = lab.session_for("x")
    if nos == "vrp":
        said, s = _say(lab, "x", ("system-view", "interface GigabitEthernet0/0/1", "undo vrrp vrid 10", "return"))
        assert not [p for p in s.device.processes if p.proto == "vrrp"], said


ISIS = {
    "eos": ("Ethernet1", (*_IOS, "router isis A", "net 49.0001.0000.0000.0001.00", "is-type level-2", "address-family ipv4 unicast", "exit", "exit",
                          "interface Ethernet1", "isis enable A", "isis metric 20", "end")),
    "nxos": ("Ethernet1/1", ("configure terminal", "feature isis", "router isis A", "net 49.0001.0000.0000.0001.00", "is-type level-2",
                             "interface Ethernet1/1", "ip router isis A", "isis metric 20 level-2", "end")),
    "vrp": ("GigabitEthernet0/0/1", ("system-view", "isis 1", "network-entity 49.0001.0000.0000.0001.00", "is-level level-2", "quit",
                                     "interface GigabitEthernet0/0/1", "isis enable 1", "isis cost 20", "return")),
}


@pytest.mark.parametrize("nos", ISIS)
def test_isis_forms_an_adjacency_with_ios(nos):
    port, lines = ISIS[nos]
    nodes = [_n("x", nos, [(port, ["10.0.0.1/24"])]), _n("b", "ios", [("GigabitEthernet0/0", ["10.0.0.2/24"]), ("GigabitEthernet0/1", ["10.2.0.1/24"])])]
    links = [("x0", "b0")]
    lab = _lab(nodes, links)
    _say(lab, "b", (*_IOS, "router isis", "net 49.0001.0000.0000.0002.00", "is-type level-2-only", "interface GigabitEthernet0/0", "ip router isis",
                    "interface GigabitEthernet0/1", "ip router isis", "no shutdown", "end"))
    said, s = _say(lab, "x", lines)
    lab.net.run_for(60)
    p = next(p for p in s.device.processes if p.proto == "isis")
    assert (p.system_id, p.metrics) == ("0000.0000.0001", {port: 20}), said
    assert p.neighbors, said


PASSIVE = {
    "ios": ("GigabitEthernet0/0", (*_IOS, "router ospf 1", "network 10.0.0.0 0.0.0.255 area 0", "end"),
            (*_IOS, "router ospf 1", "passive-interface default", "end"), (*_IOS, "router ospf 1", "no passive-interface GigabitEthernet0/0", "end")),
    "eos": ("Ethernet1", (*_IOS, "router ospf 1", "network 10.0.0.0/24 area 0", "end"),
            (*_IOS, "router ospf 1", "passive-interface Ethernet1", "end"), (*_IOS, "router ospf 1", "no passive-interface Ethernet1", "end")),
    "nxos": ("Ethernet1/1", ("configure terminal", "feature ospf", "router ospf 1", "interface Ethernet1/1", "ip router ospf 1 area 0", "end"),
             ("configure terminal", "interface Ethernet1/1", "ip ospf passive-interface", "end"),
             ("configure terminal", "interface Ethernet1/1", "no ip ospf passive-interface", "end")),
    "vrp": ("GigabitEthernet0/0/1", ("system-view", "ospf 1", "area 0", "network 10.0.0.0 0.0.0.255", "return"),
            ("system-view", "ospf 1", "silent-interface GigabitEthernet0/0/1", "return"),
            ("system-view", "ospf 1", "undo silent-interface GigabitEthernet0/0/1", "return")),
    "junos": ("ge-0/0/0", ("configure", "set protocols ospf area 0 interface ge-0/0/0", "commit", "exit"),
              ("configure", "set protocols ospf area 0 interface ge-0/0/0 passive", "commit", "exit"),
              ("configure", "delete protocols ospf area 0 interface ge-0/0/0 passive", "commit", "exit")),
}


@pytest.mark.parametrize("nos", PASSIVE)
def test_a_passive_port_is_advertised_but_forms_no_adjacency(nos):
    port, on, quiet, loud = PASSIVE[nos]
    nodes = [_n("x", nos, [(port, ["10.0.0.1/24"])]), _n("b", "ios", [("GigabitEthernet0/0", ["10.0.0.2/24"])])]
    links = [("x0", "b0")]
    lab = _lab(nodes, links)
    _say(lab, "b", PASSIVE["ios"][1])
    said, s = _say(lab, "x", on)

    def nbrs(dev):
        lab.net.run_for(60)
        return len(next(p for p in dev.processes if p.proto == "ospf").neighbors)

    assert nbrs(s.device) == 1, said
    said, s = _say(lab, "x", quiet)
    assert (nbrs(s.device), nbrs(lab.session_for("b").device)) == (0, 0), said
    patch = node_patch(nodes[0], s.device, s)
    assert patch["intent"]["ospf"]["passive"] == [port]
    said, s = _say(lab, "x", loud)
    assert nbrs(s.device) == 1, said
