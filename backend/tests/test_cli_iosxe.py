"""Cisco IOS-XE console depth (Slice 3.4): modes, abbreviation, errors, sim effects, show, pipes.

Lab: PE1 (``ios``, config-gen golden render as running config) cabled to P over 10.0.12.0/30,
P also owns 10.77.0.0/24 behind it; PE1 Gi0/0/1 goes to the access switch SW1. Strings that
stay UNVERIFIED are listed in ``engine/netstack/cli/iosxe.py``.
"""
from __future__ import annotations

import re
from ipaddress import IPv4Interface, IPv4Network

import pytest

from app.services import configgen
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.protocols.bgp import BgpProcess
from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.routing import Router, Vrf
from engine.netstack.switching import Switch
from tests.test_configgen_golden import CASES, _node


def _lab(empty: bool = False):
    node = _node(*CASES["ios"])
    net = Network(seed=1)
    pe = net.add_device(Router(node.name, nos="ios"))
    p = net.add_device(Router("P", nos="ios"))
    sw = net.add_device(Switch("SW1", nos="ios"))
    net.connect("core", net.add_iface(pe, "GigabitEthernet0/0/0", ["10.0.12.1/30"]),
                net.add_iface(p, "GigabitEthernet0/0/0", ["10.0.12.2/30"]))
    net.connect("acc", net.add_iface(pe, "GigabitEthernet0/0/1", []), net.add_iface(sw, "GigabitEthernet1/0/1"))
    net.connect("acc2", net.add_iface(sw, "GigabitEthernet1/0/2"),
                net.add_iface(net.add_device(Router("R9", nos="ios")), "GigabitEthernet0/0", ["10.5.5.1/24"]))
    net.add_iface(pe, "Loopback0", ["10.255.255.1/32"])
    net.add_iface(p, "GigabitEthernet0/0/1", ["10.77.0.1/24"])
    rc = configgen.running_config(node, "ios")
    if empty:
        rc = RunningConfig("", rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete)
    pe.config_source = lambda: rc
    net.start()
    return CliSession(net, pe), pe, p, sw, configgen.render(node, "ios")


@pytest.fixture
def lab():
    return _lab()


def _priv(s: CliSession) -> CliSession:
    s.execute("enable")
    return s


def _cfg(s: CliSession, *cmds: str) -> CliSession:
    _priv(s)
    s.execute("conf t")
    for c in cmds:
        out = s.execute(c)
        assert out == "", f"{c!r} -> {out!r}"
    return s


def _run(s: CliSession) -> str:
    if s.mode == "exec":
        _priv(s)
    return s.execute(("do " if s.mode.startswith("config") else "") + "show running-config")


# ----------------------------- modes & prompts --------------------------------------
def test_user_priv_config_modes(lab):
    s = lab[0]
    assert s.prompt == "PE1>"
    s.execute("enable")
    assert s.prompt == "PE1#"
    assert s.execute("conf t") == "Enter configuration commands, one per line.  End with CNTL/Z.\n"
    assert s.prompt == "PE1(config)#"
    s.execute("end")
    assert s.prompt == "PE1#"
    s.execute("disable")
    assert s.prompt == "PE1>"


def test_configure_needs_enable(lab):
    s = lab[0]
    out = s.execute("configure terminal")
    assert out == " " * len("PE1>") + "^\n% Invalid input detected at '^' marker.\n"
    assert s.prompt == "PE1>"


@pytest.mark.parametrize(("cmds", "prompt"), [
    (["interface g0/0/0"], "PE1(config-if)#"),
    (["router ospf 1"], "PE1(config-router)#"),
    (["router bgp 65000"], "PE1(config-router)#"),
    (["router bgp 65000", "address-family ipv4 unicast"], "PE1(config-router-af)#"),
    (["vrf definition CUST-A"], "PE1(config-vrf)#"),
    (["vrf definition CUST-A", "address-family ipv4"], "PE1(config-vrf-af)#"),
    (["vlan 20"], "PE1(config-vlan)#"),
    (["line vty 0 4"], "PE1(config-line)#"),
    (["ip access-list standard MGMT"], "PE1(config-std-nacl)#"),
    (["ip access-list extended EDGE"], "PE1(config-ext-nacl)#"),
    (["route-map RM permit 10"], "PE1(config-route-map)#"),
])
def test_sub_mode_prompts(lab, cmds, prompt):
    s = _cfg(lab[0], *cmds)
    assert s.prompt == prompt


def test_exit_pops_one_level_and_end_leaves_all(lab):
    s = _cfg(lab[0], "router bgp 65000", "address-family ipv4 unicast")
    s.execute("exit")
    assert s.prompt == "PE1(config-router)#"
    s.execute("exit")
    assert s.prompt == "PE1(config)#"
    s.execute("exit")
    assert s.prompt == "PE1#"
    _cfg(s, "interface Loopback0")
    assert s.execute("end") == "" and s.prompt == "PE1#"
    _cfg(s, "interface Loopback0")
    assert s.execute("^Z") == "" and s.prompt == "PE1#"      # Ctrl-Z is `end`


def test_global_command_inside_a_submode_jumps_to_global(lab):
    s = _cfg(lab[0], "interface Loopback0", "router ospf 1")
    assert s.prompt == "PE1(config-router)#"
    s.execute("interface g0/0/1")
    assert s.prompt == "PE1(config-if)#"
    s.execute("hostname X1")
    assert s.prompt == "X1(config)#"


