"""RouterOS 7 console depth (Slice 3.3): menus, item commands, sim views.

One lab: PE1 (routeros, config-gen golden render as running config) cabled to P (ios)
over 10.0.12.0/30, P also owns 10.77.0.0/24 behind it. Syntax facts and the strings
that stay UNVERIFIED are listed in ``engine/netstack/cli/routeros.py``.
"""
from __future__ import annotations

import re
from ipaddress import IPv4Interface, IPv4Network

import pytest

from app.services import configgen
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.routing import Router
from tests.test_configgen_golden import CASES, _node


def _lab(runcfg: bool = True) -> tuple[CliSession, Router, Router, str]:
    node = _node(*CASES["routeros"])
    net = Network(seed=1)
    pe = net.add_device(Router(node.name, nos="routeros"))
    p = net.add_device(Router("P", nos="ios"))
    net.connect("core", net.add_iface(pe, "ether1", ["10.0.12.1/30"]), net.add_iface(p, "eth0", ["10.0.12.2/30"]))
    net.add_iface(pe, "ether2", [])
    net.add_iface(p, "eth1", ["10.77.0.1/24"])
    if runcfg:
        rc = configgen.running_config(node, "routeros")
        pe.config_source = lambda: rc
    net.start()
    return CliSession(net, pe), pe, p, configgen.render(node, "routeros")


@pytest.fixture
def lab():
    return _lab()


# ----------------------------- navigation -----------------------------------------
@pytest.mark.parametrize(("cmd", "prompt"), [
    ("/ip address", "[admin@PE1] /ip/address> "),
    ("/ip/address", "[admin@PE1] /ip/address> "),
    ("/ip addr", "[admin@PE1] /ip/address> "),                      # unambiguous prefix
    ("/rou bgp conn", "[admin@PE1] /routing/bgp/connection> "),
    ("/routing ospf interface-template", "[admin@PE1] /routing/ospf/interface-template> "),
    ("/interface bridge vlan", "[admin@PE1] /interface/bridge/vlan> "),
])
def test_menu_paths(lab, cmd, prompt):
    s = lab[0]
    assert s.execute(cmd) == ""
    assert s.prompt == prompt


def test_up_home_and_relative_paths(lab):
    s = lab[0]
    s.execute("/routing bgp")
    s.execute("connection")                      # relative
    assert s.prompt.endswith("/routing/bgp/connection> ")
    s.execute("..")
    s.execute("..")
    assert s.prompt.endswith("/routing> ")
    s.execute("ospf area")
    assert s.prompt.endswith("/routing/ospf/area> ")
    s.execute("/")
    assert s.prompt == "[admin@PE1] > "
    s.execute("/ip address")
    assert "ether1" in s.execute("/interface print")      # `/` runs a command elsewhere, menu stays
    assert s.prompt.endswith("/ip/address> ")


def test_ambiguous_and_unknown_words_are_bad_command_names(lab):
    s = lab[0]
    assert s.execute("/ip a") == "bad command name a (line 1 column 5)\n"       # address | arp
    assert s.execute("/ip frob") == "bad command name frob (line 1 column 5)\n"
    assert s.execute("/frob") == "bad command name /frob (line 1 column 1)\n"
    assert s.prompt == "[admin@PE1] > "


def test_command_prefix_and_slash_command_forms(lab):
    s = lab[0]
    assert s.execute("/ip address pr") == s.execute("/ip/address/print") == s.execute("/ip address print")
    s.execute("/ip address")
    assert s.execute("pr") == s.execute("print")


# ----------------------------- print shape ------------------------------------------
def test_print_table_shape(lab):
    s = lab[0]
    out = s.execute("/ip address print").splitlines()
    assert out[0] == "Flags: X - disabled, I - invalid, D - dynamic"
    assert out[1] == "Columns: ADDRESS, NETWORK, INTERFACE"
    assert out[2].split() == ["#", "ADDRESS", "NETWORK", "INTERFACE"]
    assert out[3].split() == ["0", "10.255.255.1/32", "10.255.255.1", "lobridge"]
    assert out[4].split() == ["1", "10.0.12.1/30", "10.0.12.0", "ether1"]
    assert len(out) == 5


