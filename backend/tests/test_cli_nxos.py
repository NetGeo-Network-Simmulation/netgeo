"""Cisco NX-OS console depth (founder plan C9): prompts, feature gating, interface OSPF, BGP blocks, checkpoint/rollback, show.

Lab: PE1 (``nxos``, config-gen golden render as running config) cabled to P2 over 10.0.12.0/30 (Ethernet1/1); PE1 also owns
loopback0 10.255.255.1/32 and an unwired Ethernet1/2. Strings that stay UNVERIFIED are listed in ``engine/netstack/cli/nxos.py``.
"""
from __future__ import annotations

import pytest

from app.services import configgen
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.routing import Router
from tests.test_configgen_golden import CASES, _node

INVALID = "% Invalid command at '^' marker.\n"


def _lab(empty: bool = False):
    node = _node(*CASES["nxos"])
    net = Network(seed=1)
    pe = net.add_device(Router(node.name, nos="nxos"))
    p2 = net.add_device(Router("P2", nos="nxos"))
    net.connect("l", net.add_iface(pe, "Ethernet1/1", ["10.0.12.1/30"]), net.add_iface(p2, "Ethernet1/1", ["10.0.12.2/30"]))
    net.add_iface(pe, "Ethernet1/2", [])
    net.add_iface(pe, "loopback0", ["10.255.255.1/32"])
    rc = configgen.running_config(node, "nxos")
    if empty:
        rc = RunningConfig("", rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete)
    pe.config_source = lambda: rc
    net.start()
    return CliSession(net, pe), pe, p2, configgen.render(node, "nxos")


@pytest.fixture
def lab():
    return _lab()


@pytest.fixture
def bare():
    return _lab(empty=True)


def _cfg(s: CliSession, *cmds: str) -> CliSession:
    if s.mode == "priv":
        s.execute("configure terminal")
    for c in cmds:
        out = s.execute(c)
        assert out == "", f"{c!r} -> {out!r}"
    return s


# ----------------------------- modes & prompts --------------------------------------
def test_session_opens_privileged_and_has_no_enable(lab):
    s = lab[0]
    assert s.prompt == "PE1#"
    assert s.execute("enable") == "    ^\n" + INVALID
    assert s.execute("configure terminal").startswith("Enter configuration commands")
    assert s.prompt == "PE1(config)#"
    s.execute("end")
    assert s.prompt == "PE1#"
    s.execute("conf t")
    assert s.prompt == "PE1(config)#"
    s.execute("exit")
    assert s.prompt == "PE1#"


@pytest.mark.parametrize(("cmds", "prompt"), [
    (["interface Ethernet1/1"], "PE1(config-if)#"),
    (["interface loopback0"], "PE1(config-if)#"),
    (["router ospf 1"], "PE1(config-router)#"),
    (["router bgp 65000"], "PE1(config-router)#"),
    (["router bgp 65000", "address-family ipv4 unicast"], "PE1(config-router-af)#"),
    (["router bgp 65000", "neighbor 10.0.12.2"], "PE1(config-router-neighbor)#"),
    (["router bgp 65000", "neighbor 10.0.12.2", "address-family ipv4 unicast"], "PE1(config-router-neighbor-af)#"),
    (["vrf context CUST-A"], "PE1(config-vrf)#"),
    (["vrf context CUST-A", "address-family ipv4 unicast"], "PE1(config-vrf-af-ipv4)#"),
    (["vlan 30"], "PE1(config-vlan)#"),
])
def test_sub_mode_prompts(lab, cmds, prompt):
    assert _cfg(lab[0], *cmds).prompt == prompt


def test_exit_pops_one_level_and_end_leaves_all(lab):
    s = _cfg(lab[0], "router bgp 65000", "neighbor 10.0.12.2", "address-family ipv4 unicast")
    for p in ("PE1(config-router-neighbor)#", "PE1(config-router)#", "PE1(config)#", "PE1#"):
        s.execute("exit")
        assert s.prompt == p
    _cfg(s, "interface loopback0")
    assert s.execute("end") == "" and s.prompt == "PE1#"


# ----------------------------- feature gating ---------------------------------------
@pytest.mark.parametrize("cmd", ["router ospf 1", "router bgp 65000", "router isis 1", "interface Vlan10", "show ip ospf neighbors",
                                 "show bgp ipv4 unicast summary", "show running-config ospf"])
