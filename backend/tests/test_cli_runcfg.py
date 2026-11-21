"""Running-config round trip (Slice 3.2) and the dialect modes that need it.

Round trip: the console's running-config view is config-gen's render for the node;
pasting that render back in config mode is accepted line by line and leaves the
running config identical. Fresh (empty) configs rebuilt from the same paste hold the
same statements. Unknown lines get the vendor's own error.
"""
from __future__ import annotations

import pytest

from app.services import configgen
from engine.netstack import Network
from engine.netstack.cli import CliSession, junos
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.routing import Router
from tests.test_configgen_golden import CASES, _node

# vendor -> (enter config, leave config, running-config command, bad line, error marker)
DIALECTS = {
    "ios": (["enable", "conf t"], ["end"], "show running-config", "frobnicate now", "% Invalid input detected at '^' marker."),
    "iosxr": (["conf t"], ["end", "yes"], "show running-config", "frobnicate now", "% Invalid input detected at '^' marker."),
    "nxos": (["conf t"], ["end"], "show running-config", "frobnicate now", "% Invalid command at '^' marker."),
    "frr": (["enable", "conf t"], ["end"], "show running-config", "frobnicate now", "% Invalid input detected at '^' marker."),
    "eos": (["enable", "conf t"], ["end"], "show running-config", "frobnicate now", "% Invalid input"),
    "junos": (["configure"], ["commit", "exit"], "show configuration | display set", "set frobnicate now", "syntax error."),
    "vrp": (["system-view"], ["return"], "display current-configuration", "frobnicate now", "Error: Unrecognized command found at '^' position."),
    "sros": (["edit-config private"], ["commit", "quit-config"], "info flat", "/configure frobnicate now", "MINOR: MGMT_CORE #2201: Unknown element - 'frobnicate'"),
    "srl": (["enter candidate"], ["commit now"], "info flat", "set / frobnicate now", "Parsing error: Unknown token 'frobnicate'."),
    "routeros": ([], [], "/export", "/frobnicate now", "bad command name /frobnicate (line 1 column 1)"),
}


def _session(vendor: str, empty: bool = False) -> tuple[CliSession, str]:
    example, case = CASES[vendor]
    node = _node(example, case)
    net = Network(seed=1)
    dev = net.add_device(Router(node.name, nos=vendor))
    rc = configgen.running_config(node, vendor)
    dev.config_source = (lambda: RunningConfig("", rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete)) if empty else (lambda: rc)
    return CliSession(net, dev), configgen.render(node, vendor)


def _want(vendor: str, render: str) -> str:
    """What the running-config command prints for an untouched config: the render itself, except Junos, whose
    set form is the tree's effective statements (no comments, no ``delete`` lines, leaves only)."""
    return junos.display_set(render) if vendor == "junos" else render


def _enter(s: CliSession, vendor: str) -> None:
    for cmd in DIALECTS[vendor][0]:
        s.execute(cmd)


def _leave(s: CliSession, vendor: str) -> None:
    for cmd in DIALECTS[vendor][1]:
        s.execute(cmd)


# ----------------------------- dialect modes over the running config -------------
def test_junos_prompt_and_modes():
    s, _ = _session("junos")
    assert s.prompt == "user@PE1>"
    assert s.execute("configure") == "Entering configuration mode\n"
    assert s.prompt == "user@PE1#"
    assert s.execute("exit") == "Exiting configuration mode\n"
    assert s.prompt == "user@PE1>"


def test_junos_candidate_commit_rollback():
    s, render = _session("junos")
    want = junos.display_set(render)
    s.execute("configure")
    s.execute("set system host-name PE9")
    assert "host-name PE9;" in s.execute("show")
    assert "+   host-name PE9;" in s.execute("show | compare")
    assert "uncommitted" in s.execute("exit") and s.prompt.endswith("#")   # asks; the answer leaves
    assert s.execute("yes") == "Exiting configuration mode\n" and s.prompt.endswith(">")
    assert s.execute("show configuration | display set") == want           # never committed
    assert s.execute("configure").endswith("not committed\n")           # the candidate survived the exit
    s.execute("rollback 0")
    s.execute("set system host-name PE9")
    assert s.execute("commit") == "commit complete\n"
    s.execute("exit")
    assert "set system host-name PE9" in s.execute("show configuration | display set")
    s.execute("configure")
    s.execute("rollback 0")
    s.execute("delete system host-name")
    assert "PE9" not in s.execute("show")
    assert "set system host-name PE9" in s.execute("run show configuration | display set")  # still the committed one