def test_print_flags_comment_detail_where_count(lab):
    s = lab[0]
    s.execute('/ip address add address=10.9.9.9/32 interface=ether2 comment="uplink b"')
    s.execute("/ip address disable 2")
    out = s.execute("/ip address print")
    assert ";;; uplink b" in out and re.search(r"^2 X +10\.9\.9\.9/32", out, re.MULTILINE)
    det = s.execute("/ip address print detail")
    assert re.search(r"^ 2 X +address=10\.9\.9\.9/32 interface=ether2", det, re.MULTILINE)
    assert s.execute("/ip address print where interface=ether1").count("ether1") == 1
    assert s.execute("/ip address print where disabled").count("10.9.9.9/32") == 1
    assert "10.9.9.9" not in s.execute("/ip address print where !disabled")
    assert "10.0.12.1" in s.execute('/ip address print where address~"^10\\.0\\." or interface=ether2')
    assert s.execute("/ip address print count-only") == "3\n"
    assert s.execute("/ip address print where interface=nope") == ""      # empty list prints nothing


def test_single_menu_print(lab):
    assert lab[0].execute("/system identity print") == "name: PE1\n"


# ----------------------------- item commands on every config-gen menu ---------------
_ADD = {
    "/ip address": "address=10.8.8.8/32 interface=ether2",
    "/ip route": "dst-address=10.60.0.0/16 gateway=10.0.12.2",
    "/ip vrf": "name=CUST-B interfaces=ether2",
    "/interface bridge": "name=br9",
    "/routing ospf instance": "name=second version=2 router-id=9.9.9.9",
    "/routing ospf area": "name=area7 area-id=0.0.0.7 instance=default",
    "/routing ospf interface-template": "area=area7 networks=10.7.0.0/24",
    "/routing bgp instance": "name=other as=65100 router-id=9.9.9.9",
    "/routing bgp connection": "name=peer-9 instance=default remote.address=10.9.9.9 remote.as=65009",
    "/routing bgp template": "name=tmpl1 as=65000",
    "/routing bgp vpn": "name=vpn-B instance=default vrf=CUST-B route-distinguisher=65000:200",
}


@pytest.mark.parametrize("menu", sorted(_ADD))
def test_add_set_disable_comment_remove_roundtrips_the_export(lab, menu):
    s, _, _, render = lab
    base = s.execute("/export")
    s.execute(menu)
    assert s.execute(f"add {_ADD[menu]}") == ""
    n = "[ find " + " ".join(_ADD[menu].split()[:2]) + " ]"
    assert f"{menu} add {_ADD[menu]}" in s.execute("/export")
    assert s.execute(f"disable {n}") == ""
    assert f"{menu} add {_ADD[menu]} disabled=yes" in s.execute("/export")
    assert s.execute(f"enable {n}") == ""
    assert f"{menu} add {_ADD[menu]}\n" in s.execute("/export")
    assert s.execute(f'comment {n} "note one"') == ""
    assert f'{menu} add {_ADD[menu]} comment="note one"' in s.execute("/export")
    assert s.execute(f"set {n} comment=") == ""
    assert s.execute(f"remove {n}") == ""
    assert s.execute("/export") == base == render


def test_set_by_find_number_and_name(lab):
    s = lab[0]
    s.execute("/routing bgp connection")
    assert s.execute("set [ find remote.as=65000 ] hold-time=30s") == ""
    assert s.execute("set 0 keepalive-time=10s") == ""
    assert s.execute("set peer-1 multihop=yes") == ""
    assert "hold-time=30s keepalive-time=10s multihop=yes" in s.execute("/export")
    assert s.execute("set [find remote.as=1] hold-time=1s") == ""       # no match: nothing happens
    assert "hold-time=1s" not in s.execute("/export")
    assert s.execute("set numbers=0 hold-time=90s") == ""
    exp = s.execute("/export")
    assert "hold-time=90s" in exp and "hold-time=30s" not in exp


def test_identity_set_moves_the_prompt_and_property_prefixes_complete(lab):
    s = lab[0]
    assert s.execute("/system identity set name=PE-NEW") == ""
    assert s.prompt == "[admin@PE-NEW] > "
    assert "/system identity set name=PE-NEW" in s.execute("/export")
    s.execute("/routing bgp connection")
    assert s.execute("set 0 remote.al=64512") == ""                     # unique prefix of remote.allowed-as
    assert "remote.allowed-as=64512" in s.execute("/export")
    assert s.execute("set 0 hold=45s") == ""                            # `hold` completes to hold-time
    assert "hold-time=45s" in s.execute("/export")


