"""Nokia SR Linux console depth (founder plan C9): candidate modes, path-based set / delete / info with schema validation,
commit now|stay|confirmed, discard, diff, checkpoints, show tables, and a sweep of the schema against Nokia's YANG models.

Lab: PE1 (``srl``, config-gen golden render as running config) cabled to P2 over 10.0.12.0/30 (ethernet-1/1); PE1 also owns
system0 10.255.255.1/32 and an unwired ethernet-1/2. Strings that stay UNVERIFIED are listed in ``engine/netstack/cli/srl.py``.
The YANG tests need ``NETGEO_SRL_YANG_DIR`` (see ``tests/test_srl_yang.py``) and skip otherwise.
"""
from __future__ import annotations

import pytest

from app.services import configgen
from engine.netstack import Network
from engine.netstack.cli import CliSession, pathcfg, srl
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.routing import Router
from tests.test_configgen_golden import CASES, _node, _rich_node
from tests.test_srl_yang import (
    schema,  # noqa: F401  (fixture: skips without the models)
)

COMMITTED = "All changes have been committed. Starting new transaction.\n"


def _lab(empty: bool = False):
    node = _node(*CASES["srl"])
    net = Network(seed=1)
    pe = net.add_device(Router(node.name, nos="srl"))
    p2 = net.add_device(Router("P2", nos="srl"))
    net.connect("l", net.add_iface(pe, "ethernet-1/1", ["10.0.12.1/30"]), net.add_iface(p2, "ethernet-1/1", ["10.0.12.2/30"]))
    net.add_iface(pe, "ethernet-1/2", [])
    net.add_iface(pe, "system0", ["10.255.255.1/32"])
    rc = configgen.running_config(node, "srl")
    if empty:
        rc = RunningConfig("", rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete)
    pe.config_source = lambda: rc
    net.start()
    return CliSession(net, pe), pe, p2


@pytest.fixture
def lab():
    return _lab()


def _ed(s: CliSession, *cmds: str) -> CliSession:
    for c in cmds:
        out = s.execute(c)
        assert out == "", f"{c!r} -> {out!r}"
    return s


def _cand(s: CliSession, kind: str = "") -> CliSession:
    s.execute(f"enter candidate {kind}".strip())
    return s


def _marks(out: str) -> list[tuple[str, str]]:
    return [(ln[0], ln[1:].strip()) for ln in out.splitlines() if ln[0] in "+-"]


def _tick(net, secs: float) -> None:
    net.scheduler.now += secs      # the sim clock only moves with events and this lab has none


# ----------------------------- modes & prompts ----------------------------------------
@pytest.mark.parametrize(("cmd", "kind", "name"), [
    ("enter candidate", "shared", "default"), ("enter candidate private", "private", "default"),
    ("enter candidate exclusive", "exclusive", "default"), ("enter candidate name cand1", "shared", "cand1"),
    ("enter candidate private name x1", "private", "x1"),
])
def test_enter_candidate_variants_and_status_line(lab, cmd, kind, name):
    s = lab[0]
    assert s.prompt == "A:PE1#"
    assert s.execute(cmd) == "" and s.mode == "candidate"
    assert s.prompt == f"--{{ candidate {kind} {name} }}--[  ]-- A:PE1#"
    assert s.execute("enter running") == "" and s.mode == "running" and s.prompt == "A:PE1#"


def test_status_line_marks_uncommitted_changes_and_the_context(lab):
    s = _cand(lab[0])
    _ed(s, "interface ethernet-1/1")
    assert s.prompt == "--{ candidate shared default }--[ interface ethernet-1/1 ]-- A:PE1#"
    _ed(s, "set admin-state disable")
    assert s.prompt == "--{ * candidate shared default }--[ interface ethernet-1/1 ]-- A:PE1#"
    _ed(s, "..")
    assert s.prompt.endswith("[  ]-- A:PE1#") and s.prompt.startswith("--{ * candidate")
    s.execute("commit stay")
    assert s.prompt.startswith("--{ candidate")
    s.execute("save startup")
    assert "+" not in s.prompt
    _ed(s, "set / system name host-name PE7")
    s.execute("commit stay")
    assert s.prompt.startswith("--{ + candidate") and s.prompt.endswith("A:PE7#")


