"""Cisco IOS-XR console depth (founder plan C9): two-stage commit, rollback, eBGP route-policy requirement, show tables.

Lab: PE1 (``iosxr``, config-gen golden render as running config) cabled to P2 over 10.0.12.0/30 (GigabitEthernet0/0/0/0);
PE1 also owns Loopback0 10.255.255.1/32 and an unwired GigabitEthernet0/0/0/1. Strings that stay UNVERIFIED are listed in
``engine/netstack/cli/iosxr.py``.
"""
from __future__ import annotations

import pytest

from app.services import configgen
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.protocols.bgp import BgpProcess
from engine.netstack.routing import Router
from tests.test_configgen_golden import CASES, _node

INVALID = "% Invalid input detected at '^' marker.\n"
ASK = "Uncommitted changes found, commit them before exiting(yes/no/cancel)? [cancel]:\n"
P = "RP/0/RP0/CPU0:PE1"


def _lab(empty: bool = False):
    node = _node(*CASES["iosxr"])
    net = Network(seed=1)
    pe = net.add_device(Router(node.name, nos="iosxr"))
    p2 = net.add_device(Router("P2", nos="iosxr"))
    net.connect("l", net.add_iface(pe, "GigabitEthernet0/0/0/0", ["10.0.12.1/30"]),
                net.add_iface(p2, "GigabitEthernet0/0/0/0", ["10.0.12.2/30"]))
    net.add_iface(pe, "GigabitEthernet0/0/0/1", [])
    net.add_iface(pe, "Loopback0", ["10.255.255.1/32"])
    rc = configgen.running_config(node, "iosxr")
    if empty:
        rc = RunningConfig("", rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete)
    pe.config_source = lambda: rc
    net.start()
    return CliSession(net, pe), pe, p2, configgen.render(node, "iosxr")


@pytest.fixture
def lab():
    return _lab()


def _cfg(s: CliSession, *cmds: str) -> CliSession:
    if s.mode == "priv":
        s.execute("configure")
    for c in cmds:
        out = s.execute(c)
        assert out == "", f"{c!r} -> {out!r}"
    return s


def _run(s: CliSession) -> str:
    return s.execute(("do " if s.mode.startswith("config") else "") + "show running-config")


# ----------------------------- modes & prompts --------------------------------------
def test_session_opens_privileged_with_the_xr_prompt(lab):
    s = lab[0]
    assert s.prompt == f"{P}#"
    assert s.execute("enable") == " " * len(f"{P}#") + "^\n" + INVALID
    assert s.execute("configure") == "" and s.prompt == f"{P}(config)#"
    assert s.execute("end") == "" and s.prompt == f"{P}#"          # nothing staged: no question
    assert s.execute("configure terminal") == "" and s.execute("exit") == "" and s.prompt == f"{P}#"


@pytest.mark.parametrize(("cmds", "prompt"), [
    (["interface HundredGigE0/0/0/0"], "(config-if)#"),
    (["interface Loopback9"], "(config-if)#"),
    (["router ospf 1"], "(config-ospf)#"),
    (["router ospf 1", "area 0"], "(config-ospf-ar)#"),
    (["router ospf 1", "area 0", "interface Loopback0"], "(config-ospf-ar-if)#"),
    (["router bgp 65000"], "(config-bgp)#"),
    (["router bgp 65000", "address-family ipv4 unicast"], "(config-bgp-af)#"),
    (["router bgp 65000", "neighbor 10.0.12.2"], "(config-bgp-nbr)#"),
    (["router bgp 65000", "neighbor 10.0.12.2", "address-family ipv4 unicast"], "(config-bgp-nbr-af)#"),
    (["router bgp 65000", "vrf CUST-B"], "(config-bgp-vrf)#"),
    (["vrf CUST-B"], "(config-vrf)#"),
    (["vrf CUST-B", "address-family ipv4 unicast"], "(config-vrf-af)#"),
    (["router static"], "(config-static)#"),
    (["router static", "address-family ipv4 unicast"], "(config-static-afi)#"),
    (["route-policy PASS"], "(config-rpl)#"),
])
def test_sub_mode_prompts(lab, cmds, prompt):
    assert _cfg(lab[0], *cmds).prompt == P + prompt