def test_scoped_export_and_verbose(lab):
    s, _, _, render = lab
    assert s.execute("/export verbose") == render
    out = s.execute("/ip address export")
    assert out.splitlines()[:2] == render.splitlines()[:2]
    assert [ln for ln in out.splitlines() if not ln.startswith("#")] == [
        ln for ln in render.splitlines() if ln.startswith("/ip address ")
    ]
    s.execute("/routing")
    assert "/routing bgp instance add" in s.execute("export")
    assert "/ip address" not in s.execute("export")


def test_export_paste_export_is_identical_after_edits(lab):
    s, _, _, _ = lab
    s.execute("/ip address add address=10.8.8.8/32 interface=ether2")
    s.execute('/ip route add dst-address=10.60.0.0/16 gateway=10.0.12.2 comment="to P"')
    s.execute("/interface disable ether2")
    s.execute("/ip vrf add name=CUST-B interfaces=ether2")
    first = s.execute("/export")
    s2 = _lab()[0]
    s2.runcfg.lines = []                                  # an empty box takes the whole export
    assert s2.execute(first) == ""
    def body(text):    # pasted comments are dropped
        return [ln for ln in text.splitlines() if not ln.startswith("#")]

    assert body(s2.execute("/export")) == body(first)
    assert s.execute(first) == "" and s.execute("/export") == first      # and so does the live one


# ----------------------------- sim state effects -------------------------------------
def test_ip_address_add_set_disable_remove_reach_the_sim(lab):
    s, pe, _, _ = lab
    ether2 = pe.interfaces["ether2"]
    s.execute("/ip address add address=10.5.5.1/24 interface=ether2")
    assert [str(i) for i in ether2.ips] == ["10.5.5.1/24"]
    assert any(r["prefix"] == "10.5.5.0/24" and r["source"] == "connected" for r in pe.route_table_rows())
    s.execute("/ip address set [ find interface=ether2 ] address=10.5.6.1/24")
    assert [str(i) for i in ether2.ips] == ["10.5.6.1/24"]
    s.execute("/ip address disable [ find interface=ether2 ]")
    assert ether2.ips == [] and not any(r["prefix"] == "10.5.6.0/24" for r in pe.route_table_rows())
    s.execute("/ip address enable [ find interface=ether2 ]")
    assert [str(i) for i in ether2.ips] == ["10.5.6.1/24"]
    s.execute("/ip address remove [ find interface=ether2 ]")
    assert ether2.ips == []


def test_sim_only_address_is_listed_and_editable(lab):
    s, pe, _, _ = lab
    assert s.execute("/ip address print").count("10.0.12.1/30") == 1      # config line + sim address = ONE row
    pe.interfaces["ether2"].ips.append(IPv4Interface("10.3.3.1/24"))
    assert s.execute("/ip address print").count("10.3.3.1/24") == 1
    s.execute("/ip address set [ find address=10.3.3.1/24 ] comment=sim-only")
    assert '/ip address add address=10.3.3.1/24 interface=ether2 comment="sim-only"' in s.execute("/export")
    s.execute("/ip address remove [ find address=10.3.3.1/24 ]")
    assert pe.interfaces["ether2"].ips == []
    assert "10.3.3.1" not in s.execute("/export")


def test_ip_route_add_enable_disable_remove_reach_the_sim(lab):
    s, pe, _, _ = lab
    assert "received=0" in s.execute("/ping 10.77.0.1 count=1")
    s.execute("/ip route add dst-address=10.77.0.0/24 gateway=10.0.12.2")
    assert any(r["prefix"] == "10.77.0.0/24" and r["next_hop"] == "10.0.12.2" and r["source"] == "static"
               for r in pe.route_table_rows())
    assert "received=2" in s.execute("/ping 10.77.0.1 count=2")
    s.execute("/ip route disable [ find dst-address=10.77.0.0/24 ]")
    assert not any(r["prefix"] == "10.77.0.0/24" for r in pe.route_table_rows())
    assert "received=0" in s.execute("/ping 10.77.0.1 count=1")
    s.execute("/ip route enable [ find dst-address=10.77.0.0/24 ]")
    assert "received=1" in s.execute("/ping 10.77.0.1 count=1")
    s.execute("/ip route remove [ find dst-address=10.77.0.0/24 ]")
    assert not any(r["prefix"] == "10.77.0.0/24" for r in pe.route_table_rows())
    assert "10.77.0.0" not in s.execute("/export")