def test_commands_of_a_disabled_feature_are_not_in_the_parse_tree(bare, cmd):
    s = bare[0]
    out = s.execute(cmd) if cmd.startswith("show") else _cfg(s).execute(cmd)
    assert out.endswith(INVALID), out
    assert s.prompt in ("PE1#", "PE1(config)#")                     # the mode did not change
    assert "router" not in s.execute("show running-config") and "Vlan" not in s.execute("show running-config")


def test_caret_points_at_the_first_token_the_enabled_features_cannot_parse(bare):
    s = _cfg(bare[0], "feature bgp")
    out = s.execute("router ospf 1")
    assert out == " " * (len("PE1(config)#") + len("router ")) + "^\n" + INVALID     # `router` parses (bgp is on), `ospf` does not


def test_feature_enables_then_no_feature_purges_its_config(bare):
    s = _cfg(bare[0], "feature ospf", "router ospf 1", "router-id 1.1.1.1", "exit", "interface Ethernet1/1",
             "ip router ospf 1 area 0", "no switchport", "end")
    cfg = s.execute("show running-config")
    assert cfg.index("feature ospf") < cfg.index("router ospf 1") and "ip router ospf 1 area 0.0.0.0" in cfg
    _cfg(s, "no feature ospf")
    cfg = s.execute("show running-config")
    assert "ospf" not in cfg and "interface Ethernet1/1" in cfg and "no switchport" in cfg
    assert s.execute("router ospf 1").endswith(INVALID)


def test_feature_names_and_show_feature(bare):
    s = bare[0]
    assert _cfg(s).execute("feature nonsense") == " " * (len("PE1(config)#") + len("feature ")) + "^\n" + INVALID
    assert s.execute("feature") == "% Incomplete command at '^' marker.\n"
    _cfg(s, "feature lacp", "feature interface-vlan")
    table = {ln.split()[0]: ln.split()[-1] for ln in s.execute("show feature").splitlines()[2:]}
    assert table["lacp"] == table["interface-vlan"] == "enabled" and table["ospf"] == table["bgp"] == "disabled"
    assert s.execute("interface Vlan10") == "" and s.prompt == "PE1(config-if)#"
    assert s.execute("exit") == "" and s.execute("interface Ethernet1/1") == ""
    assert s.execute("channel-group 5 mode active") == ""
    assert "channel-group 5 mode active" in s.execute("show running-config")


def test_lacp_needs_its_feature(bare):
    s = _cfg(bare[0], "interface Ethernet1/1")
    assert s.execute("channel-group 5 mode active").endswith(INVALID)
    _cfg(s, "exit", "feature lacp", "interface Ethernet1/1", "channel-group 5 mode active")


# ----------------------------- interfaces & sim effects -----------------------------
def test_interface_names_abbreviate_and_no_switchport_is_stored(lab):
    s, pe = lab[0], lab[1]
    _cfg(s, "interface eth1/2")
    assert s.prompt == "PE1(config-if)#"
    _cfg(s, "ip address 10.0.99.1/24", "no shutdown")
    assert [str(i) for i in pe.interfaces["Ethernet1/2"].ips] == ["10.0.99.1/24"] and pe.interfaces["Ethernet1/2"].enabled
    blk = s.execute("do show running-config interface Ethernet1/2")
    assert "  no switchport\n" in blk and "  ip address 10.0.99.1/24\n" in blk and blk.count("no shutdown") == 1
    _cfg(s, "no ip address", "switchport", "shutdown")
    assert pe.interfaces["Ethernet1/2"].ips == [] and not pe.interfaces["Ethernet1/2"].enabled
    run = s.execute("do show running-config interface Ethernet1/2")
    assert "no switchport" not in run and "ip address" not in run and "  shutdown\n" in run
    assert s.execute("interface bogus9") .endswith(INVALID)


def test_ip_address_validation_and_secondary(lab):
    s = _cfg(lab[0], "interface Ethernet1/2")
    assert s.execute("ip address 10.0.99.1/33").endswith(INVALID)
    assert s.execute("ip address 10.0.99.1").startswith("% Incomplete")
    _cfg(s, "ip address 10.0.99.1/24", "ip address 10.0.98.1/24 secondary")
    assert len(lab[1].interfaces["Ethernet1/2"].ips) == 2
    assert "ip address 10.0.98.1/24 secondary" in s.execute("do show running-config")