def test_bad_enter_arguments(lab):
    s = lab[0]
    assert s.execute("enter candidate bogus") == "Parsing error: Unknown token 'bogus'.\n"
    assert s.execute("enter candidate name") == "Parsing error: Unknown token 'name'.\n"
    assert s.execute("enter bogus") == "Parsing error: Unknown token 'bogus'.\n"
    assert s.execute("set / system name host-name X") == "Parsing error: Unknown token 'system'.\n"      # needs a candidate
    assert s.execute("commit now").startswith("Parsing error")


def test_navigation_slash_dotdot_and_absolute_paths(lab):
    s = _cand(lab[0])
    _ed(s, "/network-instance default protocols bgp")
    assert s.prompt.endswith("[ network-instance default protocols bgp ]-- A:PE1#")
    _ed(s, "..")
    assert s.prompt.endswith("[ network-instance default protocols ]-- A:PE1#")
    _ed(s, "/")
    assert s.prompt.endswith("[  ]-- A:PE1#")
    assert s.execute("interface ethernet-1/1 admin-state enable").startswith("Parsing error: Unknown token")  # set needs `set`
    _ed(s, "interface ethernet-1/1", "subinterface 0", "ipv4")
    assert s.execute("exit") == "" and s.mode == "running" and s.candidate is None


# ----------------------------- path validation -----------------------------------------
@pytest.mark.parametrize(("line", "err"), [
    ("set / frobnicate now", "Parsing error: Unknown token 'frobnicate'.\n"),
    ("set / interface ethernet-1/1 bogus 1", "Parsing error: Unknown token 'bogus'.\n"),
    ("set / interface ethernet-1/1 admin-state enabled", "Parsing error: 'admin-state' expected keyword 'disable' or 'enable'\n"),
    ("set / interface ethernet-1/1 subinterface 0 ip-mtu 100", "Parsing error: 100 out of range 1280..9486\n"),
    ("set / interface ethernet-1/1 subinterface 99999 admin-state enable", "Parsing error: 99999 out of range 0..9999\n"),
    ("set / interface ethernet-1/1 subinterface 0 ipv4 address 10.0.0.1", "Parsing error: 'address' expected an IPv4 address with prefix length a.b.c.d/len\n"),
    ("set / network-instance default protocols bgp autonomous-system 0", "Parsing error: 0 out of range 1..4294967295\n"),
    ("set / network-instance default protocols ospf instance a version ospf-v9", "Parsing error: 'version' expected keyword 'ospf-v2' or 'ospf-v3'\n"),
    ("set / network-instance default protocols bgp group G import-policy [ A", "Parsing error: 'import-policy' unterminated [ ] list\n"),
    ("set / system name hostname R1", "Parsing error: Unknown token 'hostname'.\n"),
    ("set / interface ethernet-1/1 admin-state", "Parsing error: Incomplete command, 'admin-state' needs more arguments\n"),
    ("set / interface", "Parsing error: Incomplete command, 'interface' needs more arguments\n"),
    ("set", "Parsing error: Incomplete command, 'set' needs a path\n"),
])
def test_set_errors_name_the_first_bad_token_and_change_nothing(lab, line, err):
    s = _cand(lab[0])
    assert s.execute(line) == err
    assert s.execute("diff") == "" and "*" not in s.prompt


def test_set_creates_entries_and_leaves_and_replaces_values(lab):
    s = _cand(lab[0])
    _ed(s, "set / interface ethernet-1/2 admin-state enable", "set / interface ethernet-1/2 description \"uplink to X\"",
        "set / interface ethernet-1/2 subinterface 0 ipv4 address 10.9.9.1/30", "set / interface ethernet-1/2 subinterface 0 ip-mtu 9000")
    flat = s.execute("info flat")
    for want in ('set / interface ethernet-1/2 description "uplink to X"', "set / interface ethernet-1/2 subinterface 0 ipv4 address 10.9.9.1/30"):
        assert want in flat
    _ed(s, "set / interface ethernet-1/2 subinterface 0 ip-mtu 9100")
    assert s.execute("info flat").count("ethernet-1/2 subinterface 0 ip-mtu") == 1 and "ip-mtu 9100" in s.execute("info flat")
    _ed(s, "set / interface ethernet-1/2 subinterface 0 ip-mtu 9100")          # same value again: nothing changes
    assert ("+", "ip-mtu 9100") in _marks(s.execute("diff"))


