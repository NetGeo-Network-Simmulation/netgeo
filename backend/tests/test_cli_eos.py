"""Arista EOS console depth (Slice 3.7): modes, configure sessions, abbreviation, errors, sim effects, show, pipes, json.

Lab: LEAF1 (``eos``, config-gen golden render as running config) cabled to SPINE over 10.0.1.0/31 (Ethernet1) and
to SPINE2 over 10.0.1.2/31 (Ethernet2); SPINE also owns 10.77.0.0/24 behind it; LEAF1 Ethernet10 goes to the access
switch SW1. Strings that stay UNVERIFIED are listed in ``engine/netstack/cli/eos.py``.
"""
from __future__ import annotations

import json

import pytest

from app.services import configgen
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.routing import Router
from engine.netstack.switching import Switch
from tests.test_configgen_golden import CASES, _node


def _lab(empty: bool = False):
    node = _node(*CASES["eos"])
    net = Network(seed=1)
    leaf = net.add_device(Router(node.name, nos="eos"))
    spine = net.add_device(Router("SPINE", nos="eos"))
    spine2 = net.add_device(Router("SPINE2", nos="eos"))
    sw = net.add_device(Switch("SW1", nos="eos"))
    net.connect("s1", net.add_iface(leaf, "Ethernet1", ["10.0.1.1/31"]), net.add_iface(spine, "Ethernet1", ["10.0.1.0/31"]))
    net.connect("s2", net.add_iface(leaf, "Ethernet2", ["10.0.1.3/31"]), net.add_iface(spine2, "Ethernet1", ["10.0.1.2/31"]))
    net.connect("acc", net.add_iface(leaf, "Ethernet10", []), net.add_iface(sw, "Ethernet1"))
    net.add_iface(leaf, "Loopback0", ["10.255.0.11/32"])
    net.add_iface(spine, "Ethernet2", ["10.77.0.1/24"])
    rc = configgen.running_config(node, "eos")
    if empty:
        rc = RunningConfig("", rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete)
    leaf.config_source = lambda: rc
    net.start()
    return CliSession(net, leaf), leaf, spine, sw, configgen.render(node, "eos")


@pytest.fixture
def lab():
    return _lab()


def _cfg(s: CliSession, *cmds: str) -> CliSession:
    if s.mode == "exec":
        s.execute("enable")
    if s.mode == "priv":
        s.execute("configure")
    for c in cmds:
        out = s.execute(c)
        assert out == "", f"{c!r} -> {out!r}"
    return s


def _priv(s: CliSession) -> CliSession:
    s.execute("enable")
    return s


def _run(s: CliSession) -> str:
    return s.execute(("do " if s.mode.startswith("config") else "") + "show running-config")


# ----------------------------- modes & prompts --------------------------------------
def test_user_priv_config_modes(lab):
    s = lab[0]
    assert s.prompt == "LEAF1>"
    s.execute("enable")
    assert s.prompt == "LEAF1#"
    assert s.execute("configure terminal") == ""          # EOS prints no banner
    assert s.prompt == "LEAF1(config)#"
    s.execute("end")
    assert s.prompt == "LEAF1#"
    s.execute("configure")
    assert s.prompt == "LEAF1(config)#"
    s.execute("exit")
    s.execute("disable")
    assert s.prompt == "LEAF1>"


def test_configure_needs_enable_with_the_eos_message(lab):
    s = lab[0]
    assert s.execute("configure terminal") == "% Invalid input (privileged mode required)\n"
    assert s.prompt == "LEAF1>"
    assert s.execute("show running-config").startswith("! target: Arista EOS")   # the 3.2 contract reads it unprivileged


@pytest.mark.parametrize(("cmds", "prompt"), [
    (["interface Ethernet1"], "LEAF1(config-if-Et1)#"),
    (["interface Loopback0"], "LEAF1(config-if-Lo0)#"),
    (["interface Vlan10"], "LEAF1(config-if-Vl10)#"),
    (["interface Port-Channel1"], "LEAF1(config-if-Po1)#"),
    (["interface Management1"], "LEAF1(config-if-Ma1)#"),
    (["router bgp 65101"], "LEAF1(config-router-bgp)#"),
    (["router bgp 65101", "address-family evpn"], "LEAF1(config-router-bgp-af)#"),
    (["router bgp 65101", "vrf CUST"], "LEAF1(config-router-bgp-vrf-CUST)#"),
    (["router bgp 65101", "vrf CUST", "address-family ipv4"], "LEAF1(config-router-bgp-vrf-CUST-af)#"),
    (["router ospf 1"], "LEAF1(config-router-ospf)#"),
    (["vlan 30"], "LEAF1(config-vlan-30)#"),
    (["vrf instance CUST"], "LEAF1(config-vrf-CUST)#"),
    (["ip access-list EDGE"], "LEAF1(config-acl-EDGE)#"),
    (["ip access-list standard MGMT"], "LEAF1(config-std-acl-MGMT)#"),
    (["route-map RM permit 10"], "LEAF1(config-route-map-RM)#"),
    (["management api http-commands"], "LEAF1(config-mgmt-api-http-cmds)#"),
    (["management ssh"], "LEAF1(config-mgmt-ssh)#"),
])
def test_sub_mode_prompts(lab, cmds, prompt):
    assert _cfg(lab[0], *cmds).prompt == prompt


