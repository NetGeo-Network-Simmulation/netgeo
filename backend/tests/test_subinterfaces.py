"""Router on a stick: 802.1Q sub-interfaces typed on every vendor's console, driven through the real REST API."""
from __future__ import annotations

import pytest

from app.api.device_types import device_index
from tests.test_qa_2026_12_28 import Lab, port


def two(lines):
    """The lines of VLAN 10 and VLAN 20."""
    return [x for v in (10, 20) for x in lines(v)]


# {P} = the router's port to the switch
STICK = {
    "ios": ["enable", "configure terminal", "interface {P}", "no shutdown",
            *two(lambda v: [f"interface {{P}}.{v}", f"encapsulation dot1Q {v}", f"ip address 10.0.{v}.1 255.255.255.0"]), "end"],
    "eos": ["enable", "configure", "ip routing", "interface {P}", "no switchport",
            *two(lambda v: [f"interface {{P}}.{v}", f"encapsulation dot1q vlan {v}", f"ip address 10.0.{v}.1/24"]), "end"],
    "nxos": ["configure terminal", "interface {P}", "no switchport", "no shutdown",
             *two(lambda v: [f"interface {{P}}.{v}", f"encapsulation dot1q {v}", f"ip address 10.0.{v}.1/24", "no shutdown"]), "end"],
    "iosxr": ["configure", *two(lambda v: [f"interface {{P}}.{v}", f"encapsulation dot1q {v}", f"ipv4 address 10.0.{v}.1 255.255.255.0"]), "commit", "end"],
    "vrp": ["system-view", *two(lambda v: [f"interface {{P}}.{v}", f"dot1q termination vid {v}", f"ip address 10.0.{v}.1 24", "arp broadcast enable", "quit"]), "return"],
    "junos": ["configure", "set interfaces {P} vlan-tagging",
              *two(lambda v: [f"set interfaces {{P}} unit {v} vlan-id {v}", f"set interfaces {{P}} unit {v} family inet address 10.0.{v}.1/24"]), "commit and-quit"],
    "routeros": two(lambda v: [f"/interface vlan add name=vlan{v} vlan-id={v} interface={{P}}", f"/ip address add address=10.0.{v}.1/24 interface=vlan{v}"]),
    "vyos": ["configure", *two(lambda v: [f"set interfaces ethernet {{P}} vif {v} address 10.0.{v}.1/24"]), "commit", "exit"],
    "frr": ["configure terminal", *two(lambda v: [f"interface {{P}}.{v}", f"ip address 10.0.{v}.1/24"]), "end"],
    "sros": ["configure global", "port {P} ethernet mode hybrid", "port {P} ethernet encap-type dot1q",
             *two(lambda v: [f'router "Base" interface "v{v}" port {{P}}:{v}', f'router "Base" interface "v{v}" ipv4 primary address 10.0.{v}.1 prefix-length 24']), "commit"],
    "srl": ["enter candidate", "set / interface {P} vlan-tagging true",
            *two(lambda v: [f"set / interface {{P}} subinterface {v} vlan encap single-tagged vlan-id {v}",
                            f"set / interface {{P}} subinterface {v} ipv4 address 10.0.{v}.1/24", f"set / network-instance default interface {{P}}.{v}"]), "commit now"],
    "fortios": ["config system interface",
                *two(lambda v: [f'edit "VLAN{v}"', 'set vdom "root"', 'set interface "{P}"', f"set vlanid {v}", f"set ip 10.0.{v}.1 255.255.255.0", "next"]), "end"],
    "panos": ["configure", *two(lambda v: [f"set network interface ethernet {{P}} layer3 units {{P}}.{v} tag {v}",
                                           f"set network interface ethernet {{P}} layer3 units {{P}}.{v} ip 10.0.{v}.1/24"]), "commit"],
}
NO_VLAN20 = {
    "ios": ["enable", "configure terminal", "no interface {P}.20", "end"], "eos": ["enable", "configure", "no interface {P}.20", "end"],
    "nxos": ["configure terminal", "no interface {P}.20", "end"], "iosxr": ["configure", "no interface {P}.20", "commit", "end"],
    "vrp": ["system-view", "undo interface {P}.20", "return"], "junos": ["configure", "delete interfaces {P} unit 20", "commit and-quit"],
    "routeros": ["/interface vlan remove [find name=vlan20]"], "vyos": ["configure", "delete interfaces ethernet {P} vif 20", "commit", "exit"],
    "frr": ["configure terminal", "no interface {P}.20", "end"], "sros": ["configure global", 'delete router "Base" interface "v20"', "commit"],
    "srl": ["enter candidate", "delete / network-instance default interface {P}.20", "delete / interface {P} subinterface 20", "commit now"],
    "fortios": ["config system interface", 'delete "VLAN20"', "end"],
    "panos": ["configure", "delete network interface ethernet {P} layer3 units {P}.20", "commit"],
}


class Stick(Lab):
    """Router R1 on the trunk of switch SW; PC A in VLAN 10, PC B in VLAN 20."""

    def __init__(self, nos: str, gateways: bool = True):
        super().__init__()
        pack = next((d.id for d in device_index().values() if nos in ("fortios", "panos") and nos in (d.nos or [])), None)
        kind = {"kind": "firewall", "device_type_id": pack} if pack else {"kind": "router", "nos": nos, "seed_ports": True}
        self.n["R1"] = self.h.post("/api/nodes", json={"project_id": self.pid, "name": "R1", **kind}).json()
        self.p = next(i["name"] for i in self.n["R1"]["interfaces"] if i["type"] == "eth")
        self.node("SW", "ios", 4, kind="switch")
        for name, vlan in (("A", 10), ("B", 20)):
            self.host(name, f"10.0.{vlan}.5/24", f"10.0.{vlan}.1" if gateways else None)
        for n, (node, p) in enumerate((("R1", self.p), ("A", "eth0"), ("B", "eth0"))):
            self.link(node, p, "SW", port("ios", n))
        access = [x for n, v in ((1, 10), (2, 20)) for x in (f"interface {port('ios', n)}", "switchport mode access", f"switchport access vlan {v}")]
        self.cli("SW", "enable", "configure terminal", "vlan 10", "vlan 20", f"interface {port('ios', 0)}", "switchport mode trunk", *access, "end")

    def r1(self, lines):
        return self.cli("R1", *(x.replace("{P}", self.p) for x in lines))


