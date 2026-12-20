"""Console completion is tree-driven, cursor-aware and non-mutating."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.routing import Router
from tests.conftest import make_auth_headers, make_test_token


def _session(nos: str) -> CliSession:
    net = Network(seed=1)
    router = net.add_device(Router("R1", nos=nos))
    net.add_iface(router, "eth0", ["10.0.0.1/24"])
    net.add_iface(router, "eth1", [])
    net.start()
    return CliSession(net, router)


def test_ios_tab_unique_prefix_ambiguity_and_context_help():
    s = _session("ios")
    assert s.complete("sh", 2)["insert_text"] == "show "

    ambiguous = s.complete("show ip i", 9)
    assert ambiguous["insert_text"] == ""
    assert ambiguous["items"] == ["igmp", "interface"]

    help_ = s.complete("show ", 5, "question")
    assert "  ip " in help_["help_text"]
    assert "interfaces" in help_["items"]
    assert s.prompt == "R1>"


def test_completion_replaces_only_the_token_under_the_cursor():
    s = _session("ios")
    line = "show ip ro vrf BLUE"
    cursor = 10
    answer = s.complete(line, cursor)
    assert (answer["replace_start"], answer["replace_end"]) == (8, 10)
    assert answer["insert_text"] == "route "
    assert line[: answer["replace_start"]] + answer["insert_text"] + line[answer["replace_end"] :] == (
        "show ip route  vrf BLUE"
    )


def test_frr_vtysh_uses_the_generic_cisco_completion_tree():
    s = _session("frr")
    assert s.complete("sh", 2)["insert_text"] == "show "
    assert s.complete("show ip r", 9)["insert_text"] == "route "
    s.execute("enable")
    s.execute("configure terminal")
    assert s.complete("int", 3)["insert_text"] == "interface "
    assert s.complete("interface eth", 12)["items"] == ["eth0", "eth1"]


def test_interface_completion_uses_live_names_in_each_supported_tree():
    ios = _session("ios")
    ios.execute("enable")
    ios.execute("configure terminal")
    assert ios.complete("interface eth", 13)["items"] == ["eth0", "eth1"]

    junos = _session("junos")
    assert junos.complete("show interfaces eth", 19)["items"] == ["eth0", "eth1"]
    junos.execute("configure")
    assert junos.complete("set interfaces eth", 18)["items"] == ["eth0", "eth1"]

    routeros = _session("routeros")
    line = "/ip address add interface=eth"
    answer = routeros.complete(line, len(line))
    assert answer["items"] == ["eth0", "eth1"]
    assert answer["replace_start"] == line.index("eth")
    find = "/interface ethernet set [ find default-name=eth"
    assert routeros.complete(find, len(find))["items"] == ["eth0", "eth1"]

    frr = _session("frr")
    frr.execute("enable")
    frr.execute("configure terminal")
    assert frr.complete("interface eth", 13)["items"] == ["eth0", "eth1"]


def test_junos_pipe_completion_only_offers_implemented_filters():
    s = _session("junos")
    assert s.complete("show route | ", 13, "question")["items"] == [
        "compare",
        "count",
        "display",
        "except",
        "find",
        "last",
        "match",
        "no-more",
    ]
    assert s.complete("show route | m", 14)["insert_text"] == "match "
    assert s.complete("show route | z", 14)["items"] == []
    assert s.complete("show route | match ", 20)["items"] == []


def test_junos_operational_config_hierarchy_and_question_help():
    s = _session("junos")
    assert s.complete("sh", 2)["insert_text"] == "show "
    assert s.complete("show int", 8)["insert_text"] == "interfaces "

    s.execute("configure")
    assert s.complete("se", 2)["insert_text"] == "set "
    assert s.complete("set sys", 7)["insert_text"] == "system "
    assert "host-name" in s.complete("set system ", 11, "question")["items"]
    assert s.complete("set interfaces eth", 18)["items"] == ["eth0", "eth1"]


def test_routeros_menu_verb_and_property_completion():
    s = _session("routeros")
    assert s.complete("/ip a", 5)["items"] == ["address", "arp"]
    assert s.complete("/ip address ad", 14)["insert_text"] == "add "
    assert s.complete("/ip address add int", 19)["insert_text"] == "interface="
    help_ = s.complete("/ip address ", 12, "question")
    assert "add" in help_["items"] and "set" in help_["items"]


def test_routeros_tab_completes_argument_names_with_equals():
    s = _session("routeros")
    assert s.complete("/ip address add addr", 18)["insert_text"] == "address="
    assert s.complete("/ip address add interf", 20)["insert_text"] == "interface="
    line = "/ip address add address=10.0.0.1 interf"
    assert s.complete(line, len(line))["insert_text"] == "interface="


def test_routeros_values_complete_after_equals():
    s = _session("routeros")
    line = "/ip address add address=10.0.0.1 interface=eth"
    assert s.complete(line, len(line))["items"] == ["eth0", "eth1"]
    disabled = "/ip address add address=10.0.0.2 interface=eth0 disabled=y"
    assert s.complete(disabled, len(disabled))["insert_text"] == "yes "
    passive = "/routing ospf interface-template add area=backbone interfaces=eth0 passive="
    assert s.complete(passive, len(passive), "question")["items"] == ["no", "yes"]


def test_routeros_question_lists_argument_names_across_modelled_menus():
    s = _session("routeros")
    cases = {
        "/interface bridge add ": ("name=", "vlan-filtering="),
        "/ip route add ": ("dst-address=", "gateway="),
        "/routing ospf instance add ": ("name=", "router-id="),
        "/routing bgp connection add ": ("instance=", "remote.address="),
    }
    for line, expected in cases.items():
        answer = s.complete(line, len(line), "question")
        assert answer["insert_text"] == ""
        assert all(item in answer["items"] for item in expected), (line, answer["items"])
        assert all(item.endswith("=") for item in answer["items"])


def test_completion_does_not_change_mode_stack_or_prompt():
    s = _session("ios")
    s.execute("enable")
    s.execute("configure terminal")
    before = (s.prompt, s.mode, list(s.stack), s.runcfg)
    s.complete("interface eth", 12)
    s.complete("ip address ", 11, "question")
    assert (s.prompt, s.mode, s.stack, s.runcfg) == before


def test_websocket_completion_is_a_non_executing_console_frame():
    client = TestClient(app)
    project = client.post(
        "/api/projects", json={"name": "completion"}, headers=make_auth_headers()
    ).json()
    node = client.post(
        "/api/nodes",
        json={"project_id": project["id"], "name": "R1", "nos": "ios"},
        headers=make_auth_headers(),
    ).json()
    with client.websocket_connect(
        f"/ws/console/{node['id']}?token={make_test_token()}"
    ) as ws:
        assert ws.receive_json()["type"] == "banner"
        ws.send_json({
            "type": "complete",
            "request_id": "c1",
            "line": "sh",
            "cursor": 2,
            "trigger": "tab",
        })
        answer = ws.receive_json()
        assert answer == {
            "type": "complete",
            "request_id": "c1",
            "replace_start": 0,
            "replace_end": 2,
            "insert_text": "show ",
            "items": ["show"],
            "help_text": "",
            "prompt": "R1>",
        }
        ws.send_json({"type": "input", "data": "show version"})
        executed = ws.receive_json()
        assert executed["type"] == "output"
        assert "Cisco IOS" in executed["data"]


@pytest.mark.parametrize(("nos", "setup", "line", "inserts", "offers"), [
    ("eos", ["enable"], "show ip ro", "route ", "route"),
    ("eos", ["enable", "configure"], "router o", "ospf ", "ospf"),
    ("nxos", [], "sh", "show ", "show"),
    ("iosxr", [], "conf", "configure ", "configure"),
    ("vrp", [], "display ip ro", "routing-table ", "routing-table"),
    ("vrp", ["system-view"], "inter", "interface ", "interface"),
    ("fortios", [], "config sys", "system ", "system"),
    ("panos", [], "show sys", "system ", "system"),
    ("vyos", [], "show ip r", "route ", "route"),
    ("sros", [], "show router rou", "route-table ", "route-table"),
    ("sros", ["configure global"], "router Base in", "interface ", "interface"),
    ("srl", [], "enter c", "candidate ", "candidate"),
    ("srl", ["enter candidate"], "set / net", "network-instance ", "network-instance"),
    ("forgeos", [], "show ip int", "interface ", "interface"),
])
def test_tab_and_help_keys_answer_on_every_nos(nos, setup, line, inserts, offers):
    """QA 20 Dec: the banner says "Type ? for help", yet both keys were dead outside IOS, Junos, RouterOS and FRR."""
    s = _session(nos)
    for cmd in setup:
        s.execute(cmd)
    before = (s.mode, s.prompt, s.runcfg.text() if s.runcfg else None)
    assert s.complete(line, len(line))["insert_text"] == inserts
    asked = s.complete(line, len(line), "question")
    assert offers in asked["items"] and offers in asked["help_text"] and "Possible completions" not in asked["help_text"]
    assert s.complete("zzz", 3, "question")["help_text"].strip()      # never silence
    assert s.complete("", 0, "question")["items"]
    assert before == (s.mode, s.prompt, s.runcfg.text() if s.runcfg else None)