def test_do_runs_exec_commands_from_config(lab):
    s = _cfg(lab[0], "interface g0/0/0")
    out = s.execute("do show ip interface brief")
    assert out.startswith("Interface") and "10.0.12.1" in out
    assert s.prompt == "PE1(config-if)#"
    assert "hostname PE1" in s.execute("do sh run | include hostname")
    bad = s.execute("do show frob")
    assert bad.splitlines()[0] == " " * (len("PE1(config-if)#") + len("do show ")) + "^"


def test_exec_exit_and_help():
    s = _lab()[0]
    assert s.execute("exit") == ""
    out = s.execute("show ip ?")
    assert "interface" in out and "route" in out
    assert "<cr>" in s.execute("show version ?")
    assert s.execute("sh?").split() == ["show"]


# ----------------------------- abbreviation & errors ---------------------------------
def test_abbreviations_reach_the_same_output(lab):
    s = _priv(lab[0])
    assert s.execute("sh ip int br") == s.execute("show ip interface brief")
    assert s.execute("show ip ro") == s.execute("show ip route")
    assert s.execute("sh run") == s.execute("show running-config")
    assert s.execute("sh int gi0/0/0") == s.execute("show interfaces GigabitEthernet0/0/0")
    assert s.execute("sh ip bgp sum") == s.execute("show ip bgp summary")
    s.execute("conf t")
    s.execute("int g0/0/0")
    assert s.prompt == "PE1(config-if)#"
    s.execute("exit")
    s.execute("interface gigabitethernet 0/0/1")           # name and number as two words
    assert s.prompt == "PE1(config-if)#"
    s.execute("int lo0")
    assert s.prompt == "PE1(config-if)#" and "interface Loopback0" in s.runcfg.text()


def test_ambiguous_command_quotes_the_line(lab):
    s = _priv(lab[0])
    assert s.execute("s") == '% Ambiguous command: "s"\n'
    assert s.execute("sh ip r") == '% Ambiguous command: "sh ip r"\n'
    assert s.execute("t") == '% Ambiguous command: "t"\n'
    _cfg(s)
    assert s.execute("en") == '% Ambiguous command: "en"\n'          # end | enable
    assert s.prompt == "PE1(config)#"


def test_invalid_input_caret_sits_under_the_bad_word(lab):
    s = _priv(lab[0])
    for line, col in (("frobnicate", 0), ("sh ip frob", 6), ("show frob now", 5), ("ping", None)):
        out = s.execute(line)
        if col is None:
            assert out == "% Incomplete command.\n"
            continue
        caret, msg = out.splitlines()
        assert msg == "% Invalid input detected at '^' marker."
        assert caret == " " * (len("PE1#") + col) + "^", (line, caret)
    _cfg(s)
    caret, _ = s.execute("interface frob").splitlines()
    assert caret == " " * (len("PE1(config)#") + len("interface ")) + "^"
    caret, _ = s.execute("ip address 1.1.1.1 255.255.255.0").splitlines()      # not valid in global
    assert caret == " " * (len("PE1(config)#") + 3) + "^"
    assert s.prompt == "PE1(config)#"


def test_incomplete_commands(lab):
    s = _cfg(lab[0])
    for line in ("hostname", "interface", "router ospf", "router bgp", "vlan", "ip route", "route-map",
                 "ip access-list extended", "vrf definition"):
        assert s.execute(line) == "% Incomplete command.\n", line
    s.execute("end")
    for line in ("show ip", "show", "traceroute", "ping", "show running-config interface"):
        assert s.execute(line) == "% Incomplete command.\n", line


def test_bad_arguments_are_invalid_input_at_the_argument(lab):
    s = _cfg(lab[0], "interface g0/0/1")
    pre = len("PE1(config-if)#")
    caret, _ = s.execute("ip address 300.1.1.1 255.255.255.0").splitlines()
    assert caret == " " * (pre + len("ip address ")) + "^"
    caret, _ = s.execute("ip address 10.1.1.1 255.0.255.0").splitlines()
    assert caret == " " * (pre + len("ip address 10.1.1.1 ")) + "^"
    assert s.execute("ip address 10.1.1.1") == "% Incomplete command.\n"
    assert s.execute("switchport access vlan 5000").endswith("% Invalid input detected at '^' marker.\n")
    assert s.execute("ipv6 address nonsense").endswith("% Invalid input detected at '^' marker.\n")
    s.execute("exit")
    s.execute("router ospf 1")
    assert "Invalid input" in s.execute("router-id 1.2.3")
    assert "Invalid input" in s.execute("network 10.0.0.0 0.0.0.5 area 0")       # not a wildcard mask
    assert s.execute("router bgp 65000") == ""                                   # same AS: just enters it
    s.execute("exit")
    assert s.execute("router bgp 65001") == "BGP is already running; AS is 65000\n"
    assert "Invalid input" in s.execute("interface GigabitEthernet9/9/9")


