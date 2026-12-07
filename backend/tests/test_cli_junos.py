"""Juniper Junos console depth (Slice 3.6): modes, candidate/commit/compare/rollback, abbreviation, errors,
sim effects on commit, show, pipes, curly/set round trip and ``load`` paste.

Lab: PE1 (``junos``, config-gen golden render as the first active configuration) cabled to P over 10.0.12.0/30,
P owns 10.77.0.0/24 behind it; PE1 ge-0/0/1 goes to the access switch SW1. Strings that stay UNVERIFIED are
listed in ``engine/netstack/cli/junos.py``.

Commit model under test: two-stage, shared candidate on the device, 50-deep rollback history,
``commit confirmed`` accepted without an automatic rollback.
"""
from __future__ import annotations

from ipaddress import IPv4Interface

import pytest

from app.services import configgen
from engine.netstack import Network
from engine.netstack.cli import CliSession, junos
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.protocols.bgp import BgpProcess
from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.routing import Router, Vrf
from engine.netstack.switching import Switch
from tests.test_configgen_golden import CASES, _node

SET = "show configuration | display set"


def _lab(empty: bool = False):
    node = _node(*CASES["junos"])
    net = Network(seed=1)
    pe = net.add_device(Router(node.name, nos="junos"))
    p = net.add_device(Router("P", nos="junos"))
    sw = net.add_device(Switch("SW1", nos="junos"))
    net.connect("core", net.add_iface(pe, "ge-0/0/0", ["10.0.12.1/30"]),
                net.add_iface(p, "ge-0/0/0", ["10.0.12.2/30"]))
    net.connect("acc", net.add_iface(pe, "ge-0/0/1", []), net.add_iface(sw, "ge-0/0/1"))
    net.add_iface(pe, "lo0", ["10.255.255.1/32"])
    net.add_iface(p, "ge-0/0/1", ["10.77.0.1/24"])
    rc = configgen.running_config(node, "junos")
    if empty:
        rc = RunningConfig("", rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete)
    pe.config_source = lambda: rc
    net.start()
    return CliSession(net, pe), pe, p, sw, configgen.render(node, "junos")


@pytest.fixture
def lab():
    return _lab()


def _cfg(s: CliSession, *cmds: str) -> CliSession:
    if s.mode != "config":
        s.execute("configure")
    for c in cmds:
        out = s.execute(c)
        assert out == "", f"{c!r} -> {out!r}"
    return s


def _commit(s: CliSession, *cmds: str) -> None:
    _cfg(s, *cmds)
    assert s.execute("commit") == "commit complete\n"
    s.execute("exit")


# ----------------------------- modes, hierarchy, banner -----------------------------------
def test_modes_prompt_and_hierarchy(lab):
    s = lab[0]
    assert s.prompt == "user@PE1>"
    assert s.execute("configure") == "Entering configuration mode\n"
    assert s.prompt == "user@PE1#"
    assert s.execute("edit interfaces ge-0/0/0 unit 0") == "[edit interfaces ge-0/0/0 unit 0]\n"
    assert s.execute("edit family inet") == "[edit interfaces ge-0/0/0 unit 0 family inet]\n"
    assert s.execute("up") == "[edit interfaces ge-0/0/0 unit 0]\n"
    assert s.execute("top") == "[edit]\n"
    s.execute("edit protocols ospf area 0.0.0.0")
    assert s.execute("exit") == "[edit protocols ospf]\n"      # exit climbs one level before it leaves
    s.execute("edit area 0.0.0.0")
    assert s.execute("up 2") == "[edit protocols]\n"
    s.execute("top")
    assert s.execute("exit") == "Exiting configuration mode\n"
    assert s.prompt == "user@PE1>"


def test_set_is_relative_to_the_edit_level(lab):
    s = lab[0]
    s.execute("configure")
    s.execute("edit interfaces ge-0/0/1 unit 0 family inet")
    assert s.execute("set address 10.9.0.1/24") == ""
    s.execute("top")
    assert "+           address 10.9.0.1/24;" in s.execute("show | compare")  # the port had no unit before (N-46)
    assert "set interfaces ge-0/0/1 unit 0 family inet address 10.9.0.1/24" in s.execute("show | display set")
    s.execute("edit interfaces ge-0/0/1 unit 0 family inet")
    assert s.execute("show") == "address 10.9.0.1/24;\n"      # `show` prints the current level only


def test_exit_asks_when_uncommitted_and_the_candidate_survives(lab):
    s = lab[0]
    _cfg(s, "set system host-name R2")
    out = s.execute("exit")
    assert out.startswith("The configuration has been changed but not committed\nExit with uncommitted changes? [yes,no] (yes)")
    assert s.prompt == "user@PE1#"            # still asking
    assert s.execute("no") == "" and s.prompt == "user@PE1#"
    s.execute("exit")
    assert s.execute("yes") == "Exiting configuration mode\n" and s.prompt == "user@PE1>"
    assert s.execute("configure").endswith("The configuration has been changed but not committed\n")
    assert "host-name R2;" in s.execute("show")
    assert hostname_of(s) == "PE1"             # active is untouched


def test_exit_configuration_mode_warns_and_leaves(lab):
    s = lab[0]
    _cfg(s, "set system host-name R2")
    s.execute("edit protocols")
    assert s.execute("exit configuration-mode") == (
        "The configuration has been changed but not committed\nExiting configuration mode\n")
    assert s.mode == "oper" and s.prompt == "user@PE1>"
    s.execute("configure")
    assert s.j.edit == [] and s.execute("rollback 0") == "load complete\n"
    assert s.execute("exit configuration-mode") == "Exiting configuration mode\n"