def test_leaf_list_and_entry_only_statements(lab):
    s = _cand(lab[0])
    _ed(s, "set / network-instance default protocols bgp group IBGP import-policy [ A B ]")
    assert "group IBGP import-policy [ A B ]" in s.execute("info flat")
    _ed(s, "set / network-instance default protocols bgp group IBGP import-policy [ C ]")
    assert "import-policy [ C ]" in s.execute("info flat") and "[ A B ]" not in s.execute("info flat")
    _ed(s, "set / network-instance default interface ethernet-1/2.0")
    assert "set / network-instance default interface ethernet-1/2.0" in s.execute("info flat")


def test_relative_set_uses_the_context(lab):
    s = _cand(lab[0])
    _ed(s, "network-instance default protocols bgp", "set router-id 10.9.9.9")
    assert "set / network-instance default protocols bgp router-id 10.9.9.9" in s.execute("info flat /")
    assert s.execute("set bogus 1") == "Parsing error: Unknown token 'bogus'.\n"
    _ed(s, "/")
    assert s.execute("diff flat") == "- set / network-instance default protocols bgp router-id 10.255.255.1\n" \
                                      "+ set / network-instance default protocols bgp router-id 10.9.9.9\n"


def test_delete_leaf_entry_subtree(lab):
    s = _cand(lab[0])
    _ed(s, "delete / interface ethernet-1/1 subinterface 0 ip-mtu")
    assert ("-", "ip-mtu 1500") in _marks(s.execute("diff"))
    _ed(s, "delete / network-instance default protocols ospf")
    flat = s.execute("info flat")
    assert "protocols ospf" not in flat and "protocols bgp" in flat
    _ed(s, "delete / network-instance default protocols bgp neighbor")
    assert "bgp neighbor" not in s.execute("info flat")
    assert s.execute("delete / bogus").startswith("Parsing error: Unknown token 'bogus'")
    assert s.execute("delete").startswith("Parsing error: Incomplete command")


# ----------------------------- info / diff -----------------------------------------------
def test_info_tree_and_flat_and_from(lab):
    s = lab[0]
    flat = s.execute("info flat")
    assert flat == s.runcfg.text() and flat.startswith("# target:")
    out = s.execute("info interface ethernet-1/1")
    assert out.startswith("    admin-state enable\n    subinterface 0 {\n") and "address 10.0.12.1/30 {\n            }" in out
    assert s.execute("info from running interface ethernet-1/1") == out
    assert s.execute("info flat interface ethernet-1/1 subinterface 0 ip-mtu") == "set / interface ethernet-1/1 subinterface 0 ip-mtu 1500\n"
    assert s.execute("info detail interface ethernet-1/1") == out
    assert s.execute("info bogus").startswith("Parsing error: Unknown token 'bogus'")
    assert s.execute("info from candidate") == "Parsing error: Unknown token 'candidate'.\n"      # no candidate in running mode


def test_info_from_state_adds_oper_state(lab):
    s = lab[0]
    state = s.execute("info from state interface ethernet-1/1")
    assert "    oper-state up\n" in state and "oper-state" not in s.execute("info from running interface ethernet-1/1")
    assert "oper-state down" in s.execute("info from state interface ethernet-1/2")


def test_diff_tree_flat_and_nothing(lab):
    s = _cand(lab[0])
    assert s.execute("diff") == "" and s.execute("diff flat") == ""
    _ed(s, 'set / interface ethernet-1/2 description "x"', "set / system name host-name PE7")
    tree = s.execute("diff")
    assert tree.startswith("    ")
    assert sorted(_marks(tree)) == sorted([("-", "host-name PE1"), ("+", "host-name PE7"), ("+", 'description "x"')])
    flat = s.execute("diff flat")
    assert "- set / system name host-name PE1\n" in flat and "+ set / system name host-name PE7\n" in flat
    assert s.execute("diff bogus").startswith("Parsing error")