# ----------------------------- sim effects -------------------------------------------
def test_ip_address_changes_the_sim_and_the_route_table(lab):
    s, pe, *_ = lab
    _cfg(s, "interface g0/0/0", "ip address 10.0.12.1 255.255.255.0")
    assert pe.interfaces["GigabitEthernet0/0/0"].ips == [IPv4Interface("10.0.12.1/24")]
    assert any(r.prefix == IPv4Network("10.0.12.0/24") and r.source == "connected" for r in pe.routes)
    assert not any(r.prefix == IPv4Network("10.0.12.0/30") for r in pe.routes)
    assert "ip address 10.0.12.1 255.255.255.0" in _run(s)
    assert "ip address 10.0.12.1 255.255.255.252" not in _run(s)            # replaced, not duplicated
    s.execute("ip address 10.9.9.1 255.255.255.0 secondary")
    assert len(pe.interfaces["GigabitEthernet0/0/0"].ips) == 2
    s.execute("no ip address 10.9.9.1 255.255.255.0 secondary")
    assert len(pe.interfaces["GigabitEthernet0/0/0"].ips) == 1
    s.execute("no ip address")
    assert pe.interfaces["GigabitEthernet0/0/0"].ips == []
    assert not any(r.iface_name == "GigabitEthernet0/0/0" for r in pe.routes)
    assert " no ip address" in _run(s).split("interface GigabitEthernet0/0/0")[1].split("!")[0]
    s.execute("ip address 10.0.12.1 255.255.255.252")
    assert pe.interfaces["GigabitEthernet0/0/0"].ips == [IPv4Interface("10.0.12.1/30")]


def test_ipv6_address_and_shutdown_state(lab):
    s, pe, *_ = lab
    _cfg(s, "interface g0/0/0", "ipv6 address 2001:db8:12::1/64")
    gi = pe.interfaces["GigabitEthernet0/0/0"]
    assert [str(i) for i in gi.ips6] == ["2001:db8:12::1/64"]
    assert "ipv6 address 2001:db8:12::1/64" in _run(s)
    s.execute("no ipv6 address 2001:db8:12::1/64")
    assert gi.ips6 == []
    assert s.execute("shutdown") == "" and gi.enabled is False
    assert " shutdown" in _run(s) and " no shutdown" not in _run(s).split("interface GigabitEthernet0/0/0")[1].split("!")[0]
    s.execute("end")
    assert "administratively down" in s.execute("show ip interface brief")
    _cfg(s, "interface g0/0/0")
    s.execute("no shutdown")
    assert gi.enabled is True
    assert " no shutdown" in _run(s).split("interface GigabitEthernet0/0/0")[1].split("!")[0]


def test_static_routes_global_and_vrf(lab):
    s, pe, *_ = lab
    _cfg(s, "ip route 10.77.0.0 255.255.255.0 10.0.12.2")
    r = next(r for r in pe.routes if r.source == "static" and str(r.prefix) == "10.77.0.0/24")
    assert str(r.next_hop) == "10.0.12.2"
    s.execute("ip route 10.77.0.0 255.255.255.0 10.0.12.2")                  # repeat: no second route
    assert sum(1 for r in pe.routes if str(r.prefix) == "10.77.0.0/24") == 1
    assert "ip route 10.77.0.0 255.255.255.0 10.0.12.2" in _run(s)
    s.execute("end")
    assert "Success rate is 100 percent (5/5)" in s.execute("ping 10.77.0.1")   # the sim really forwards
    _cfg(s)
    assert s.execute("ip route 10.1.0.0 255.255.255.7 10.0.12.2").endswith("% Invalid input detected at '^' marker.\n")
    assert s.execute("ip route 10.1.0.1 255.255.255.0 10.0.12.2") == "% Inconsistent address and mask\n"
    s.execute("no ip route 10.77.0.0 255.255.255.0")
    assert not any(r.source == "static" for r in pe.routes)
    assert "ip route 10.77.0.0" not in _run(s)
    assert s.execute("ip route vrf NOPE 10.1.0.0 255.255.0.0 10.0.12.2").startswith("% IP routing table VRF NOPE")
    pe.vrfs["CUST-A"] = Vrf("CUST-A")
    s.execute("ip route vrf CUST-A 172.16.0.0 255.255.0.0 10.0.12.2")
    assert [str(x.prefix) for x in pe.vrfs["CUST-A"].routes] == ["172.16.0.0/16"]
    assert "ip route vrf CUST-A 172.16.0.0 255.255.0.0 10.0.12.2" in _run(s)
    s.execute("no ip route vrf CUST-A 172.16.0.0 255.255.0.0")
    assert pe.vrfs["CUST-A"].routes == [] and "172.16.0.0" not in _run(s)


def test_ipv6_static_route(lab):
    s, pe, *_ = lab
    _cfg(s, "ipv6 route 2001:db8:77::/48 2001:db8:12::2")
    assert [str(r.prefix) for r in pe.routes6 if r.source == "static"] == ["2001:db8:77::/48"]
    assert "ipv6 route 2001:db8:77::/48 2001:db8:12::2" in _run(s)
    s.execute("no ipv6 route 2001:db8:77::/48")
    assert not [r for r in pe.routes6 if r.source == "static"]


def test_switchport_commands_reach_the_sim():
    s, _, _, sw, _ = _lab()
    c = CliSession(s.net, sw)
    gi = sw.interfaces["GigabitEthernet1/0/1"]
    _cfg(c, "interface gi1/0/1", "switchport mode trunk", "switchport trunk allowed vlan 10,20,30-32")
    assert gi.vlan_mode == "trunk" and gi.trunk_vlans == {10, 20, 30, 31, 32}
    c.execute("switchport trunk allowed vlan add 40")
    c.execute("switchport trunk allowed vlan remove 20,31")
    assert gi.trunk_vlans == {10, 30, 32, 40}
    text = _run(c)
    assert " switchport trunk allowed vlan 10,30,32,40" in text
    assert text.count("switchport trunk allowed vlan") == 1
    c.execute("switchport trunk native vlan 99")
    assert gi.native_vlan == 99
    c.execute("no switchport trunk allowed vlan")
    assert gi.trunk_vlans is None
    c.execute("switchport mode access")
    c.execute("switchport access vlan 20")
    assert gi.vlan_mode == "access" and gi.access_vlan == 20
    assert " switchport access vlan 20" in _run(c)
    c.execute("no switchport access vlan")
    assert gi.access_vlan == 1
    assert "switchport access vlan" not in _run(c)