def test_operational_commands_do_not_work_in_config_mode_without_run(lab):
    s = lab[0]
    s.execute("configure")
    assert "syntax error." in s.execute("show version")
    assert "Junos: 26.2R1" in s.execute("run show version")
    assert s.mode == "config"
    assert "not implemented" in s.execute("annotate x")


def hostname_of(s: CliSession) -> str:
    return junos.hostname(s)


# ----------------------------- candidate / commit / compare / rollback ------------------------
def test_set_touches_the_candidate_only_until_commit(lab):
    s, pe, *_ = lab
    _cfg(s, "set interfaces ge-0/0/0 unit 0 family inet address 10.9.9.1/24", "set system host-name R2")
    assert IPv4Interface("10.9.9.1/24") not in pe.interfaces["ge-0/0/0"].ips
    assert s.prompt == "user@PE1#"                                     # the prompt follows the ACTIVE host name
    assert "10.9.9.1/24" in s.execute("show | display set")
    assert "10.9.9.1/24" not in s.execute("run " + SET)
    assert s.execute("commit") == "commit complete\n"
    assert IPv4Interface("10.9.9.1/24") in pe.interfaces["ge-0/0/0"].ips
    assert s.prompt == "user@R2#"
    assert "10.9.9.1/24" in s.execute("run " + SET)


def test_compare_shows_edit_headers_and_markers(lab):
    s = lab[0]
    _cfg(s, "set system host-name R2", "set interfaces ge-0/0/0 mtu 9014",
         "set interfaces lo1 unit 0 family inet address 10.9.0.1/24",
         "delete protocols ospf area 0.0.0.0 interface lo0.0")
    assert s.execute("show | compare") == (
        "[edit system]\n-   host-name PE1;\n+   host-name R2;\n"
        "[edit interfaces ge-0/0/0]\n-   mtu 1514;\n+   mtu 9014;\n"
        "[edit interfaces]\n"
        "+   lo1 {\n+       unit 0 {\n+           family inet {\n+               address 10.9.0.1/24;\n"
        "+           }\n+       }\n+   }\n"
        "[edit protocols ospf area 0.0.0.0]\n-   interface lo0.0 {\n-       passive;\n-   }\n"
    )
    assert s.execute("show | compare | count") == "Count: 18 lines\n"


def test_compare_is_empty_when_nothing_changed(lab):
    s = lab[0]
    s.execute("configure")
    assert s.execute("show | compare") == ""
    _cfg(s, "set system host-name PE1")             # same value: still nothing
    assert s.execute("show | compare") == ""


def test_single_valued_leaf_replaces_in_place(lab):
    s = lab[0]
    _cfg(s, "set interfaces ge-0/0/0 mtu 9014", "set interfaces ge-0/0/0 mtu 9100")
    cur = s.execute("show interfaces ge-0/0/0 | display set")
    assert cur.count("mtu") == 1 and "mtu 9100" in cur
    _cfg(s, "set routing-instances CUST-A vrf-target import target:65000:200")
    sets = s.execute("show routing-instances | display set")
    assert "vrf-target target:65000:100" in sets and "vrf-target import target:65000:200" in sets   # distinct keys


def test_delete_and_warning(lab):
    s = lab[0]
    _cfg(s, "delete protocols ospf", "delete protocols bgp group IBGP neighbor 10.255.255.2 description")
    assert "protocols" in s.execute("show | compare")
    assert s.execute("delete protocols ospf") == "warning: statement not found\n"
    assert "ospf" not in s.execute("show protocols")
    assert s.execute("show protocols") .count("neighbor 10.255.255.2;") == 1


def test_deactivate_activate(lab):
    s = lab[0]
    _cfg(s, "deactivate protocols ospf")
    assert "inactive: ospf {" in s.execute("show protocols")
    assert "!   inactive: ospf;" in s.execute("show | compare")
    assert "deactivate protocols ospf" in s.execute("show | display set")
    _cfg(s, "activate protocols ospf")
    assert "inactive" not in s.execute("show protocols") and s.execute("show | compare") == ""
    assert s.execute("deactivate protocols bgp group NOPE") == "warning: statement not found\n"


def test_rename_and_insert(lab):
    s = lab[0]
    _cfg(s, "rename interfaces ge-0/0/1 to ge-0/0/7")
    assert "ge-0/0/7" in s.execute("show interfaces") and "ge-0/0/1" not in s.execute("show interfaces")
    assert s.execute("rename interfaces ge-0/0/7 to ge-0/0/0").endswith("invalid value.\n")   # target exists
    _cfg(s, "set policy-options policy-statement P term a then accept", "set policy-options policy-statement P term b then reject",
         "insert policy-options policy-statement P term b before term a")
    body = s.execute("show policy-options")
    assert body.index("term b") < body.index("term a")
    _cfg(s, "insert policy-options policy-statement P term b after term a")
    body = s.execute("show policy-options")
    assert body.index("term a") < body.index("term b")
    _cfg(s, "rename policy-options policy-statement P term b to term c")
    assert "term c" in s.execute("show policy-options")


def test_commit_check_and_failure_shapes(lab):
    s = lab[0]
    _cfg(s, "set protocols bgp group EXT type external", "set protocols bgp group EXT neighbor 10.1.1.1")
    out = s.execute("commit check")
    assert out == ("[edit protocols bgp group EXT]\n  'neighbor 10.1.1.1'\n    Missing mandatory statement: 'peer-as'\n"
                   "error: configuration check-out failed: (missing mandatory statements)\n")
    assert s.execute("commit").endswith("(missing mandatory statements)\n")
    assert "EXT" not in s.execute("run " + SET)                  # nothing was committed
    _cfg(s, "set protocols bgp group EXT peer-as 65100")
    assert s.execute("commit check") == "configuration check succeeds\n"
    _cfg(s, "set routing-instances V2 instance-type vrf")
    assert "Missing mandatory statement: 'route-distinguisher'" in s.execute("commit check")
    _cfg(s, "delete routing-options autonomous-system")
    assert "Missing mandatory statement: 'autonomous-system'" in s.execute("commit check")