# ----------------------------- commit / discard -------------------------------------------
def test_commit_stay_now_and_discard_stay_now(lab):
    s = lab[0]
    _cand(s)
    _ed(s, "set / system name host-name PE7")
    assert s.execute("commit stay") == COMMITTED and s.mode == "candidate" and s.execute("diff") == "" and s.prompt.endswith("A:PE7#")
    _ed(s, "set / system name host-name PE8")
    assert s.execute("discard stay") == "" and s.mode == "candidate" and s.execute("diff") == ""
    _ed(s, "set / system name host-name PE8")
    assert s.execute("discard now") == "" and s.mode == "running" and s.prompt == "A:PE7#"
    _cand(s)
    _ed(s, "set / system name host-name PE9")
    assert s.execute("commit now") == "All changes have been committed. Leaving candidate mode.\n" and s.mode == "running"
    assert "host-name PE9" in s.execute("info flat")
    _cand(s)
    for bad in ("commit", "commit bogus", "discard", "discard bogus"):
        assert s.execute(bad).startswith("Parsing error"), bad


def test_commit_pushes_into_the_sim_only_at_commit(lab):
    s, pe, _ = lab
    _cand(s)
    _ed(s, "set / interface ethernet-1/2 admin-state enable", "set / interface ethernet-1/2 subinterface 0 ipv4 address 10.9.9.1/30",
        "set / network-instance default next-hop-groups group NH1 nexthop 1 ip-address 10.0.12.2",
        "set / network-instance default static-routes route 10.77.0.0/24 next-hop-group NH1")
    assert pe.interfaces["ethernet-1/2"].ips == [] and not any(str(r.prefix) == "10.77.0.0/24" for r in pe.routes)
    assert s.execute("commit stay") == COMMITTED
    assert [str(i) for i in pe.interfaces["ethernet-1/2"].ips] == ["10.9.9.1/30"]
    assert any(str(r.prefix) == "10.77.0.0/24" and str(r.next_hop) == "10.0.12.2" for r in pe.routes)
    _ed(s, "set / network-instance default static-routes route 10.77.0.0/24 admin-state disable", "set / interface ethernet-1/1 admin-state disable")
    s.execute("commit stay")
    assert not any(str(r.prefix) == "10.77.0.0/24" for r in pe.routes) and pe.interfaces["ethernet-1/1"].enabled is False
    assert "| ethernet-1/1 | disable" in s.execute("show interface brief")
    assert "10.9.9.0/30" not in s.execute("show network-instance default route-table")  # the port has no cable


@pytest.mark.parametrize(("lines", "err"), [
    (["set / network-instance default protocols ospf instance NETGEO area 0.0.0.0 interface ethernet-1/2.0 admin-state enable"],
     "Error: Commit failed - network-instance default protocols ospf: interface ethernet-1/2.0 is not a member of the network-instance\n"),
    (["set / network-instance default protocols bgp neighbor 10.1.1.1 peer-group ghost"],
     "Error: Commit failed - network-instance default protocols bgp neighbor 10.1.1.1: peer-group ghost does not exist\n"),
    (["set / network-instance default static-routes route 10.8.0.0/24 next-hop-group NOPE"],
     "Error: Commit failed - network-instance default static-routes route 10.8.0.0/24: next-hop-group NOPE does not exist\n"),
])
def test_commit_checks_refuse_and_keep_the_candidate(lab, lines, err):
    s = _cand(lab[0])
    _ed(s, *lines)
    before = lab[0].runcfg.text()
    for c in ("commit validate", "commit stay", "commit now"):
        assert s.execute(c) == err
    assert lab[0].runcfg.text() == before and s.mode == "candidate" and s.prompt.startswith("--{ *")


def test_commit_confirmed_accept_reject_and_expiry(lab):
    s = lab[0]
    net = s.net
    _cand(s)
    assert s.execute("tools system configuration confirmed-accept") == "Error: no confirmed commit is in progress\n"
    _ed(s, "set / system name host-name PE7")
    assert s.execute("commit confirmed").startswith("All changes have been committed. Confirm within 600 seconds")
    assert s.prompt.endswith("A:PE7#")
    _ed(s, "tools system configuration confirmed-accept")
    _tick(net, 700)
    assert s.prompt.endswith("A:PE7#")                                # accepted: stays
    _ed(s, "set / system name host-name PE5")
    s.execute("commit confirmed timeout 30")
    assert s.prompt.endswith("A:PE5#")
    _tick(net, 31)
    assert s.execute("diff").startswith("Confirmed commit timed out") and s.prompt.endswith("A:PE7#")
    _ed(s, "set / system name host-name PE6")
    s.execute("commit confirmed")
    _ed(s, "tools system configuration confirmed-reject")
    assert s.prompt.endswith("A:PE7#") and s.execute("diff") == ""


