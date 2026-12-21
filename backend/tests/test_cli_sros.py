"""Nokia SR OS MD-CLI console depth (founder plan C9): modes, configure-tree validation, candidate / commit / confirmed /
rollback, compare, info, show tables.

Lab: PE1 (``sros``, config-gen golden render as running config) cabled to P2 over 10.0.12.0/30 (port 1/1/1); PE1 also owns
the system interface 10.255.255.1/32 and an unwired port 1/1/2. Strings that stay UNVERIFIED are listed in
``engine/netstack/cli/sros.py``.
"""
from __future__ import annotations

import pytest

from app.services import configgen
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.routing import Router
from tests.test_configgen_golden import CASES, _node


def _lab(empty: bool = False):
    node = _node(*CASES["sros"])
    net = Network(seed=1)
    pe = net.add_device(Router(node.name, nos="sros"))
    p2 = net.add_device(Router("P2", nos="sros"))
    net.connect("l", net.add_iface(pe, "1/1/1", ["10.0.12.1/30"]), net.add_iface(p2, "1/1/1", ["10.0.12.2/30"]))
    net.add_iface(pe, "1/1/2", [])
    net.add_iface(pe, "system", ["10.255.255.1/32"])
    rc = configgen.running_config(node, "sros")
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


def _tick(net, secs: float) -> None:
    """The sim clock only moves with events and this lab has none: move it by hand."""
    net.scheduler.now += secs


def _marks(out: str) -> list[tuple[str, str]]:
    """(marker, text) of every changed line of a compare / diff."""
    return [(ln[0], ln[1:].strip()) for ln in out.splitlines() if ln[0] in "+-"]


def _cfg(s: CliSession) -> CliSession:
    s.execute("edit-config private")
    return s


# ----------------------------- modes, prompts, banners --------------------------------
@pytest.mark.parametrize(("mode", "tag", "banner"), [
    ("private", "pr", "INFO: CLI #2070: Entering private configuration mode"),
    ("exclusive", "ex", "INFO: CLI #2060: Entering exclusive configuration mode"),
    ("global", "gl", "INFO: CLI #2054: Entering global configuration mode"),
])
def test_edit_config_modes_and_banners(lab, mode, tag, banner):
    s = lab[0]
    assert s.execute(f"edit-config {mode}").startswith(banner)
    assert s.prompt == f"({tag})[/] A:admin@PE1#"
    assert s.execute(f"edit-config {mode}").startswith("MINOR:")        # already inside
    assert s.execute("quit-config") == f"INFO: CLI #2064: Exiting {mode} configuration mode\n"
    assert s.prompt == "A:admin@PE1#" and s.mode == "oper"


def test_implicit_workflow_region_and_prompt(lab):
    s = lab[0]
    assert s.execute("configure private").startswith("INFO: CLI #2070")
    assert s.prompt == "[pr:/configure] A:admin@PE1#"
    s.execute('router "Base"')
    assert s.prompt == '[pr:/configure router "Base"] A:admin@PE1#'
    assert s.execute("show router interface").startswith("MINOR: CLI #2069: Operation not allowed - cannot navigate out")
    assert "Interface Table" in s.execute("/show router interface")
    assert s.execute("/system").startswith("MINOR: CLI #2069")            # leaving the region by an absolute path
    s.execute("top")
    assert s.prompt == "[pr:/configure] A:admin@PE1#"
    assert s.execute("exit").startswith("INFO: CLI #2064")                # exit at the region root leaves


def test_explicit_workflow_allows_show_inside(lab):
    s = _cfg(lab[0])
    assert "Interface Table" in s.execute("show router interface")


def test_context_navigation_and_pwc(lab):
    s = _cfg(lab[0])
    _ed(s, 'configure router "Base" interface "1/1/1"')
    assert s.prompt == '(pr)[/configure router "Base" interface "1/1/1"] A:admin@PE1#'
    assert s.execute("pwc") == 'Present Working Context:\n/configure router "Base" interface "1/1/1"\n'
    _ed(s, "ipv4 primary")
    assert s.prompt.endswith('interface "1/1/1" ipv4 primary] A:admin@PE1#')
    _ed(s, "back")
    assert s.prompt.endswith('interface "1/1/1" ipv4] A:admin@PE1#')
    _ed(s, "top")
    assert s.prompt == "(pr)[/] A:admin@PE1#"
    _ed(s, '/configure router "Base"')
    assert s.prompt == '(pr)[/configure router "Base"] A:admin@PE1#'
    s.execute("router")                                                    # relative to the context, not a root keyword
    assert s.execute("exit").startswith("") and s.prompt == "(pr)[/configure] A:admin@PE1#"