# ----------------------------- config that only changes the running config ----------
def test_hostname_changes_prompt_and_config_only(lab):
    s, pe, *_ = lab
    _cfg(s, "hostname core-1")
    assert s.prompt == "core-1(config)#"
    assert pe.name == "PE1"
    text = _run(s)
    assert text.count("hostname ") == 1 and "hostname core-1" in text


def test_ospf_statements_are_running_config_only(lab):
    s, *_ = lab
    _cfg(s, "router ospf 1", "router-id 10.9.9.9", "network 10.5.0.0 0.0.255.255 area 1",
         "passive-interface Loopback0", "default-information originate")
    assert "not simulated" in s.execute("auto-cost reference-bandwidth 10000")
    text = _run(s)
    block = text.split("router ospf 1\n")[1].split("!")[0].splitlines()
    assert " router-id 10.9.9.9" in block and " router-id 10.255.255.1" not in block
    assert " network 10.5.0.0 0.0.255.255 area 1" in block
    assert " passive-interface Loopback0" in block
    assert " default-information originate" in block
    s.execute("no passive-interface Loopback0")
    s.execute("no network 10.5.0.0 0.0.255.255 area 1")
    assert " passive-interface" not in _run(s) and "area 1" not in _run(s)


def test_bgp_statements_and_address_families(lab):
    s, *_ = lab
    _cfg(s, "router bgp 65000", "neighbor 192.0.2.9 remote-as 65009", "neighbor 192.0.2.9 description edge peer",
         "network 198.51.100.0 mask 255.255.255.0", "address-family vpnv4", "neighbor 192.0.2.9 activate",
         "neighbor 192.0.2.9 send-community extended", "exit-address-family")
    assert s.prompt == "PE1(config-router)#"
    text = _run(s)
    assert " neighbor 192.0.2.9 remote-as 65009" in text
    assert " neighbor 192.0.2.9 description edge peer" in text
    assert " network 198.51.100.0 mask 255.255.255.0" in text
    af = text.split(" address-family vpnv4\n")[1].splitlines()
    assert af[:3] == ["  neighbor 192.0.2.9 activate", "  neighbor 192.0.2.9 send-community extended",
                      " exit-address-family"]
    assert text.count(" exit-address-family") == 3                          # vrf CUST-A, bgp ipv4 unicast, vpnv4
    s.execute("neighbor 192.0.2.9 remote-as 65010")
    assert text.count("remote-as 65009") == 1 and "remote-as 65009" not in _run(s)
    s.execute("no neighbor 192.0.2.9")
    assert "192.0.2.9" not in _run(s)
    s.execute("address-family ipv4 vrf CUST-A")
    assert s.prompt == "PE1(config-router-af)#"
    s.execute("exit")                                   # `exit` closes the block like exit-address-family
    assert " exit-address-family" in _run(s).split(" address-family ipv4 vrf CUST-A\n")[1].splitlines()[0]
    assert "BGP is already running" in s.execute("router bgp 65001")


def test_vrf_definition_rd_and_route_targets(lab):
    s, *_ = lab
    _cfg(s, "vrf definition CUST-B", "rd 65000:200", "address-family ipv4", "route-target both 65000:200",
         "exit-address-family")
    text = _run(s)
    blk = text.split("vrf definition CUST-B\n")[1].split("end\n")[0]
    assert blk.splitlines() == [" rd 65000:200", " address-family ipv4", "  route-target import 65000:200",
                                "  route-target export 65000:200", " exit-address-family"]
    assert "Invalid input" in s.execute("rd nonsense")
    s.execute("exit")
    assert "vrf definition CUST-B" in _run(s)
    s.execute("no vrf definition CUST-B")
    assert "CUST-B" not in _run(s) and "vrf definition CUST-A" in _run(s)


def test_interface_extras_vlan_acl_routemap_line(lab):
    s, *_ = lab
    _cfg(s, "interface g0/0/1", "description link to the access switch", "ip ospf cost 40", "ip helper-address 10.9.9.9",
         "exit", "vlan 20", "name SALES", "exit", "vlan 30", "exit",
         "ip access-list standard MGMT", "permit 10.0.0.0 0.0.0.255", "deny any", "exit",
         "ip access-list extended EDGE", "10 permit tcp any host 10.0.12.1 eq 22", "permit icmp any any", "exit",
         "access-list 101 permit ip any any", "route-map RM permit 10", "match ip address MGMT",
         "set local-preference 200", "exit", "line vty 0 4", "transport input ssh", "exit")
    text = _run(s)
    gi = text.split("interface GigabitEthernet0/0/1\n")[1].split("!")[0].splitlines()
    assert " description link to the access switch" in gi and " ip ospf cost 40" in gi
    assert "vlan 20\n name SALES\n" in text and "vlan 30\n" in text
    assert "ip access-list standard MGMT\n permit 10.0.0.0 0.0.0.255\n deny any\n" in text
    assert "ip access-list extended EDGE\n 10 permit tcp any host 10.0.12.1 eq 22\n permit icmp any any\n" in text
    assert "access-list 101 permit ip any any" in text
    assert "route-map RM permit 10\n match ip address MGMT\n set local-preference 200\n" in text
    assert "line vty 0 4\n transport input ssh\n" in text
    # no forms
    s.execute("no vlan 30")
    s.execute("no access-list 101")
    s.execute("no ip access-list standard MGMT")
    s.execute("no route-map RM")
    s.execute("interface g0/0/1")
    s.execute("no description")
    s.execute("no ip helper-address 10.9.9.9")
    s.execute("end")
    text = _run(s)
    for gone in ("vlan 30", "access-list 101", "MGMT", "route-map RM", "description link", "helper-address"):
        assert gone not in text, gone
    assert "vlan 20\n name SALES\n" in text and "ip access-list extended EDGE" in text