def test_commit_confirmed_is_accepted_and_a_plain_commit_confirms(lab):
    s = lab[0]
    _cfg(s, "set system host-name R2")
    assert s.execute("commit confirmed 5") == (
        "commit confirmed will be automatically rolled back in 5 minutes unless confirmed\ncommit complete\n")
    assert s.j.confirm_pending == 5 and hostname_of(s) == "R2"     # no timer: it stays
    assert s.execute("commit") == "commit complete\n" and s.j.confirm_pending is None
    assert s.execute("commit confirmed 0").endswith("invalid value.\n")
    assert s.execute("commit confirmed").startswith("commit confirmed will be automatically rolled back in 10")


def test_commit_and_quit_and_comment(lab):
    s = lab[0]
    _cfg(s, "set system host-name R2")
    assert s.execute('commit comment "go" and-quit') == "commit complete\nExiting configuration mode\n"
    assert s.mode == "oper" and s.prompt == "user@R2>"


def test_rollback_history_keeps_at_least_five_commits(lab):
    s = lab[0]
    for n in range(2, 8):                         # six commits: host names R2..R7
        _commit(s, f"set system host-name R{n}")
    assert hostname_of(s) == "R7" and len(s.j.hist) == 6
    s.execute("configure")
    assert s.execute("rollback 5") == "load complete\n"
    assert "host-name R2;" in s.execute("show")
    assert hostname_of(s) == "R7"                  # a rollback only loads the candidate
    assert s.execute("show | compare rollback 3").splitlines()[1:] == ["-   host-name R4;", "+   host-name R2;"]
    assert s.execute("commit") == "commit complete\n" and hostname_of(s) == "R2"
    assert s.execute("rollback 1") == "load complete\n" and "host-name R7;" in s.execute("show")   # undo the rollback
    assert s.execute("rollback 50") == "error: rollback index out of range\n"
    assert s.execute("rollback 99").startswith("error: rollback")
    assert s.execute("rollback x").endswith("invalid value.\n")


def test_rollback_zero_discards_the_candidate(lab):
    s = lab[0]
    _cfg(s, "set system host-name R2", "delete protocols")
    assert s.execute("rollback 0") == "load complete\n"
    assert s.execute("show | compare") == "" and "R2" not in s.execute("show")
    assert s.execute("rollback") == "load complete\n"             # no number = 0


def test_history_is_capped_at_fifty(lab):
    s = lab[0]
    s.execute("configure")
    for n in range(55):
        _cfg(s, f"set interfaces lo0 unit 0 description d{n}")
        s.execute("commit")
    assert len(s.j.hist) == 50 and s.execute("rollback 49") == "load complete\n"


def test_the_candidate_and_history_belong_to_the_device_not_the_session(lab):
    s, pe, *_ = lab
    _cfg(s, "set system host-name R2")
    s2 = CliSession(s.net, pe)                     # a second console on the same device
    s2.execute("configure")
    assert "host-name R2;" in s2.execute("show")   # shared candidate
    s2.execute("commit")
    assert junos.hostname(s) == "R2" and s.execute("run " + SET).count("R2") == 1


# ----------------------------- abbreviation & errors -----------------------------------------
def test_unique_prefix_abbreviation_everywhere(lab):
    s, _pe, *_ = lab
    assert s.execute("sh int te").splitlines()[0].startswith("Interface")
    assert "+ = Active Route" in s.execute("sho route")
    assert s.execute("conf") == "Entering configuration mode\n"
    assert s.execute("se int ge-0/0/0 un 0 fam inet add 10.9.8.1/24") == ""
    assert s.execute("sh | com") .startswith("[edit interfaces ge-0/0/0 unit 0 family inet]")
    assert s.execute("ed prot ospf area 0.0.0.0") == "[edit protocols ospf area 0.0.0.0]\n"
    assert s.execute("ro 0") == "load complete\n"
    s.execute("top")
    assert s.execute("comm check") == "configuration check succeeds\n"


def test_ambiguous_prefixes_list_the_completions(lab):
    s = lab[0]
    out = s.execute("show interfaces d")
    assert "'d' is ambiguous." in out and "  descriptions\n" in out and "  detail\n" in out
    s.execute("configure")
    out = s.execute("e interfaces")
    assert "'e' is ambiguous.\nPossible completions:\n  edit\n  exit\n" in out
    out = s.execute("set protocols o")
    assert "'o' is ambiguous." in out and "  ospf\n" in out and "  ospf3\n" in out


def test_operational_errors(lab):
    s = lab[0]
    assert s.execute("frobnicate") == " " * len("user@PE1> ") + "^\nunknown command.\n"
    out = s.execute("show frobnicate")
    assert out.endswith("syntax error.\n") and out.splitlines()[0].index("^") == len("user@PE1> show ")
    assert s.execute("show route table") == " " * len("user@PE1> show route table") + "^\nmissing argument.\n"
    assert s.execute("show route table nope.inet.0") == "error: table nope.inet.0 does not exist\n"
    assert s.execute("show interfaces ge-9/9/9") == "error: device ge-9/9/9 not found\n"
    assert s.execute("show ospf neighbor") == "OSPF instance is not running\n"
    assert s.execute("show bgp summary").startswith("Threading mode")        # configured, not running
    assert s.execute("request system reboot") == "error: request is not implemented in the NetGeo console.\n"
    assert s.execute("show chassis hardware").startswith("Hardware inventory:\nItem ")   # RC24 N-17
    assert s.execute("show chassis fpc") == "error: show chassis is not implemented in the NetGeo console.\n"