def test_exit_all_with_changes_asks_then_discards_or_cancels(lab):
    s = _cfg(lab[0])
    _ed(s, '/configure system name "PE9"')
    assert s.prompt.startswith("*")
    out = s.execute("exit all")
    assert "INFO: CLI #2071" in out and out.endswith("Discard uncommitted changes? [y,n] ")
    assert s.execute("n") == "INFO: CLI #2072: Exit private configuration mode canceled\n" and s.mode == "candidate"
    s.execute("quit-config")
    assert s.execute("y").startswith("WARNING: CLI #2073") and s.mode == "oper"
    assert lab[0].prompt == "A:admin@PE1#"          # never committed


def test_read_only_refuses_edits(lab):
    s = lab[0]
    s.execute("edit-config read-only")
    assert s.execute('/configure system name "X"') == "MINOR: CLI #2069: Operation not allowed - currently in read-only mode\n"
    assert s.execute("commit").startswith("MINOR: CLI #2069")
    assert s.execute("discard").startswith("MINOR: CLI #2069")
    assert 'router "Base"' in s.execute("info")


# ----------------------------- tree-path validation ---------------------------------
@pytest.mark.parametrize(("line", "err"), [
    ("/configure frobnicate", "MINOR: MGMT_CORE #2201: Unknown element - 'frobnicate'\n"),
    ('/configure router "Base" interface "x" colour red', "MINOR: MGMT_CORE #2201: Unknown element - 'colour'\n"),
    ('/configure router "Base" interface "x" admin-state up',
     "MINOR: MGMT_CORE #2301: Invalid element value - 'admin-state' expected keyword 'disable' or 'enable'\n"),
    ('/configure router "Base" interface "x" ipv4 primary prefix-length 33', "MINOR: MGMT_CORE #2301: Invalid element value - 33 out of range 1..32\n"),
    ('/configure router "Base" interface "x" ipv4 primary address 10.0.0.256',
     "MINOR: MGMT_CORE #2301: Invalid element value - 'address' expected an IPv4 address\n"),
    ("/configure port 1/1 admin-state enable", "MINOR: MGMT_CORE #2301: Invalid element value - 'port' expected a port id slot/mda/port\n"),
    ('/configure router "Base" ospf 99 admin-state enable', "MINOR: MGMT_CORE #2301: Invalid element value - 99 out of range 0..31\n"),
    ('/configure router "Base" bgp group "g" peer-as 0', "MINOR: MGMT_CORE #2301: Invalid element value - 0 out of range 1..4294967295\n"),
    ('/configure router "Base" static-routes route 10.0.0.0/24 route-type anycast next-hop "1.1.1.1"',
     "MINOR: MGMT_CORE #2301: Invalid element value - 'route' expected keyword 'multicast' or 'unicast'\n"),
])
def test_path_errors_name_the_first_bad_token_and_change_nothing(lab, line, err):
    s = _cfg(lab[0])
    assert s.execute(line) == err
    assert s.execute("compare") == ""


def test_incomplete_command_names_the_missing_value(lab):
    s = _cfg(lab[0])
    assert s.execute('/configure router "Base" bgp group') == "MINOR: CLI: Missing value - 'group' needs more arguments\n"
    assert s.execute('/configure router "Base" router-id') == "MINOR: CLI: Missing value - 'router-id' needs more arguments\n"


def test_unquoted_names_are_accepted_and_stored_quoted(lab):
    s = _cfg(lab[0])
    _ed(s, "/configure router Base interface to-r2 admin-state enable")
    assert '/configure router "Base" interface "to-r2" admin-state enable' in s.execute("info flat")


# ----------------------------- candidate: set / replace / delete / compare ----------------
def test_setting_a_leaf_replaces_it_even_inside_a_rendered_multi_leaf_line(lab):
    s = _cfg(lab[0])
    flat = s.execute("info flat")
    assert '/configure router "Base" interface "1/1/1" ipv4 primary address 10.0.12.1 prefix-length 30' in flat
    _ed(s, '/configure router "Base" interface "1/1/1" ipv4 primary address 10.0.12.5')
    out = s.execute("info flat")
    assert 'interface "1/1/1" ipv4 primary address 10.0.12.5' in out
    assert 'interface "1/1/1" ipv4 primary prefix-length 30' in out and "10.0.12.1 prefix-length" not in out
    assert _marks(s.execute("compare")) == [("-", "address 10.0.12.1"), ("+", "address 10.0.12.5")]   # prefix-length untouched