def test_exit_pops_one_level_and_end_asks_only_when_something_is_staged(lab):
    s = _cfg(lab[0], "router ospf 1", "area 0", "interface Loopback0")
    for p in ("(config-ospf-ar)#", "(config-ospf)#", "(config)#"):
        s.execute("exit")
        assert s.prompt == P + p
    assert s.execute("end") == "" and s.prompt == f"{P}#"


# ----------------------------- two-stage commit -------------------------------------
def test_config_edits_the_candidate_only_until_commit(lab):
    s, pe = lab[0], lab[1]
    _cfg(s, "interface GigabitEthernet0/0/0/1", "ipv4 address 10.0.99.1 255.255.255.0", "no shutdown")
    assert "10.0.99.1" not in _run(s)                              # running config unchanged
    assert pe.interfaces["GigabitEthernet0/0/0/1"].ips == []       # sim untouched
    pending = s.execute("show configuration")
    assert pending.startswith("Building configuration...\n!! IOS XR Configuration 26.3.1\ninterface GigabitEthernet0/0/0/1\n")
    assert " ipv4 address 10.0.99.1 255.255.255.0\n" in pending and pending.endswith("!\nend\n")
    assert s.execute("commit") == ""
    assert " ipv4 address 10.0.99.1 255.255.255.0\n" in _run(s)
    assert [str(i) for i in pe.interfaces["GigabitEthernet0/0/0/1"].ips] == ["10.0.99.1/24"]
    assert s.execute("show configuration") == ""                  # nothing left to commit
    assert s.execute("commit") == "% No configuration changes to commit.\n"
    assert s.prompt == f"{P}(config-if)#"                          # commit keeps the session in config mode


def test_abort_drops_the_candidate_and_returns_to_exec(lab):
    s = _cfg(lab[0], "hostname EDGE", "interface Loopback9", "ipv4 address 10.9.9.9 255.255.255.255")
    assert s.prompt == f"{P}(config-if)#"                          # the prompt shows the running hostname
    assert s.execute("abort") == "" and s.prompt == f"{P}#"
    assert _run(s) == lab[3]
    _cfg(s)
    assert s.execute("show configuration") == ""                   # a new session starts from the running config


def test_exit_question_yes_no_cancel(lab):
    s = lab[0]
    _cfg(s, "hostname EDGE")
    assert s.execute("end") == ASK and s.prompt == f"{P}(config)#"
    assert s.execute("cancel") == "" and s.prompt == f"{P}(config)#"       # (an empty line never reaches the dialect)
    assert s.execute("end") == ASK
    assert s.execute("maybe") == "Please enter yes, no or cancel.\n" + ASK
    assert s.execute("yes") == "" and s.prompt == "RP/0/RP0/CPU0:EDGE#"
    _cfg(s, "hostname PE1")
    assert s.execute("exit") == ASK                                # `exit` from the top config level asks too
    assert s.execute("no") == "" and s.prompt == "RP/0/RP0/CPU0:EDGE#"       # discarded
    assert "hostname EDGE" in _run(s)