def test_static_route_reaches_the_sim_and_no_removes_it(lab):
    s, pe = lab[0], lab[1]
    _cfg(s, "ip route 10.77.0.0/24 10.0.12.2")
    assert any(str(r.prefix) == "10.77.0.0/24" and str(r.next_hop) == "10.0.12.2" and r.source == "static" for r in pe.routes)
    assert "*via 10.0.12.2, [1/0]" in s.execute("show ip route")
    _cfg(s, "no ip route 10.77.0.0/24 10.0.12.2")
    assert not any(str(r.prefix) == "10.77.0.0/24" for r in pe.routes)
    assert s.execute("ip route 10.77.0.0 10.0.12.2").endswith(INVALID)


# ----------------------------- OSPF -------------------------------------------------
def test_interface_level_ospf_area_prints_dotted(lab):
    s = _cfg(lab[0], "interface Ethernet1/2", "ip router ospf 1 area 5")
    run = s.execute("do show running-config interface Ethernet1/2")
    assert "  ip router ospf 1 area 0.0.0.5\n" in run
    _cfg(s, "ip router ospf 1 area 0.0.0.7")                       # one OSPF instance/area per interface: replaced in place
    assert s.execute("do show running-config interface Ethernet1/2").count("ip router ospf") == 1
    assert s.execute("ip router ospf 1 area x").endswith(INVALID)
    assert s.execute("ip router ospf 1").startswith("% Incomplete")


def test_router_ospf_block_and_no_network_statement(lab):
    s = _cfg(lab[0], "router ospf 1", "router-id 10.255.255.9")
    assert "not simulated" in s.execute("auto-cost reference-bandwidth 100 Gbps")
    assert "router ospf 1\n  router-id 10.255.255.9\n" in s.execute("do show running-config")
    assert s.execute("network 10.0.0.0/8 area 0").endswith(INVALID)     # NX-OS enables OSPF per interface, not per network
    assert s.execute("router-id 300.1.1.1").endswith(INVALID)


# ----------------------------- BGP --------------------------------------------------
def test_bgp_neighbor_block_with_address_family(lab):
    s = _cfg(lab[0], "router bgp 65000", "neighbor 10.0.12.2", "remote-as 65001", "description P2", "update-source loopback0",
             "address-family ipv4 unicast", "send-community", "next-hop-self")
    run = s.execute("do show running-config")
    assert ("  neighbor 10.0.12.2\n    remote-as 65001\n    description P2\n    update-source loopback0\n"
            "    address-family ipv4 unicast\n      send-community\n      next-hop-self\n") in run


def test_neighbor_remote_as_one_liner_enters_the_neighbor_mode(lab):
    s = _cfg(lab[0], "router bgp 65000", "neighbor 10.0.12.2 remote-as 65001")
    assert s.prompt == "PE1(config-router-neighbor)#"
    assert s.execute("neighbor 10.0.12.9") == "" and s.prompt == "PE1(config-router-neighbor)#"
    assert "neighbor 10.0.12.9\n" in s.execute("show running-config")
    assert s.execute("neighbor 10.0.12.2 remote-as") .startswith("% Incomplete")
    assert s.execute("neighbor 10.0.12.2 remote-as x").endswith(INVALID)
    assert s.execute("neighbor nothost").endswith(INVALID)


def test_bgp_network_lives_in_the_af_and_second_as_is_refused(lab):
    s = _cfg(lab[0], "router bgp 65000", "address-family ipv4 unicast", "network 10.1.0.0/16")
    run = s.execute("do show running-config")
    af = run.index("  address-family ipv4 unicast\n    network 10.1.0.0/16\n")
    assert af < run.index("  neighbor 10.255.255.2")                    # in the router-level af, not the neighbor's
    assert s.execute("network 10.1.0.0").endswith(INVALID)
    s.execute("end")
    _cfg(s)
    assert s.execute("router bgp 65001") == "% BGP is already running with AS number 65000\n"
    assert s.execute("router bgp x").endswith(INVALID)
    assert s.execute("router bgp").startswith("% Incomplete")