@pytest.mark.parametrize("nos", STICK)
def test_two_vlans_over_one_trunk(nos):
    lab = Stick(nos)
    assert lab.ping("A", "10.0.20.5") == 0
    lab.r1(STICK[nos])
    assert (lab.ping("A", "10.0.10.1"), lab.ping("A", "10.0.20.5")) == (3, 3)
    lab.rebuild()
    assert lab.ping("A", "10.0.20.5") == 3
    lab.r1(NO_VLAN20[nos])
    assert (lab.ping("A", "10.0.10.1"), lab.ping("A", "10.0.20.5")) == (3, 0)


def test_a_port_without_the_vlan_drops_its_frames():
    """A router port that has the address itself, on a trunk whose VLAN 10 is tagged, answered as if there were no tag."""
    lab = Stick("ios")
    lab.r1(["enable", "configure terminal", "interface {P}", "ip address 10.0.10.1 255.255.255.0", "no shutdown", "end"])
    assert lab.ping("A", "10.0.10.1") == 0
    lab.cli("SW", "enable", "configure terminal", f"interface {port('ios', 0)}", "switchport trunk native vlan 10", "end")
    assert lab.ping("A", "10.0.10.1") == 3


def test_ios_order_native_vlan_and_shutdown():
    lab = Stick("ios")
    out = lab.r1(["enable", "configure terminal", "interface {P}", "no shutdown", "interface {P}.10", "ip address 10.0.10.1 255.255.255.0"])
    assert "only allowed if that" in out  # the VLAN comes first
    lab.r1(["encapsulation dot1Q 10 native", "ip address 10.0.10.1 255.255.255.0", "end"])
    assert lab.ping("A", "10.0.10.1") == 0  # untagged against a tagging switch
    lab.cli("SW", "enable", "configure terminal", f"interface {port('ios', 0)}", "switchport trunk native vlan 10", "end")
    assert lab.ping("A", "10.0.10.1") == 3
    lab.r1(["configure terminal", "interface {P}.10", "shutdown", "end"])
    assert lab.ping("A", "10.0.10.1") == 0
    assert "administratively down" in lab.r1(["show ip interface brief | include {P}.10"])


@pytest.mark.parametrize("nos", ["ios", "eos", "junos", "vrp", "routeros"])
def test_services_run_on_a_sub_interface(nos):
    """OSPF announces the VLANs to a neighbour that itself hangs on a VLAN of the trunk."""
    lab = Stick(nos)
    lab.r1(STICK[nos])
    lab.node("R2", "ios")
    lab.link("R2", port("ios", 0), "SW", port("ios", 3))
    lab.cli("SW", "enable", "configure terminal", f"interface {port('ios', 3)}", "switchport mode access", "switchport access vlan 20", "end")
    lab.cli("R2", "enable", "configure terminal", f"interface {port('ios', 0)}", "ip address 10.0.20.2 255.255.255.0", "no shutdown", "exit",
            "router ospf 1", "network 10.0.0.0 0.255.255.255 area 0", "end")
    lab.r1({"ios": ["enable", "configure terminal", "router ospf 1", "network 10.0.0.0 0.255.255.255 area 0", "end"],
            "eos": ["enable", "configure", "router ospf 1", "network 10.0.0.0/8 area 0", "end"],
            "junos": ["configure", "set protocols ospf area 0 interface {P}.10", "set protocols ospf area 0 interface {P}.20", "commit and-quit"],
            "vrp": ["system-view", "ospf 1", "area 0", "network 10.0.0.0 0.255.255.255", "return"],
            "routeros": ["/routing ospf instance add name=o router-id=1.1.1.1", "/routing ospf area add name=b instance=o area-id=0.0.0.0",
                         "/routing ospf interface-template add area=b networks=10.0.0.0/8"]}[nos])
    lab.run(60)
    assert ("10.0.10.0/24", "10.0.20.1") in {r[:2] for r in lab.routes("R2", "ospf")}
    lab.rebuild()
    lab.run(60)
    assert ("10.0.10.0/24", "10.0.20.1") in {r[:2] for r in lab.routes("R2", "ospf")}


def test_ios_nat_and_dhcp_on_sub_interfaces():
    lab = Stick("ios", gateways=False)
    lab.r1(STICK["ios"])
    lab.r1(["enable", "configure terminal", "ip dhcp pool V10", "network 10.0.10.0 255.255.255.0", "default-router 10.0.10.1", "exit",
            "interface {P}.10", "ip nat inside", "interface {P}.20", "ip nat outside", "exit", "access-list 1 permit 10.0.10.0 0.0.0.255",
            "ip nat inside source list 1 interface {P}.20 overload", "end"])
    lab.host("C", "10.0.10.77/24", "10.0.10.1")
    lab.link("C", "eth0", "SW", port("ios", 3))
    lab.cli("SW", "enable", "configure terminal", f"interface {port('ios', 3)}", "switchport mode access", "switchport access vlan 10", "end")
    assert lab.ping("C", "10.0.20.5") == 3  # B has no gateway: only a translated source can be answered