def test_exit_pops_one_level_and_end_leaves_all(lab):
    s = _cfg(lab[0], "router bgp 65101", "vrf CUST", "address-family ipv4")
    for p in ("LEAF1(config-router-bgp-vrf-CUST)#", "LEAF1(config-router-bgp)#", "LEAF1(config)#", "LEAF1#"):
        s.execute("exit")
        assert s.prompt == p
    _cfg(s, "interface Loopback0")
    assert s.execute("end") == "" and s.prompt == "LEAF1#"
    _cfg(s, "interface Loopback0")
    assert s.execute("^Z") == "" and s.prompt == "LEAF1#"


def test_global_command_inside_a_submode_jumps_to_global(lab):
    s = _cfg(lab[0], "interface Loopback0", "router ospf 1")
    assert s.prompt == "LEAF1(config-router-ospf)#"
    s.execute("interface Ethernet1")
    assert s.prompt == "LEAF1(config-if-Et1)#"
    s.execute("hostname X1")
    assert s.prompt == "X1(config)#"


def test_do_and_show_work_from_config_modes(lab):
    s = _cfg(lab[0], "interface Ethernet1")
    assert "10.0.1.1/31" in s.execute("do show ip interface brief")
    assert s.prompt == "LEAF1(config-if-Et1)#"
    out = s.execute("show active")                       # only the open block
    assert out.splitlines()[0] == "interface Ethernet1" and "ip address 10.0.1.1/31" in out and "Ethernet2" not in out
    assert s.execute("show version | include Software") == "Software image version: 4.36.2F\n"


# ----------------------------- abbreviation & errors --------------------------------
def test_unique_prefix_abbreviation(lab):
    s = lab[0]
    assert s.execute("sh ip int br") == s.execute("show ip interface brief")
    assert s.execute("sh ru | i hostname") == "hostname LEAF1\n"
    s.execute("en")
    assert s.prompt == "LEAF1#"
    s.execute("conf t")
    s.execute("int et1")
    s.execute("sw")                                   # `switchport` is the unique match here
    assert s.prompt == "LEAF1(config-if-Et1)#"


def test_error_shapes(lab):
    s = _priv(lab[0])
    assert s.execute("con") == "% Ambiguous command\n"                # configure / connect (arista.com)
    assert s.execute("show") == "% Incomplete command\n"
    assert s.execute("frobnicate now") == "% Invalid input (at token 0: 'frobnicate')\n"
    assert s.execute("show ip foo") == "% Invalid input (at token 2: 'foo')\n"
    assert s.execute("ping") == "% Incomplete command\n"
    _cfg(s)
    assert s.execute("interface Ethernet99") == "% Invalid input (at token 1: 'Ethernet99')\n"
    s.execute("interface Ethernet1")
    assert s.execute("mtu 70000") == "% Invalid input (at token 1: '70000')\n"
    assert s.execute("mtu") == "% Incomplete command\n"
    assert s.execute("ip address 10.0.0.1/99") == "% Invalid input (at token 2: '10.0.0.1/99')\n"
    assert s.execute("no") == "% Incomplete command\n"
    assert s.execute("do show nothing") == "% Invalid input (at token 2: 'nothing')\n"
    assert s.execute("router bgp 65999") == "% BGP is already running with AS number 65101\n" or s.prompt.endswith("#")
    assert _run(s) == lab[4]                           # refused lines change nothing


def test_help_lists_next_keywords(lab):
    s = _cfg(lab[0])
    out = s.execute("router ?")
    assert "  bgp\n" in out and "  ospf\n" in out and "  isis\n" in out
    assert "<cr>" in lab[0].execute("do show version ?")


