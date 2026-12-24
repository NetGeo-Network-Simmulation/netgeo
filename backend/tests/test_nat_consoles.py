"""Source NAT from each console: only what the ACL or rule names is translated, and it survives Stop/Play.
Lab: host A 192.168.1.2 (in the ACL) and host B 192.168.2.2 (not) behind X; the ISP has no route back to either LAN."""
import pytest

from app.services.cliwriteback import node_patch
from tests.test_floating_static import Link, Node, Project, Topology, _i, netlab

CASES = {
 "ios":("GigabitEthernet0/0","GigabitEthernet0/1",["enable","configure terminal","access-list 1 permit 192.168.1.0 0.0.0.255","interface GigabitEthernet0/0","ip nat inside","exit","interface GigabitEthernet0/1","ip nat outside","exit","ip nat inside source list 1 interface GigabitEthernet0/1 overload","end"],{}),
 "nxos":("Ethernet1/1","Ethernet1/2",["configure terminal","feature nat","ip access-list IN","permit ip 192.168.1.0/24 any","exit","interface Ethernet1/1","ip nat inside","exit","interface Ethernet1/2","ip nat outside","exit","ip nat inside source list IN interface Ethernet1/2 overload","end"],{}),
 "eos":("Ethernet1","Ethernet2",["enable","configure","ip access-list IN","permit ip 192.168.1.0/24 any","exit","interface Ethernet2","ip nat source dynamic access-list IN overload","end"],{}),
 "vrp":("GigabitEthernet0/0/0","GigabitEthernet0/0/1",["system-view","acl number 2000","rule 5 permit source 192.168.1.0 0.0.0.255","quit","interface GigabitEthernet0/0/1","nat outbound 2000","return"],{}),
 "junos":("ge-0/0/0","ge-0/0/1",["configure","set security zones security-zone trust interfaces ge-0/0/0.0","set security zones security-zone untrust interfaces ge-0/0/1.0",
   "set security nat source rule-set RS from zone trust","set security nat source rule-set RS to zone untrust","set security nat source rule-set RS rule R1 match source-address 192.168.1.0/24",
   "set security nat source rule-set RS rule R1 then source-nat interface","commit","exit"],{}),
 "routeros":("ether1","ether2",["/ip firewall nat add chain=srcnat src-address=192.168.1.0/24 out-interface=ether2 action=masquerade"],{}),
 "vyos":("eth0","eth1",["configure","set nat source rule 10 outbound-interface name eth1","set nat source rule 10 source address 192.168.1.0/24","set nat source rule 10 translation address masquerade","commit","exit"],{}),
 "fortios":("port1","port2",["config firewall policy","edit 1","set srcintf port1","set dstintf port2","set srcaddr all","set dstaddr all","set action accept","set service ALL","set schedule always","set nat enable","next","end"],{"nos":"forgeos","kind":"firewall","device_type_id":"firewalls:fortinet-fortigate-120g-utm"}),
 "panos":("ethernet1/1","ethernet1/2",["configure","set zone trust network layer3 ethernet1/1","set zone untrust network layer3 ethernet1/2",
   "set rulebase nat rules SNAT from trust to untrust source 192.168.1.0/24 destination any service any","set rulebase nat rules SNAT source-translation dynamic-ip-and-port interface-address interface ethernet1/2",
   "set rulebase security rules OUT from trust to untrust source any destination any application any service any action allow","commit","exit"],{"nos":"forgeos","kind":"firewall","device_type_id":"firewalls:paloalto-pa560-ngfw"}),
}


def _lab(nos, x=None):
    p1,p2,cmds,kw=CASES[nos]
    x = x or Node(id="x",project_id="p",name="X",interfaces=[_i("x",0,p1,"192.168.1.1/24"),_i("x",1,p2,"100.64.0.1/30"),_i("x",2,p1[:-1]+"9" if nos!="routeros" else "ether9","192.168.2.1/24")],**{"nos":nos,"kind":"router",**kw})
    isp=Node(id="i",project_id="p",name="ISP",kind="router",nos="frr",interfaces=[_i("i",0,"eth0","100.64.0.2/24")])
    hs=[Node(id=h,project_id="p",name=h.upper(),kind="host",intent={"gateway":f"192.168.{k}.1"},interfaces=[_i(h,0,"eth0",f"192.168.{k}.2/24")]) for h,k in (("a",1),("b",2))]
    links=[Link(id=str(n),project_id="p",a_iface=a,b_iface=z) for n,(a,z) in enumerate((("a0","x0"),("x1","i0"),("b0","x2")))]
    return netlab.LabManager().get(Topology(project=Project(id="p", name="x"), nodes=[x, isp, *hs], links=links)), cmds, x


