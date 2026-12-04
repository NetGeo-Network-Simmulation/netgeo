"""Per-vendor console dialects (Slice 3.1): the NOS picks prompt, modes and error style.

No config-gen here: bare sim devices, so this file pins the dialect architecture
itself. Running-config behaviour lives in test_cli_runcfg.py.
"""
from __future__ import annotations

import pytest

from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.cli.dialects import for_nos
from engine.netstack.routing import Router


def _s(nos: str, name: str = "PE1") -> CliSession:
    net = Network(seed=1)
    r = net.add_device(Router(name, nos=nos))
    net.add_iface(r, "eth0", ["10.0.0.1/30"])
    return CliSession(net, r)


def test_registry_maps_nos_to_dialect():
    assert for_nos("ios").name == "iosxe"      # Slice 3.4 gave IOS-XE its own dialect (a Cisco-like subclass)
    assert [for_nos(n).name for n in ("frr", "forgeos")] == ["cisco"] * 2
    assert [for_nos(n).name for n in ("vyos", "fortios", "panos")] == ["vyos", "fortios", "panos"]   # RC24 N-05
    assert [for_nos(n).name for n in ("iosxr", "nxos")] == ["iosxr", "nxos"]      # C9: deep dialects
    assert for_nos("srl").name == "srl"
    assert [for_nos(n).name for n in ("eos", "junos", "vrp", "sros", "routeros")] == [
        "eos", "junos", "vrp", "sros", "mikrotik",
    ]
    assert for_nos("zxr-os").name == "zxros"   # shape level: Cisco-like grammar under its own name
    assert _s("zxr-os", "R1").prompt == "R1>"
    assert _s("routeros").dialect == "mikrotik"      # the dialect compares equal to its name


def test_junos_prompts():
    s = _s("junos")
    assert s.prompt == "user@PE1>"
    assert s.execute("configure") == "Entering configuration mode\n"
    assert s.prompt == "user@PE1#"
    assert s.execute("exit") == "Exiting configuration mode\n"
    assert s.prompt == "user@PE1>"


def test_vrp_prompts():
    s = _s("vrp")
    assert s.prompt == "<PE1>"
    s.execute("system-view")
    assert s.prompt == "[PE1]"
    s.execute("return")
    assert s.prompt == "<PE1>"
    s.execute("system-view")
    s.execute("quit")
    assert s.prompt == "<PE1>"


def test_eos_prompts_are_cisco_like():
    s = _s("eos", "LEAF1")
    assert s.prompt == "LEAF1>"
    s.execute("enable")
    assert s.prompt == "LEAF1#"
    s.execute("configure terminal")
    assert s.prompt == "LEAF1(config)#"
    s.execute("end")
    assert s.prompt == "LEAF1#"


def test_sros_prompts():
    s = _s("sros")
    assert s.prompt == "A:admin@PE1#"
    assert s.mode == "oper"
    s.execute("edit-config private")
    assert s.mode == "candidate"
    s.execute("quit-config")
    assert s.mode == "oper"


def test_srl_prompts_and_candidate_round():
    s = _s("srl")
    assert s.prompt == "A:PE1#"
    assert s.mode == "running"
    s.execute("enter candidate")
    assert s.mode == "candidate"
    assert s.execute("enter candidate bogus").startswith("Parsing error")
    s.execute("exit")
    assert s.mode == "running"
    s.execute("enter candidate private")
    s.execute("quit")
    assert s.mode == "running"
    assert s.execute("set / system name host-name X").startswith("Parsing error")   # needs a candidate


def test_routeros_prompt_unchanged():
    assert _s("routeros", "r2").prompt == "[admin@r2] > "


@pytest.mark.parametrize(("nos", "bad", "marker"), [
    ("ios", "frobnicate", "% Invalid"),
    ("junos", "frobnicate", "unknown command."),
    ("vrp", "frobnicate", "Error: Unrecognized command found at '^' position."),
    ("sros", "frobnicate", "MINOR:"),
    ("srl", "frobnicate", "Parsing error: Unknown token 'frobnicate'."),
    ("routeros", "/frobnicate", "bad command"),
])
def test_each_dialect_has_its_own_error_style(nos: str, bad: str, marker: str):
    assert marker in _s(nos).execute(bad)


@pytest.mark.parametrize(("nos", "cmd", "needle"), [
    ("junos", "show route", "+ = Active Route"),
    ("vrp", "display ip routing-table", "Route Flags:"),
    ("sros", "show router route-table", "Route Table (Router: Base)"),
    ("srl", "show network-instance default route-table", "IPv4 unicast route table"),
    ("srl", "show interface brief", "Oper State"),
])
def test_vendor_command_names_reach_the_sim_tables(nos: str, cmd: str, needle: str):
    assert needle in _s(nos).execute(cmd)


def test_cisco_commands_are_not_accepted_by_other_dialects():
    for nos in ("junos", "vrp", "sros", "srl"):
        assert "Codes:" not in _s(nos).execute("show ip route")