# ----------------------------- sim effects -------------------------------------------
def test_interface_address_shutdown_and_connected_route(lab):
    s, leaf, _, _, _ = lab
    _cfg(s, "interface Ethernet2", "ip address 10.9.9.1/24")
    assert [str(i) for i in leaf.interfaces["Ethernet2"].ips] == ["10.9.9.1/24"]
    assert "ip address 10.9.9.1/24" in _run(s) and "ip address 10.0.1.3/31" not in _run(s)
    assert "C        10.9.9.0/24 is directly connected, Ethernet2" in s.execute("do show ip route")
    s.execute("ip address 10.9.8.1 255.255.255.0")             # dotted mask is stored as a prefix length
    assert "ip address 10.9.8.1/24" in _run(s)
    s.execute("shutdown")
    assert leaf.interfaces["Ethernet2"].enabled is False and "   shutdown" in _run(s)
    s.execute("no shutdown")
    assert leaf.interfaces["Ethernet2"].enabled is True
    s.execute("no ip address")
    assert leaf.interfaces["Ethernet2"].ips == [] and "ip address 10.9.8.1/24" not in _run(s)
    s.execute("ipv6 address 2001:db8::1/64")
    assert [str(i) for i in leaf.interfaces["Ethernet2"].ips6] == ["2001:db8::1/64"]
    s.execute("no ipv6 address 2001:db8::1/64")
    assert leaf.interfaces["Ethernet2"].ips6 == []


def test_static_routes_global_and_vrf(lab):
    s, leaf, _, _, _ = lab
    _cfg(s, "ip route 10.77.0.0/24 10.0.1.0")
    assert any(r.source == "static" and str(r.prefix) == "10.77.0.0/24" for r in leaf.routes)
    assert "ip route 10.77.0.0/24 10.0.1.0" in _run(s)
    s.execute("ip route 10.88.0.0 255.255.255.0 10.0.1.0 20")  # mask form + distance operand
    assert "ip route 10.88.0.0/24 10.0.1.0 20" in _run(s)
    assert s.execute("ip route vrf NOPE 10.1.0.0/16 10.0.1.0") == "% VRF NOPE does not exist\n"
    s.execute("vrf instance CUST")
    s.execute("exit")
    assert s.execute("ip route vrf CUST 10.1.0.0/16 10.0.1.0") == ""
    assert "ip route vrf CUST 10.1.0.0/16 10.0.1.0" in _run(s)
    s.execute("no ip route 10.77.0.0/24 10.0.1.0")
    assert not any(str(r.prefix) == "10.77.0.0/24" for r in leaf.routes)
    assert "ip route 10.77.0.0/24" not in _run(s)
    s.execute("end")
    assert "! IP routing not enabled" not in s.execute("show ip route")


def test_switchport_effects_on_a_switch(lab):
    sw = lab[3]
    s = _cfg(CliSession(lab[0].net, sw), "interface Ethernet1", "switchport mode access", "switchport access vlan 10")
    assert (sw.interfaces["Ethernet1"].vlan_mode, sw.interfaces["Ethernet1"].access_vlan) == ("access", 10)
    s.execute("switchport mode trunk")
    s.execute("switchport trunk allowed vlan 10,20")
    assert sw.interfaces["Ethernet1"].trunk_vlans == {10, 20}
    assert "switchport trunk allowed vlan 10,20" in _run(s)
    s.execute("no switchport")                          # routed port: text only
    assert "   no switchport" in _run(s)
    s.execute("switchport")
    assert "   no switchport" not in _run(s)


def test_config_only_statements_are_stored_and_removable(lab):
    s = _cfg(lab[0], "router ospf 1", "router-id 10.255.0.11", "network 10.0.1.0/31 area 0", "passive-interface default",
             "exit", "vlan 30", "name BACKUP", "exit",
             "vrf instance CUST", "description customer", "exit",
             "ip access-list EDGE", "10 permit ip any any", "deny tcp any any eq 22", "exit",
             "route-map RM permit 10", "match ip address prefix-list X", "set local-preference 200", "exit",
             "management api http-commands", "protocol https", "no shutdown", "exit")
    text = _run(s)
    for line in ("router ospf 1", "   router-id 10.255.0.11", "   network 10.0.1.0/31 area 0", "   passive-interface default",
                 "vlan 30", "   name BACKUP", "vrf instance CUST", "   description customer",
                 "ip access-list EDGE", "   10 permit ip any any", "   deny tcp any any eq 22",
                 "route-map RM permit 10", "   match ip address prefix-list X", "management api http-commands",
                 "   protocol https"):
        assert line in text.splitlines(), line
    s.execute("no router ospf 1")
    s.execute("no vlan 30")
    s.execute("no ip access-list EDGE")
    text = _run(s)
    assert "router ospf" not in text and "vlan 30" not in text and "EDGE" not in text
    s.execute("router ospf 7")
    s.execute("network 10.0.0.0/8 area 0.0.0.1")
    assert s.execute("network 10.0.0.0 area 0") == "% Invalid input (at token 1: '10.0.0.0')\n"   # CIDR only
    s.execute("router-id nonsense")
    assert "nonsense" not in _run(s)