def test_vrf_context_route_targets_and_member(lab):
    s = _cfg(lab[0], "vrf context CUST-B", "rd 65000:200", "address-family ipv4 unicast", "route-target both 65000:200")
    run = s.execute("do show running-config")
    assert ("vrf context CUST-B\n  rd 65000:200\n  address-family ipv4 unicast\n    route-target import 65000:200\n"
            "    route-target export 65000:200\n") in run
    _cfg(s, "exit")
    assert s.execute("rd nonsense").endswith(INVALID)
    _cfg(s, "end")
    _cfg(s, "interface Ethernet1/2", "vrf member CUST-B")
    assert "vrf member CUST-B" in s.execute("do show running-config interface Ethernet1/2")


# ----------------------------- show -------------------------------------------------
def test_show_ip_interface_brief_and_interface_brief_shapes(lab):
    s = lab[0]
    rows = s.execute("show ip interface brief").splitlines()
    assert rows[0] == 'IP Interface Status for VRF "default"(1)' and rows[1].split() == ["Interface", "IP", "Address", "Interface", "Status"]
    by = {r.split()[0]: r.split()[1:] for r in rows[2:]}
    assert by["Eth1/1"] == ["10.0.12.1", "protocol-up/link-up/admin-up"]
    assert by["Lo0"][0] == "10.255.255.1" and by["Eth1/2"] == ["unassigned", "protocol-down/link-down/admin-up"]
    brief = s.execute("show interface brief")
    assert "Eth1/1" in brief and "routed up      none" in brief and "Interface     Status     Description" in brief
    detail = s.execute("show interface Ethernet1/1")
    assert detail.startswith("Ethernet1/1 is up") and "Internet Address is 10.0.12.1/30" in detail
    assert s.execute("show interface Ethernet9/9").endswith(INVALID)


def test_show_ip_route_nxos_shape(lab):
    s = lab[0]
    _cfg(s, "ip route 192.168.5.0/24 10.0.12.2", "end")
    out = s.execute("show ip route").splitlines()
    assert out[0] == 'IP Route Table for VRF "default"' and out[2] == "'**' denotes best mcast next-hop"
    text = "\n".join(out)
    assert "10.0.12.0/30, ubest/mbest: 1/0, attached\n    *via 10.0.12.1, Eth1/1, [0/0]," in text and ", direct" in text
    assert "10.0.12.1/32, ubest/mbest: 1/0, attached\n    *via 10.0.12.1, Eth1/1, [0/0]," in text and ", local" in text
    assert "192.168.5.0/24, ubest/mbest: 1/0\n    *via 10.0.12.2, [1/0]," in text and text.rstrip().endswith("static")
    assert s.execute("show ip route vrf nothere") == '% VRF "nothere" does not exist\n'


def test_running_config_sections_and_pipes(lab):
    s = lab[0]
    assert s.execute("show running-config") == lab[3]
    assert s.execute("show running-config bgp").startswith("!Command: show running-config bgp\n\nfeature bgp\n\nrouter bgp 65000\n")
    ospf = s.execute("show running-config ospf")
    assert "router ospf 1\n  router-id 10.255.255.1\n" in ospf and "interface Ethernet1/1\n  ip router ospf 1 area 0.0.0.0\n" in ospf
    assert "mtu" not in ospf
    assert s.execute("show running-config interface Ethernet1/1").count("\ninterface ") == 1
    assert s.execute("show running-config interface Ethernet9/9").endswith(INVALID)
    assert s.execute("show running-config | section router bgp").startswith("router bgp 65000\n  router-id")
    assert s.execute("show running-config | include ^hostname") == "hostname PE1\n"
    assert s.execute("show running-config | count").startswith("Count: ")
    assert s.execute("show running-config | bogus x").endswith(INVALID)