def test_retyping_what_is_already_there_is_a_no_op(lab):
    s = _cfg(lab[0])
    _ed(s, '/configure router "Base" interface "1/1/1" ipv4 primary address 10.0.12.1 prefix-length 30',
        '/configure router "Base" interface "1/1/1" ipv4 primary address 10.0.12.1', '/configure port 1/1/1 admin-state enable')
    assert s.execute("compare") == "" and not s.prompt.startswith("*")


def test_compare_tree_summary_flat_and_discard(lab):
    s = _cfg(lab[0])
    _ed(s, '/configure router "Base" interface "to-r2" port 1/1/2', '/configure router "Base" interface "to-r2" ipv4 primary address 10.9.9.1 prefix-length 30',
        '/configure system location "Lab"')
    cmp = s.execute("compare")
    assert cmp.startswith("    configure {\n") and '+           interface "to-r2" {\n+               port 1/1/2\n' in cmp
    assert ("-", 'location "NetGeo-managed"') in _marks(cmp) and ("+", 'location "Lab"') in _marks(cmp)
    assert cmp.rstrip().endswith("}")
    assert ("+", 'interface "to-r2" { ... }') in _marks(s.execute("compare summary"))
    flat = s.execute("compare flat")
    assert '- /configure system location "NetGeo-managed"' in flat and '+ /configure system location "Lab"' in flat
    _ed(s, "discard")
    assert s.execute("compare") == "" and "to-r2" not in s.execute("info flat")


def test_discard_of_a_path_restores_only_that_branch(lab):
    s = _cfg(lab[0])
    _ed(s, '/configure system name "PE9"', '/configure system location "Lab"')
    _ed(s, "discard /configure system name")
    assert _marks(s.execute("compare")) == [("-", 'location "NetGeo-managed"'), ("+", 'location "Lab"')]


def test_delete_leaf_entry_and_everything_below(lab):
    s = _cfg(lab[0])
    _ed(s, '/configure router "Base" bgp group "IBGP"')
    _ed(s, "delete peer-as")
    assert 'group "IBGP" peer-as' not in s.execute("info flat")
    _ed(s, "top", '/configure router "Base"', 'delete interface "1/1/1"')
    out = s.execute("info flat")
    assert 'interface "1/1/1" port' not in out and 'interface "1/1/2" port' in out
    assert s.execute("delete frobnicate").startswith("MINOR: MGMT_CORE #2201")
    assert s.execute("delete").startswith("MINOR: CLI: Missing value")


def test_info_tree_flat_detail_and_a_path(lab):
    s = lab[0]
    s.execute("edit-config private")
    _ed(s, '/configure router "Base" interface "system"')
    assert s.execute("info") == "    admin-state enable\n    ipv4 {\n        primary {\n            address 10.255.255.1\n" \
        "            prefix-length 32\n        }\n    }\n"
    assert s.execute("info flat") == "ipv4 primary address 10.255.255.1\nipv4 primary prefix-length 32\nadmin-state enable\n"
    assert s.execute("info detail") == s.execute("info")
    assert s.execute("info /configure system name").strip() == 'name "PE1"'
    assert s.execute("info flat /configure system").splitlines() == ['name "PE1"', 'location "NetGeo-managed"']
    assert s.execute("info bogus").startswith("MINOR: MGMT_CORE #2201")


def test_info_at_the_root_of_the_running_config_is_the_render_text(lab):
    s = lab[0]
    flat = s.execute("info flat")
    assert flat == s.runcfg.text() and flat.startswith("# target: Nokia SR OS")
    assert s.execute("admin show configuration flat") == flat
    assert s.execute("info").startswith("    configure {\n")