def test_bgp_blocks_vrf_and_address_families(lab):
    s = _cfg(lab[0], "router bgp 65101", "neighbor 10.0.1.4 remote-as 65000", "neighbor 10.0.1.4 update-source Loopback0",
             "network 10.99.0.0/24",
             "vrf CUST", "rd 65101:100", "route-target import evpn 65101:100", "route-target export vpn-ipv4 65101:100",
             "neighbor 10.0.1.6 remote-as 65200", "address-family ipv4", "neighbor 10.0.1.6 activate", "exit", "exit",
             "address-family vpn-ipv4", "neighbor 10.0.1.4 activate", "exit")
    lines = _run(s).splitlines()
    for line in ("   neighbor 10.0.1.4 remote-as 65000", "   neighbor 10.0.1.4 update-source Loopback0",
                 "   network 10.99.0.0/24", "   vrf CUST", "      rd 65101:100", "      route-target import evpn 65101:100",
                 "      route-target export vpn-ipv4 65101:100", "      neighbor 10.0.1.6 remote-as 65200",
                 "      address-family ipv4", "         neighbor 10.0.1.6 activate",
                 "   address-family vpn-ipv4", "      neighbor 10.0.1.4 activate"):
        assert line in lines, line
    assert not any("exit-address-family" in ln for ln in lines)       # EOS has none
    s.execute("neighbor 10.0.1.4 update-source Loopback1")           # a keyed statement is replaced in place
    assert _run(s).count("update-source") == 1 and "update-source Loopback1" in _run(s)
    s.execute("no neighbor 10.0.1.4")                                 # the peer leaves every address family too
    assert "10.0.1.4" not in _run(s)
    assert s.execute("neighbor 10.0.1.9 remote-as notanumber").startswith("% Invalid input")
    assert s.execute("route-target import evpn nonsense").startswith("% Invalid input")


def test_vrf_instance_and_interface_vrf(lab):
    s = _cfg(lab[0], "vrf instance CUST", "rd 65101:7", "exit", "ip routing vrf CUST", "interface Ethernet10", "vrf CUST")
    text = _run(s)
    assert "vrf instance CUST" in text and "   rd 65101:7" in text and "ip routing vrf CUST" in text
    assert "ip routing\n" in text                                    # `ip routing vrf` did not replace `ip routing`
    assert "   vrf CUST" in s.execute("do show running-config interfaces Ethernet10")
    s.execute("vrf OTHER")                                           # a single-valued statement: replaced
    assert "   vrf OTHER" in _run(s) and "   vrf CUST\n" not in _run(s).split("interface Ethernet10")[1].split("!")[0]
    s.execute("no ip routing vrf CUST")
    s.execute("no ip routing")
    assert "ip routing" not in _run(s).replace("ip routing vrf", "")


# ----------------------------- show ---------------------------------------------------
def test_show_running_config_variants(lab):
    s, _, _, _, render = lab
    assert s.execute("show running-config") == render
    one = s.execute("show running-config interfaces Ethernet1")
    assert one == "interface Ethernet1\n   no switchport\n   ip address 10.0.1.1/31\n   mtu 9214\n   no shutdown\n"
    assert s.execute("show running-config interfaces et1") == one
    assert "interface Vlan10" in s.execute("show running-config interfaces") and "router bgp" not in s.execute("show running-config interfaces")


def test_show_ip_interface_brief(lab):
    out = lab[0].execute("show ip interface brief").splitlines()
    assert out[0].split() == ["Interface", "IP", "Address", "Status", "Protocol", "MTU", "Owner"]
    rows = {ln.split()[0]: ln.split() for ln in out[2:]}
    assert rows["Ethernet1"][1:4] == ["10.0.1.1/31", "up", "up"] and rows["Ethernet1"][4] == "9214"
    assert rows["Ethernet10"][1] == "unassigned" and rows["Loopback0"][1] == "10.255.0.11/32"
    lab[0].execute("enable")
    _cfg(lab[0], "interface Ethernet2", "shutdown")
    assert any(ln.split()[:3] == ["Ethernet2", "10.0.1.3/31", "admin"] for ln in lab[0].execute("do show ip interface brief").splitlines())


def test_show_interfaces_and_status(lab):
    s = lab[0]
    status = {ln.split()[0]: ln.split() for ln in s.execute("show interfaces status").splitlines()[1:]}
    assert status["Et1"][1:3] == ["connected", "routed"] and "Lo0" not in status
    _cfg(s, "interface Ethernet2", "shutdown", "description uplink")
    assert "disabled" in s.execute("do show interfaces status | include Et2")
    out = s.execute("do show interfaces Ethernet1")
    assert out.splitlines()[0] == "Ethernet1 is up, line protocol is up (connected)"
    assert "Internet address is 10.0.1.1/31" in out and "IP MTU 9214 bytes" in out
    assert "administratively down" in s.execute("do show interfaces et2").splitlines()[0]
    assert "Description: uplink" in s.execute("do show interfaces et2")