def test_vrp_views():
    s, _ = _session("vrp")
    assert s.prompt == "<PE1>"
    assert s.execute("system-view").startswith("Enter system view")
    assert s.prompt == "[PE1]"
    s.execute("interface GigabitEthernet0/0/0")
    assert s.prompt == "[PE1-GigabitEthernet0/0/0]"
    s.execute("quit")
    assert s.prompt == "[PE1]"
    s.execute("interface LoopBack0")
    s.execute("return")
    assert s.prompt == "<PE1>"
    s.execute("system-view")
    s.execute("quit")
    assert s.prompt == "<PE1>"


def test_vrp_user_view_refuses_config():
    s, _ = _session("vrp")
    assert "Unrecognized command" in s.execute("sysname X")


def test_eos_prompts():
    s, _ = _session("eos")
    assert s.prompt == "LEAF1>"
    s.execute("enable")
    assert s.prompt == "LEAF1#"
    s.execute("configure terminal")
    assert s.prompt == "LEAF1(config)#"
    s.execute("interface Ethernet1")
    assert s.prompt == "LEAF1(config-if-Et1)#"
    s.execute("exit")
    assert s.prompt == "LEAF1(config)#"
    s.execute("router bgp 65101")
    assert s.prompt == "LEAF1(config-router-bgp)#"
    s.execute("end")
    assert s.prompt == "LEAF1#"


def test_ios_submodes_follow_blocks():
    s, _ = _session("ios")
    s.execute("enable")
    s.execute("conf t")
    s.execute("router bgp 65000")
    assert s.prompt == "PE1(config-router)#"
    s.execute("address-family ipv4 unicast")
    assert s.prompt == "PE1(config-router-af)#"
    s.execute("exit")
    s.execute("exit")
    assert s.prompt == "PE1(config)#"


def test_sros_candidate_modes():
    s, _ = _session("sros")
    assert s.prompt == "A:admin@PE1#"
    assert s.execute("/configure system name \"X\"").startswith("MINOR:")   # needs edit-config
    assert s.execute("edit-config private").startswith("INFO: CLI #2070")
    assert s.mode == "candidate"
    s.execute('/configure system name "PE9"')
    cmp = s.execute("compare")
    assert '-           name "PE1"' in cmp and '+           name "PE9"' in cmp
    s.execute("discard")
    assert s.execute("compare") == ""
    s.execute('/configure system name "PE9"')
    s.execute("commit")
    s.execute("quit-config")
    assert s.mode == "oper"
    assert '/configure system name "PE9"' in s.execute("info flat")
    assert s.prompt == "A:admin@PE9#"
    assert s.execute("edit-config bogus").startswith("MINOR:")


def test_srl_candidate_commit_discard_diff():
    s, _ = _session("srl")
    s.execute("enter candidate")
    s.execute("set / system name host-name PE9")
    assert "+ set / system name host-name PE9" in s.execute("diff flat")
    assert "PE9" not in s.execute("info from running")       # running untouched until commit
    assert "PE9" in s.execute("info")
    s.execute("discard stay")
    assert s.execute("diff") == "" and s.mode == "candidate"
    s.execute("set / system name host-name PE9")
    assert s.execute("commit stay") == "All changes have been committed. Starting new transaction.\n" and s.mode == "candidate"
    s.execute("delete / system name")
    assert "- set / system name host-name PE9" in s.execute("diff flat")
    s.execute("discard now")
    assert s.mode == "running"
    assert "set / system name host-name PE9" in s.execute("info flat")
    assert s.execute("commit now").startswith("Parsing error")  # not in a candidate


def test_routeros_menu_and_export():
    s, render = _session("routeros")
    assert s.prompt == "[admin@PE1] > "
    s.execute("/ip address")
    assert s.prompt == "[admin@PE1] /ip/address> "
    s.execute("..")
    assert s.prompt == "[admin@PE1] /ip> "
    s.execute("/")
    assert s.execute("/export") == render
    s.execute("/ip address")
    s.execute("add address=10.9.9.9/32 interface=ether9")
    assert "/ip address add address=10.9.9.9/32 interface=ether9" in s.execute("/export")


def test_ping_and_traceroute_per_dialect():
    for vendor, cmd, head in (("junos", "ping 10.0.0.1 count 2", "PING 10.0.0.1 (10.0.0.1): 56 data bytes"),
                              ("vrp", "ping -c 2 10.0.0.1", "  PING 10.0.0.1: 56  data bytes"),
                              ("sros", "ping 10.0.0.1 count 2", "Sending 2 ICMP echos to 10.0.0.1")):
        s, _ = _session(vendor)
        assert s.execute(cmd).startswith(head)


# ----------------------------- 3.2 running-config round trip ----------------------
@pytest.mark.parametrize("vendor", sorted(DIALECTS))
def test_running_config_is_the_render(vendor: str):
    s, render = _session(vendor)
    if vendor == "ios":
        s.execute("enable")   # show running-config is privileged EXEC
    assert s.execute(DIALECTS[vendor][2]) == _want(vendor, render)