def test_confirmed_commit_expiry_reverts_the_sim(lab):
    s, pe, _ = lab
    _cand(s)
    _ed(s, "set / interface ethernet-1/2 subinterface 0 ipv4 address 10.9.9.1/30")
    s.execute("commit confirmed timeout 30")
    assert pe.interfaces["ethernet-1/2"].ips
    _tick(s.net, 31)
    s.execute("diff")
    assert pe.interfaces["ethernet-1/2"].ips == []


# ----------------------------- checkpoints ---------------------------------------------------
def test_checkpoint_generate_load_revert_clear(lab):
    s = lab[0]
    out = s.execute("tools system configuration generate-checkpoint name base comment first")
    assert "Generated checkpoint '/etc/opt/srlinux/checkpoint/checkpoint-0.json' with name 'base'" in out
    _cand(s)
    _ed(s, "set / system name host-name PE7")
    s.execute("commit stay")
    s.execute("tools system configuration generate-checkpoint name second")
    _ed(s, "set / system name host-name PE8")
    s.execute("commit stay")
    # checkpoint 0 = the newest ("second", host-name PE7)
    assert s.execute("tools system configuration checkpoint 1 load") == (
        "/system/configuration/checkpoint[id=1]:\n    Loaded checkpoint '/etc/opt/srlinux/checkpoint/checkpoint-1.json'\n")
    assert "host-name PE1" in s.execute("info flat") and s.prompt.startswith("--{ *")
    s.execute("discard stay")
    rev = s.execute("tools system configuration checkpoint 0 revert")
    assert "Reverting to checkpoint 0 (name 'second'" in rev and rev.endswith("Successfully reverted configuration\n")
    assert s.prompt.endswith("A:PE7#") and s.mode == "candidate" and s.execute("diff") == ""
    assert s.execute("tools system configuration checkpoint 1 clear") == (
        "/system/configuration/checkpoint[id=1]:\n    Cleared checkpoint '/etc/opt/srlinux/checkpoint/checkpoint-1.json'\n")
    assert s.execute("tools system configuration checkpoint 5 revert") == "Error: checkpoint 5 does not exist\n"
    s.execute("enter running")
    assert s.execute("tools system configuration checkpoint 0 load") == "Error: loading a checkpoint requires candidate mode\n"
    assert s.execute("tools bogus").startswith("Parsing error")


# ----------------------------- show tables ------------------------------------------------------
def test_show_interface_brief(lab):
    out = lab[0].execute("show interface brief")
    lines = out.splitlines()
    assert lines[1].split("|")[1].strip() == "Port" and lines[2].startswith("+==")
    row = next(ln for ln in lines if "ethernet-1/1 " in ln)
    assert [c.strip() for c in row.split("|")[1:4]] == ["ethernet-1/1", "enable", "up"]
    assert [c.strip() for c in next(ln for ln in lines if "ethernet-1/2 " in ln).split("|")[1:4]] == ["ethernet-1/2", "enable", "down"]


def test_show_route_table_uses_subinterface_names(lab):
    out = lab[0].execute("show network-instance default route-table")
    assert "IPv4 unicast route table of network instance default" in out and "IPv4 routes total" in out
    assert "| 10.0.12.0/30" in out and "local" in out and "ethernet-1/1.0" in out and "system0.0" in out


def test_show_bgp_and_ospf_without_processes(lab):
    s = lab[0]
    nbr = s.execute("show network-instance default protocols bgp neighbor")
    assert 'BGP neighbor summary for network-instance "default"' in nbr and "10.255.255.2" in nbr and "IBGP" in nbr and "65000" in nbr
    summ = s.execute("show network-instance default protocols bgp summary")
    assert "Global AS number  : 65000" in summ and "BGP identifier    : 10.255.255.1" in summ and "Total neighbors   : 1" in summ
    assert s.execute("show network-instance default protocols ospf neighbor") == "Error: OSPF is not running in network-instance default\n"