def test_show_ip_route_eos_format(lab):
    s = _cfg(lab[0], "ip route 0.0.0.0/0 10.0.1.0", "ip route 10.77.0.0/24 10.0.1.0")
    out = s.execute("do show ip route")
    lines = out.splitlines()
    assert lines[0] == "VRF: default" and lines[1].startswith("Codes: C - connected, S - static, K - kernel")
    assert "Gateway of last resort:" in lines
    assert " S        0.0.0.0/0 [1/0] via 10.0.1.0" in lines
    assert " C        10.0.1.0/31 is directly connected, Ethernet1" in lines
    assert " S        10.77.0.0/24 [1/0] via 10.0.1.0" in lines
    assert not any("/32 is directly" in ln and "10.0.1." in ln for ln in lines)           # no local routes
    assert s.execute("do show ip route vrf NOPE") == "% VRF NOPE does not exist\n"
    assert lab[3].interfaces and CliSession(lab[0].net, lab[3]).execute("show ip route") == "! IP routing not enabled\n"


def test_show_ospf_bgp_vlan_arp_lldp_version(lab):
    s = lab[0]
    assert "BGP summary information for VRF default" in s.execute("show ip bgp summary")
    bgp = s.execute("show ip bgp summary").splitlines()
    assert bgp[1] == "Router identifier 10.255.0.11, local AS number 65101"
    assert any(ln.split()[:3] == ["10.0.1.0", "4", "65000"] and ln.split()[-1] == "Idle" for ln in bgp)
    assert s.execute("show ip bgp summary") == s.execute("show bgp summary")
    assert s.execute("show ip ospf neighbor") == ""
    vlan = s.execute("show vlan").splitlines()
    assert vlan[0].split() == ["VLAN", "Name", "Status", "Ports"]
    assert [ln.split()[:3] for ln in vlan[2:]] == [["1", "default", "active"], ["10", "WEB-TIER", "active"], ["20", "APP-TIER", "active"]]
    lldp = s.execute("show lldp neighbors")
    assert "Number of table inserts  : 3" in lldp
    assert any(ln.split()[:3] == ["Et1", "SPINE", "Ethernet1"] for ln in lldp.splitlines())
    s.execute("ping 10.0.1.0")
    assert s.execute("show arp").splitlines()[0].split()[0] == "Address" and "10.0.1.0" in s.execute("show arp")
    ver = s.execute("show version")
    assert ver.startswith("Arista ") and "Software image version: 4.36.2F" in ver and "no Arista image runs" in ver
    assert "Uptime:" in ver


def test_ospf_and_bgp_tables_read_the_sim(lab):
    from engine.netstack.protocols.bgp import BgpProcess
    from engine.netstack.protocols.ospf import OspfProcess
    net = Network(seed=2)
    a = net.add_device(Router("A", nos="eos"))
    b = net.add_device(Router("B", nos="eos"))
    net.connect("l", net.add_iface(a, "Ethernet1", ["10.0.0.1/30"]), net.add_iface(b, "Ethernet1", ["10.0.0.2/30"]))
    OspfProcess(a, router_id="1.1.1.1", hello_interval=0.5)
    OspfProcess(b, router_id="2.2.2.2", hello_interval=0.5)
    b1 = BgpProcess(a, asn=65000, router_id="1.1.1.1", keepalive_interval=1.0)
    b1.add_neighbor("10.0.0.2", 65001)
    b2 = BgpProcess(b, asn=65001, router_id="2.2.2.2", keepalive_interval=1.0)
    b2.add_neighbor("10.0.0.1", 65000)
    b2.advertise_network("198.51.100.0/24")
    net.start()
    net.run_for(20.0)
    out = CliSession(net, a).execute("show ip ospf neighbor").splitlines()
    assert out[0].split()[:2] == ["Neighbor", "ID"]
    assert out[1].split()[0] == "2.2.2.2" and "FULL" in out[1] and "10.0.0.2" in out[1] and out[1].split()[-1] == "Ethernet1"
    bgp = CliSession(net, a).execute("show ip bgp summary").splitlines()
    assert bgp[:3] == ["BGP summary information for VRF default", "Router identifier 1.1.1.1, local AS number 65000",
                       "Neighbor Status Codes: m - Under maintenance"]
    row = bgp[4].split()
    assert row[:3] == ["10.0.0.2", "4", "65001"] and "Estab" in row and row[-2:] == ["1", "1"]
    assert " B E      198.51.100.0/24 [200/1] via 10.0.0.2" in CliSession(net, a).execute("show ip route")
    lone = Network(seed=1)
    lr = lone.add_device(Router("lone", nos="eos"))
    assert CliSession(lone, lr).execute("show ip bgp summary") == "BGP inactive\n"