def test_acl_entry_validation(lab):
    s = _cfg(lab[0], "ip access-list standard A1")
    assert "Invalid input" in s.execute("permit tcp any any")                   # standard takes an address
    assert s.execute("permit") == "% Incomplete command.\n"
    s.execute("exit")
    s.execute("ip access-list extended A2")
    assert "Invalid input" in s.execute("permit bogus any any")
    assert s.execute("permit tcp any any") == ""
    s.execute("exit")
    assert "Invalid input" in s.execute("access-list 5000 permit ip any any")
    assert s.execute("access-list 10 allow any").splitlines()[-1] == "% Invalid input detected at '^' marker."


def test_plain_ios_device_without_a_render_gets_an_editable_config():
    net = Network(seed=1)
    r = net.add_device(Router("r1", nos="ios"))
    net.add_iface(r, "eth0", ["10.0.0.1/30"])
    s = CliSession(net, r)
    s.execute("enable")
    s.execute("conf t")
    s.execute("interface eth0")
    assert s.execute("ip address 10.0.0.9 255.255.255.252") == ""
    assert r.interfaces["eth0"].ips == [IPv4Interface("10.0.0.9/30")]
    s.execute("end")
    out = s.execute("show running-config")
    assert out.startswith("!\nhostname r1\n") and "interface eth0\n ip address 10.0.0.9 255.255.255.252\n" in out
    assert out.endswith("end\n")


# ----------------------------- show ---------------------------------------------------
def test_show_ip_interface_brief_shape(lab):
    s = lab[0]
    lines = s.execute("show ip interface brief").splitlines()
    assert lines[0] == "Interface              IP-Address      OK? Method Status                Protocol"
    assert lines[1] == "GigabitEthernet0/0/0   10.0.12.1       YES manual up                    up      "[:len(lines[1])]
    assert lines[2].split() == ["GigabitEthernet0/0/1", "unassigned", "YES", "unset", "up", "up"]
    assert lines[3].split() == ["Loopback0", "10.255.255.1", "YES", "manual", "up", "up"]
    pe = lab[1]
    pe.interfaces["GigabitEthernet0/0/1"].enabled = False
    assert s.execute("show ip interface brief").splitlines()[2].split()[3:] == [
        "unset", "administratively", "down", "down"]


def test_show_ip_route_legend_and_rows(lab):
    s, pe, *_ = lab
    _cfg(s, "ip route 10.77.0.0 255.255.255.0 10.0.12.2", "ip route 0.0.0.0 0.0.0.0 10.0.12.2")
    s.execute("end")
    out = s.execute("show ip route")
    lines = out.splitlines()
    assert lines[0] == "Codes: L - local, C - connected, S - static, R - RIP, M - mobile, B - BGP"
    assert lines[10] == "       + - replicated route, % - next hop override, p - overrides from PfR"
    assert "Gateway of last resort is 10.0.12.2 to network 0.0.0.0" in lines
    assert "S*       0.0.0.0/0 [1/0] via 10.0.12.2" in lines
    assert "      10.0.0.0/8 is variably subnetted, 5 subnets, 3 masks" in lines
    assert "C        10.0.12.0/30 is directly connected, GigabitEthernet0/0/0" in lines
    assert "L        10.0.12.1/32 is directly connected, GigabitEthernet0/0/0" in lines
    assert "S        10.77.0.0/24 [1/0] via 10.0.12.2" in lines
    assert "C        10.255.255.1/32 is directly connected, Loopback0" in lines
    pe.routes = [r for r in pe.routes if r.source == "connected" and r.iface_name == "GigabitEthernet0/0/0"]
    pe.interfaces["Loopback0"].ips = []
    out = s.execute("show ip route")
    assert "      10.0.12.0/30 is subnetted, 1 subnets" not in out        # connected + local = two masks
    assert "Gateway of last resort is not set" in out


def test_show_ip_route_vrf(lab):
    s, pe, *_ = lab
    assert s.execute("show ip route vrf NOPE").startswith("% IP routing table VRF NOPE")
    pe.vrfs["CUST-A"] = Vrf("CUST-A")
    out = s.execute("show ip route vrf CUST-A")
    assert out.startswith("Routing Table: VRF CUST-A\nCodes: L - local")


def test_show_version_reads_the_pinned_target(lab):
    out = lab[0].execute("show version")
    assert out.splitlines()[0] == "Cisco IOS XE Software, Version 26.2.1"
    assert "no Cisco image" in out and "PE1 uptime is" in out


