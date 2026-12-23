"""A downed interface takes its connected and static routes with it: the floating static takes over, on every console, and
again after Stop/Play. Vendors rank protocols their own way (Huawei and Juniper prefer OSPF differently from Cisco)."""
from ipaddress import IPv4Address, IPv4Network

import pytest

from app.models.schemas import Interface, Link, Node, Project, Topology
from app.services import netlab
from app.services.cliwriteback import node_patch
from engine.netstack.routing import Route

_IOS = ("ip route 10.9.0.0 255.255.255.0 10.1.0.2", "ip route 10.9.0.0 255.255.255.0 10.2.0.2 200")
_CIDR = ("ip route 10.9.0.0/24 10.1.0.2", "ip route 10.9.0.0/24 10.2.0.2 200")


def _c(p1, p2, routes, pre=("enable", "configure terminal"), end=("end",), **kw):
    return (p1, p2, (*pre, *routes, *end), (*pre, f"interface {p1}", "shutdown", *end), (*pre, f"interface {p1}", "no shutdown", *end), kw)


def _set(p1, p2, routes, off, on, first="configure", last=("commit", "exit"), **kw):
    return (p1, p2, *((first, *b, *last) for b in (routes, off, on)), kw)


_JUNOS_R = "set routing-options static route 10.9.0.0/24"
_PA = "set network virtual-router default routing-table ip static-route"
_SR = '/configure router "Base" static-routes route 10.9.0.0/24 route-type unicast next-hop'
CASES = {
    "ios": _c("GigabitEthernet0/0", "GigabitEthernet0/1", _IOS),
    "eos": _c("Ethernet1", "Ethernet2", _CIDR),
    "nxos": _c("Ethernet1/1", "Ethernet1/2", _CIDR),
    "frr": _c("eth0", "eth1", _CIDR),
    "zxr-os": _c("gei-0/1/0/1", "gei-0/1/0/2", _IOS),
    "iosxr": _c("GigabitEthernet0/0/0/0", "GigabitEthernet0/0/0/1", ("router static", "address-family ipv4 unicast", "10.9.0.0/24 10.1.0.2",
                "10.9.0.0/24 10.2.0.2 200"), end=("commit", "end")),
    "vrp": ("GigabitEthernet0/0/0", "GigabitEthernet0/0/1",
            ("system-view", "ip route-static 10.9.0.0 24 10.1.0.2", "ip route-static 10.9.0.0 24 10.2.0.2 preference 200", "return"),
            ("system-view", "interface GigabitEthernet0/0/0", "shutdown", "return"),
            ("system-view", "interface GigabitEthernet0/0/0", "undo shutdown", "return"), {}),
    "junos": _set("ge-0/0/0", "ge-0/0/1", (f"{_JUNOS_R} next-hop 10.1.0.2", f"{_JUNOS_R} qualified-next-hop 10.2.0.2 preference 200"),
                  ("set interfaces ge-0/0/0 disable",), ("delete interfaces ge-0/0/0 disable",)),
    "routeros": ("ether1", "ether2", ("/ip route add dst-address=10.9.0.0/24 gateway=10.1.0.2",
                 "/ip route add dst-address=10.9.0.0/24 gateway=10.2.0.2 distance=200"),
                 ("/interface disable ether1",), ("/interface enable ether1",), {}),
    "vyos": _set("eth0", "eth1", ("set protocols static route 10.9.0.0/24 next-hop 10.1.0.2",
                 "set protocols static route 10.9.0.0/24 next-hop 10.2.0.2 distance 200"),
                 ("set interfaces ethernet eth0 disable",), ("delete interfaces ethernet eth0 disable",)),
    "fortios": ("port1", "port2",
                ("config router static", "edit 1", "set dst 10.9.0.0 255.255.255.0", "set gateway 10.1.0.2", "set device port1", "next", "edit 2",
                 "set dst 10.9.0.0 255.255.255.0", "set gateway 10.2.0.2", "set device port2", "set distance 200", "next", "end"),
                ("config system interface", "edit port1", "set status down", "next", "end"),
                ("config system interface", "edit port1", "set status up", "next", "end"),
                {"nos": "forgeos", "kind": "firewall", "device_type_id": "firewalls:fortinet-fortigate-120g-utm"}),
    "panos": _set("ethernet1/1", "ethernet1/2",
                  (f"{_PA} a destination 10.9.0.0/24 nexthop ip-address 10.1.0.2", f"{_PA} b destination 10.9.0.0/24 nexthop ip-address 10.2.0.2",
                   f"{_PA} b admin-dist 200"),
                  ("set network interface ethernet ethernet1/1 link-state down",), ("delete network interface ethernet ethernet1/1 link-state",),
                  nos="forgeos", kind="firewall", device_type_id="firewalls:paloalto-pa560-ngfw"),
    "sros": ("1/1/1", "1/1/2", ("edit-config private", f'{_SR} "10.1.0.2" admin-state enable', f'{_SR} "10.2.0.2" admin-state enable',
             f'{_SR} "10.2.0.2" preference 200', "commit"),
             ("/configure port 1/1/1 admin-state disable", "commit"), ("edit-config private", "/configure port 1/1/1 admin-state enable", "commit"), {}),
}


def _i(nid, k, name, *ip):
    return Interface(id=f"{nid}{k}", node_id=nid, name=name, ip=list(ip))