def test_ping_and_traceroute_linux_shape(lab):
    s = lab[0]
    out = s.execute("ping 10.0.1.0 repeat 3")
    lines = out.splitlines()
    assert lines[0] == "PING 10.0.1.0 (10.0.1.0) 72(100) bytes of data."
    assert [ln.split(":")[0] for ln in lines[1:4]] == ["80 bytes from 10.0.1.0"] * 3 and "icmp_seq=1 ttl=64 time=" in lines[1]
    assert "--- 10.0.1.0 ping statistics ---" in lines
    assert any(ln.startswith("3 packets transmitted, 3 received, 0% packet loss") for ln in lines)
    assert lines[-1].startswith("rtt min/avg/max/mdev = ")
    assert s.execute("ping vrf MGMT ip 10.0.1.0 repeat 1").splitlines()[0].startswith("PING 10.0.1.0")
    lost = s.execute("ping 10.250.250.250 repeat 2")
    assert "0 received" in lost and "100% packet loss" in lost or "Network is unreachable" in lost
    _cfg(s, "ip route 10.77.0.0/24 10.0.1.0")
    tr = s.execute("do traceroute 10.77.0.1").splitlines()
    assert tr[0] == "traceroute to 10.77.0.1 (10.77.0.1), 30 hops max, 60 byte packets"
    assert tr[1].split()[:3] == ["1", "10.77.0.1", "(10.77.0.1)"] and tr[1].endswith(" ms")
    s.execute("end")
    assert s.execute("ping nosuchhost") == "ping: unknown host nosuchhost\n"


# ----------------------------- pipes & json ------------------------------------------
def test_pipes(lab):
    s = lab[0]
    assert s.execute("show running-config | include router-id") == "   router-id 10.255.0.11\n"
    exc = s.execute("show running-config | exclude ^!")
    assert "!" not in exc.splitlines()[0] and "hostname LEAF1" in exc
    assert s.execute("show running-config | begin router bgp").startswith("router bgp 65101\n")
    sec = s.execute("show running-config | section interface Ethernet1$")
    assert sec == "interface Ethernet1\n   no switchport\n   ip address 10.0.1.1/31\n   mtu 9214\n   no shutdown\n"
    assert s.execute("show version | no-more") == s.execute("show version")
    assert s.execute("show version | frob") == "% Invalid input (at token 3: 'frob')\n"
    assert s.execute("show version | include") == "% Incomplete command\n"
    assert s.execute("show version | include (") == "% Invalid regular expression\n"
    assert s.execute("show running-config | in vlan 1|vlan 2").count("\n") == 4     # a `|` in the regex is the regex's


def test_json_version_and_ip_interface_brief(lab):
    s = lab[0]
    v = json.loads(s.execute("show version | json"))
    assert {"modelName", "version", "architecture", "systemMacAddress", "uptime", "memTotal", "memFree"} <= set(v)
    assert v["version"] == "4.36.2F" and v["mfgName"] == "Arista"
    brief = json.loads(s.execute("show ip interface brief | json"))["interfaces"]
    e1 = brief["Ethernet1"]
    assert e1["interfaceAddress"]["ipAddr"] == {"address": "10.0.1.1", "maskLen": 31}
    assert (e1["interfaceStatus"], e1["lineProtocolStatus"], e1["mtu"], e1["name"]) == ("connected", "up", 9214, "Ethernet1")
    assert brief["Ethernet10"]["interfaceAddress"]["ipAddr"]["address"] == "0.0.0.0"
    assert s.execute("show ip interface brief | json").startswith('{\n    "interfaces"')   # 4-space indent
    st = json.loads(s.execute("show interfaces status | json"))["interfaceStatuses"]
    assert st["Ethernet1"]["interfaceStatus"] == "connected"
    vl = json.loads(s.execute("show vlan | json"))["vlans"]
    assert vl["10"]["name"] == "WEB-TIER" and vl["1"]["name"] == "default"
    assert s.execute("show arp | json") == "% This is an unconverted command\n"
    assert json.loads(s.execute("sh ver | j"))["version"] == "4.36.2F"
    _cfg(s)
    assert json.loads(s.execute("do show version | json"))["modelName"]