def test_show_ip_arp_and_cdp(lab):
    s = lab[0]
    pe_arp = s.execute("show ip arp").splitlines()
    assert pe_arp[0] == "Protocol  Address          Age (min)  Hardware Addr   Type   Interface"
    own = next(ln for ln in pe_arp if ln.split()[1] == "10.0.12.1")
    assert own.split()[2] == "-" and own.split()[-1] == "GigabitEthernet0/0/0"
    assert re.fullmatch(r"[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}", own.split()[3])
    s.execute("ping 10.0.12.2")
    assert any(ln.split()[1] == "10.0.12.2" for ln in s.execute("show ip arp").splitlines()[1:])
    cdp = s.execute("show cdp neighbors").splitlines()
    assert cdp[0].startswith("Capability Codes: R - Router")
    rows = [ln.split() for ln in cdp[5:]]
    assert ["P", "Gi", "0/0/0", "180", "R", "NetGeo", "Gi", "0/0/0"] == rows[0]
    assert ["SW1", "Gi", "0/0/1", "180", "S", "NetGeo", "Gi", "1/0/1"] == rows[1]


def test_show_ospf_neighbor_and_bgp_summary_from_live_processes():
    net = Network(seed=1)
    r1 = net.add_device(Router("r1", nos="ios"))
    r2 = net.add_device(Router("r2", nos="ios"))
    net.connect("x", net.add_iface(r1, "GigabitEthernet0/0", ["10.0.0.1/30"]),
                net.add_iface(r2, "GigabitEthernet0/0", ["10.0.0.2/30"]))
    OspfProcess(r1, router_id="1.1.1.1", hello_interval=0.5)
    OspfProcess(r2, router_id="2.2.2.2", hello_interval=0.5)
    b1 = BgpProcess(r1, asn=65000, router_id="1.1.1.1", keepalive_interval=1.0)
    b1.add_neighbor("10.0.0.2", 65001)
    b2 = BgpProcess(r2, asn=65001, router_id="2.2.2.2", keepalive_interval=1.0)
    b2.add_neighbor("10.0.0.1", 65000)
    b2.advertise_network("198.51.100.0/24")
    net.start()
    net.run_for(20.0)
    s = CliSession(net, r1)
    ospf = s.execute("show ip ospf neighbor").splitlines()
    assert ospf[0] == "Neighbor ID     Pri   State           Dead Time   Address         Interface"
    assert ospf[1].split()[0] == "2.2.2.2" and ospf[1].split()[2].startswith("FULL") and ospf[1].split()[-1] == "GigabitEthernet0/0"
    bgp = s.execute("show ip bgp summary").splitlines()
    assert bgp[0] == "BGP router identifier 1.1.1.1, local AS number 65000"
    assert bgp[1] == "BGP table version is 1, IPv4 Unicast config peers 1, capable peers 1"
    assert bgp[3].split()[:3] == ["Neighbor", "V", "AS"] and bgp[3].split()[-1] == "State/PfxRcd"
    row = bgp[4].split()
    assert row[:3] == ["10.0.0.2", "4", "65001"] and row[-1] == "1"            # one prefix received
    routes = s.execute("show ip route").splitlines()
    assert "      198.51.100.0/24 is subnetted, 1 subnets" in routes
    assert "B        198.51.100.0/24 [20/1] via 10.0.0.2" in routes
    # no process and no router bgp: the IOS message
    assert CliSession(net, r2).execute("show ip bgp summary").splitlines()[0].startswith("BGP router identifier 2.2.2.2")
    lone = Network(seed=1)
    lr = lone.add_device(Router("lone", nos="ios"))
    assert CliSession(lone, lr).execute("show ip bgp summary") == "% BGP not active\n"
    assert CliSession(lone, lr).execute("show ip ospf neighbor") == ""


def test_show_bgp_summary_lists_configured_peers_as_idle_without_a_process(lab):
    out = lab[0].execute("show ip bgp summary").splitlines()
    assert out[0] == "BGP router identifier 10.255.255.1, local AS number 65000"
    assert out[-1].split() == ["10.255.255.2", "4", "65000", "0", "0", "0", "0", "0", "never", "Idle"]


def test_show_vlan_brief_names_and_ports():
    s, _, _, sw, _ = _lab()
    c = CliSession(s.net, sw)
    _cfg(c, "vlan 20", "name SALES", "exit", "vlan 30", "exit", "interface gi1/0/1", "switchport access vlan 20",
         "exit", "interface gi1/0/2", "switchport access vlan 20")
    c.execute("end")
    lines = c.execute("show vlan brief").splitlines()
    assert lines[0] == "VLAN Name                             Status    Ports"
    assert lines[1].startswith("---- ----")
    rows = {ln.split()[0]: ln.split() for ln in lines[2:]}
    assert rows["1"][:3] == ["1", "default", "active"]
    assert rows["20"][:3] == ["20", "SALES", "active"] and rows["20"][3:] == ["Gi1/0/1,", "Gi1/0/2"]
    assert rows["30"][:3] == ["30", "VLAN0030", "active"]
    assert rows["1002"] == ["1002", "fddi-default", "act/unsup"]
    assert lines[-1].split() == ["1005", "trnet-default", "act/unsup"]


def test_show_access_lists_numbers_entries():
    s = _cfg(_lab()[0], "ip access-list extended EDGE", "permit tcp any any eq 22", "20 deny ip any any",
             "permit icmp any any", "exit", "access-list 10 permit 10.0.0.0 0.0.0.255")
    s.execute("end")
    assert s.execute("show access-lists").splitlines() == [
        "Extended IP access list EDGE", "    10 permit tcp any any eq 22", "    20 deny ip any any",
        "    30 permit icmp any any", "Standard IP access list 10", "    10 permit 10.0.0.0 0.0.0.255"]
    assert s.execute("show access-lists EDGE").splitlines()[0] == "Extended IP access list EDGE"
    assert "Standard" not in s.execute("show ip access-lists EDGE")


