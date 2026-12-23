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
    isp=Node(id="i",project_id="p",name="ISP",kind="router",nos="frr",interfaces=[_i("i",0,"eth0","100.64.0.2/30")])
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