def _pings(lab):
    lab.net.run_for(3)
    return [lab.net.ping(h, "100.64.0.2", count=2).as_dict()["received"] for h in ("A", "B")]


@pytest.mark.parametrize("nos", CASES)
def test_source_nat_translates_what_the_rule_names(nos):
    lab, cmds, node = _lab(nos)
    s = lab.session_for("x")
    said = [f"{c} -> {o}" for c in cmds if "Invalid" in (o := s.execute(c)) or "Error" in o]
    assert not said
    assert _pings(lab) == [2, 0]
    lab2, *_ = _lab(nos, node.model_copy(update=node_patch(node, s.device, s)))
    assert _pings(lab2) == [2, 0]


def _ios(*cmds):
    lab, _, node = _lab("ios")
    s = lab.session_for("x")
    base = ["enable", "configure terminal", "interface GigabitEthernet0/0", "ip nat inside", "exit", "interface GigabitEthernet0/9",
            "ip nat inside", "exit", "interface GigabitEthernet0/1", "ip nat outside", "exit"]
    for c in (*base, *cmds, "end"):
        assert "Invalid" not in s.execute(c), c
    return lab, s, node


OVERLOAD = "ip nat inside source list 1 interface GigabitEthernet0/1 overload"


def test_a_denied_source_is_not_translated():
    lab, *_ = _ios("access-list 1 deny 192.168.1.0 0.0.0.255", "access-list 1 permit 192.168.0.0 0.0.255.255", OVERLOAD)
    assert _pings(lab) == [0, 2]


def test_an_acl_opened_later_still_translates_after_a_rebuild():
    lab, s, node = _ios("access-list 1 deny any", OVERLOAD)
    assert _pings(lab) == [0, 0]
    node = node.model_copy(update=node_patch(node, s.device, s))
    for c in ("configure terminal", "no access-list 1", "access-list 1 permit any", "end"):
        s.execute(c)
    node = node.model_copy(update=node_patch(node, s.device, s))
    assert "sources" not in node.intent["nat"]
    lab2, *_ = _lab("ios", node)
    assert _pings(lab2) == [2, 2]


def test_static_pat_typed_on_ios_publishes_a_port_and_can_be_removed():
    line = "ip nat inside source static tcp 192.168.1.2 80 interface GigabitEthernet0/1 8080"
    lab, s, node = _ios(line)
    rows = [("tcp", "192.168.1.2:80", "100.64.0.1:8080")]
    seen = lambda d: [(r["proto"], r["inside"], r["outside"]) for r in d.nat_rows() if r["static"]]
    assert seen(s.device) == rows
    assert _pings(lab) == [0, 0]  # only the port is published, nobody is overloaded
    node = node.model_copy(update=node_patch(node, s.device, s))
    lab2, *_ = _lab("ios", node)
    s2 = lab2.session_for("x")
    assert seen(s2.device) == rows
    for c in ("enable", "configure terminal", "no " + line, "end"):
        s2.execute(c)
    assert seen(s2.device) == []


def test_only_the_contacted_host_can_answer_through_a_dynamic_binding():
    from ipaddress import IPv4Address

    from engine.netstack.frames import PROTO_UDP, Ipv4Packet, UdpSegment
    lab, s, _ = _ios("access-list 1 permit any", OVERLOAD)
    d, out = s.device, s.device.interfaces["GigabitEthernet0/1"]
    a, dns, evil = map(IPv4Address, ("192.168.1.2", "8.8.8.8", "203.0.113.9"))
    pkt = Ipv4Packet(src=a, dst=dns, proto=PROTO_UDP, payload=UdpSegment(src_port=5000, dst_port=53))
    assert d._nat_outbound(lab.net, out, pkt)
    back = lambda src: Ipv4Packet(src=src, dst=pkt.src, proto=PROTO_UDP, payload=UdpSegment(src_port=53, dst_port=pkt.payload.src_port))
    assert not d._nat_inbound(lab.net, back(evil))
    assert d._nat_inbound(lab.net, back(dns))


def _again(node, s):
    return _lab("ios", node.model_copy(update=node_patch(node, s.device, s)))[0]