def test_show_running_config_interface_block(lab):
    s = _priv(lab[0])
    out = s.execute("show running-config interface gi0/0/0")
    lines = out.splitlines()
    assert lines[0] == "Building configuration..."
    assert "Current configuration :" in lines[2]
    assert lines[3:] == ["!", "interface GigabitEthernet0/0/0", " ip address 10.0.12.1 255.255.255.252",
                         " mtu 1500", " no shutdown", "end"]
    assert "Invalid input" in s.execute("show running-config interface g9/9/9")


def test_other_sim_tables_still_answer(lab):
    s = _priv(lab[0])
    assert s.execute("show mpls forwarding-table").startswith("Local")
    assert s.execute("show ip nat translations").startswith("Proto")
    assert re.fullmatch(r"\*\d\d:\d\d:\d\d\.\d{3} UTC \w{3} \w{3} \d+ \d{4}\n", s.execute("show clock"))
    assert s.execute("clear counters") == ""   # RC24 N-17: counters really reset
    assert s.execute("reload") == "% reload is not implemented in the NetGeo console\n"
    assert s.execute("terminal length 0") == ""


# ----------------------------- ping & traceroute -------------------------------------
def test_ping_has_the_ios_shape(lab):
    s = lab[0]
    out = s.execute("ping 10.0.12.2").splitlines()
    assert out[:3] == ["Type escape sequence to abort.",
                       "Sending 5, 100-byte ICMP Echos to 10.0.12.2, timeout is 2 seconds:", "!!!!!"]
    assert re.fullmatch(r"Success rate is 100 percent \(5/5\), round-trip min/avg/max = \d+/\d+/\d+ ms", out[3])
    assert s.execute("ping ip 10.0.12.2 repeat 2").splitlines()[1] == \
        "Sending 2, 100-byte ICMP Echos to 10.0.12.2, timeout is 2 seconds:"
    dead = s.execute("ping 10.99.0.1").splitlines()
    assert dead[2] == "....." and dead[3] == "Success rate is 0 percent (0/5)"
    assert s.execute("ping nosuchhost") == "% Unrecognized host or address, or protocol not running.\n"


def test_traceroute_has_the_ios_shape(lab):
    s = _cfg(lab[0], "ip route 10.77.0.0 255.255.255.0 10.0.12.2")
    s.execute("end")
    out = s.execute("traceroute 10.77.0.1").splitlines()
    assert out[:2] == ["Type escape sequence to abort.", "Tracing the route to 10.77.0.1"]
    assert re.fullmatch(r"  1 10\.77\.0\.1 \d+ msec \d+ msec \d+ msec", out[2])
    assert s.execute("tr 10.77.0.1") == s.execute("traceroute ip 10.77.0.1")


# ----------------------------- pipes --------------------------------------------------
def test_pipe_include_exclude_begin_section(lab):
    s = _priv(lab[0])
    assert s.execute("show running-config | include ^interface") == (
        "interface Loopback0\ninterface GigabitEthernet0/0/0\ninterface GigabitEthernet0/0/1\n")
    assert s.execute("sh run | i hostname|ip cef") == "hostname PE1\nip cef\n"
    ex = s.execute("show running-config | exclude ^!")
    assert "!" not in ex and "hostname PE1" in ex
    beg = s.execute("show running-config | begin router ospf")
    assert beg.startswith("router ospf 1\n") and "hostname" not in beg
    sec = s.execute("show running-config | section router bgp").splitlines()
    assert sec[0] == "router bgp 65000" and " bgp router-id 10.255.255.1" in sec and sec[-1] == " exit-address-family"
    assert "router ospf" not in "\n".join(sec)
    both = s.execute("show running-config | section Loopback0").splitlines()      # a match deep inside a section
    assert "interface Loopback0" in both and " ip address 10.255.255.1 255.255.255.255" in both
    assert s.execute("show ip interface brief | include Loopback") .startswith("Loopback0")
    assert s.execute("show run | sec ^vrf").splitlines()[0] == "vrf definition CUST-A"


def test_pipe_errors(lab):
    s = _priv(lab[0])
    caret, msg = s.execute("show run | frob x").splitlines()
    assert caret == " " * (len("PE1#") + len("show run | ")) + "^" and "Invalid input" in msg
    assert s.execute("show run | include") == "% Incomplete command.\n"
    assert s.execute("show run | include (") == "% Invalid regular expression\n"
    out = s.execute("show frob | include x")                                      # an error skips the pipe
    assert out.startswith(" " * (len("PE1#") + 5) + "^\n% Invalid input")


# ----------------------------- persistence & round trip ------------------------------
def test_write_memory_persists_the_running_config(lab):
    s, pe, *_ = lab
    assert "Invalid input" in s.execute("show startup-config")                    # privileged EXEC only
    _priv(s)
    assert s.execute("show startup-config") == "startup-config is not present\n"
    _cfg(s, "hostname edge-7")
    s.execute("end")
    assert s.execute("write memory") == "Building configuration...\n[OK]\n"
    assert "hostname edge-7" in s.execute("show startup-config")
    _cfg(s, "hostname edge-8")
    s.execute("end")
    assert "hostname edge-7" in s.execute("show startup-config")                 # unsaved change not persisted
    out = s.execute("copy running-config startup-config")
    assert out == "Destination filename [startup-config]?\nBuilding configuration...\n[OK]\n"
    assert "hostname edge-8" in s.execute("show startup-config")
    assert pe.startup_config == s.execute("show startup-config") == _run(s)
    assert s.execute("wr") == "Building configuration...\n[OK]\n"