def test_commit_records_show_changes_and_rollback_go_back_as_a_new_commit(lab):
    s, pe = lab[0], lab[1]
    _cfg(s, "interface GigabitEthernet0/0/0/0", "ipv4 address 10.7.7.1 255.255.255.0", "shutdown", "exit",
         "router static", "address-family ipv4 unicast", "10.88.0.0/24 10.0.12.2")
    s.execute("commit label first")
    s.execute("end")
    assert s.prompt == f"{P}#"
    first = [r for r in pe.routes if r.source == "static"]
    assert any(str(r.prefix) == "10.88.0.0/24" for r in first) and not pe.interfaces["GigabitEthernet0/0/0/0"].enabled
    lst = s.execute("show configuration commit list").splitlines()
    assert lst[0].split()[:3] == ["SN", "ID", "Label/ID"] and lst[2].split()[:3] == ["1", "1000000001", "first"]
    chg = s.execute("show configuration commit changes last 1")
    assert " ipv4 address 10.7.7.1 255.255.255.0\n" in chg and "  10.88.0.0/24 10.0.12.2\n" in chg
    assert "ipv4 address 10.0.12.1" not in chg                     # an edited single-value line is one change
    assert s.execute("show configuration commit changes 1000000001") == chg
    out = s.execute("rollback configuration last 1")
    assert out.endswith("Configuration successfully rolled back 1 commits.\n")
    assert _run(s) == lab[3]
    eth = pe.interfaces["GigabitEthernet0/0/0/0"]
    assert [str(i) for i in eth.ips] == ["10.0.12.1/30"] and eth.enabled
    assert not any(str(r.prefix) == "10.88.0.0/24" for r in pe.routes)
    assert len(s.execute("show configuration commit list").splitlines()) == 4          # the rollback is commit 2
    assert s.execute("rollback configuration to 1000000001").endswith("rolled back to 1000000001 commits.\n")
    assert "10.88.0.0/24 10.0.12.2" in _run(s)
    assert s.execute("rollback configuration last 9").startswith("% Failed to rollback")
    assert s.execute("show configuration commit changes last 9") == "% No such configuration commit found\n"
    assert s.execute("show configuration commit changes 42") == "% Commit ID 42 not found\n"


def test_rollback_refused_while_changes_are_staged(lab):
    s = _cfg(lab[0], "hostname EDGE")
    s.execute("commit")
    _cfg(s, "hostname PE1")
    assert s.execute("do rollback configuration last 1").startswith("% Rollback is refused")


def test_commit_with_an_undefined_route_policy_fails_and_changes_nothing(lab):
    s = _cfg(lab[0], "router bgp 65000", "neighbor 10.0.12.2", "remote-as 65001", "address-family ipv4 unicast",
             "route-policy PASS in")
    out = s.execute("commit")
    assert out.startswith("% Failed to commit one or more configuration items during a pseudo-atomic operation.")
    assert "10.0.12.2" not in _run(s)
    assert s.execute("do show configuration failed") == "!! SEMANTIC ERRORS: route-policy PASS is referenced but not defined\n"
    _cfg(s, "exit", "exit", "exit", "route-policy PASS", "pass", "end-policy")
    assert s.execute("commit") == ""
    run = _run(s)
    assert "route-policy PASS\n  pass\nend-policy\n" in run and "   route-policy PASS in\n" in run


# ----------------------------- interfaces -------------------------------------------
def test_interface_names_abbreviate_and_ipv4_address_is_stored_dotted(lab):
    s, pe = lab[0], lab[1]
    _cfg(s, "interface Gi0/0/0/1")
    assert s.prompt == f"{P}(config-if)#"
    _cfg(s, "ipv4 address 10.0.99.1/24")
    _cfg(s, "ipv4 address 10.0.98.1 255.255.255.0 secondary")
    s.execute("commit")
    blk = s.execute("do show running-config interface GigabitEthernet0/0/0/1")
    assert " ipv4 address 10.0.99.1 255.255.255.0\n" in blk and " ipv4 address 10.0.98.1 255.255.255.0 secondary\n" in blk
    assert [str(i) for i in pe.interfaces["GigabitEthernet0/0/0/1"].ips] == ["10.0.99.1/24", "10.0.98.1/24"]
    assert s.execute("ipv4 address 10.0.99.1 255.255.0.255").endswith(INVALID)
    assert s.execute("ipv4 address 10.0.99.1").startswith("% Incomplete")
    _cfg(s, "interface Hu0/0/0/3", "ipv4 address 10.3.3.1 255.255.255.252")        # not in the sim: text only
    assert s.execute("do show running-config").count("interface HundredGigE0/0/0/3") == 0     # candidate, not running
    assert s.execute("interface bogus9").endswith(INVALID)


def test_xr_interface_types(lab):
    s = lab[0]
    for typ in ("TenGigE0/0/0/5", "HundredGigE0/0/0/7", "TwentyFiveGigE0/0/0/2", "Bundle-Ether12", "Loopback44"):
        _cfg(s, f"interface {typ}")
        _cfg(s, "exit")
    assert s.execute("show configuration").count("interface ") == 5