def test_configuration_errors(lab):
    s = lab[0]
    s.execute("configure")
    assert s.execute("set frobnicate now") == "              ^\nsyntax error.\n"          # caret under the bad token
    assert s.execute("set interfaces ge-0/0/0 unit 0 family inet adress 1.1.1.1/24") == (
        " " * (len("user@PE1# set interfaces ge-0/0/0 unit 0 family inet ")) + "^\nsyntax error.\n")
    assert s.execute("set interfaces ge-0/0/0 mtu abc").endswith("^\ninvalid value.\n")
    assert s.execute("set interfaces ge-0/0/0 unit 0 family inet address 10.0.0.300/24").endswith("invalid value.\n")
    assert s.execute("set vlans v1 vlan-id 5000").endswith("invalid value.\n")
    assert s.execute("set protocols bgp group G type sideways").endswith("invalid value.\n")
    assert s.execute("set routing-instances X route-distinguisher nonsense").endswith("invalid value.\n")
    assert s.execute("set interfaces ge-0/0/0 unit").endswith("^\nmissing argument.\n")
    assert s.execute("set").endswith("missing argument.\n")
    assert s.execute("set system host-name").endswith("missing argument.\n")
    assert s.execute("set interfaces ge-0/0/0 mtu 1500 extra").endswith("syntax error.\n")
    assert s.execute("frobnicate") == "          ^\nsyntax error.\n"
    assert s.execute("show | compare") == ""                                                    # nothing got in


def test_open_containers_accept_what_the_schema_does_not_list(lab):
    s = lab[0]
    _cfg(s, "set system services ssh root-login deny", "set protocols lldp interface all",
         'set interfaces ge-0/0/0 description "uplink to P"')
    assert 'set interfaces ge-0/0/0 description "uplink to P"' in s.execute("show | display set")
    assert "set system services ssh root-login deny" in s.execute("show | display set")


# ----------------------------- sim effects only after commit ---------------------------------
def test_addresses_and_interface_state_reach_the_sim_on_commit(lab):
    s, pe, _p, *_ = lab
    _cfg(s, "delete interfaces ge-0/0/0 unit 0 family inet address 10.0.12.1/30",
         "set interfaces ge-0/0/0 unit 0 family inet address 10.0.12.5/30",
         "set interfaces ge-0/0/0 unit 0 family inet6 address 2001:db8:12::1/64",
         "set interfaces ge-0/0/1 unit 0 disable")
    assert pe.interfaces["ge-0/0/0"].ips == [IPv4Interface("10.0.12.1/30")] and pe.interfaces["ge-0/0/1"].enabled
    s.execute("commit")
    i0 = pe.interfaces["ge-0/0/0"]
    assert i0.ips == [IPv4Interface("10.0.12.5/30")] and [str(a) for a in i0.ips6] == ["2001:db8:12::1/64"]
    assert {str(r.prefix) for r in pe.routes if r.source == "connected"} >= {"10.0.12.4/30", "10.255.255.1/32"}
    assert not pe.interfaces["ge-0/0/1"].enabled
    assert "10.0.12.0/30" not in s.execute("run show route")
    _cfg(s, "delete interfaces ge-0/0/1 unit 0 disable", "delete interfaces ge-0/0/0 unit 0 family inet6")
    s.execute("commit")
    assert pe.interfaces["ge-0/0/1"].enabled and pe.interfaces["ge-0/0/0"].ips6 == []


def test_rollback_commit_reverts_the_sim(lab):
    s, pe, *_ = lab
    _commit(s, "set interfaces ge-0/0/0 unit 0 family inet address 10.0.12.5/30")
    assert len(pe.interfaces["ge-0/0/0"].ips) == 2
    s.execute("configure")
    assert s.execute("rollback 1") == "load complete\n"
    s.execute("commit")
    assert pe.interfaces["ge-0/0/0"].ips == [IPv4Interface("10.0.12.1/30")]


def test_static_routes_reach_the_sim_on_commit(lab):
    s, pe, _p, *_ = lab
    s.execute("configure")
    s.execute("set routing-options static route 10.77.0.0/24 next-hop 10.0.12.2")
    s.execute("set routing-options static route 2001:db8:77::/64 next-hop 2001:db8:12::2")
    s.execute("set routing-options static route 10.99.0.0/16 discard")
    assert not [r for r in pe.routes if str(r.prefix) == "10.77.0.0/24"]
    s.execute("commit")
    got = [(str(r.prefix), str(r.next_hop)) for r in pe.routes if r.source == "static"]
    assert ("10.77.0.0/24", "10.0.12.2") in got and not any(p_ == "10.99.0.0/16" for p_, _ in got)
    assert [str(r.prefix) for r in pe.routes6 if r.source == "static"] == ["2001:db8:77::/64"]
    s.execute("exit")
    assert "10.77.0.0/24" in s.execute("show route") and "Static/5" in s.execute("show route protocol static")
    assert pe.lookup(__import__("ipaddress").ip_address("10.77.0.9")) is not None
    s.execute("configure")
    s.execute("delete routing-options static route 10.77.0.0/24")
    s.execute("commit")
    assert not [r for r in pe.routes if str(r.prefix) == "10.77.0.0/24"]


def test_static_route_in_a_routing_instance_needs_the_sim_vrf(lab):
    s, pe, *_ = lab
    _commit(s, "set routing-instances CUST-A routing-options static route 10.9.0.0/24 next-hop 10.0.12.2")
    assert "10.9.0.0/24" not in [str(r.prefix) for r in pe.routes]            # never into the global table
    pe.vrfs["CUST-A"] = Vrf("CUST-A", rd="65000:100")
    _commit(s, "set routing-instances CUST-A routing-options static route 10.8.0.0/24 next-hop 10.0.12.2")
    assert [str(r.prefix) for r in pe.vrfs["CUST-A"].routes] == ["10.8.0.0/24"]
    assert "10.8.0.0/24" in s.execute("show route table CUST-A.inet.0")
    assert s.execute("show route table CUST-B.inet.0").startswith("error: table")