# ----------------------------- persistence ---------------------------------------------
def test_write_memory_and_startup_config(lab):
    s, leaf, _, _, _ = lab
    assert s.execute("show startup-config") == "! No startup-config\n"
    _cfg(s, "hostname EDGE9")
    s.execute("end")
    assert s.execute("write memory") == "Copy completed successfully.\n"
    assert "hostname EDGE9" in s.execute("show startup-config")
    s.execute("configure")
    s.execute("hostname EDGE10")
    s.execute("end")
    assert s.execute("copy running-config startup-config") == "Copy completed successfully.\n"
    assert "hostname EDGE10" in leaf.startup_config
    assert s.execute("write") == "Copy completed successfully.\n"


# ----------------------------- configure sessions ---------------------------------------
def test_plain_configure_applies_at_once(lab):
    s, leaf, *_ = lab
    _cfg(s, "interface Ethernet2", "ip address 10.9.9.1/24")
    assert str(leaf.interfaces["Ethernet2"].ips[0]) == "10.9.9.1/24"      # no commit needed


def test_session_isolates_diffs_then_commits_to_the_sim(lab):
    s, leaf, _, _, render = lab
    s.execute("enable")
    assert s.execute("configure session") == ""
    assert s.prompt == "LEAF1(config-s-sess-1)#"                           # arista.com: no name -> sess-1
    for cmd in ("interface Ethernet2", "ip address 10.9.9.1/24", "exit", "vlan 30", "name X", "exit",
                "ip route 10.77.0.0/24 10.0.1.0", "hostname LEAF9"):
        assert s.execute(cmd) == "", cmd
    assert s.prompt == "LEAF1(config-s-sess-1)#"                           # the running hostname until commit
    assert [str(i) for i in leaf.interfaces["Ethernet2"].ips] == ["10.0.1.3/31"]     # sim untouched
    assert not any(str(r.prefix) == "10.77.0.0/24" for r in leaf.routes)
    assert s.execute("show running-config") == render                       # running config untouched
    cand = s.execute("show session-config")
    assert "hostname LEAF9" in cand and "ip address 10.9.9.1/24" in cand and "vlan 30" in cand
    diff = s.execute("show session-config diffs").splitlines()
    assert diff[:2] == ["--- system:/running-config", "+++ session:/sess-1-session-config"]
    assert "-hostname LEAF1" in diff and "+hostname LEAF9" in diff and "+vlan 30" in diff and "+ip route 10.77.0.0/24 10.0.1.0" in diff
    assert "-   ip address 10.0.1.3/31" in diff and "+   ip address 10.9.9.1/24" in diff
    assert s.execute("commit") == "" and s.prompt == "LEAF9#"
    assert [str(i) for i in leaf.interfaces["Ethernet2"].ips] == ["10.9.9.1/24"]     # now in the sim
    assert any(str(r.prefix) == "10.77.0.0/24" for r in leaf.routes)
    assert s.execute("show running-config") == cand
    assert "completed" in s.execute("show configuration sessions")
    assert s.execute("show session-config diffs") == "% Not in a configuration session\n"


def test_session_abort_discards_and_exit_keeps_pending(lab):
    s, leaf, _, _, render = lab
    s.execute("enable")
    s.execute("configure session work")
    assert s.prompt == "LEAF1(config-s-work)#"
    s.execute("hostname NEW")
    s.execute("interface Ethernet2")
    assert s.prompt == "LEAF1(config-s-work-if-Et2)#"
    s.execute("shutdown")
    assert leaf.interfaces["Ethernet2"].enabled is True
    s.execute("end")                                                         # leaves, session stays pending
    assert s.prompt == "LEAF1#"
    table = s.execute("show configuration sessions")
    assert table.startswith("Maximum number of completed sessions: 10\nMaximum number of pending sessions: 5\n")
    assert "work       pending" in table
    s.execute("configure session work")                                      # resumes with its candidate
    assert "hostname NEW" in s.execute("show session-config")
    assert s.execute("abort") == "" and s.prompt == "LEAF1#"
    assert "work" not in s.execute("show configuration sessions")
    assert s.execute("show running-config") == render and leaf.interfaces["Ethernet2"].enabled is True
    s.execute("configure session work")                                      # a fresh one again
    assert s.execute("show session-config") == render


def test_session_name_prompt_is_six_chars_and_sessions_are_device_wide(lab):
    s = lab[0]
    s.execute("enable")
    s.execute("configure session maintenance-window")
    assert s.prompt == "LEAF1(config-s-mainte)#"
    s.execute("hostname FROM-SESSION")
    s.execute("exit")
    other = CliSession(s.net, lab[1])                                        # a second console on the same device
    other.execute("enable")
    other.execute("configure session maintenance-window")
    assert "hostname FROM-SESSION" in other.execute("show session-config")
    assert other.execute("show session-config named maintenance-window").count("hostname") == 1
    assert s.execute("show session-config named nothing") == "% Session nothing not found\n"
    assert s.execute("configure session bad/name") == "% Invalid input (at token 2: 'bad/name')\n"