# ----------------------------- OSPF -------------------------------------------------
def test_ospf_area_interfaces(lab):
    s = _cfg(lab[0], "router ospf 7", "router-id 10.255.255.7", "area 0", "interface GigabitEthernet0/0/0/1",
             "cost 20", "network point-to-point", "exit", "interface Loopback0")
    s.execute("commit")
    run = _run(s)
    assert ("router ospf 7\n router-id 10.255.255.7\n area 0\n  interface GigabitEthernet0/0/0/1\n   cost 20\n"
            "   network point-to-point\n") in run
    assert s.execute("area 0.0.0.5") == "" and s.prompt == f"{P}(config-ospf-ar)#"
    assert s.execute("area x").endswith(INVALID)
    assert s.execute("network 10.0.0.0/8 area 0").endswith(INVALID)       # XR has no network statement


# ----------------------------- BGP and the eBGP policy requirement -------------------
def test_bgp_blocks_and_validation(lab):
    s = _cfg(lab[0], "router bgp 65000", "bgp router-id 10.255.255.1", "address-family ipv4 unicast", "network 10.1.0.0/16",
             "exit", "neighbor 10.0.12.2", "remote-as 65001", "update-source Loopback0", "description P2",
             "address-family ipv4 unicast", "next-hop-self", "exit", "exit", "vrf CUST-B", "rd 65000:200")
    s.execute("commit")
    run = _run(s)
    assert " address-family ipv4 unicast\n  network 10.1.0.0/16\n" in run
    assert " neighbor 10.0.12.2\n  remote-as 65001\n  update-source Loopback0\n  description P2\n  address-family ipv4 unicast\n   next-hop-self\n" in run
    assert " vrf CUST-B\n  rd 65000:200\n" in run
    assert s.execute("router bgp 65001") == "% BGP is already running with AS number 65000\n"
    assert s.execute("neighbor nothost").endswith(INVALID)
    assert s.execute("remote-as 65001").endswith(INVALID)                # only inside a neighbor
    assert s.execute("network 10.1.0.0").endswith(INVALID)


def _ebgp_net(policy: bool, unsafe: bool = False):
    """PE1 (iosxr, AS 65000) peers with P2 (AS 65001) which originates 198.51.100.0/24."""
    net = Network(seed=3)
    pe = net.add_device(Router("PE1", nos="iosxr"))
    p2 = net.add_device(Router("P2", nos="iosxr"))
    net.connect("l", net.add_iface(pe, "GigabitEthernet0/0/0/0", ["10.0.0.1/30"]), net.add_iface(p2, "GigabitEthernet0/0/0/0", ["10.0.0.2/30"]))
    b1 = BgpProcess(pe, asn=65000, router_id="1.1.1.1", keepalive_interval=1.0)
    b1.add_neighbor("10.0.0.2", 65001)
    b2 = BgpProcess(p2, asn=65001, router_id="2.2.2.2", keepalive_interval=1.0)
    b2.add_neighbor("10.0.0.1", 65000)
    b2.advertise_network("198.51.100.0/24")
    s = CliSession(net, pe)
    cmds = ["configure", "route-policy PASS", "pass", "end-policy", "router bgp 65000", "bgp router-id 1.1.1.1"]
    cmds += ["bgp unsafe-ebgp-policy"] if unsafe else []
    cmds += ["neighbor 10.0.0.2", "remote-as 65001", "address-family ipv4 unicast"]
    cmds += ["route-policy PASS in", "route-policy PASS out"] if policy else []
    cmds += ["commit", "end"]
    for c in cmds:
        assert s.execute(c) == "", c
    net.start()
    net.run_for(30.0)
    return s, b1