def test_vrf_routes_stay_config_only_and_blackhole_drops(lab):
    s, pe, _, _ = lab
    before = list(pe.route_table_rows())
    s.execute("/ip route add dst-address=172.20.0.0/16 gateway=10.0.20.2@CUST-A routing-table=CUST-A")
    assert pe.route_table_rows() == before
    s.execute("/ip route add dst-address=172.21.0.0/16 blackhole=yes")  # RC25 N-51: a blackhole route is installed and drops
    assert [r.prefix for r in pe.routes if r.blackhole] == [IPv4Network("172.21.0.0/16")]


def test_interface_enable_disable_reach_the_sim(lab):
    s, pe, _, render = lab
    ether1 = pe.interfaces["ether1"]
    assert "received=1" in s.execute("/ping 10.0.12.2 count=1")
    assert s.execute("/interface disable ether1") == ""
    assert ether1.enabled is False
    assert "received=0" in s.execute("/ping 10.0.12.2 count=1")
    row = next(ln for ln in s.execute("/interface print").splitlines() if "ether1" in ln)
    assert row.split()[1] == "X"
    assert "/interface ethernet set [ find default-name=ether1 ] disabled=yes" in s.execute("/export")
    assert s.execute("/interface set [ find default-name=ether1 ] disabled=no") == ""
    assert ether1.enabled is True and "received=1" in s.execute("/ping 10.0.12.2 count=1")
    assert s.execute("/export") == render                    # enabling drops the line again
    s.execute("/interface disable 1")                        # by number: ether2
    assert pe.interfaces["ether2"].enabled is False
    s.execute("/interface enable ether2")
    assert pe.interfaces["ether2"].enabled is True


def test_other_menus_do_not_touch_the_sim(lab):
    s, pe, _, _ = lab
    ips = {n: list(i.ips) for n, i in pe.interfaces.items()}
    routes = pe.route_table_rows()
    s.execute("/routing ospf area add name=a1 area-id=0.0.0.9 instance=default")
    s.execute("/routing bgp connection add name=c9 instance=default remote.address=1.1.1.1 remote.as=1")
    s.execute("/system identity set name=X")
    assert {n: list(i.ips) for n, i in pe.interfaces.items()} == ips and pe.route_table_rows() == routes


# ----------------------------- read-only sim views -----------------------------------
def test_ip_route_print_is_the_sim_rib(lab):
    s = lab[0]
    out = s.execute("/ip route print").splitlines()
    assert out[1] == "Columns: DST-ADDRESS, GATEWAY, DISTANCE"
    rows = {ln.split()[2]: ln.split() for ln in out[3:]}
    assert rows["10.0.12.0/30"][:2] == ["0", "DAc"] and rows["10.0.12.0/30"][3] == "ether1"
    assert rows["192.168.100.0/24"][1] == "s"                  # config static the sim never installed
    s.execute("/ip route add dst-address=10.77.0.0/24 gateway=10.0.12.2")
    assert re.search(r"As +10\.77\.0\.0/24 +10\.0\.12\.2", s.execute("/ip route print"))
    assert s.execute("/ip route print where dst-address=10.77.0.0/24 and distance=1").count("10.77.0.0") == 1
    assert "failure: cannot remove dynamic item" in s.execute("/ip route remove [ find dst-address=10.0.12.0/30 ]")


def test_interface_print_ping_and_traceroute_shapes(lab):
    s = lab[0]
    out = s.execute("/interface print").splitlines()
    assert out[0] == "Flags: R - running, X - disabled"
    assert out[2].split() == ["#", "NAME", "TYPE", "ACTUAL-MTU", "MAC-ADDRESS"]
    assert out[3].split()[:3] == ["0", "R", "ether1"]
    ping = s.execute("/ping 10.0.12.2 count=3").splitlines()
    assert ping[0].split() == ["SEQ", "HOST", "SIZE", "TTL", "TIME", "STATUS"]
    assert [ln.split()[0] for ln in ping[1:4]] == ["0", "1", "2"]
    assert re.fullmatch(r"\s+sent=3 received=3 packet-loss=0% min-rtt=\S+ avg-rtt=\S+ max-rtt=\S+", ping[4])
    assert "sent=4 received=4" in s.execute("/ping 10.0.12.2")
    s.execute("/ip route add dst-address=10.77.0.0/24 gateway=10.0.12.2")
    tr = s.execute("/tool traceroute 10.77.0.1").splitlines()
    assert tr[0].split()[:3] == ["#", "ADDRESS", "LOSS"]
    assert [ln.split()[1] for ln in tr[1:]][-1] == "10.77.0.1" and tr[1].split()[:3] == ["1", "10.77.0.1", "0%"]
    assert "bad command name" in s.execute("/tool frob")