def test_ethernet_switching_reaches_the_port(lab):
    s, pe, _p, _sw, _r = lab
    _commit(s, "set vlans v10 vlan-id 10", "set vlans v20 vlan-id 20",
            "set interfaces ge-0/0/1 unit 0 family ethernet-switching interface-mode access",
            "set interfaces ge-0/0/1 unit 0 family ethernet-switching vlan members v10")
    i = pe.interfaces["ge-0/0/1"]
    assert i.vlan_mode == "access" and i.access_vlan == 10
    _commit(s, "set interfaces ge-0/0/1 unit 0 family ethernet-switching interface-mode trunk",
            "delete interfaces ge-0/0/1 unit 0 family ethernet-switching vlan members v10",
            "set interfaces ge-0/0/1 unit 0 family ethernet-switching vlan members [ v10 v20 ]",
            "set interfaces ge-0/0/1 unit 0 family ethernet-switching native-vlan-id 10")
    assert i.vlan_mode == "trunk" and i.trunk_vlans == {10, 20} and i.native_vlan == 10
    assert "members [ v10 v20 ];" in s.execute("show configuration interfaces ge-0/0/1")


def test_everything_else_changes_the_active_config_only(lab):
    s, pe, *_ = lab
    before = (list(pe.routes), {k: list(v.ips) for k, v in pe.interfaces.items()})
    _commit(s, "set protocols ospf area 0.0.0.5 interface ge-0/0/1.0", "set routing-options router-id 9.9.9.9",
            "set protocols bgp group X type external", "set protocols bgp group X peer-as 65009",
            "set protocols bgp group X neighbor 10.5.5.5", "set routing-options autonomous-system 65001",
            "set firewall family inet filter F term t then accept",
            "set policy-options policy-statement PS term 1 then accept",
            "set routing-instances V3 instance-type vrf", "set routing-instances V3 route-distinguisher 65000:300",
            "set routing-instances V3 vrf-target target:65000:300")
    assert (list(pe.routes), {k: list(v.ips) for k, v in pe.interfaces.items()}) == before
    cfg = s.execute(SET)
    for want in ("protocols ospf area 0.0.0.5 interface ge-0/0/1.0", "routing-options router-id 9.9.9.9",
                 "bgp group X neighbor 10.5.5.5", "firewall family inet filter F term t then accept"):
        assert want in cfg
    assert "autonomous-system 65001" in cfg and "65000\n" not in cfg.split("autonomous-system")[1][:8]


def test_host_name_changes_prompt_and_show_version_after_commit(lab):
    s = lab[0]
    _commit(s, "set system host-name edge-7")
    assert s.prompt == "user@edge-7>" and "Hostname: edge-7" in s.execute("show version")


# ----------------------------- show ------------------------------------------------------------
def test_show_configuration_is_curly_and_display_set_is_the_effective_render(lab):
    s, *_, render = lab
    curly = s.execute("show configuration")
    assert curly.startswith("version 26.2R1;\nsystem {\n    host-name PE1;\n}\ninterfaces {\n    lo0 {\n")
    assert "            interface lo0.0 {\n                passive;\n            }\n" in curly
    assert "        route 192.168.100.0/24 next-hop 10.0.20.2;\n" in curly         # one-line route
    assert '            neighbor 10.255.255.2 {\n                description "iBGP to PE2 (RR or full-mesh)";\n' in curly
    assert "        vrf-target target:65000:100;\n" in curly
    sets = s.execute(SET)
    assert sets == junos.display_set(render)
    assert not any(ln.startswith(("#", "delete")) for ln in sets.splitlines())
    want = [ln for ln in render.splitlines() if ln.startswith("set ")]
    assert all(ln in sets for ln in want if "neighbor 10.255.255.2" != ln.split("group IBGP ")[-1])
    assert "set interfaces ge-0/0/1 unit 0" not in sets                             # an unconfigured port has no unit (N-46)


def test_show_configuration_path_and_prune(lab):
    s = lab[0]
    assert s.execute("show configuration system") == "system {\n    host-name PE1;\n}\n"
    out = s.execute("show configuration interfaces ge-0/0/0")
    assert out.startswith("interfaces {\n    ge-0/0/0 {\n") and "ge-0/0/1" not in out
    assert s.execute("sho conf prot bgp | display set") == (
        "set protocols bgp group IBGP type internal\nset protocols bgp group IBGP local-address 10.255.255.1\n"
        'set protocols bgp group IBGP neighbor 10.255.255.2 description "iBGP to PE2 (RR or full-mesh)"\n')
    assert s.execute("show configuration nothing").endswith("syntax error.\n")
    assert s.execute("show configuration protocols bgp group NOPE") == ""


def test_show_interfaces_terse_and_detail(lab):
    s, _pe, *_ = lab
    out = s.execute("show interfaces terse").splitlines()
    assert out[0] == "Interface               Admin Link Proto    Local                 Remote"
    assert out[1] == "ge-0/0/0                up    up"
    assert out[2].split() == ["ge-0/0/0.0", "up", "up", "inet", "10.0.12.1/30"]
    lo = next(r for r in out if r.startswith("lo0.0")).split()
    assert lo == ["lo0.0", "up", "up", "inet", "10.255.255.1", "-->", "0/0"]
    assert next(r for r in out if r.startswith("ge-0/0/1 ")).split() == ["ge-0/0/1", "up", "up"]
    assert s.execute("show interfaces terse ge-0/0/0").count("ge-0/0/0") == 2
    assert s.execute("show interfaces ge-0/0/0.0 terse").count("\n") == 2
    _commit(s, "set interfaces ge-0/0/0 description uplink", "set interfaces ge-0/0/0 unit 0 family inet6 address 2001:db8::1/64")
    det = s.execute("show interfaces ge-0/0/0")
    assert det.startswith("Physical interface: ge-0/0/0, Enabled, Physical link is Up")
    assert "Description: uplink" in det and "Destination: 10.0.12.0/30, Local: 10.0.12.1" in det and "Protocol inet6" in det
    assert "Input packets" in det
    assert "uplink" in s.execute("show interfaces descriptions")
    _commit(s, "set interfaces ge-0/0/0 disable")
    assert s.execute("show interfaces terse ge-0/0/0").splitlines()[1].split()[:3] == ["ge-0/0/0", "down", "down"]