# ----------------------------- commit, sim effects, checks ---------------------------
def test_commit_pushes_interface_and_route_changes_into_the_sim_only_at_commit(lab):
    s, pe, _ = lab
    _cfg(s)
    _ed(s, '/configure router "Base" interface "1/1/2" ipv4 primary address 10.9.9.1 prefix-length 30',
        '/configure router "Base" static-routes route 10.77.0.0/24 route-type unicast next-hop "10.0.12.2" admin-state enable')
    assert pe.interfaces["1/1/2"].ips == [] and not any(str(r.prefix) == "10.77.0.0/24" for r in pe.routes)
    assert s.execute("commit") == ""
    assert [str(i) for i in pe.interfaces["1/1/2"].ips] == ["10.9.9.1/30"]
    assert any(str(r.prefix) == "10.77.0.0/24" and str(r.next_hop) == "10.0.12.2" for r in pe.routes)
    _ed(s, '/configure router "Base" static-routes route 10.77.0.0/24 route-type unicast next-hop "10.0.12.2" admin-state disable', "commit")
    assert not any(str(r.prefix) == "10.77.0.0/24" for r in pe.routes)
    assert "10.9.9.0/30" not in s.execute("/show router route-table")  # the port has no cable


def test_port_admin_state_disable_downs_the_sim_interface(lab):
    s, pe, _ = lab
    _cfg(s)
    _ed(s, "/configure port 1/1/1 admin-state disable", "commit")
    assert pe.interfaces["1/1/1"].enabled is False
    assert "Down" in next(ln for ln in s.execute("/show port").splitlines() if ln.startswith("1/1/1"))
    _ed(s, "/configure port 1/1/1 admin-state enable", "commit")
    assert pe.interfaces["1/1/1"].enabled is True


@pytest.mark.parametrize(("lines", "err"), [
    (['/configure router "Base" ospf 0 area 0.0.0.0 interface "nope"'],
     'MINOR: MGMT_CORE: Invalid reference - ospf 0 interface "nope": no such interface in router "Base"\n'),
    (['/configure router "Base" bgp neighbor "10.1.1.1" group "ghost"'],
     'MINOR: MGMT_CORE: Invalid reference - neighbor "10.1.1.1" group "ghost": no such group\n'),
    (['/configure service vprn "V" admin-state enable'],
     'MINOR: MGMT_CORE #236: configure service vprn "V" - Missing mandatory fields\n'),
])
def test_commit_checks_refuse_and_leave_running_untouched(lab, lines, err):
    s = _cfg(lab[0])
    _ed(s, *lines)
    before = lab[0].runcfg.text()
    assert s.execute("validate") == err and s.execute("commit") == err
    assert lab[0].runcfg.text() == before and s.prompt.startswith("*")


def test_commit_confirmed_accept_cancel_and_expiry_on_the_sim_clock(lab):
    s = lab[0]
    net = s.net
    _cfg(s)
    assert s.execute("commit confirmed accept").startswith("MINOR: MGMT_CORE: No commit confirmed")
    _ed(s, '/configure system name "PE9"')
    assert s.execute("commit confirmed 2") == "INFO: CLI #2090: Commit confirmed - automatic rollback in 2 minutes 0 seconds\n"
    assert s.prompt.endswith("A:admin@PE9#")
    assert s.execute("commit confirmed accept") == "" and s.prompt.endswith("A:admin@PE9#")
    _tick(net, 300)
    assert s.prompt.endswith("A:admin@PE9#")                                # accepted: no rollback
    _ed(s, '/configure system name "PE5"')
    s.execute("commit confirmed 1")
    assert s.prompt.endswith("A:admin@PE5#")
    _tick(net, 61)
    out = s.execute("pwc")
    assert out.startswith("INFO: CLI: Commit confirmed - timeout expired") and s.prompt.endswith("A:admin@PE9#")
    _ed(s, '/configure system name "PE6"')
    s.execute("commit confirmed")
    assert s.execute("commit confirmed cancel").startswith("INFO: CLI: Commit confirmed canceled") and s.prompt.endswith("A:admin@PE9#")
    assert s.execute("commit confirmed 70000").startswith("MINOR: MGMT_CORE #2301")


def test_confirmed_commit_rollback_also_reverts_the_sim(lab):
    s, pe, _ = lab
    _cfg(s)
    _ed(s, '/configure router "Base" interface "1/1/2" ipv4 primary address 10.9.9.1 prefix-length 30')
    s.execute("commit confirmed 1")
    assert pe.interfaces["1/1/2"].ips
    _tick(s.net, 61)
    s.execute("pwc")
    assert pe.interfaces["1/1/2"].ips == []