def test_ebgp_without_policy_drops_every_route():
    s, b1 = _ebgp_net(policy=False)
    peer = b1.peers[next(iter(b1.peers))]
    assert peer.state == "established" and not peer.rib_in            # the session is up, nothing is accepted
    assert "198.51.100.0/24" not in s.execute("show route")
    assert "eBGP neighbor with no inbound or outbound policy; defaults to 'drop'" in s.execute("show bgp neighbors 10.0.0.2")
    row = s.execute("show bgp summary").splitlines()[-1].split()
    assert row[0] == "10.0.0.2" and row[2] == "65001" and row[-1] == "0"


def test_ebgp_with_policy_or_unsafe_knob_learns_the_route():
    for kw in ({"policy": True}, {"policy": False, "unsafe": True}):
        s, _ = _ebgp_net(**kw)
        assert "B    198.51.100.0/24 [20/1] via 10.0.0.2" in s.execute("show route")
        assert row_ok(s.execute("show bgp summary"))
    out = _ebgp_net(policy=True)[0].execute("show bgp neighbors 10.0.0.2")
    assert "defaults to 'drop'" not in out and "Policy for incoming advertisements is configured" in out


def row_ok(text: str) -> bool:
    row = text.splitlines()[-1].split()
    return row[0] == "10.0.0.2" and row[-1] == "1"


def test_removing_the_policy_puts_the_drop_back():
    s, b1 = _ebgp_net(policy=True)
    peer = next(iter(b1.peers.values()))
    assert peer.plist_in == () and peer.plist_out == ()
    _cfg(s, "router bgp 65000", "neighbor 10.0.0.2", "address-family ipv4 unicast", "no route-policy PASS in")
    s.execute("commit")
    assert len(peer.plist_in) == 1 and peer.plist_in[0].action == "deny" and peer.plist_out == ()


def test_ibgp_is_never_gated(lab):
    s, pe = lab[0], lab[1]
    b = BgpProcess(pe, asn=65000, router_id="10.255.255.1")
    b.add_neighbor("10.255.255.2", 65000)
    s.execute("configure")
    s.execute("router bgp 65000")
    s.execute("neighbor 10.255.255.2")
    s.execute("description touched")
    assert s.execute("commit") == ""
    assert b.peers[next(iter(b.peers))].plist_in == ()


# ----------------------------- static routes ----------------------------------------
def test_router_static_reaches_the_sim_only_at_commit(lab):
    s, pe = lab[0], lab[1]
    _cfg(s, "router static", "address-family ipv4 unicast", "10.77.0.0/24 10.0.12.2")
    assert not any(str(r.prefix) == "10.77.0.0/24" for r in pe.routes)
    s.execute("commit")
    assert any(str(r.prefix) == "10.77.0.0/24" and str(r.next_hop) == "10.0.12.2" for r in pe.routes)
    assert "S    10.77.0.0/24 [1/0] via 10.0.12.2" in s.execute("do show route")
    _cfg(s, "no 10.77.0.0/24 10.0.12.2")
    s.execute("commit")
    assert not any(str(r.prefix) == "10.77.0.0/24" for r in pe.routes)
    assert s.execute("10.77.0.0 10.0.12.2").endswith(INVALID)


# ----------------------------- show -------------------------------------------------
def test_show_ipv4_interface_brief_and_route_shapes(lab):
    s = lab[0]
    rows = s.execute("show ipv4 interface brief").splitlines()
    assert rows[0].split() == ["Interface", "IP-Address", "Status", "Protocol", "Vrf-Name"]
    by = {r.split()[0]: r.split()[1:] for r in rows[1:]}
    assert by["GigabitEthernet0/0/0/0"] == ["10.0.12.1", "Up", "Up", "default"]
    assert by["GigabitEthernet0/0/0/1"] == ["Unassigned", "Down", "Down", "default"]
    route = s.execute("show route")
    assert route.startswith("Codes: C - connected, S - static") and "Gateway of last resort is not set" in route
    assert "C    10.0.12.0/30 is directly connected" in route and "L    10.0.12.1/32 is directly connected" in route
    assert s.execute("show route vrf nothere") == "% VRF nothere does not exist\n"
    assert s.execute("show interfaces GigabitEthernet0/0/0/0").startswith("GigabitEthernet0/0/0/0 is up, line protocol is up")
    assert s.execute("show interfaces Hu9/9/9/9").endswith(INVALID)