def test_session_only_commands_are_invalid_outside_a_session(lab):
    s = _cfg(lab[0])
    assert s.execute("commit").startswith("% Invalid input")
    assert s.execute("abort").startswith("% Invalid input")


def test_session_rejects_bad_commands_and_does_not_log_them(lab):
    s = lab[0]
    s.execute("enable")
    s.execute("configure session s2")
    s.execute("interface Ethernet2")
    assert s.execute("mtu 99999").startswith("% Invalid input")
    s.execute("mtu 9000")
    s.execute("end")
    s.execute("configure session s2")
    assert s.execute("commit timer 00:05:00").startswith("! NetGeo: commit timer accepted")
    s.execute("configure session s3")
    assert s.execute("commit timer later").startswith("% Invalid input")
    note = s.execute("commit timer 01:00:00")
    assert note.startswith("! NetGeo: commit timer accepted") and "never rolls back" in note
    assert s.prompt == "LEAF1#"                                              # arista.com: back to `switch#`
    assert "   mtu 9000" in s.execute("show running-config interfaces Ethernet2")


def test_session_overwrites_later_running_config_edits_on_commit(lab):
    s = lab[0]
    s.execute("enable")
    s.execute("configure session overw")
    s.execute("hostname FROM-SESSION")
    s.execute("exit")
    _cfg(s, "vlan 77")                                                       # a plain edit made while the session waits
    s.execute("end")
    s.execute("configure session overw")
    s.execute("commit")
    run = s.execute("show running-config")
    assert "hostname FROM-SESSION" in run and "vlan 77" not in run           # arista.com: commit replaces the running config


# ----------------------------- running-config round trip ---------------------------------
def test_edited_running_config_pastes_back_identically(lab):
    s = lab[0]
    _cfg(s, "hostname EDGE1", "interface Ethernet2", "ip address 10.9.9.1/24", "description to spine2", "exit",
         "vlan 30", "name BACKUP", "exit", "vrf instance CUST", "exit", "ip routing vrf CUST",
         "ip route 10.77.0.0/24 10.0.1.0", "ip route vrf CUST 10.1.0.0/16 10.0.1.0",
         "router ospf 1", "router-id 10.255.0.11", "network 10.0.1.0/31 area 0", "exit",
         "router bgp 65101", "neighbor 10.0.1.9 remote-as 65009", "vrf CUST", "rd 65101:100",
         "route-target import evpn 65101:100", "address-family ipv4", "neighbor 10.0.1.9 activate", "end")
    edited = s.execute("show running-config")
    # 1. paste onto the live device: a no-op
    s.execute("configure")
    assert s.execute(edited) == ""
    s.execute("end")
    assert s.execute("show running-config") == edited
    # 2. paste onto an empty device: the same statements
    empty, *_ = _lab(empty=True)
    empty.execute("enable")
    empty.execute("configure")
    out = empty.execute(edited)
    assert "Invalid" not in out, out
    empty.execute("end")
    want = RunningConfig(edited, empty.runcfg.shapes, empty.runcfg.comment, empty.runcfg.trailer).statements()
    assert empty.runcfg.statements() == {k for k in want if k[1] != "end"}
    # 3. stripped indentation lands in the same blocks
    third, *_ = _lab(empty=True)
    third.execute("enable")
    third.execute("configure")
    third.execute("\n".join(ln.strip() for ln in edited.splitlines()))
    third.execute("end")
    assert third.runcfg.statements() == empty.runcfg.statements()


def test_session_commit_round_trips_with_a_plain_paste(lab):
    s = lab[0]
    s.execute("enable")
    s.execute("configure session rt")
    for c in ("vlan 40", "name RT", "exit", "interface Ethernet2", "mtu 9000", "exit"):
        s.execute(c)
    s.execute("commit")
    committed = s.execute("show running-config")
    other, *_ = _lab(empty=True)
    other.execute("enable")
    other.execute("configure")
    other.execute(committed)
    other.execute("end")
    assert other.runcfg.statements() == RunningConfig(committed, other.runcfg.shapes, "!", "end").statements() - {((), "end")}


def test_dialect_is_registered_and_bare_device_gets_a_config():
    from engine.netstack.cli.dialects import for_nos
    assert for_nos("eos").name == "eos" and for_nos("eos").step == 3
    net = Network(seed=1)
    r = net.add_device(Router("R1", nos="eos"))
    net.add_iface(r, "Ethernet1", ["10.0.0.1/24"])
    net.start()
    s = CliSession(net, r)
    assert s.execute("show running-config") == "!\nhostname R1\n!\nend\n"
    _cfg(s, "interface Ethernet1", "mtu 1500")
    assert "interface Ethernet1\n   mtu 1500\n" in s.execute("do show running-config")