def _lab(x):
    b = Node(id="b", project_id="p", name="B", kind="router", nos="frr",
             interfaces=[_i("b", 0, "eth0", "10.1.0.2/24"), _i("b", 1, "eth1", "10.2.0.2/24"), _i("b", 2, "eth2", "10.9.0.1/24")])
    h = Node(id="h", project_id="p", name="H", kind="host", intent={"gateway": "10.9.0.1"}, interfaces=[_i("h", 0, "eth0", "10.9.0.2/24")])
    links = [Link(id=str(n), project_id="p", a_iface=a, b_iface=z) for n, (a, z) in enumerate((("x0", "b0"), ("x1", "b1"), ("b2", "h0")))]
    return netlab.LabManager().get(Topology(project=Project(id="p", name="x"), nodes=[x, b, h], links=links))


def _x(p1, p2, **kw):
    return Node(id="x", project_id="p", name="X", interfaces=[_i("x", 0, p1, "10.1.0.1/24"), _i("x", 1, p2, "10.2.0.1/24")], **kw)


def _state(lab):
    dev = lab.session_for("x").device
    lab.net.run_for(5)
    r = dev.lookup(IPv4Address("10.9.0.2"))
    return str(r.next_hop), lab.net.ping("X", "10.9.0.2", count=2).as_dict()["received"]


@pytest.mark.parametrize("nos", CASES)
def test_floating_static_takes_over_and_gives_back(nos):
    p1, p2, routes, off, on, kw = CASES[nos]
    x = _x(p1, p2, **{"nos": nos, "kind": "router", **kw})
    lab = _lab(x)
    s = lab.session_for("x")

    def run(lines):
        return [f"{ln} -> {o}" for ln in lines if (o := s.execute(ln)).strip()]

    said = run(routes)
    assert _state(lab) == ("10.1.0.2", 2), said
    said = run(off)
    assert _state(lab) == ("10.2.0.2", 2), said
    assert sorted(r["ad"] for r in s.device.route_table_rows() if r["source"] == "static") == [200]
    assert "10.1.0.0/24" not in {r["prefix"] for r in s.device.route_table_rows()}
    lab = _lab(x.model_copy(update=node_patch(x, s.device, s)))   # Stop/Play keeps both the shutdown and the distance
    s = lab.session_for("x")
    assert _state(lab) == ("10.2.0.2", 2)
    said = run(on)
    assert _state(lab) == ("10.1.0.2", 2), said


@pytest.mark.parametrize(("nos", "ports", "winner"), [("ios", ("GigabitEthernet0/0", "GigabitEthernet0/1"), "static"), ("vrp", ("GigabitEthernet0/0/0", "GigabitEthernet0/0/1"), "ospf"),
                                                      ("junos", ("ge-0/0/0", "ge-0/0/1"), "static")])
def test_static_against_ospf_follows_the_vendors_ranking(nos, ports, winner):
    lab = _lab(_x(*ports, nos=nos, kind="router"))
    dev = lab.session_for("x").device
    dev.add_static_route("10.9.0.0/24", "10.1.0.2")
    dev.install_route(Route(IPv4Network("10.9.0.0/24"), IPv4Address("10.2.0.2"), ports[1], "ospf", metric=2))
    assert dev.lookup(IPv4Address("10.9.0.2")).source == winner


def test_junos_irb_belongs_to_the_vlan_that_names_it():
    """`l3-interface irb.110` on a VLAN with id 10: the unit number is not the VLAN id; a unit no VLAN names stays down."""
    x = Node(id="x", project_id="p", name="X", kind="switch", nos="junos", device_type_id="switches:juniper-ex4400-48p",
             interfaces=[_i("x", 0, "ge-0/0/0"), _i("x", 1, "ge-0/0/1")])
    lab = _lab(x)
    s = lab.session_for("x")
    for ln in ("configure", "set vlans V10 vlan-id 10", "set vlans V10 l3-interface irb.110",
               "set interfaces irb unit 110 family inet address 10.1.0.1/24",
               "set interfaces ge-0/0/0 unit 0 family ethernet-switching vlan members V10", "commit"):
        s.execute(ln)
    lab.net.run_for(60)
    assert lab.net.ping("B", "10.1.0.1", count=2).as_dict()["received"] == 2
    for ln in ("delete vlans V10 l3-interface", "commit"):
        s.execute(ln)
    assert not s.device.interfaces["irb.110"].is_up


def test_a_downed_port_takes_its_vrf_route_with_it():
    """Inside a VRF as well: the learned route takes over from the static whose own port is down, and gives way again."""
    from engine.netstack.device import Host
    from engine.netstack.frames import Ipv4Packet
    from engine.netstack.network import Network
    from engine.netstack.routing import Router, Vrf
    net = Network(seed=1)
    r = net.add_device(Router("r"))
    for n, k in (("a", 1), ("b", 2)):
        peer = net.add_device(Host(f"h{n}"))
        net.connect(n, net.add_iface(r, n, [f"10.{k}.0.1/24"]), net.add_iface(peer, "eth0", [f"10.{k}.0.2/24"]))
    vrf = r.vrfs["C"] = Vrf("C")
    dst = IPv4Network("10.9.0.0/24")
    vrf.install(Route(dst, IPv4Address("10.1.0.2"), "a", "static"))
    vrf.install(Route(dst, IPv4Address("10.2.0.2"), "b", "bgp"))
    sent = []
    r._resolve_and_send = lambda _net, out, _hop, _pkt: sent.append(out.name)
    pkt = Ipv4Packet(src=IPv4Address("10.3.0.1"), dst=IPv4Address("10.9.0.9"))
    for up in (True, False, True):
        r.interfaces["a"].enabled = up
        r._vrf_deliver(net, pkt, "C")
    assert sent == ["a", "b", "a"]