def test_rollback_loads_an_earlier_commit_into_the_candidate(lab):
    s = lab[0]
    _cfg(s)
    _ed(s, '/configure system name "PE8"', "commit", '/configure system name "PE9"', "commit")
    assert s.execute("rollback 1").startswith("Loaded ") and s.execute("rollback 1").endswith("lines in 0.0 seconds from file\n")
    assert 'name "PE8"' in s.execute("info flat") and s.prompt.startswith("*")
    assert 'A:admin@PE9' in s.prompt
    _ed(s, "commit")
    assert "A:admin@PE8#" in s.prompt
    assert s.execute("rollback 40").startswith("MINOR: MGMT_CORE: Rollback checkpoint does not exist")
    assert s.execute("rollback").startswith("MINOR: CLI: Missing value")
    assert s.execute("rollback startup").startswith("MINOR: MGMT_CORE: Rollback checkpoint")      # nothing saved yet


def test_admin_save_and_rollback_startup(lab):
    s = lab[0]
    assert s.execute("admin save").endswith("Completed.\n")
    _cfg(s)
    _ed(s, '/configure system name "PE9"', "commit")
    assert s.execute("rollback startup").startswith("Loaded ")
    assert 'name "PE1"' in s.execute("info flat")


def test_second_session_sees_the_same_commit_history(lab):
    s, pe, _ = lab
    _cfg(s)
    _ed(s, '/configure system name "PE9"', "commit")
    s2 = CliSession(s.net, pe)
    s2.execute("edit-config private")
    assert s2.execute("rollback 1").startswith("Loaded ")
    assert 'name "PE1"' in s2.execute("info flat")


# ----------------------------- show tables ------------------------------------------
def test_show_router_interface(lab):
    out = lab[0].execute("show router interface")
    assert out.splitlines()[1] == "Interface Table (Router: Base)"
    row = next(ln for ln in out.splitlines() if ln.startswith("1/1/1"))
    assert row.split()[1:4] == ["Up", "Up/Down", "Network"] and "   10.0.12.1/30" in out
    assert "Interfaces : 3" in out
    assert "10.0.12.1/30" in lab[0].execute('show router "Base" interface')
    assert "to-r2" not in lab[0].execute("show router interface to-r2")


def test_show_router_route_table_names_router_interfaces(lab):
    s = lab[0]
    out = s.execute("show router route-table")
    assert out.startswith("=" * 79) and "Route Table (Router: Base)" in out
    assert "10.0.12.0/30" in out and "Local   Local" in out and "No. of Routes: 2" in out
    assert "       system" in out


def test_show_ospf_and_bgp_without_processes(lab):
    s = lab[0]
    assert s.execute("show router ospf neighbor") == "MINOR: CLI: OSPFv2 instance 0 is not configured\n"
    out = s.execute("show router bgp summary")
    assert "BGP Router ID:10.255.255.1" in out and "AS:65000" in out and "Active" in out and "10.255.255.2" in out


def test_show_port_system_information_version(lab):
    s = lab[0]
    assert "Ports on Slot 1" in s.execute("show port") and "1/1/1" in s.execute("show port 1/1/1")
    assert "1/1/2" not in s.execute("show port 1/1/1")
    info = s.execute("show system information")
    assert "System Name            : PE1" in info and "System Location        : NetGeo-managed" in info
    assert "B-26.7.R1" in info
    assert s.execute("show frobnicate").startswith("MINOR: CLI Unrecognized command.")


def test_ping_works_and_comments_are_ignored(lab):
    s = lab[0]
    assert s.execute("ping 10.0.12.2 count 2").startswith("Sending 2 ICMP echos to 10.0.12.2")
    assert s.execute("# a comment") == ""


# ----------------------------- config-gen round trip -----------------------------------
def test_pasting_the_render_from_nothing_rebuilds_a_valid_config_that_commits():
    s, pe, _ = _lab(empty=True)
    render = configgen.render(_node(*CASES["sros"]), "sros")
    s.execute("edit-config exclusive")
    assert s.execute(render) == ""
    assert s.execute("validate") == "" and s.execute("commit") == ""
    assert [str(i) for i in pe.interfaces["1/1/1"].ips] == ["10.0.12.1/30"]
    assert s.prompt.endswith("A:admin@PE1#")


def test_every_rendered_statement_parses_under_the_schema():
    from engine.netstack.cli import sros
    from tests.test_configgen_golden import _rich_node

    for node in (_node(*CASES["sros"]), _rich_node("sros")):
        for ln in configgen.render(node, "sros").splitlines():
            if ln.strip() and not ln.startswith("#"):
                assert sros.CFG.recs(ln), ln