def test_show_route_format_and_filters(lab):
    s, pe, _p, *_ = lab
    out = s.execute("show route")
    assert out.splitlines()[0] == "inet.0: 3 destinations, 3 routes (3 active, 0 holddown, 0 hidden)"
    assert "+ = Active Route, - = Last Active, * = Both" in out
    assert "10.0.12.0/30       *[Direct/0] 00:00:" in out
    assert "                    > via ge-0/0/0.0" in out
    assert "10.0.12.1/32       *[Local/0] 00:00:" in out and "Local via ge-0/0/0.0" in out
    pe.add_static_route("10.77.0.0/24", "10.0.12.2")
    out = s.execute("show route")
    assert "10.77.0.0/24       *[Static/5]" in out and "> to 10.0.12.2 via ge-0/0/0.0" in out
    assert "10.77.0.0/24" not in s.execute("show route protocol direct")
    only = s.execute("show route 10.77.0.9")
    assert "10.77.0.0/24" in only and "10.0.12.0/30" not in only
    assert s.execute("show route table inet6.0").startswith("inet6.0: 0 destinations")
    assert s.execute("show route protocol nope").startswith("error:")
    assert s.execute("show route not-an-address").startswith("error:")


def test_show_route_groups_routes_of_one_prefix_by_preference(lab):
    s, pe, *_ = lab
    pe.add_static_route("10.0.12.0/30", "10.0.12.2")           # a worse route for a connected prefix
    out = s.execute("show route").splitlines()
    i = next(n for n, ln in enumerate(out) if ln.startswith("10.0.12.0/30"))
    assert "*[Direct/0]" in out[i] and out[i + 2].lstrip().startswith("[Static/5]") and "*" not in out[i + 2]


def test_show_ospf_and_bgp_over_live_processes():
    net = Network(seed=1)
    r1 = net.add_device(Router("r1", nos="junos"))
    r2 = net.add_device(Router("r2", nos="junos"))
    net.connect("x", net.add_iface(r1, "ge-0/0/0", ["10.0.0.1/30"]), net.add_iface(r2, "ge-0/0/0", ["10.0.0.2/30"]))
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
    ospf = s.execute("show ospf neighbor").splitlines()
    assert ospf[0].split() == ["Address", "Interface", "State", "ID", "Pri", "Dead"]
    assert ospf[1].split()[:5] == ["10.0.0.2", "ge-0/0/0.0", "Full", "2.2.2.2", ospf[1].split()[4]]
    bgp = s.execute("show bgp summary")
    assert "Groups: 1 Peers: 1 Down peers: 0" in bgp
    row = next(ln for ln in bgp.splitlines() if ln.startswith("10.0.0.2"))
    assert row.split()[1] == "65001" and row.split()[-1] == "Establ"
    assert "  inet.0: 1/1/1/0" in bgp
    assert int(row.split()[2]) > 0 and int(row.split()[3]) > 0 and row.split()[-2] != "00:00:00"   # R19-12
    nbr = s.execute("show bgp neighbor 10.0.0.2")
    assert "Peer: 10.0.0.2+179 AS 65001" in nbr and "State: Established" in nbr
    assert "198.51.100.0/24" in s.execute("show route")
    assert "[BGP/170]" in s.execute("show route protocol bgp")
    assert s.execute("sh route protocol b").count("198.51.100.0/24") == 1


def test_show_vlans_version_arp_lldp(lab):
    s, _pe, _p, _sw, _r = lab
    assert s.execute("show version") == (
        "Hostname: PE1\nModel: NetGeo emulated router\nJunos: 26.2R1\n"
        "NetGeo emulated console: no Juniper image runs on this device.\n")
    _commit(s, "set vlans v10 vlan-id 10")
    assert s.execute("show vlans").splitlines()[1].split() == ["default-switch", "v10", "10"]
    s.net.ping("PE1", "10.0.12.2", count=1)
    arp = s.execute("show arp").splitlines()
    assert arp[0].split()[:3] == ["MAC", "Address", "Address"] and arp[-1] == "Total entries: 1"
    assert "10.0.12.2" in arp[1] and "ge-0/0/0.0" in arp[1]
    lldp = s.execute("show lldp neighbors")
    assert lldp.splitlines()[0].startswith("Local Interface")
    assert any(ln.startswith("ge-0/0/0") and ln.endswith("P") for ln in lldp.splitlines())
    assert any(ln.startswith("ge-0/0/1") and ln.endswith("SW1") for ln in lldp.splitlines())