def _isp_sees(lab):
    """Source addresses of the pings that reach the ISP, per host."""
    seen, isp = {}, lab.net.devices["ISP"]
    deliver = isp._local_deliver
    for h in ("A", "B"):
        isp._local_deliver = lambda net, i, p, h=h: (seen.setdefault(h, str(p.src)), deliver(net, i, p))[1]
        lab.net.ping(h, "100.64.0.2", count=1)
    del isp._local_deliver
    return seen


WIDE = ("interface GigabitEthernet0/1", "ip address 100.64.0.1 255.255.255.0", "exit", "access-list 1 permit any")


def _wide(*cmds):
    lab, s, node = _ios(*WIDE, *cmds)
    lab.net.run_for(3)
    return lab, s, node


def test_static_one_to_one_works_both_ways_and_survives_a_rebuild():
    lab, s, node = _wide("ip nat inside source static 192.168.1.2 100.64.0.50")
    assert _isp_sees(lab) == {"A": "100.64.0.50", "B": "192.168.2.2"}  # only A has a mapping
    assert lab.net.ping("ISP", "100.64.0.50", count=1).as_dict()["received"] == 1
    assert {"proto": "---", "inside": "192.168.1.2", "outside": "100.64.0.50", "static": True} in s.device.nat_rows()
    assert node_patch(node, s.device, s)["intent"]["nat"]["static"] == [{"inside": "192.168.1.2", "outside": "100.64.0.50"}]
    assert _again(node, s).net.devices["X"].nat_static == s.device.nat_static
    for c in ("configure terminal", "no ip nat inside source static 192.168.1.2 100.64.0.50", "end"):
        s.execute(c)
    assert not s.device.nat_static and s.device.nat_outside is None


@pytest.mark.parametrize("tail, seen", [("", {"A": "100.64.0.10"}), (" overload", {"A": "100.64.0.10", "B": "100.64.0.10"})])
def test_nat_pool_hands_out_addresses_until_it_is_empty(tail, seen):
    lab, s, node = _wide("ip nat pool P 100.64.0.10 100.64.0.10 netmask 255.255.255.0", "ip nat inside source list 1 pool P" + tail)
    assert _isp_sees(lab) == seen  # without overload one address serves one host
    lab2 = _again(node, s)
    assert (lab2.net.devices["X"].nat_pool, lab2.net.devices["X"].nat_overload) == (s.device.nat_pool, bool(tail))


def test_a_published_port_is_translated_once():
    from ipaddress import IPv4Address

    from engine.netstack.frames import PROTO_TCP, Ipv4Packet, TcpSegment
    lab, s, _ = _ios("ip nat inside source static tcp 192.168.1.2 80 interface GigabitEthernet0/1 8080",
                     "ip nat inside source static tcp 192.168.2.2 81 interface GigabitEthernet0/1 80")
    pkt = Ipv4Packet(src=IPv4Address("100.64.0.2"), dst=IPv4Address("100.64.0.1"), proto=PROTO_TCP,
                     payload=TcpSegment(src_port=4000, dst_port=8080))
    assert s.device._nat_inbound(lab.net, pkt)
    s.device._nat_inbound(lab.net, pkt)  # the forwarding path runs it again: 8080 must not end on the server behind port 80
    assert (str(pkt.dst), pkt.payload.dst_port) == ("192.168.1.2", 80)


@pytest.mark.parametrize("nat, seen", [
    ("ip nat inside source list 1 interface GigabitEthernet0/1 vrf CUST overload", "100.64.0.1"),
    ("ip nat inside source static 192.168.1.2 100.64.0.50 vrf CUST", "100.64.0.50"),
])
def test_nat_between_two_ports_of_a_vrf(nat, seen):
    lab, *_ = _lab("ios")
    s = lab.session_for("x")
    for c in ("enable", "configure terminal", "vrf definition CUST", "rd 1:1", "address-family ipv4", "exit", "exit", "access-list 1 permit any",
              "interface GigabitEthernet0/0", "vrf forwarding CUST", "ip address 192.168.1.1 255.255.255.0", "ip nat inside", "exit",
              "interface GigabitEthernet0/1", "vrf forwarding CUST", "ip address 100.64.0.1 255.255.255.0", "ip nat outside", "exit", nat, "end"):
        assert "Invalid" not in s.execute(c), c
    lab.net.run_for(3)
    assert _isp_sees(lab).get("A") == seen
    assert lab.net.ping("A", "100.64.0.2", count=2).as_dict()["received"] == 2