@pytest.mark.parametrize("vendor", sorted(DIALECTS))
def test_render_paste_render_is_identical(vendor: str):
    s, render = _session(vendor)
    _enter(s, vendor)
    out = s.execute(render)
    assert out == "", f"{vendor}: paste produced output:\n{out}"
    _leave(s, vendor)
    assert s.execute(DIALECTS[vendor][2]) == _want(vendor, render)


@pytest.mark.parametrize("vendor", sorted(DIALECTS))
def test_paste_rebuilds_the_same_statements_from_nothing(vendor: str):
    s, render = _session(vendor, empty=True)
    if vendor == "ios":
        s.execute("enable")
    assert s.execute(DIALECTS[vendor][2]).strip() == ""
    _enter(s, vendor)
    out = s.execute(render)
    assert "Invalid" not in out and "syntax error" not in out and "Unrecognized" not in out and "bad command" not in out, out
    _leave(s, vendor)
    if vendor == "junos":      # a tree, not statements: the effective set form must match
        assert s.execute(DIALECTS[vendor][2]) == _want(vendor, render)
        return
    want = RunningConfig(render, s.runcfg.shapes, s.runcfg.comment, s.runcfg.trailer).statements()
    assert s.runcfg.statements() == {k for k in want if k[1] not in ("end", "return", "exit")}


@pytest.mark.parametrize("vendor", sorted(DIALECTS))
def test_paste_ignores_lost_indentation(vendor: str):
    s, render = _session(vendor)
    _enter(s, vendor)
    assert s.execute("\n".join(ln.strip() for ln in render.splitlines())) == ""
    _leave(s, vendor)
    assert s.execute(DIALECTS[vendor][2]) == _want(vendor, render)


@pytest.mark.parametrize("vendor", sorted(DIALECTS))
def test_invalid_line_gets_a_vendor_style_error(vendor: str):
    s, render = _session(vendor)
    _enter(s, vendor)
    out = s.execute(DIALECTS[vendor][3])
    assert DIALECTS[vendor][4] in out, out
    assert "^" in out or vendor in ("eos", "sros", "srl", "routeros")
    _leave(s, vendor)
    assert s.execute(DIALECTS[vendor][2]) == _want(vendor, render)      # a refused line changes nothing


def test_new_statement_lands_in_its_block():
    s, _ = _session("ios")
    s.execute("enable")
    s.execute("conf t")
    s.execute("interface GigabitEthernet0/0/0")
    s.execute("mtu 9000")
    s.execute("end")
    lines = s.execute("show running-config").splitlines()
    i = lines.index("interface GigabitEthernet0/0/0")
    assert " mtu 9000" in lines[i : i + 5]


def test_no_removes_a_stored_statement():
    s, _ = _session("ios")
    s.execute("enable")
    s.execute("conf t")
    s.execute("router ospf 1")
    s.execute("no router-id 10.255.255.1")
    s.execute("end")
    assert "router-id 10.255.255.1" not in s.execute("show running-config").split("router bgp")[0]


def test_plain_sim_device_keeps_legacy_behaviour():
    net = Network(seed=1)
    r = net.add_device(Router("r1"))
    net.add_iface(r, "eth0", ["10.0.0.1/30"])
    s = CliSession(net, r)
    s.execute("enable")
    s.execute("conf t")
    s.execute("interface eth0")
    assert s.prompt == "r1(config-if)#"
    assert s.execute("show running-config").startswith("% Invalid")


def test_lab_build_hands_the_console_its_render():
    """build_network wires config_source, so a lab console shows config-gen's render."""
    from app.models import Project, Topology
    from app.services.netlab import build_network

    node = _node(*CASES["junos"]).model_copy(update={"nos": "junos"})
    topo = Topology(project=Project(id="proj-golden", name="g"), nodes=[node])
    net = build_network(topo)
    s = CliSession(net, net.find_device(node.name))
    assert s.prompt == "user@PE1>"
    assert s.execute("show configuration | display set") == junos.display_set(configgen.render(node, "junos"))
    host = _node(*CASES["forgeos"]).model_copy(update={"kind": "host", "nos": "vyos"})
    hnet = build_network(Topology(project=Project(id="proj-golden", name="g"), nodes=[host]))
    assert CliSession(hnet, hnet.find_device(host.name)).runcfg is None     # NOS without a console dialect


def test_export_project_uses_the_console_running_config():      # RC7 M03
    node = _node(*CASES["frr"])
    edited = node.model_copy(update={"intent": {**(node.intent or {}), "console_config": "hostname console-edited\n"}})
    assert configgen.export_project([edited], None)[node.name] == "hostname console-edited\n"
    assert configgen.export_project([edited], "frr")[node.name] != "hostname console-edited\n"   # other dialect: rendered