def test_show_running_config_sections_and_pipes(lab):
    s = lab[0]
    assert s.execute("show running-config") == lab[3]
    assert s.execute("show running-config router ospf").startswith("router ospf 1\n router-id 10.255.255.1\n area 0\n")
    assert s.execute("show running-config router bgp").startswith("router bgp 65000\n bgp router-id")
    assert s.execute("show running-config interface Loopback0").startswith("interface Loopback0\n ipv4 address 10.255.255.1 255.255.255.255\n")
    assert s.execute("show running-config | include ^hostname") == "hostname PE1\n"
    assert s.execute("show running-config | count").startswith("Count: ")
    assert s.execute("show running-config interface Hu9/9/9/9").endswith(INVALID)


def test_show_ospf_neighbor_and_bgp_summary_read_the_sim():
    from engine.netstack.protocols.ospf import OspfProcess
    net = Network(seed=2)
    a = net.add_device(Router("A", nos="iosxr"))
    b = net.add_device(Router("B", nos="iosxr"))
    net.connect("l", net.add_iface(a, "GigabitEthernet0/0/0/0", ["10.0.0.1/30"]), net.add_iface(b, "GigabitEthernet0/0/0/0", ["10.0.0.2/30"]))
    OspfProcess(a, router_id="1.1.1.1", hello_interval=0.5)
    OspfProcess(b, router_id="2.2.2.2", hello_interval=0.5)
    net.start()
    net.run_for(20.0)
    out = CliSession(net, a).execute("show ospf neighbor").splitlines()
    assert out[0] == "Neighbors for OSPF 1" and out[2].split()[:3] == ["Neighbor", "ID", "Pri"]
    assert out[3].split()[0] == "2.2.2.2" and "FULL" in out[3] and out[3].split()[-2:] == ["10.0.0.2", "GigabitEthernet0/0/0/0"]
    assert out[-1] == "Total neighbor count: 1"
    assert CliSession(net, a).execute("show bgp summary") == ""


def test_show_bgp_summary_lists_configured_peers_as_idle_without_a_process(lab):
    rows = lab[0].execute("show bgp summary").splitlines()
    assert rows[0] == "BGP router identifier 10.255.255.1, local AS number 65000"
    assert rows[-1].split()[:3] == ["10.255.255.2", "0", "65000"] and rows[-1].split()[-1] == "Idle"


# ----------------------------- errors -----------------------------------------------
def test_invalid_incomplete_and_ambiguous(lab):
    s = lab[0]
    assert s.execute("frobnicate") == " " * len(f"{P}#") + "^\n" + INVALID
    assert s.execute("show frob") == " " * len(f"{P}#show ") + "^\n" + INVALID
    assert s.execute("show route vrf").startswith("% Incomplete command.")
    assert s.execute("commit") .endswith(INVALID)              # config-only command in EXEC
    assert s.execute("abort").endswith(INVALID)
    _cfg(s)
    assert s.execute("interface") == "% Incomplete command.\n"
    assert s.execute("no") == "% Incomplete command.\n"
    assert s.execute("hostname") == "% Incomplete command.\n"
    assert s.execute("co") .startswith("% Ambiguous command:")


def test_exec_only_commands_need_do_and_show_is_limited_in_config_mode(lab):
    s = _cfg(lab[0])
    assert s.execute("ping 10.0.12.2").endswith(INVALID)
    assert s.execute("show ipv4 interface brief").endswith(INVALID)       # only run/configuration shows without `do`
    assert s.execute("do show ipv4 interface brief").startswith("Interface ")
    assert s.execute("show running-config interface Loopback0").startswith("interface Loopback0")
    assert s.execute("do").startswith("% Incomplete")


def test_unimplemented_real_commands_say_so(lab):
    assert lab[0].execute("show inventory").endswith("is not implemented in the NetGeo console\n")
    assert lab[0].execute("reload").endswith("is not implemented in the NetGeo console\n")