def test_show_ospf_and_bgp_tables_read_the_sim():
    from engine.netstack.protocols.bgp import BgpProcess
    from engine.netstack.protocols.ospf import OspfProcess
    net = Network(seed=2)
    a = net.add_device(Router("A", nos="nxos"))
    b = net.add_device(Router("B", nos="nxos"))
    net.connect("l", net.add_iface(a, "Ethernet1/1", ["10.0.0.1/30"]), net.add_iface(b, "Ethernet1/1", ["10.0.0.2/30"]))
    OspfProcess(a, router_id="1.1.1.1", hello_interval=0.5)
    OspfProcess(b, router_id="2.2.2.2", hello_interval=0.5)
    BgpProcess(a, asn=65000, router_id="1.1.1.1", keepalive_interval=1.0).add_neighbor("10.0.0.2", 65001)
    b2 = BgpProcess(b, asn=65001, router_id="2.2.2.2", keepalive_interval=1.0)
    b2.add_neighbor("10.0.0.1", 65000)
    b2.advertise_network("198.51.100.0/24")
    net.start()
    net.run_for(20.0)
    s = CliSession(net, a)
    s.execute("configure terminal")
    s.execute("feature ospf")
    s.execute("feature bgp")
    s.execute("end")
    ospf = s.execute("show ip ospf neighbors").splitlines()
    assert ospf[0].strip() == "OSPF Process ID 1 VRF default" and ospf[1].strip() == "Total number of neighbors: 1"
    assert ospf[3].split()[0] == "2.2.2.2" and "FULL" in ospf[3] and ospf[3].split()[-2:] == ["10.0.0.2", "Eth1/1"]
    bgp = s.execute("show bgp ipv4 unicast summary").splitlines()
    assert bgp[0] == "BGP summary information for VRF default, address family IPv4 Unicast"
    assert bgp[1] == "BGP router identifier 1.1.1.1, local AS number 65000"
    assert bgp[-1].split()[:3] == ["10.0.0.2", "4", "65001"] and bgp[-1].split()[-1] == "1"
    assert "198.51.100.0/24, ubest/mbest: 1/0" in s.execute("show ip route") and "bgp-65000, external, tag 65000" in s.execute("show ip route")


def test_show_bgp_summary_lists_configured_peers_as_idle_without_a_process(lab):
    rows = lab[0].execute("show bgp ipv4 unicast summary").splitlines()
    assert rows[1] == "BGP router identifier 10.255.255.1, local AS number 65000"
    assert rows[-1].split() == ["10.255.255.2", "4", "65000", "0", "0", "0", "0", "0", "never", "Idle"]


# ----------------------------- copy / checkpoint / rollback ------------------------
def test_copy_running_config_startup_config(lab):
    s = lab[0]
    assert s.execute("show startup-config") == "No startup-config\n"
    assert s.execute("copy running-config startup-config").endswith("Copy complete.\n")
    assert s.execute("show startup-config") == lab[3]
    assert s.execute("copy running-config bootflash:x").endswith(INVALID)


def test_checkpoint_and_rollback_restore_text_and_sim(lab):
    s, pe = lab[0], lab[1]
    assert s.execute("checkpoint before") == "..Done\n"
    assert s.execute("checkpoint before") == "ERROR: Checkpoint before already exists\n"
    _cfg(s, "hostname EDGE", "interface Ethernet1/1", "ip address 10.7.7.1/24", "shutdown", "exit",
         "ip route 10.88.0.0/24 10.0.12.2", "end")
    assert s.prompt == "EDGE#" and not pe.interfaces["Ethernet1/1"].enabled
    out = s.execute("rollback running-config checkpoint before")
    assert out.endswith("Rollback completed successfully.\n")
    assert s.prompt == "PE1#" and s.execute("show running-config") == lab[3]
    eth = pe.interfaces["Ethernet1/1"]
    assert [str(i) for i in eth.ips] == ["10.0.12.1/30"] and eth.enabled
    assert not any(str(r.prefix) == "10.88.0.0/24" for r in pe.routes)
    assert s.execute("rollback running-config checkpoint nope") == "ERROR: Checkpoint nope does not exist\n"
    assert s.execute("rollback running-config checkpoint before wrong").endswith(INVALID)
    summary = s.execute("show checkpoint summary")
    assert summary.startswith("User Checkpoint Summary\n") and "1) before:" in summary
    assert s.execute("show checkpoint before").startswith("! target: Cisco NX-OS")


# ----------------------------- errors -----------------------------------------------
def test_invalid_incomplete_and_ambiguous_have_the_caret_shape(lab):
    s = lab[0]
    assert s.execute("frobnicate") == "    ^\n" + INVALID
    assert s.execute("show ip frob") == " " * (len("PE1#") + len("show ip ")) + "^\n" + INVALID
    assert s.execute("show ip route vrf") .startswith("% Incomplete command")
    assert s.execute("co") == " " * len("PE1#") + "^\n% Ambiguous command at '^' marker.\n"
    _cfg(s)
    assert s.execute("interface").startswith("% Incomplete command")
    assert s.execute("no").startswith("% Incomplete command")
    assert s.execute("hostname") .startswith("% Incomplete command")