def test_ping_and_traceroute_shape(lab):
    s = lab[0]
    out = s.execute("ping 10.0.12.2 count 3").splitlines()
    assert out[0] == "PING 10.0.12.2 (10.0.12.2): 56 data bytes"
    assert out[1].startswith("64 bytes from 10.0.12.2: icmp_seq=0 ttl=64 time=") and out[1].endswith(" ms")
    assert "--- 10.0.12.2 ping statistics ---" in out
    assert "3 packets transmitted, 3 packets received, 0% packet loss" in out
    assert out[-1].startswith("round-trip min/avg/max/stddev = ")
    assert s.execute("ping 10.0.12.2 count 2 size 100 rapid").splitlines()[0] == "PING 10.0.12.2 (10.0.12.2): 100 data bytes"
    assert s.execute("ping 10.0.12.2 count 2 rapid").splitlines()[1] == "!!"
    dead = s.execute("ping 10.77.0.9 count 2")
    assert dead.startswith("ping: sendto: No route to host") or "Request timeout for icmp_seq 0" in dead
    assert s.execute("ping nosuchhost") == "ping: cannot resolve nosuchhost: Name or service not known\n"
    assert s.execute("ping 10.0.12.2 count x").endswith("invalid value.\n")
    tr = s.execute("traceroute 10.0.12.2").splitlines()
    assert tr[0] == "traceroute to 10.0.12.2 (10.0.12.2), 30 hops max, 40 byte packets"
    assert tr[1].startswith(" 1  10.0.12.2 (10.0.12.2)  ") and tr[1].count(" ms") == 3
    assert s.execute("traceroute 10.0.12.2 no-resolve").splitlines()[1].startswith(" 1  10.0.12.2  ")


# ----------------------------- pipes -------------------------------------------------------------
def test_pipes_match_except_count_last_find_no_more(lab):
    s = lab[0]
    assert s.execute(SET + " | match host") == "set system host-name PE1\n"
    assert "host-name" not in s.execute(SET + " | except host")
    assert s.execute(SET + " | match host | count") == "Count: 1 lines\n"
    assert s.execute(SET + ' | match "host-name|router-id"').count("\n") == 2
    assert s.execute("show configuration | count").startswith("Count: ")
    assert s.execute(SET + " | no-more") == s.execute(SET)
    assert s.execute(SET + " | last 2").count("\n") == 2
    assert s.execute(SET + " | find autonomous").startswith("set routing-options autonomous-system")
    assert s.execute(SET + " | mat HOST") == ""                      # case-sensitive
    assert s.execute("show interfaces terse | m ge-0/0/0").count("\n") == 2
    assert s.execute("show interfaces terse | except lo0 | match ge-0/0/1").count("\n") == 1


def test_pipe_errors(lab):
    s = lab[0]
    assert s.execute(SET + " | bogus").endswith("syntax error.\n")
    assert "missing argument." in s.execute(SET + " | match")
    assert "'c' is ambiguous." in s.execute(SET + " | c")
    assert s.execute(SET + " | display").endswith("syntax error.\n")
    assert s.execute(SET + " | match [").startswith("error: invalid regular expression")


def test_display_set_and_compare_pipes_inside_config_mode(lab):
    s = lab[0]
    _cfg(s, "set system host-name R2")
    assert "set system host-name R2" in s.execute("show system | display set")
    assert s.execute("show | compare | match host") == "-   host-name PE1;\n+   host-name R2;\n"
    assert s.execute("show | compare | count") == "Count: 3 lines\n"


# ----------------------------- round trips ---------------------------------------------------------
def test_display_set_paste_round_trip_into_an_empty_box():
    s, pe, *_ , render = _lab(empty=True)
    want = junos.display_set(render)
    assert s.execute(SET) == ""
    s.execute("configure")
    s.execute("load set terminal")
    out = s.execute(want + "^D")
    assert out == "load complete\n"
    assert s.execute("commit") == "commit complete\n"
    s.execute("exit")
    assert s.execute(SET) == want
    assert IPv4Interface("10.0.12.1/30") in pe.interfaces["ge-0/0/0"].ips


def test_config_gen_render_pastes_with_load_set_including_comments_and_deletes(lab):
    _s, *_, render = lab
    s2, *_ = _lab(empty=True)
    s2.execute("configure")
    s2.execute("load set terminal")
    assert s2.execute(render + "\n^D") == "load complete\n"          # `# ..` lines and delete lines included
    assert s2.execute("show | display set") == junos.display_set(render)
    assert s2.execute("show | compare") != ""                          # vs the empty active


def test_curly_brace_round_trip_through_load_merge():
    s, _pe, *_ , _render = _lab(empty=True)
    ref, *_ = _lab()
    curly = ref.execute("show configuration")
    s.execute("configure")
    assert s.execute("load merge terminal") == "[Type ^D at a new line to end input]\n"
    assert s.execute(curly + "^D") == "load complete\n"
    assert s.execute("show") == curly.split("\n", 1)[1]
    assert s.execute("show | display set") == ref.execute(SET)
    s.execute("commit")
    s.execute("exit")
    assert s.execute("show configuration | display set") == ref.execute(SET)
    assert s.execute("show configuration") == curly.split("\n", 1)[1]                     # no `version` without a target


def test_load_merge_keeps_existing_and_adds(lab):
    s = lab[0]
    s.execute("configure")
    s.execute("load merge terminal")
    out = s.execute("interfaces {\n    ge-0/0/9 {\n        description new;\n        unit 0 {\n"
                    "            family inet {\n                address 10.9.0.1/24;\n            }\n        }\n    }\n}\n"
                    "system {\n    inactive: host-name RX;\n}\n/* comment */\n# another\n^D")
    assert out == "load complete\n"
    cmp_ = s.execute("show | compare")
    assert "+   ge-0/0/9 {" in cmp_ and "-   host-name PE1;" in cmp_ and "ge-0/0/0" not in cmp_
    assert "inactive: host-name RX;" in s.execute("show system")


def test_load_override_replaces_everything(lab):
    s = lab[0]
    s.execute("configure")
    s.execute("load override terminal")
    assert s.execute("system {\n    host-name ONLY;\n}\n^D") == "load complete\n"
    assert s.execute("show | display set") == "set system host-name ONLY\n"
    s.execute("rollback 0")
    assert "ge-0/0/0" in s.execute("show")