def test_ping_and_traceroute_xr_shape(lab):
    s = lab[0]
    out = s.execute("ping 10.0.12.2")
    assert out.startswith("Type escape sequence to abort.\nSending 5, 100-byte ICMP Echos to 10.0.12.2")
    assert "Success rate is 100 percent (2/2)" in s.execute("ping ipv4 10.0.12.2 repeat 2")
    assert s.execute("traceroute ipv4 10.0.12.2").startswith("Type escape sequence to abort.\nTracing the route to 10.0.12.2")


def test_pasting_the_golden_into_an_empty_device_stages_then_commits():
    s, _, _, render = _lab(empty=True)
    s.execute("configure")
    assert "Invalid" not in s.execute(render)
    assert s.execute("cancel") == ""                                  # the pasted `end` asked about the staged changes
    assert s.execute("show configuration").startswith("Building configuration...")
    assert _run(s).strip() == ""
    assert s.execute("commit") == ""
    run = _run(s)
    assert run.count("router bgp 65000") == 1 and run.count("router ospf 1") == 1 and run.count("router static") == 1


def test_ebgp_render_with_the_pass_all_policy_is_accepted_and_committable():
    node = _node(*CASES["iosxr"])
    node.intent = {**node.intent, "bgp": {**node.intent["bgp"], "neighbors": [{"ip": "10.0.12.2", "remote_as": 65001}]}}
    render = configgen.render(node, "iosxr")
    assert "route-policy PASS\n  pass\nend-policy\n" in render and "   route-policy PASS in\n   route-policy PASS out\n" in render
    net = Network(seed=1)
    pe = net.add_device(Router("PE1", nos="iosxr"))
    rc = configgen.running_config(node, "iosxr")
    pe.config_source = lambda: RunningConfig("", rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete)
    s = CliSession(net, pe)
    s.execute("configure")
    assert "Invalid" not in s.execute(render)
    s.execute("cancel")
    assert s.execute("commit") == ""
    assert s.execute("show running-config").count("route-policy PASS in") == 1


# ----------------------------- Batfish oracle over what the dialect committed -------
def test_batfish_parses_the_config_the_dialect_committed(lab, tmp_path):
    from tests import batfish_support as bfs
    from tests.test_batfish_oracle import ALLOWED_UNRECOGNIZED
    try:
        bf = bfs.connect()
    except bfs.BatfishUnavailable as e:
        pytest.skip(f"Batfish unavailable: {e}")
    s = _cfg(lab[0], "interface GigabitEthernet0/0/0/1", "ipv4 address 10.9.9.1 255.255.255.0", "no shutdown", "exit",
             "route-policy PASS", "pass", "end-policy", "router ospf 1", "area 0", "interface GigabitEthernet0/0/0/1", "exit", "exit",
             "router bgp 65000", "neighbor 10.0.12.2", "remote-as 65001", "address-family ipv4 unicast", "route-policy PASS in",
             "route-policy PASS out")
    assert s.execute("commit") == ""
    path = tmp_path / "iosxr-dialect.cfg"
    path.write_text(_run(s), encoding="utf-8", newline="\n")
    a = bfs.analyze(bf, "iosxr-dialect", {path.name: path}, "CISCO_IOS_XR", "!")
    assert a.status[path.name] in ("PASSED", "PARTIALLY_UNRECOGNIZED"), a.issues
    assert not [w for w in a.warnings if ("iosxr", w["text"].strip()) not in ALLOWED_UNRECOGNIZED], a.warnings
    ifs = {r.Interface.interface.lower(): str(r.Primary_Address) for r in a.questions("interfaceProperties").itertuples()}
    assert ifs["gigabitethernet0/0/0/1"] == "10.9.9.1/24" and ifs["gigabitethernet0/0/0/0"] == "10.0.12.1/30"
    assert {str(r.Remote_AS) for r in a.questions("bgpPeerConfiguration").itertuples()} >= {"65001", "65000"}


def test_n64_show_route_protocol_filter(lab):
    s, *_ = lab
    assert "10.0.12.0/30" in s.execute("show route connected")
    assert "10.0.12.0/30" not in s.execute("show route static")
    assert s.execute("show route bogus").startswith("% Invalid")