def test_show_system_information_ping_and_unknown(lab):
    s = lab[0]
    assert "Hostname             : PE1" in s.execute("show system information") and "v26.7.2" in s.execute("show version")
    assert s.execute("ping 10.0.12.2 network-instance default -c 2").startswith("Sending 2 ICMP echos to 10.0.12.2")
    assert s.execute("show frobnicate") == "Parsing error: Unknown token 'frobnicate'.\n"
    assert s.execute("frobnicate") == "Parsing error: Unknown token 'frobnicate'.\n"
    assert s.execute("save startup").endswith("config.json'\n") and s.execute("exit") == ""


# ----------------------------- config-gen round trip & YANG oracle ----------------------------------
def test_pasting_the_render_from_nothing_rebuilds_a_valid_config_that_commits():
    s, pe, _ = _lab(empty=True)
    render = configgen.render(_node(*CASES["srl"]), "srl")
    s.execute("enter candidate")
    assert s.execute(render) == ""
    out = s.execute("commit now")  # the render carries OSPF, which the sim does not run on SR Linux (RC25 N-63)
    assert out.startswith("All changes have been committed. Leaving candidate mode.\n") and "OSPF/BGP is not simulated" in out
    assert [str(i) for i in pe.interfaces["ethernet-1/1"].ips] == ["10.0.12.1/30"]
    assert s.prompt == "A:PE1#"


def test_every_rendered_statement_parses_under_the_schema():
    for node in (_node(*CASES["srl"]), _rich_node("srl"), _node("leaf-evpn-vxlan", "x")):
        for ln in configgen.render(node, "srl").splitlines():
            if ln.strip() and not ln.startswith("#"):
                assert srl.CFG.recs(ln), ln


def _sweep(node: dict, pre: list[str]):
    """One ``set /`` line per schema node, with the sample values of the schema."""
    for k, spec in node.items():
        if isinstance(spec, dict):
            yield from _sweep(spec, [*pre, k])
        elif isinstance(spec, pathcfg.Keyed):
            keys = [kl.sample for kl in spec.keys]
            yield " ".join(["set /", *pre, k, *keys])
            yield from _sweep(spec.kids, [*pre, k, *keys])
        else:
            yield " ".join(["set /", *pre, k, f"[ {spec.sample} ]" if spec.many else spec.sample])


def test_every_schema_path_is_a_real_yang_path_with_valid_enums(schema):  # noqa: F811
    lines = list(_sweep(srl.SCHEMA, []))
    assert len(lines) > 60 and schema.errors("\n".join(lines)) == []


def test_what_the_cli_produces_passes_the_yang_models(schema):  # noqa: F811
    s, *_ = _lab()
    _cand(s)
    _ed(s, "set / interface ethernet-1/2 admin-state enable", 'set / interface ethernet-1/2 description "uplink"',
        "set / interface ethernet-1/2 subinterface 0 ipv4 address 10.9.9.1/30",
        "set / network-instance default interface ethernet-1/2.0",
        "set / network-instance default protocols ospf instance NETGEO area 0.0.0.1 interface ethernet-1/2.0 interface-type point-to-point",
        "set / network-instance default protocols bgp group G2 import-policy [ NETGEO-ACCEPT-ALL ]",
        "set / network-instance default protocols bgp neighbor 10.9.9.2 peer-group G2",
        "set / network-instance default next-hop-groups group NH2 nexthop 1 ip-address 10.9.9.2",
        "set / network-instance default static-routes route 10.88.0.0/24 next-hop-group NH2")
    assert s.execute("commit stay") == COMMITTED
    assert schema.errors(s.execute("info flat")) == []


@pytest.mark.parametrize("bad", ["set / interface ethernet-1/1 admin-state enabled", "set / network-instance default protocols bgp autonomous_system 65000"])
def test_the_cli_rejects_what_the_yang_oracle_rejects(schema, bad):  # noqa: F811
    assert schema.check(bad)
    assert _cand(_lab()[0]).execute(bad).startswith("Parsing error")


def test_n64_info_from_state_single_leaf(lab):
    s = lab[0]
    assert s.execute("info from state interface ethernet-1/1 oper-state").strip().endswith("oper-state up")
    assert "down" in s.execute("info from state interface ethernet-1/2 oper-state")