def test_render_paste_is_a_noop_and_edits_round_trip(lab):
    s, _, _, _, render = lab
    assert _run(s) == render
    _priv(s).execute("conf t")
    assert s.execute(render) == ""
    s.execute("end")
    assert _run(s) == render
    # edit, then rebuild the edited config on a bare device from its own text
    _cfg(s, "hostname core-1", "interface g0/0/1", "description to SW1", "ip address 10.9.0.1 255.255.255.0",
         "no shutdown", "exit", "vlan 20", "name SALES", "exit", "ip access-list extended EDGE",
         "permit tcp any any eq 22", "exit", "route-map RM permit 10", "set local-preference 200", "exit",
         "router ospf 1", "passive-interface Loopback0", "exit", "router bgp 65000", "address-family vpnv4",
         "neighbor 10.255.255.2 activate", "exit-address-family", "exit", "ip route 172.16.0.0 255.255.0.0 10.0.12.2")
    s.execute("end")
    edited = _run(s)
    assert edited != render and "hostname core-1" in edited and "hostname PE1" not in edited
    fresh, *_ = _lab(empty=True)
    _priv(fresh).execute("conf t")
    out = fresh.execute(edited)
    assert "Invalid" not in out, out
    fresh.execute("end")
    want = RunningConfig(edited, fresh.runcfg.shapes, "!", "end").statements()
    assert fresh.runcfg.statements() == {k for k in want if k[1] != "end"}
    # and pasting the edited text over the session that holds it changes nothing
    s.execute("conf t")
    assert s.execute(edited) == ""
    s.execute("end")
    assert _run(s) == edited


def test_refused_lines_leave_the_config_untouched(lab):
    s = _cfg(lab[0], "interface g0/0/0")
    before = _run(s)
    for bad in ("ip address 10.0.0.1", "ip address 999.1.1.1 255.0.0.0", "switchport access vlan 9999",
                "frobnicate now", "neighbor 1.1.1.1 remote-as 5"):
        out = s.execute(bad)
        assert out.startswith(("%", " ")), (bad, out)
    s.execute("end")
    assert _run(s) == before


def test_no_without_arguments_and_unknown_negations(lab):
    s = _cfg(lab[0])
    assert s.execute("no") == "% Incomplete command.\n"
    assert "Invalid input" in s.execute("no frobnicate")
    assert s.execute("no ip domain-lookup") == ""                                 # already stored: stays once
    assert _run(s).count("no ip domain-lookup") == 1
    s.execute("ip domain-lookup")
    assert "no ip domain-lookup" not in _run(s)
    s.execute("no ip domain-lookup")
    assert "no ip domain-lookup" in _run(s)
    s.execute("no ip cef")
    assert "ip cef" not in _run(s)
    assert s.execute("ip cef") == "" and "ip cef" in _run(s)


# ----------------------------- odds and ends ------------------------------------------
def test_keywords_are_case_insensitive_arguments_keep_their_case(lab):
    s = lab[0]
    assert s.execute("SHOW IP INTERFACE BRIEF") == s.execute("show ip interface brief")
    _priv(s)
    s.execute("Conf T")
    s.execute("INT G0/0/1")
    assert s.execute("DESCRIPTION Uplink To CORE") == ""
    s.execute("end")
    assert " description Uplink To CORE" in s.execute("show running-config")


def test_a_refused_global_command_does_not_leave_the_submode(lab):
    s = _cfg(lab[0], "router ospf 1")
    assert s.execute("hostname") == "% Incomplete command.\n"
    assert s.prompt == "PE1(config-router)#"
    assert s.execute("vlan 9999").endswith("% Invalid input detected at '^' marker.\n")
    assert s.prompt == "PE1(config-router)#"
    assert s.execute("router ospf 7") == ""
    assert s.prompt == "PE1(config-router)#" and s.stack == [(0, "router ospf 7")]


def test_switch_console_shows_the_mac_table_and_stp():
    lab = _lab()
    net, sw = lab[0].net, lab[3]
    net.ping("PE1", "10.0.12.2", count=1)
    c = CliSession(net, sw)
    assert c.prompt == "SW1>"
    sw.mac_table[(1, "aa:bb:cc:00:00:01")] = "GigabitEthernet1/0/1"   # a learned station
    mac = c.execute("show mac address-table")
    assert mac.startswith("          Mac Address Table") and re.search(r"^ +1 +\w{4}\.\w{4}\.\w{4} +DYNAMIC +Gi1/0/1$", mac, re.MULTILINE)
    assert "aabb.cc00.0001" in mac and mac.endswith("Total Mac Addresses for this criterion: 1\n")
    stp = c.execute("show spanning-tree")
    assert stp.startswith("VLAN0001\n  Spanning tree enabled protocol rstp") and "Bridge ID  Priority    32769" in stp
    assert re.search(r"^Gi1/0/1 +Desg FWD 20000 +128\.1 ", stp, re.MULTILINE)


def test_show_running_config_needs_enable_and_ospf_interface_lists_all(lab):   # RC7 M14
    s = lab[0]
    assert "Invalid input" in s.execute("show running-config")
    assert "Invalid input" not in s.execute("show ip ospf interface")
