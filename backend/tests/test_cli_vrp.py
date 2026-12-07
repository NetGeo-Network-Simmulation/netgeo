"""Huawei VRP console depth (Slice 3.5): views, abbreviation, errors, sim effects, display, pipes.

Lab: PE1 (``vrp``, config-gen golden render as running config) cabled to P over 10.0.12.0/30,
P also owns 10.77.0.0/24 behind it; PE1 GigabitEthernet0/0/1 goes to the access switch SW1.
Strings that stay UNVERIFIED are listed in ``engine/netstack/cli/vrp.py``.

Commit model under test: immediate-apply (``commit`` is a silent no-op, nothing is staged).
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
    node = _node(*CASES["vrp"])
    net = Network(seed=1)
    pe = net.add_device(Router(node.name, nos="vrp"))
    p = net.add_device(Router("P", nos="vrp"))
    sw = net.add_device(Switch("SW1", nos="vrp"))
    net.connect("core", net.add_iface(pe, "GigabitEthernet0/0/0", ["10.0.12.1/30"]),
                net.add_iface(p, "GigabitEthernet0/0/0", ["10.0.12.2/30"]))
    net.connect("acc", net.add_iface(pe, "GigabitEthernet0/0/1", []), net.add_iface(sw, "GigabitEthernet0/0/1"))
    net.add_iface(pe, "LoopBack0", ["10.255.255.1/32"])
    net.add_iface(p, "GigabitEthernet0/0/1", ["10.77.0.1/24"])
    rc = configgen.running_config(node, "vrp")
    if empty:
        rc = RunningConfig("", rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete)
    pe.config_source = lambda: rc
    net.start()
    return CliSession(net, pe), pe, p, sw, configgen.render(node, "vrp")


@pytest.fixture
def lab():
    return _lab()


def _sys(s: CliSession, *cmds: str) -> CliSession:
    s.execute("system-view")
    for c in cmds:
        out = s.execute(c)
        assert out == "" or out.startswith("% NetGeo:"), f"{c!r} -> {out!r}"  # an unsimulated view is marked (RC23 N-33)
    return s


def _run(s: CliSession) -> str:
    return s.execute("display current-configuration")


# ----------------------------- views & prompts --------------------------------------
def test_user_and_system_view(lab):
    s = lab[0]
    assert s.prompt == "<PE1>"
    assert s.execute("system-view") == "Enter system view, return user view with return command.\n"
    assert s.prompt == "[PE1]"
    s.execute("return")
    assert s.prompt == "<PE1>"


@pytest.mark.parametrize(("cmds", "prompt"), [
    (["interface g0/0/0"], "[PE1-GigabitEthernet0/0/0]"),
    (["interface LoopBack 5"], "[PE1-LoopBack5]"),
    (["ospf 1"], "[PE1-ospf-1]"),
    (["ospf 1", "area 0"], "[PE1-ospf-1-area-0.0.0.0]"),
    (["bgp 65000"], "[PE1-bgp]"),
    (["bgp 65000", "ipv4-family unicast"], "[PE1-bgp-af-ipv4]"),
    (["bgp 65000", "ipv4-family vpnv4"], "[PE1-bgp-af-vpnv4]"),
    (["ip vpn-instance CUST-A"], "[PE1-vpn-instance-CUST-A]"),
    (["ip vpn-instance CUST-A", "ipv4-family"], "[PE1-vpn-instance-CUST-A-af-ipv4]"),
    (["vlan 20"], "[PE1-vlan20]"),
    (["acl number 2000"], "[PE1-acl-basic-2000]"),
    (["acl number 3000"], "[PE1-acl-adv-3000]"),
    (["route-policy RP permit node 10"], "[PE1-route-policy]"),
    (["user-interface vty 0 4"], "[PE1-ui-vty0-4]"),
    (["isis 1"], "[PE1-isis-1]"),
])
def test_sub_view_prompts(lab, cmds, prompt):
    assert _sys(lab[0], *cmds).prompt == prompt


def test_quit_pops_one_view_and_return_leaves_all(lab):
    s = _sys(lab[0], "bgp 65000", "ipv4-family unicast")
    s.execute("quit")
    assert s.prompt == "[PE1-bgp]"
    s.execute("quit")
    assert s.prompt == "[PE1]"
    s.execute("quit")
    assert s.prompt == "<PE1>"
    assert s.execute("quit") == "" and s.prompt == "<PE1>"
    _sys(s, "interface LoopBack0")
    assert s.execute("return") == "" and s.prompt == "<PE1>"
    _sys(s, "interface LoopBack0")
    assert s.execute("\x1a") == "" and s.prompt == "<PE1>"      # Ctrl-Z is `return`


def test_sysname_changes_the_prompt(lab):
    s = _sys(lab[0], "sysname R9")
    assert s.prompt == "[R9]"
    s.execute("return")
    assert s.prompt == "<R9>" and "sysname R9" in _run(s) and "sysname PE1" not in _run(s)
    s.execute("system-view")
    s.execute("undo sysname")
    assert s.prompt == "[PE1]"      # back to the node name


def test_display_works_in_every_view(lab):
    s = _sys(lab[0], "interface g0/0/0")
    assert s.execute("display ip interface brief").splitlines()[-3].startswith("GigabitEthernet0/0/0")
    assert s.prompt == "[PE1-GigabitEthernet0/0/0]"


# ----------------------------- abbreviation & errors ---------------------------------
def test_abbreviations_reach_the_same_output(lab):
    s = lab[0]
    assert s.execute("dis ip int br") == s.execute("display ip interface brief")
    assert s.execute("dis ip rout") == s.execute("display ip routing-table")
    assert s.execute("dis cur") == s.execute("display current-configuration")
    assert s.execute("dis int g0/0/0") == s.execute("display interface GigabitEthernet0/0/0")
    assert s.execute("dis bgp peer") == s.execute("display bgp peer")
    s.execute("sys")
    assert s.prompt == "[PE1]"
    s.execute("int g0/0/0")
    assert s.prompt == "[PE1-GigabitEthernet0/0/0]"
    s.execute("quit")
    s.execute("interface gigabitethernet 0/0/1")           # name and number as two words
    assert s.prompt == "[PE1-GigabitEthernet0/0/1]"
    s.execute("quit")
    s.execute("int lo0")
    assert s.prompt == "[PE1-LoopBack0]"


def test_unrecognized_caret_sits_under_the_bad_word(lab):
    s = lab[0]
    assert s.execute("frobnicate") == " " * len("<PE1>") + "^\nError: Unrecognized command found at '^' position.\n"
    assert s.execute("display frob") == " " * len("<PE1>display ") + "^\nError: Unrecognized command found at '^' position.\n"
    assert s.execute("display ip frob") == " " * len("<PE1>display ip ") + "^\nError: Unrecognized command found at '^' position.\n"
    s.execute("system-view")
    assert s.execute("sysname X Y").startswith(" " * len("[PE1]sysname X ") + "^\nError: Too many parameters")
    s.execute("interface g0/0/0")
    out = s.execute("bgp 65000")      # a system-view command typed inside an interface view
    assert out == " " * len("[PE1-GigabitEthernet0/0/0]") + "^\nError: Unrecognized command found at '^' position.\n"
    assert s.prompt == "[PE1-GigabitEthernet0/0/0]"


def test_incomplete_caret_is_one_past_the_line(lab):
    s = _sys(lab[0])
    for line in ("sysname", "interface", "bgp", "vlan", "ip route-static 10.0.0.0 24", "ip vpn-instance", "ospf 1 router-id"):
        out = s.execute(line)
        assert out == " " * (len("[PE1]") + len(line) + 1) + "^\nError: Incomplete command found at '^' position.\n", line


def test_ambiguous_command(lab):
    s = lab[0]
    assert s.execute("d") == " " * len("<PE1>") + "^\nError: Ambiguous command found at '^' position.\n"
    assert s.execute("s") == " " * len("<PE1>") + "^\nError: Ambiguous command found at '^' position.\n"
    assert s.execute("display i") == " " * len("<PE1>display ") + "^\nError: Ambiguous command found at '^' position.\n"
    assert s.prompt == "<PE1>"


def test_bad_argument_value_is_wrong_parameter(lab):
    s = _sys(lab[0], "interface g0/0/0")
    for line, col in (("ip address 999.1.1.1 24", len("ip address ")), ("ip address 10.1.1.1 99", len("ip address 10.1.1.1 ")),
                      ("port default vlan 5000", len("port default vlan ")), ("mtu 5", len("mtu "))):
        assert s.execute(line) == " " * (len(s.prompt) + col) + "^\nError: Wrong parameter found at '^' position.\n", line
    s.execute("return")
    assert "999" not in _run(s)       # a refused line changes nothing
    s.execute("system-view")
    assert "Wrong parameter" in s.execute("interface frob")
    assert "Wrong parameter" in s.execute("bgp 4294967296")


def test_user_view_refuses_config(lab):
    s = lab[0]
    assert "Unrecognized command" in s.execute("sysname X")
    assert "Unrecognized command" in s.execute("interface g0/0/0")
    assert "sysname X" not in _run(s)


def test_commands_the_emulator_does_not_have_say_so(lab):
    s = lab[0]
    assert s.execute("reboot") == "Info: reboot is not implemented in the NetGeo console.\n"
    assert s.execute("display cpu-usage").startswith("CPU Usage Stat. Cycle: 60 (Second)\n")   # RC24 N-17: now answers


def test_help_lists_keywords(lab):
    s = lab[0]
    out = s.execute("display ip ?")
    assert "interface" in out and "routing-table" in out
    assert "<cr>" in s.execute("display version ?")
    assert s.execute("sy?").split() == ["system-view"]


# ----------------------------- paste vs typed views ----------------------------------
def test_pasted_block_may_jump_views_but_typed_lines_may_not(lab):
    s = lab[0]
    s.execute("system-view")
    s.execute("interface g0/0/1")
    assert "Unrecognized" in s.execute("sysname X")
    assert s.execute("ospf 7\nsysname X\nreturn") == ""        # paste: ospf block, then a system-view line
    assert "sysname X" in _run(s) and "ospf 7" in _run(s)
    assert s.pasting is False


# ----------------------------- sim effects -------------------------------------------
def test_ip_address_reaches_the_sim_and_routing(lab):
    s, pe, *_ = lab
    _sys(s, "interface g0/0/1", "ip address 192.0.2.1 24")
    assert pe.interfaces["GigabitEthernet0/0/1"].ips == [IPv4Interface("192.0.2.1/24")]
    assert any(r.prefix == IPv4Network("192.0.2.0/24") and r.source == "connected" for r in pe.routes)
    s.execute("ip address 192.0.2.9 255.255.255.0")                # replaces the primary
    assert pe.interfaces["GigabitEthernet0/0/1"].ips == [IPv4Interface("192.0.2.9/24")]
    s.execute("ip address 198.51.100.1 255.255.255.0 sub")
    assert len(pe.interfaces["GigabitEthernet0/0/1"].ips) == 2
    s.execute("undo ip address 198.51.100.1 24 sub")
    assert pe.interfaces["GigabitEthernet0/0/1"].ips == [IPv4Interface("192.0.2.9/24")]
    s.execute("undo ip address")
    assert pe.interfaces["GigabitEthernet0/0/1"].ips == []
    assert not any(r.prefix == IPv4Network("192.0.2.0/24") for r in pe.routes)
    s.execute("return")
    blk = _run(s).split("interface GigabitEthernet0/0/1\n")[1].split("#")[0]
    assert "ip address" not in blk
    assert s.execute("ping -c 1 10.0.12.2").count("Reply from") == 1    # the other link still works


def test_ip_address_is_stored_with_a_dotted_mask(lab):
    s = _sys(lab[0], "interface LoopBack7", "ip address 7.7.7.7 32")
    s.execute("return")
    assert " ip address 7.7.7.7 255.255.255.255" in _run(s).splitlines()
    assert "interface LoopBack7" in _run(s)           # a virtual interface the sim does not have: text only


def test_shutdown_and_undo_shutdown(lab):
    s, pe, *_ = lab
    _sys(s, "interface g0/0/0", "shutdown")
    assert pe.interfaces["GigabitEthernet0/0/0"].enabled is False
    s.execute("display this")
    assert " shutdown" in s.execute("display this").splitlines() and " undo shutdown" not in s.execute("display this")
    assert "*down" in next(ln for ln in s.execute("display ip interface brief").splitlines() if ln.startswith("GigabitEthernet0/0/0"))
    assert s.execute("ping -c 1 10.0.12.2").count("Request time out") == 1
    s.execute("undo shutdown")
    assert pe.interfaces["GigabitEthernet0/0/0"].enabled is True
    assert " undo shutdown" in s.execute("display this").splitlines() and " shutdown" not in s.execute("display this").splitlines()


def test_ipv6_address_reaches_the_sim(lab):
    s, pe, *_ = lab
    _sys(s, "interface g0/0/0", "ipv6 address 2001:db8:12::1/64")
    assert [str(i) for i in pe.interfaces["GigabitEthernet0/0/0"].ips6] == ["2001:db8:12::1/64"]
    s.execute("undo ipv6 address 2001:db8:12::1/64")
    assert pe.interfaces["GigabitEthernet0/0/0"].ips6 == []


def test_static_route_reaches_the_sim(lab):
    s, pe, _p, *_ = lab
    _sys(s, "ip route-static 10.77.0.0 24 10.0.12.2")
    rt = [r for r in pe.routes if r.prefix == IPv4Network("10.77.0.0/24")]
    assert len(rt) == 1 and rt[0].source == "static" and str(rt[0].next_hop) == "10.0.12.2"
    assert "ip route-static 10.77.0.0 255.255.255.0 10.0.12.2" in _run(s).splitlines()
    assert s.execute("ping -c 1 10.77.0.1").count("Reply from") == 1
    s.execute("ip route-static 10.77.0.0 255.255.255.0 10.0.12.2")        # same route again: no duplicate
    assert len([r for r in pe.routes if r.prefix == IPv4Network("10.77.0.0/24")]) == 1
    s.execute("undo ip route-static 10.77.0.0 24 10.0.12.2")
    assert not [r for r in pe.routes if r.prefix == IPv4Network("10.77.0.0/24")]
    assert "10.77.0.0" not in _run(s)
    assert "Wrong parameter" in s.execute("ip route-static 10.77.0.1 24 10.0.12.2")     # host bits set


def test_static_route_in_a_vpn_instance(lab):
    s, pe, *_ = lab
    s.execute("system-view")
    assert s.execute("ip route-static vpn-instance NOPE 10.9.0.0 24 10.0.12.2") == "Error: The VPN instance does not exist.\n"
    pe.vrfs["CUST-A"] = Vrf("CUST-A", rd="65000:100")
    assert s.execute("ip route-static vpn-instance CUST-A 10.9.0.0 24 10.0.12.2") == ""
    assert [str(r.prefix) for r in pe.vrfs["CUST-A"].routes] == ["10.9.0.0/24"]
    assert not [r for r in pe.routes if str(r.prefix) == "10.9.0.0/24"]
    assert "ip route-static vpn-instance CUST-A 10.9.0.0 255.255.255.0 10.0.12.2" in _run(s)
    assert "10.9.0.0/24" in s.execute("display ip routing-table vpn-instance CUST-A")
    s.execute("undo ip route-static vpn-instance CUST-A 10.9.0.0 24")
    assert pe.vrfs["CUST-A"].routes == []


def test_static_route_keeps_preference_and_replaces_by_next_hop(lab):
    s = _sys(lab[0], "ip route-static 10.88.0.0 24 10.0.12.2 preference 70")
    assert "ip route-static 10.88.0.0 255.255.255.0 10.0.12.2 preference 70" in _run(s)
    s.execute("ip route-static 10.88.0.0 24 10.0.12.2 preference 80")
    out = [ln for ln in _run(s).splitlines() if "10.88.0.0" in ln]
    assert out == ["ip route-static 10.88.0.0 255.255.255.0 10.0.12.2 preference 80"]


def test_switch_port_commands_reach_the_sim():
    s, _pe, _p, sw, _ = _lab()
    sw_s = CliSession(s.net, sw)
    i1, i2 = sw.interfaces["GigabitEthernet0/0/1"], sw.interfaces.setdefault(
        "GigabitEthernet0/0/2", s.net.add_iface(sw, "GigabitEthernet0/0/2"))
    _sys(sw_s, "vlan batch 10 20", "interface g0/0/1", "port link-type access", "port default vlan 10")
    assert (i1.vlan_mode, i1.access_vlan) == ("access", 10)
    sw_s.execute("quit")
    sw_s.execute("interface g0/0/2")
    sw_s.execute("port link-type trunk")
    assert i2.vlan_mode == "trunk" and i2.trunk_vlans == {1}          # a fresh VRP trunk allows VLAN 1 only
    sw_s.execute("port trunk allow-pass vlan 10 20")
    assert i2.trunk_vlans == {1, 10, 20}
    sw_s.execute("port trunk allow-pass vlan 30 to 32")
    assert i2.trunk_vlans == {1, 10, 20, 30, 31, 32}
    sw_s.execute("undo port trunk allow-pass vlan 20")
    assert i2.trunk_vlans == {1, 10, 30, 31, 32}
    sw_s.execute("port trunk pvid vlan 10")
    assert i2.native_vlan == 10
    sw_s.execute("port trunk allow-pass vlan all")
    assert i2.trunk_vlans is None
    stmts = sw_s.execute("display this")
    assert " port link-type trunk" in stmts and " port trunk allow-pass vlan all" in stmts and " port trunk pvid vlan 10" in stmts
    sw_s.execute("undo port trunk allow-pass vlan all")
    assert i2.trunk_vlans == {1} and "allow-pass" not in sw_s.execute("display this")
    sw_s.execute("undo port link-type")
    sw_s.execute("undo port trunk pvid vlan")
    assert (i2.vlan_mode, i2.native_vlan) == ("access", 1)


# ----------------------------- config that only changes the running config ------------
def test_new_statement_lands_in_its_block(lab):
    s = _sys(lab[0], "interface g0/0/0", "description uplink to P")
    s.execute("return")
    lines = _run(s).splitlines()
    i = lines.index("interface GigabitEthernet0/0/0")
    assert " description uplink to P" in lines[i : i + 5]


def test_single_valued_statements_are_replaced_in_place(lab):
    s = _sys(lab[0], "interface g0/0/0", "description a", "description b", "mtu 1400", "mtu 1500")
    s.execute("return")
    blk = _run(s).split("interface GigabitEthernet0/0/0\n")[1].split("#")[0]
    assert blk.count(" description") == 1 and " description b" in blk
    assert blk.count(" mtu") == 1 and " mtu 1500" in blk
    s.execute("system-view")
    s.execute("bgp 65000")
    s.execute("peer 10.255.255.2 description new")
    s.execute("return")
    assert [ln for ln in _run(s).splitlines() if "peer 10.255.255.2 description" in ln] == [" peer 10.255.255.2 description new"]


def test_ospf_area_network_and_undo(lab):
    s = _sys(lab[0], "ospf 1", "area 0.0.0.0", "network 10.9.0.0 0.0.255.255")
    assert s.prompt == "[PE1-ospf-1-area-0.0.0.0]"
    s.execute("quit")
    s.execute("silent-interface g0/0/1")
    s.execute("quit")
    text = _run(s)
    assert "ospf 1 router-id 10.255.255.1" in text and text.count("ospf 1") == 1      # the existing block, not a new one
    assert text.count(" area 0\n") == 1 and "area 0.0.0.0" not in text               # area 0 == 0.0.0.0
    assert "  network 10.9.0.0 0.0.255.255" in text and " silent-interface GigabitEthernet0/0/1" in text
    s.execute("system-view")
    s.execute("ospf 1")
    s.execute("area 0")
    assert "Wrong parameter" in s.execute("network 10.9.0.0 0.0.255.0")      # not a contiguous wildcard
    s.execute("undo network 10.9.0.0 0.0.255.255")
    s.execute("return")
    assert "10.9.0.0" not in _run(s)
    _sys(s, "ospf 1 router-id 9.9.9.9")
    s.execute("return")
    assert "ospf 1 router-id 9.9.9.9" in _run(s) and "10.255.255.1\n area" not in _run(s)
    _sys(s, "undo ospf 1")
    s.execute("return")
    assert "ospf 1" not in _run(s)


def test_ospf_without_router_id_and_bad_process(lab):
    s = _sys(lab[0], "ospf 2")
    assert s.prompt == "[PE1-ospf-2]"
    assert "ospf 2" in s.execute("display this")
    s.execute("quit")
    assert "Wrong parameter" in s.execute("ospf 70000")
    assert "Wrong parameter" in s.execute("ospf 3 router-id 300.1.1.1")


def test_bgp_peers_families_and_undo(lab):
    s = _sys(lab[0], "bgp 65000", "peer 10.0.12.2 as-number 65001", "peer 10.0.12.2 description to P",
             "peer 10.0.12.2 ebgp-max-hop 2", "ipv4-family unicast", "peer 10.0.12.2 enable", "network 10.9.0.0 24")
    s.execute("return")
    text = _run(s)
    assert text.count("\nbgp 65000") == 1
    assert " peer 10.0.12.2 as-number 65001" in text and "  peer 10.0.12.2 enable" in text
    assert "  network 10.9.0.0 255.255.255.0" in text and " peer 10.0.12.2 ebgp-max-hop 2" in text
    s.execute("system-view")
    assert s.execute("bgp 65001").startswith("Error: BGP is already running, local AS number is 65000")
    s.execute("bgp 65000")
    s.execute("undo peer 10.0.12.2")
    s.execute("return")
    assert "10.0.12.2" not in _run(s)             # every statement of the peer, in every family
    _sys(s, "undo bgp 65000")
    s.execute("return")
    assert "\nbgp " not in _run(s)


def test_bgp_router_id_and_bad_values(lab):
    s = _sys(lab[0], "bgp 65000", "router-id 7.7.7.7")
    assert [ln for ln in s.execute("display this").splitlines() if "router-id" in ln] == [" router-id 7.7.7.7"]
    assert "Wrong parameter" in s.execute("router-id 7.7.7")
    assert "Wrong parameter" in s.execute("peer 10.0.12.300 as-number 65001")
    assert "Wrong parameter" in s.execute("peer 10.0.12.2 as-number 0")
    assert "Incomplete" in s.execute("peer 10.0.12.2 as-number")
    assert "Wrong parameter" in s.execute("peer 10.0.12.2 connect-interface frob")


def test_vpn_instance_rd_and_vpn_target(lab):
    s = _sys(lab[0], "ip vpn-instance CUST-B", "ipv4-family", "route-distinguisher 65000:200",
             "vpn-target 65000:200 both", "vpn-target 65000:300 import-extcommunity")
    assert s.prompt == "[PE1-vpn-instance-CUST-B-af-ipv4]"
    assert "Wrong parameter" in s.execute("route-distinguisher abc")
    assert "Wrong parameter" in s.execute("vpn-target 65000:1 sideways")
    s.execute("return")
    lines = _run(s).splitlines()
    i = lines.index("ip vpn-instance CUST-B")
    assert lines[i : i + 6] == ["ip vpn-instance CUST-B", " ipv4-family", "  route-distinguisher 65000:200",
                                "  vpn-target 65000:200 import-extcommunity", "  vpn-target 65000:200 export-extcommunity",
                                "  vpn-target 65000:300 import-extcommunity"]
    out = s.execute("display ip vpn-instance").splitlines()
    assert out[0].strip() == "Total VPN-Instances configured : 2"
    assert any(ln.split()[:2] == ["CUST-B", "65000:200"] for ln in out)
    _sys(s, "interface g0/0/1", "ip binding vpn-instance CUST-B")
    assert " ip binding vpn-instance CUST-B" in s.execute("display this")
    assert s.execute("ip binding vpn-instance NOPE") == "Error: The VPN instance does not exist.\n"


def test_vlan_batch_vlan_view_and_undo(lab):
    s = _sys(lab[0], "vlan batch 10 20", "vlan batch 21 to 24")
    s.execute("return")
    assert "vlan batch 10 20 to 24" in _run(s).splitlines() and _run(s).count("vlan batch") == 1
    _sys(s, "undo vlan batch 22 to 23")
    s.execute("return")
    assert "vlan batch 10 20 21 24" in _run(s).splitlines()
    _sys(s, "vlan 30", "name SALES")
    assert s.prompt == "[PE1-vlan30]"
    s.execute("return")
    assert "vlan 30\n name SALES" in _run(s)
    assert "Wrong parameter" in _sys(s).execute("vlan 5000") and "Wrong parameter" in s.execute("vlan batch 1 to 5000")
    s.execute("undo vlan 30")
    s.execute("return")
    assert "vlan 30" not in _run(s)


def test_acl_rules_ids_and_undo(lab):
    s = _sys(lab[0], "acl number 3000", "rule permit ip source 10.0.0.0 0.0.0.255", "rule deny ip",
             "rule 50 permit tcp destination-port eq 22")
    out = s.execute("display this")
    assert " rule 5 permit ip source 10.0.0.0 0.0.0.255" in out and " rule 10 deny ip" in out and " rule 50 permit tcp destination-port eq 22" in out
    s.execute("rule 5 deny ip")                        # a rule id is single-valued
    assert s.execute("display this").count(" rule 5 ") == 1
    s.execute("undo rule 10")
    assert " rule 10" not in s.execute("display this")
    assert "Wrong parameter" in s.execute("rule frob")
    s.execute("quit")
    assert "Wrong parameter" in s.execute("acl number 1")
    s.execute("return")
    acl = s.execute("display acl 3000").splitlines()
    assert acl[0] == "Advanced ACL 3000, 2 rules" and acl[1] == "Acl's step is 5"
    _sys(s, "undo acl number 3000")
    s.execute("return")
    assert s.execute("display acl all") == ""


def test_route_policy_and_user_interface(lab):
    s = _sys(lab[0], "route-policy RP permit node 10", "if-match ip-prefix PL", "apply local-preference 200")
    assert s.prompt == "[PE1-route-policy]"
    s.execute("return")
    assert "route-policy RP permit node 10\n if-match ip-prefix PL\n apply local-preference 200" in _run(s)
    s = _sys(s, "user-interface vty 0 4", "authentication-mode password", "protocol inbound ssh")
    assert s.prompt == "[PE1-ui-vty0-4]"
    s.execute("return")
    assert "user-interface vty 0 4\n authentication-mode password\n protocol inbound ssh" in _run(s)
    assert "Wrong parameter" in _sys(s).execute("route-policy RP maybe node 10")


# ----------------------------- the commit model -------------------------------------
def test_changes_apply_immediately_and_commit_is_a_no_op(lab):
    s, pe, *_ = lab
    _sys(s, "interface g0/0/1", "ip address 192.0.2.1 24")
    assert pe.interfaces["GigabitEthernet0/0/1"].ips                 # applied before any commit
    before = _run(s)
    assert "192.0.2.1" in before                                       # visible in the running config at once
    assert s.execute("commit") == "" and s.prompt == "[PE1-GigabitEthernet0/0/1]"
    assert _run(s) == before
    s.execute("return")
    assert "Unrecognized" in s.execute("commit")                        # user view has no commit


# ----------------------------- the running-config round trip -------------------------
def test_running_config_is_the_render_until_edited(lab):
    s, *_, render = lab
    assert _run(s) == render
    assert "Unrecognized" in s.execute("display this")


EDITS = (
    "sysname R1", "interface g0/0/1", "ip address 192.0.2.1 24", "description lan", "ipv6 address 2001:db8::1/64",
    "quit", "interface LoopBack7", "ip address 7.7.7.7 32", "quit", "ospf 1", "area 0.0.0.0",
    "network 192.0.2.0 0.0.0.255", "quit", "silent-interface g0/0/1", "quit", "bgp 65000", "peer 10.0.12.2 as-number 65001",
    "ipv4-family unicast", "peer 10.0.12.2 enable", "network 192.0.2.0 24", "quit", "quit", "ip vpn-instance B",
    "ipv4-family", "route-distinguisher 65000:200", "vpn-target 65000:200 both", "quit", "quit", "vlan batch 10 20",
    "vlan 30", "name SALES", "quit", "acl number 3000", "rule permit ip", "quit", "route-policy RP permit node 10",
    "apply local-preference 200", "quit", "user-interface vty 0 4", "protocol inbound ssh", "quit",
    "ip route-static 10.77.0.0 24 10.0.12.2", "ip route-static 10.88.0.0 255.255.255.0 10.0.12.2 preference 80",
)


def test_render_after_edits_pastes_back_unchanged(lab):
    s = _sys(lab[0], *EDITS)
    s.execute("return")
    edited = _run(s)
    assert edited != lab[4]
    s.execute("system-view")
    assert s.execute(edited) == "", "paste of the edited render produced output"
    assert s.prompt == "<R1>"                                   # the render's last line is `return`
    assert _run(s) == edited


def test_edited_render_rebuilds_the_same_statements_from_nothing(lab):
    edited_s = _sys(lab[0], *EDITS)
    edited_s.execute("return")
    edited = _run(edited_s)
    fresh, *_ = _lab(empty=True)
    assert fresh.execute("display current-configuration").strip() == ""
    fresh.execute("system-view")
    out = fresh.execute(edited)
    assert "Error" not in out, out
    want = RunningConfig(edited, fresh.runcfg.shapes, fresh.runcfg.comment, fresh.runcfg.trailer).statements()
    got = fresh.runcfg.statements()
    assert got == {k for k in want if k[1] != "return"}


def test_every_edit_keeps_the_closing_hash_above_return(lab):
    s = _sys(lab[0], "interface LoopBack9", "ip address 9.9.9.9 32")
    s.execute("return")
    lines = _run(s).splitlines()
    assert lines[-2:] == ["#", "return"]


def test_display_current_configuration_interface_and_this(lab):
    s = lab[0]
    out = s.execute("display current-configuration interface g0/0/0")
    assert out == "#\ninterface GigabitEthernet0/0/0\n ip address 10.0.12.1 255.255.255.252\n undo shutdown\n#\nreturn\n"
    assert "Wrong parameter" in s.execute("display current-configuration interface GigabitEthernet9/9/9")
    _sys(s, "interface g0/0/0")
    assert s.execute("display this") == out
    s.execute("quit")
    assert s.execute("display this") == _run(s)         # system view: the whole configuration


# ----------------------------- display -----------------------------------------------
def test_display_ip_interface_brief(lab):
    s = lab[0]
    out = s.execute("display ip interface brief").splitlines()
    assert out[0] == "*down: administratively down"
    assert "The number of interface that is UP in Physical is 3" in out
    head = out.index(next(ln for ln in out if ln.startswith("Interface")))
    assert out[head].split() == ["Interface", "IP", "Address/Mask", "Physical", "Protocol"]
    rows = {ln.split()[0]: ln.split()[1:] for ln in out[head + 1:]}
    assert rows["GigabitEthernet0/0/0"] == ["10.0.12.1/30", "up", "up"]
    assert rows["GigabitEthernet0/0/1"] == ["unassigned", "up", "up"]
    assert rows["LoopBack0"] == ["10.255.255.1/32", "up", "up(s)"]
    _sys(s, "interface g0/0/1", "shutdown", "quit", "interface Vlanif10", "ip address 10.10.0.1 24", "shutdown")
    rows = {ln.split()[0]: ln.split()[1:] for ln in s.execute("display ip interface brief").splitlines()[head + 1:]}
    assert rows["GigabitEthernet0/0/1"] == ["unassigned", "*down", "down"]
    assert rows["Vlanif10"] == ["10.10.0.1/24", "*down", "down"]          # declared in the config only


def test_display_interface(lab):
    s = lab[0]
    s.execute("ping -c 3 10.0.12.2")
    out = s.execute("display interface GigabitEthernet0/0/0").splitlines()
    assert out[0] == "GigabitEthernet0/0/0 current state : UP"
    assert out[1] == "Line protocol current state : UP"
    assert "Route Port,The Maximum Transmit Unit is 1500" in out and "Internet Address is 10.0.12.1/30" in out
    assert any(re.search(r"Hardware address is [0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}$", ln) for ln in out)
    assert re.fullmatch(r"    Output: [1-9]\d* packets, \d+ bytes", next(ln for ln in out if "Output:" in ln))
    _sys(s, "interface g0/0/0", "description to P", "shutdown")
    out = s.execute("display interface g0/0/0").splitlines()
    assert out[0] == "GigabitEthernet0/0/0 current state : Administratively DOWN" and "Description: to P" in out
    assert len([ln for ln in s.execute("display interface").splitlines() if " current state : " in ln and not ln.startswith("Line")]) == 3
    assert "Wrong parameter" in s.execute("display interface frob")


def test_display_ip_routing_table_shape(lab):
    s, _pe, *_ = lab
    _sys(s, "ip route-static 10.77.0.0 24 10.0.12.2", "ip route-static 0.0.0.0 0 10.0.12.2")
    out = s.execute("display ip routing-table").splitlines()
    assert out[:3] == ["Route Flags: R - relay, D - download to fib", "-" * 78, "Routing Tables: Public"]
    assert re.fullmatch(r" +Destinations : 7 +Routes : 7", out[3])
    assert out[5].split() == ["Destination/Mask", "Proto", "Pre", "Cost", "Flags", "NextHop", "Interface"]
    rows = {ln.split()[0]: ln.split()[1:] for ln in out[7:]}
    assert rows["10.0.12.0/30"] == ["Direct", "0", "0", "D", "10.0.12.1", "GigabitEthernet0/0/0"]
    assert rows["10.0.12.1/32"] == ["Direct", "0", "0", "D", "127.0.0.1", "GigabitEthernet0/0/0"]
    assert rows["10.255.255.1/32"] == ["Direct", "0", "0", "D", "127.0.0.1", "LoopBack0"]
    assert rows["127.0.0.0/8"] == ["Direct", "0", "0", "D", "127.0.0.1", "InLoopBack0"]
    assert rows["10.77.0.0/24"] == ["Static", "60", "0", "RD", "10.0.12.2", "GigabitEthernet0/0/0"]
    assert rows["0.0.0.0/0"][:4] == ["Static", "60", "0", "RD"]
    assert out[7].split()[0] == "0.0.0.0/0"                                # sorted by address
    assert "Error: The VPN instance does not exist." == s.execute("display ip routing-table vpn-instance NOPE").strip()


def test_ospf_and_bgp_displays_from_live_processes():
    net = Network(seed=1)
    r1 = net.add_device(Router("r1", nos="vrp"))
    r2 = net.add_device(Router("r2", nos="vrp"))
    net.connect("x", net.add_iface(r1, "GigabitEthernet0/0/0", ["10.0.0.1/30"]),
                net.add_iface(r2, "GigabitEthernet0/0/0", ["10.0.0.2/30"]))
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
    brief = s.execute("display ospf peer brief").splitlines()
    assert brief[0].strip() == "OSPF Process 1 with Router ID 1.1.1.1"
    row = next(ln for ln in brief if "2.2.2.2" in ln).split()
    assert row == ["0.0.0.0", "GigabitEthernet0/0/0", "2.2.2.2", "Full"]
    full = s.execute("display ospf peer")
    assert "Area 0.0.0.0 interface 10.0.0.1(GigabitEthernet0/0/0)'s neighbors" in full and "State: Full" in full
    bgp = s.execute("display bgp peer").splitlines()
    assert "BGP local router ID : 1.1.1.1" in bgp[1] and "Local AS number : 65000" in bgp[2]
    assert "Total number of peers : 1" in bgp[3] and "Peers in established state : 1" in bgp[3]
    assert bgp[5].split() == ["Peer", "V", "AS", "MsgRcvd", "MsgSent", "OutQ", "Up/Down", "State", "PrefRcv"]
    assert bgp[7].split()[:3] == ["10.0.0.2", "4", "65001"] and bgp[7].split()[-2:] == ["Established", "1"]
    route = [ln.split() for ln in s.execute("display ip routing-table").splitlines() if ln.strip().startswith("198.51.100.0/24")]
    assert route == [["198.51.100.0/24", "EBGP", "255", "1", "RD", "10.0.0.2", "GigabitEthernet0/0/0"]]
    # a peer that is only configured shows Idle; no process and no `bgp` is an error
    assert CliSession(net, r2).execute("display bgp peer").splitlines()[1].strip() == "BGP local router ID : 2.2.2.2"
    lone = Network(seed=1)
    lr = lone.add_device(Router("lone", nos="vrp"))
    ls = CliSession(lone, lr)
    assert ls.execute("display bgp peer") == "Error: BGP is not configured.\n"
    assert ls.execute("display ospf peer") == ""


def test_display_bgp_peer_lists_configured_peers_as_idle_without_a_process(lab):
    out = lab[0].execute("display bgp peer").splitlines()
    assert "BGP local router ID : 10.255.255.1" in out[1] and out[-1].split() == ["10.255.255.2", "4", "65000", "0", "0", "0", "00:00:00", "Idle", "0"]


def test_display_vlan_arp_lldp_version(lab):
    s, _pe, _p, sw, _ = lab
    sw_s = CliSession(s.net, sw)
    sw.interfaces["GigabitEthernet0/0/2"] = s.net.add_iface(sw, "GigabitEthernet0/0/2")
    _sys(sw_s, "vlan batch 10", "vlan 20", "name VOICE", "quit", "interface g0/0/1", "port default vlan 10", "quit",
         "interface g0/0/2", "port link-type trunk", "port trunk allow-pass vlan 10 20")
    sw_s.execute("return")
    out = sw_s.execute("display vlan").splitlines()
    assert out[0] == "The total number of vlans is : 3"
    rows = {ln.split()[0]: ln.split()[2:] for ln in out if re.match(r"\d+ +common", ln)}
    assert rows["10"] == ["UT:GE0/0/1(U)", "TG:GE0/0/2(D)"] and rows["20"] == ["TG:GE0/0/2(D)"]
    assert rows["1"] == ["UT:GE0/0/2(D)"]
    desc = {ln.split()[0]: ln.split(None, 5)[5] for ln in out if re.match(r"\d+ +enable", ln)}
    assert desc == {"1": "VLAN 0001", "10": "VLAN 0010", "20": "VOICE"}
    s.execute("ping -c 1 10.0.12.2")
    arp = s.execute("display arp").splitlines()
    assert arp[0].split()[:3] == ["IP", "ADDRESS", "MAC"] and arp[-1].startswith("Total:")
    own = next(ln for ln in arp if ln.startswith("10.0.12.1 ")).split()
    assert own[2:] == ["I", "-", "GE0/0/0"]
    assert any(ln.startswith("10.0.12.2 ") and "D-0" in ln for ln in arp)
    lldp = s.execute("display lldp neighbor brief").splitlines()
    assert lldp[0].split()[:3] == ["Local", "Intf", "Neighbor"]
    assert [ln.split() for ln in lldp[1:]] == [["GE0/0/0", "P", "GE0/0/0", "120"], ["GE0/0/1", "SW1", "GE0/0/1", "120"]]
    ver = s.execute("display version").splitlines()
    assert ver[0] == "Huawei Versatile Routing Platform Software"
    assert ver[1] == "VRP (R) software, Version V800R025C10SPC500"
    assert "no Huawei image runs" in ver[2] and ver[3].startswith("PE1 uptime is ")


# ----------------------------- pipes --------------------------------------------------
def test_pipe_filters(lab):
    s = lab[0]
    inc = s.execute("display current-configuration | include ip address")
    assert inc.splitlines() == [" ip address 10.255.255.1 255.255.255.255", " ip address 10.0.12.1 255.255.255.252"]
    exc = s.execute("display current-configuration | exclude ^#")
    assert "#" not in "".join(ln[:1] for ln in exc.splitlines()) and "sysname PE1" in exc
    beg = s.execute("display current-configuration | begin ^ospf").splitlines()
    assert beg[0] == "ospf 1 router-id 10.255.255.1" and beg[-1] == "return"
    sec = s.execute("display current-configuration | section ^bgp").splitlines()
    assert sec[0] == "bgp 65000" and " router-id 10.255.255.1" in sec and "ospf 1 router-id 10.255.255.1" not in sec
    assert s.execute("dis cur | inc sysname") == "sysname PE1\n"
    assert s.execute("display ip interface brief | include GigabitEthernet0/0/0").count("\n") == 1
    assert s.execute("display version | no-more") == s.execute("display version")
    assert s.execute("display version | include nomatchxyz") == ""


def test_pipe_errors(lab):
    s = lab[0]
    assert s.execute("display version | frob x") == " " * len("<PE1>display version | ") + "^\nError: Unrecognized command found at '^' position.\n"
    out = s.execute("display version | include")
    assert out == " " * (len("<PE1>display version | include") + 1) + "^\nError: Incomplete command found at '^' position.\n"
    assert s.execute("display version | include (") == "Error: Invalid regular expression\n"
    assert s.execute("display version |") .endswith("Error: Incomplete command found at '^' position.\n")


# ----------------------------- save --------------------------------------------------
def test_save_asks_for_confirmation(lab):
    s, pe, *_ = lab
    assert s.execute("display saved-configuration") == "Error: The configuration file does not exist.\n"
    assert s.execute("save") == "The current configuration will be written to the device.\nAre you sure to continue?[Y/N]"
    assert s.execute("n") == ""
    assert getattr(pe, "startup_config", None) is None
    s.execute("save")
    out = s.execute("y")
    assert out == "Now saving the current configuration to the device.\nInfo: Save the configuration successfully.\n"
    assert s.execute("display saved-configuration") == lab[4]
    _sys(s, "sysname R2")
    s.execute("return")
    s.execute("save force")
    assert "sysname R2" in s.execute("display saved-configuration")
    s.execute("save")
    s.execute("whatever")                                     # anything but y/yes cancels
    assert s.prompt == "<R2>" and "Save the configuration" not in s.execute("display version")
    assert s.execute("save\nyes").endswith("Info: Save the configuration successfully.\n")     # a paste answers the prompt


# ----------------------------- ping / tracert -----------------------------------------
def test_ping_output_shape(lab):
    s = lab[0]
    out = s.execute("ping -c 3 10.0.12.2").splitlines()
    assert out[0] == "  PING 10.0.12.2: 56  data bytes, press CTRL_C to break"
    assert [ln.split()[:3] for ln in out[1:4]] == [["Reply", "from", "10.0.12.2:"]] * 3
    assert re.fullmatch(r"    Reply from 10\.0\.12\.2: bytes=56 Sequence=[123] ttl=255 time=\d+ ms", out[1])
    assert out[5:9] == ["  --- 10.0.12.2 ping statistics ---", "    3 packet(s) transmitted", "    3 packet(s) received",
                        "    0.00% packet loss"]
    assert re.fullmatch(r"    round-trip min/avg/max = \d+/\d+/\d+ ms", out[9])
    assert s.execute("ping 10.0.12.2").count("Reply from") == 5          # default count
    assert "bytes=100" in s.execute("ping -c 1 -s 100 10.0.12.2")


def test_ping_unreachable_and_bad_arguments(lab):
    s = lab[0]
    out = s.execute("ping -c 2 192.0.2.99")
    assert out.count("Request time out") == 2 and "2 packet(s) transmitted" in out and "0 packet(s) received" in out
    assert "100.00% packet loss" in out and "round-trip" not in out
    assert "Wrong parameter" in s.execute("ping -c 0 10.0.12.2")
    assert "Wrong parameter" in s.execute("ping -z 10.0.12.2")
    assert "Wrong parameter" in s.execute("ping frob")
    assert "Incomplete" in s.execute("ping")
    assert "Incomplete" in s.execute("ping -c")


def test_tracert_output_shape(lab):
    s = lab[0]
    out = s.execute("tracert 10.0.12.2").splitlines()
    assert out[0] == " traceroute to  10.0.12.2(10.0.12.2), max hops: 30 ,packet length: 40,press CTRL_C to break "
    assert re.fullmatch(r" 1 10\.0\.12\.2 \d+ ms  \d+ ms  \d+ ms ", out[1])
    _sys(s, "ip route-static 10.77.0.0 24 10.0.12.2")
    s.execute("return")
    hops = s.execute("tracert 10.77.0.1").splitlines()[1:]
    assert hops and hops[-1].split()[1] == "10.77.0.1"
    assert "Wrong parameter" in s.execute("tracert frob")


def test_n64_routing_table_protocol_filter(lab):
    s, *_ = lab
    direct = s.execute("display ip routing-table protocol direct")
    assert "Direct" in direct and "10.0.12.0/30" in direct and "Static" not in direct
    assert "Direct" not in s.execute("display ip routing-table protocol static")
    assert s.execute("display ip routing-table protocol bogus").startswith("Error:")