def test_load_errors_are_counted_and_good_lines_still_load(lab):
    s = lab[0]
    s.execute("configure")
    s.execute("load set terminal")
    out = s.execute("set system host-name OK\nbogus line\nset interfaces ge-0/0/0 mtu abc\ndelete protocols bgp group NOPE\n^D")
    assert out == ("error: syntax error at line 2: bogus line\n"
                   "error: invalid value at line 3: set interfaces ge-0/0/0 mtu abc\n"
                   "warning: statement not found\nload complete (2 errors)\n")
    assert "host-name OK;" in s.execute("show system")
    s.execute("load merge terminal")
    out = s.execute("system {\n    host-name X;\n^D")
    assert out.startswith("error: syntax error") and out.endswith("load complete (1 errors)\n")
    assert "not implemented" in s.execute("load replace terminal")
    assert s.execute("load merge /var/tmp/x.conf") == "error: file /var/tmp/x.conf not found\n"
    assert s.execute("load").endswith("missing argument.\n")


def test_load_terminal_swallows_lines_until_ctrl_d(lab):
    s = lab[0]
    s.execute("configure")
    s.execute("load set terminal")
    assert s.execute("set system host-name A") == "" and s.execute("show system") == ""    # not applied yet
    s.execute("^D")
    assert "host-name A;" in s.execute("show system")


# ----------------------------- misc --------------------------------------------------------------------
def test_set_cli_screen_length_and_exit_in_operational_mode(lab):
    s = lab[0]
    assert s.execute("set cli screen-length 0") == "Screen length set to 0\n"
    assert s.execute("set cli screen-width 200") == "Screen width set to 200\n"
    assert s.execute("set cli complete-on-space off") == ""
    assert s.execute("exit") == "" and s.execute("quit") == ""


def test_device_without_a_render_gets_a_host_name_config():
    net = Network(seed=1)
    r = net.add_device(Router("edge1", nos="junos"))
    s = CliSession(net, r)
    assert s.prompt == "user@edge1>"
    assert s.execute(SET) == "set system host-name edge1\n"
    _commit(s, "set interfaces ge-0/0/0 unit 0 family inet address 10.1.1.1/24")
    assert "10.1.1.1/24" in s.execute(SET)


def test_runcfg_text_follows_the_active_set_form(lab):
    s = lab[0]
    _commit(s, "set system host-name R2")
    assert s.runcfg.text() == s.execute(SET) and "set system host-name R2" in s.runcfg.lines


def test_inline_forms_of_the_curly_printer(lab):
    s = lab[0]
    _cfg(s, "set policy-options policy-statement P term 1 from protocol direct",
         "set policy-options policy-statement P term 1 then accept",
         "set policy-options policy-statement P term 2 from protocol static",
         "set policy-options policy-statement P term 2 from route-filter 10.0.0.0/8 exact",
         "set policy-options policy-statement P term 2 then community add C1",
         "set policy-options policy-statement P term 2 then accept",
         "set routing-options static route 10.1.0.0/16 next-hop 10.0.12.2",
         "set routing-options static route 10.1.0.0/16 preference 7")
    out = s.execute("show | compare")
    assert "+               from protocol direct;\n+               then accept;" in out
    assert "+               from {\n+                   protocol static;\n+                   route-filter 10.0.0.0/8 exact;\n" in out
    assert "+                   community add C1;\n+                   accept;" in out
    assert "+   route 10.1.0.0/16 {\n+       next-hop 10.0.12.2;\n+       preference 7;\n+   }" in out


def test_rich_render_replays_without_a_rejection_and_round_trips_both_ways():
    from tests.test_configgen_golden import _rich_node

    render = configgen.render(_rich_node("junos"), "junos")     # IS-IS (with its delete line), BGP, VRF, VRRP
    root = junos.N()
    for raw in render.splitlines():
        toks, offs = junos._toks(raw)
        if toks and toks[0] in junos.VERBS:
            junos._apply(root, toks[0], toks[1:], offs[1:], [], len(raw))         # raises on any rejection
    assert "level 2 disable" not in junos.display_set(root) and "set protocols isis level 2\n" in junos.display_set(root)
    via_set, _ = junos.load_set_text(junos.display_set(root))
    via_curly = junos.N()
    for verb, flat in junos._curly_ops("\n".join(junos._curly(root))):
        junos._apply(via_curly, verb, flat, [0] * len(flat), [], 0)
    assert via_set == root == via_curly


def test_console_bgp_group_starts_a_real_speaker_and_peers_with_routeros():
    """F-09: `set protocols bgp group` used to be accepted and never run (peer stuck Idle, InPkt 0)."""
    net = Network(seed=3)
    j = net.add_device(Router("J", nos="junos"))
    r = net.add_device(Router("R", nos="routeros"))
    net.connect("l", net.add_iface(j, "ge-0/0/0", ["10.0.1.2/30"]), net.add_iface(r, "ether1", ["10.0.1.1/30"]))
    net.start()
    sj, sr = CliSession(net, j), CliSession(net, r)
    for c in ("configure", "set routing-options autonomous-system 65004", "set routing-options router-id 4.4.4.4",
              "set protocols bgp group g1 type external", "set protocols bgp group g1 peer-as 65001",
              "set protocols bgp group g1 neighbor 10.0.1.1", "commit"):
        sj.execute(c)
    sr.execute("/routing bgp connection add name=j instance=default as=65001 remote.address=10.0.1.2 remote.as=65004 router-id=1.1.1.1")
    net.run(until=net.now + 40)
    sj.execute("exit")
    out = sj.execute("show bgp summary")
    assert "Establ" in out, out
    assert next(iter(next(p for p in r.processes if p.proto == "bgp").peers.values())).state == "established"