def test_legacy_sim_views_still_reachable(lab):
    s = lab[0]
    assert "uptime" in s.execute("/system resource print")
    assert s.execute("/ip arp print").startswith("#")
    assert "/ping" in s.execute("help")


# ----------------------------- errors -------------------------------------------------
def test_error_styles(lab):
    s = lab[0]
    base = s.execute("/export")
    assert s.execute("/ip address add address=10.0.12.1/30 interface=ether1 comment=dup") == "failure: already have such address\n"
    assert s.execute("/ip address add address=10.1.1.1/24 interface=ether2 foo=1") == "expected end of command (line 1 column 54)\n"
    assert s.execute("/ip address add interface=ether2") == "missing value(s) of argument(s) address\n"
    assert s.execute("/ip address add address=nope interface=ether2") == "invalid value for argument address\n"
    assert s.execute("/ip address remove 9") == "no such item\n"
    assert s.execute("/ip address remove nonsuch") == "no such item\n"
    assert s.execute("/ip address set 9 comment=x") == "no such item\n"
    assert s.execute("/ip address remove") == "missing value(s) of argument(s) numbers\n"
    assert s.execute("/ip address disable 0 junk") == "expected end of command (line 1 column 23)\n"
    assert s.execute("/routing ospf area add name=backbone area-id=0.0.0.0 instance=default") == ""   # pasted twice: no-op
    assert s.execute("/routing ospf area add name=backbone area-id=1.1.1.1 instance=default") == "failure: already have such name\n"
    assert s.execute("/ip address print bogus") == "expected end of command\n"
    assert s.execute("/ping") == "missing value(s) of argument(s) address\n"
    assert s.execute("/interface disable ether9") == "no such item\n"
    assert s.execute("/export") == base                      # a refused line changes nothing


# ----------------------------- no config source -------------------------------------
def test_works_without_a_config_source():
    s, pe, _, _ = _lab(runcfg=False)
    assert "10.0.12.1/30" in s.execute("/ip address print")
    s.execute("/ip address add address=10.4.4.1/24 interface=ether2")
    assert [str(i) for i in pe.interfaces["ether2"].ips] == ["10.4.4.1/24"]
    assert "/ip address add address=10.4.4.1/24 interface=ether2" in s.execute("/export")
    assert s.execute("/ip address remove [ find address=10.0.12.1/30 ]") == ""
    assert pe.interfaces["ether1"].ips == []


def test_ospf_template_accepts_bare_passive_and_passive_no(lab):
    s = lab[0] if isinstance(lab, tuple) else lab
    assert s.execute("/routing ospf interface-template add area=backbone networks=10.0.0.0/30 passive") == ""
    assert s.execute("/routing ospf interface-template add area=backbone networks=10.1.0.0/30 passive=no") == ""
    assert "passive=yes" in s.execute("/export")


def test_ip_address_on_a_missing_interface_is_rejected(lab):       # RC7 M04
    s, pe, *_ = lab
    assert s.execute("/ip address add address=192.168.9.1/24 interface=ether9") == "input does not match any value of interface\n"
    assert not any(str(i) == "192.168.9.1/24" for i in pe.interfaces["ether2"].ips)


def test_bridge_is_an_interface_that_owns_and_advertises_an_address(lab):   # RC7 M04
    s, pe, *_ = lab
    assert s.execute("/interface bridge add name=lo0") == ""
    assert "lo0" in s.execute("/interface print")
    assert s.execute("/ip address add address=10.9.9.9/32 interface=lo0") == ""
    assert IPv4Interface("10.9.9.9/32") in pe.interfaces["lo0"].ips
    assert any(str(r.prefix) == "10.9.9.9/32" for r in pe.routes)