def test_unimplemented_real_commands_say_so_instead_of_invalid(lab):
    assert lab[0].execute("show vpc").endswith("is not implemented in the NetGeo console\n")
    assert lab[0].execute("reload").endswith("is not implemented in the NetGeo console\n")


def test_help_lists_the_keywords_of_the_enabled_features(bare):
    s = bare[0]
    _cfg(s, "feature bgp")
    out = s.execute("router ?")
    assert "bgp" in out and "ospf" not in out


def test_show_works_inside_config_modes_and_do_is_accepted(lab):
    s = _cfg(lab[0], "interface loopback0")
    assert s.execute("show hostname") == "PE1\n"
    assert s.execute("do show hostname") == "PE1\n"
    assert s.execute("do").startswith("% Incomplete")


def test_ping_and_traceroute(lab):
    s = lab[0]
    out = s.execute("ping 10.0.12.2 count 2")
    assert out.splitlines()[0] == "PING 10.0.12.2 (10.0.12.2): 56 data bytes" and "2 packets transmitted, 2 packets received, 0.00% packet loss" in out
    assert s.execute("ping nohost") == "ping: unknown host nohost\n"
    assert s.execute("traceroute 10.0.12.2").splitlines()[0].startswith("traceroute to 10.0.12.2 (10.0.12.2), 30 hops max")


def test_pasting_the_golden_into_an_empty_device_needs_the_features_first(bare):
    s, render = bare[0], bare[3]
    s.execute("configure terminal")
    body = [ln for ln in render.splitlines() if not ln.startswith("feature ")]
    assert "% Invalid command" in s.execute("\n".join(body))            # router ospf / router bgp before `feature`
    s2 = _lab(empty=True)[0]
    s2.execute("configure terminal")
    assert "Invalid" not in s2.execute(render)
    s2.execute("end")
    assert s2.execute("show running-config").count("router bgp 65000") == 1


# ----------------------------- Batfish oracle over what the dialect wrote -----------
def _batfish(name: str, text: str, tmp_path):
    from tests import batfish_support as bfs
    try:
        bf = bfs.connect()
    except bfs.BatfishUnavailable as e:
        pytest.skip(f"Batfish unavailable: {e}")
    path = tmp_path / f"{name}.cfg"
    path.write_text(text, encoding="utf-8", newline="\n")
    return bfs.analyze(bf, name, {path.name: path}, "CISCO_NX", "!")


def test_batfish_parses_the_config_the_dialect_writes(lab, tmp_path):
    from tests.test_batfish_oracle import ALLOWED_UNRECOGNIZED
    s = _cfg(lab[0], "router ospf 9", "router-id 9.9.9.9", "exit", "interface Ethernet1/2", "ip address 10.9.9.1/24",
             "ip router ospf 9 area 0", "no shutdown", "exit", "router bgp 65000", "neighbor 10.0.12.2 remote-as 65001",
             "address-family ipv4 unicast", "end")
    a = _batfish("nxos-dialect", s.execute("show running-config"), tmp_path)
    assert a.status["nxos-dialect.cfg"] in ("PASSED", "PARTIALLY_UNRECOGNIZED"), a.issues
    assert not [w for w in a.warnings if ("nxos", w["text"].strip()) not in ALLOWED_UNRECOGNIZED], a.warnings
    ifs = {r.Interface.interface.lower(): str(r.Primary_Address) for r in a.questions("interfaceProperties").itertuples()}
    assert ifs["ethernet1/2"] == "10.9.9.1/24" and ifs["ethernet1/1"] == "10.0.12.1/30"
    assert "9.9.9.9" in {str(r["Router_ID"]) for _, r in a.questions("ospfProcessConfiguration").iterrows()}
    assert {str(r.Remote_AS) for r in a.questions("bgpPeerConfiguration").itertuples()} >= {"65001", "65000"}


def test_n64_show_ip_route_protocol_filter(lab):
    s, *_ = lab
    direct = s.execute("show ip route direct")
    assert "10.0.12.0/30" in direct and "direct" in direct
    assert "10.0.12.0/30" not in s.execute("show ip route static")
    assert s.execute("show ip route bogus").startswith("% Invalid")
