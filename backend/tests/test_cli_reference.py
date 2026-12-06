"""Per-vendor CLI reference trees feed `?` help and flag commands the simulator lacks."""
from __future__ import annotations

import json

from engine.netstack.cli import refdata
from engine.netstack.cli.refdata import _DIR
from tests.test_cli_completion import _session


def _help(nos: str, line: str, *pre: str) -> str:
    s = _session(nos)
    for cmd in pre:
        s.execute(cmd)
    return s.complete(line, len(line), "question")["help_text"]


def test_routeros_question_lists_argument_names_with_help():
    text = _help("routeros", "/ip address add ")
    for arg in ("address=", "interface=", "network=", "comment=", "disabled="):
        assert f"  {arg}" in text
    assert "address with prefix length" in text


def test_routeros_tab_expands_argument_name():
    answer = _session("routeros").complete("/ip address add addr", 20, "tab")
    assert answer["insert_text"] == "address="


def test_routeros_unsimulated_menu_is_marked():
    text = _help("routeros", "/ip firewall ")
    assert any(ln.strip().startswith("mangle") and "(not simulated)" in ln for ln in text.splitlines())
    assert not any(ln.strip().startswith("filter") and "(not simulated)" in ln for ln in text.splitlines())  # enforced since RC24
    assert not any(ln.strip().startswith("address-list") and "(not simulated)" in ln for ln in text.splitlines())


def test_ios_show_question_has_help_and_flags_unsimulated():
    text = _help("ios", "show ")
    assert "  ip " in text and "IPv4 information" in text
    assert "(not simulated)" in text


def test_junos_set_interfaces_question_keeps_interface_names():
    text = _help("junos", "set interfaces ", "configure")
    assert "eth0" in text and "eth1" in text


def test_junos_config_tree_reaches_family_inet():
    nodes = refdata.children("junos", "config", ["set", "interfaces", "ge-0/0/0", "unit", "0", "family"])
    assert {"inet", "inet6"} <= {n["name"] for n in nodes}
    assert refdata.children("junos", "config", ["delete", "protocols", "ospf"])


def test_frr_router_ospf_subcommands():
    names = {n["name"] for n in refdata.children("frr", "config-router-ospf", [])}
    assert {"router-id", "network", "passive-interface", "area", "redistribute"} <= names
    assert "vrf" in _help("frr", "router ospf ", "enable", "configure terminal")


def test_unknown_path_leaves_help_untouched():
    assert refdata.children("iosxe", "exec", ["show", "nonsense-word"]) is None
    assert "(not simulated)" not in _help("ios", "show nonsense-word ")


def test_reference_files_follow_schema():
    def walk(n):
        assert n["kind"] in ("keyword", "arg") and n["name"]
        for c in n.get("children", []):
            walk(c)
    for name in ("routeros", "iosxe", "junos", "frr"):
        doc = json.loads((_DIR / f"{name}.json").read_text())
        assert doc["schema"] == 1 and doc["dialect"] == name
        for mode in doc["modes"].values():
            for n in mode["children"]:
                walk(n)


def test_pack_combo_sfp_suffix_is_not_written_into_ios_config():
    from app.services.ifnames import native_name

    assert native_name("GigabitEthernet0/0/1-sfp", "ios") == "GigabitEthernet0/0/1"


def test_frr_router_ospf_mode_lists_router_commands():
    from tests.test_cli_runcfg import _session as _rc_session

    s, _render = _rc_session("frr")
    for cmd in ("enable", "configure terminal", "router ospf"):
        s.execute(cmd)
    items = s.complete("", 0, "question")["items"]
    assert {"network", "router-id", "area", "passive-interface", "redistribute", "exit"} <= set(items)
    assert "hostname" not in items
    assert s.complete("net", 3)["insert_text"] == "network "


def test_ios_router_ospf_question_lists_only_router_commands():
    s = _session("ios")
    for cmd in ("enable", "configure terminal", "router ospf 1"):
        s.execute(cmd)
    items = s.complete("", 0, "question")["items"]
    assert {"network", "router-id", "exit"} <= set(items)
    assert not {"service", "username", "vlan", "vrf", "line", "snmp-server"} & set(items)


def test_ios_brief_hides_unused_combo_sfp_twin():
    s = _session("ios")
    s.net.add_iface(s.device, "eth0-sfp", [])
    s.execute("enable")
    out = s.execute("show ip interface brief")
    assert "eth0-sfp" not in out and "eth0 " in out


def test_routeros_question_uses_dash_format_for_every_argument():
    text = _help("routeros", "/routing bgp connection add ")
    rows = [ln for ln in text.splitlines() if ln.startswith("  ") and "=" in ln]
    assert rows and all(" -- " in ln for ln in rows)
    assert "remote.ttl=" in text


def test_frr_console_accepts_configure_terminal_without_enable():
    from tests.test_cli_runcfg import _session as _rc_session

    s, _render = _rc_session("frr")
    assert "Invalid" not in s.execute("configure terminal") and s.mode == "config"

