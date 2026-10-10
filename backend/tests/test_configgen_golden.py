"""Golden config harness (NOS vendor-fidelity Slice 1.1).

Each vendor renders one ForgeOS example intent (``config-gen/forgeos/examples``)
and is compared EXACTLY to ``tests/golden/<vendor>/<case>.cfg``. Goldens freeze
the CURRENT output, known-wrong syntax included, so a later fix slice shows up
as a golden diff. ``<case>.cfg.src`` names the primary vendor doc for the dialect.

Regenerate after an intended change:  NETGEO_UPDATE_GOLDEN=1 pytest tests/test_configgen_golden.py
Then review the git diff of the goldens like any other code change.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
import yaml

from app.models import Interface, Node
from app.services import configgen

_GOLDEN = Path(__file__).parent / "golden"
_EXAMPLES = configgen._CONFIGGEN_DIR / "forgeos" / "examples"

# vendor -> (example intent, golden case name). EVPN-VXLAN is only rendered by EOS.
_PE = ("pe-router-bgp-ospf", "pe1")
CASES = {
    "ios": _PE, "iosxr": _PE, "nxos": _PE, "junos": _PE, "routeros": _PE, "vyos": _PE,
    "frr": _PE, "bird": _PE, "sros": _PE, "vrp": _PE, "forgeos": _PE,
    "eos": ("leaf-evpn-vxlan", "leaf1"),
}

# xfail-known: text in the frozen goldens that is WRONG for the real device.
# vendor -> [(exact substring of the golden, item, why)]. `item` is the number in
# research/nos-vendor-fidelity-plan-2026-10-10.md §1.5; 0 = new finding NOT in the
# audit (item 0, glued lines, is fixed: test_one_statement_per_line guards it).
# Not asserted as correct: test_known_wrong_lines_still_frozen only checks the text
# is still present, so fixing it forces removing the entry (next to the golden diff).
KNOWN_WRONG: dict[str, list[tuple[str, int, str]]] = {
    "junos": [
        ("vrf-import 65000:100", 5, "vrf-import takes a policy name, not an RT"),
        ("set protocols bgp group ext neighbor 10.255.255.2 peer-as 65000", 6, "group lacks type external/export policy"),
    ],
    "routeros": [
        ("/routing ospf network add network=10.255.255.1/32", 8, "menu absent in v7"),
        ("/routing bgp connection\nadd name=peer-1", 9, "v7 needs instance + local.role"),
        ('/ip vrf add name=CUST-A interfaces="" route-distinguisher=65000:100', 10, "v7 RD/RT live in /routing/bgp/vpn"),
    ],
    "bird": [('interface "eth*"', 18, "all links in the first area; BGP not rendered")],
    "sros": [
        ('/configure router interface "Loopback0"', 12, 'MD-CLI wants router "Base" interface'),
    ],
    "vrp": [
        ("area 0\n  network 10.255.255.1/32", 13, "OSPF network wants wildcard"),
        ("ip route-static 192.168.100.0/24 10.0.20.2", 13, "route-static wants mask"),
    ],
}


def _node(example: str, case: str) -> Node:
    doc = yaml.safe_load((_EXAMPLES / f"{example}.yaml").read_text(encoding="utf-8"))
    n = doc["node"]
    return Node(
        id=f"node-{case}",
        project_id="proj-golden",
        name=n["name"],
        kind=n["kind"],
        nos=n["nos"],
        interfaces=[
            Interface(id=f"if-{i}", node_id=f"node-{case}", **ifc)
            for i, ifc in enumerate(doc["interfaces"])
        ],
        intent=doc["intent"],
    )


def test_every_template_and_nos_has_a_target_row():
    assert set(configgen.targets()) == set(configgen._TEMPLATE_MAP) == set(CASES)
    on_disk = {p.name for p in configgen._TEMPLATE_DIR.glob("*.j2")}
    assert {configgen._TEMPLATE_MAP[k] for k in configgen.targets()} == on_disk  # 12 templates
    for key, t in configgen.targets().items():
        assert t["oracle"] in {"batfish", "vtysh", "birdp", "none"}, key
        assert t["comment"] in {"!", "#"}, key
        assert isinstance(t["doc_urls"], list), key


@pytest.mark.parametrize("vendor", sorted(CASES))
def test_golden(vendor: str):
    example, case = CASES[vendor]
    out = configgen.render(_node(example, case), vendor)
    t = configgen.targets()[vendor]
    assert out.startswith(f"{t['comment']} target: {t['vendor']} {t['version']}\n")
    golden = _GOLDEN / vendor / f"{case}.cfg"
    src = golden.with_name(golden.name + ".src")
    if os.environ.get("NETGEO_UPDATE_GOLDEN"):
        golden.parent.mkdir(parents=True, exist_ok=True)
        golden.write_text(out, encoding="utf-8", newline="\n")
        src.write_text(
            "\n".join(t["doc_urls"][:1] or ["TODO: no primary doc URL cited in config-gen/targets.yaml"]) + "\n",
            encoding="utf-8", newline="\n",
        )
    assert out == golden.read_text(encoding="utf-8"), f"{vendor}: set NETGEO_UPDATE_GOLDEN=1 to refresh"
    # provenance: the sidecar's first line is the registry's primary doc URL (or a TODO)
    first = src.read_text(encoding="utf-8").splitlines()[0]
    assert first == (t["doc_urls"] or ["TODO: no primary doc URL cited in config-gen/targets.yaml"])[0]


@pytest.mark.parametrize("vendor", sorted(CASES))
def test_render_is_deterministic(vendor: str):
    example, case = CASES[vendor]
    assert configgen.render(_node(example, case), vendor) == configgen.render(_node(example, case), vendor)


@pytest.mark.parametrize(("vendor", "line", "item", "why"), [
    (v, line, item, why) for v, rows in sorted(KNOWN_WRONG.items()) for line, item, why in rows
])
def test_known_wrong_lines_still_frozen(vendor: str, line: str, item: int, why: str):
    example, case = CASES[vendor]
    assert line in configgen.render(_node(example, case), vendor), (
        f"known-wrong text (item {item}: {why}) is gone: drop it from KNOWN_WRONG"
    )


def test_version_override_reaches_header_and_frr_template():
    node = _node(*CASES["frr"])
    out = configgen.render(node, "frr", version="10.7.1")
    lines = out.splitlines()
    assert lines[0] == "! target: FRR 10.7.1"
    assert "frr version 10.7.1" in lines
    assert "frr version 9.1" not in out


@pytest.mark.parametrize("bad", ["10.7\nhostname evil", "a b", "x" * 33, "../x"])
def test_version_is_not_injectable(bad: str):
    with pytest.raises(configgen.ConfigGenError):
        configgen.render(_node(*CASES["frr"]), "frr", version=bad)


# dialect -> regex that must match at most once per line (a second hit = two
# statements glued onto one line). Bird is brace/semicolon delimited, so it only
# gets the generic checks.
_CISCO_LIKE = re.compile(
    r"(?:^|\s)(?:interface \S|router (?:ospf|bgp|isis)|(?<!no )ip address \d|mtu \d|"
    r"no shutdown|exit-address-family|exit-vrf|address-family \w|network \d|"
    r"route-target (?:import|export)|vlan \d+|hostname |vrf definition)"
)
_ONE_PER_LINE = {
    **dict.fromkeys(("ios", "iosxr", "nxos", "eos", "frr", "vrp"), _CISCO_LIKE),
    **dict.fromkeys(("junos", "vyos"), re.compile(r"(?:^|\s)set (?:system|interfaces|protocols|routing|vrf|policy)")),
    "routeros": re.compile(r"/(?:ip|routing|interface|system)"),
    "sros": re.compile(r"/configure\s"),
}


@pytest.mark.parametrize("example", sorted(p.stem for p in _EXAMPLES.glob("*.yaml")))
@pytest.mark.parametrize("vendor", sorted(CASES))
def test_one_statement_per_line(vendor: str, example: str):
    out = configgen.render(_node(example, "x"), vendor)
    rx = _ONE_PER_LINE.get(vendor)
    for line in out.splitlines():
        if rx and not line.lstrip().startswith(("!", "#")):
            assert len(rx.findall(line)) <= 1, f"{vendor}: two statements on one line: {line!r}"
    if vendor == "forgeos":
        assert isinstance(yaml.safe_load(out), dict), "forgeos output must be valid YAML"


# --- Cisco dialects (Slice 1.3): CIDR must never reach IOS-XE network / ip route ---
_CIDR_IN_IOS = re.compile(r"^\s*(?:network|ip route) \d+\.\d+\.\d+\.\d+/\d+", re.MULTILINE)


def _rich_cisco_node(nos: str) -> Node:
    """PE1 plus the intent branches the golden example leaves empty."""
    node = _node(*_PE)
    node.nos = nos
    node.intent = {
        **node.intent,
        "bgp": {
            **node.intent["bgp"],
            "networks": ["172.16.4.9/24"],  # host bits set on purpose: must be masked
            "neighbors": [
                *node.intent["bgp"]["neighbors"],
                {"ip": "10.0.12.2", "remote_as": 65001},
            ],
        },
        "vrfs": [{**node.intent["vrfs"][0], "interfaces": ["GigabitEthernet0/1"]}],
        "isis": {"net": "49.0001.0100.0000.0001.00", "interfaces": [{"name": "GigabitEthernet0/0", "circuit_type": "p2p"}]},
        "fhrp": {"interface": "GigabitEthernet0/0", "group": 1, "vip": "10.0.12.254"},
    }
    return node


def test_cisco_filters():
    f = configgen._env().filters
    assert f["cidr_to_wildcard"]("10.0.12.0/30") == "0.0.0.3"
    assert f["cidr_to_wildcard"]("0.0.0.0/0") == "255.255.255.255"
    assert f["cidr_to_wildcard"]("32") == "0.0.0.0"
    assert f["net_addr"]("172.16.4.9/24") == "172.16.4.0"
    assert f["area_id"](0) == "0.0.0.0" and f["area_id"](10) == "0.0.0.10" and f["area_id"]("0.0.0.5") == "0.0.0.5"


@pytest.mark.parametrize("example", sorted(p.stem for p in _EXAMPLES.glob("*.yaml")))
def test_iosxe_never_emits_cidr_in_network_or_route(example: str):
    assert not _CIDR_IN_IOS.search(configgen.render(_node(example, "x"), "ios"))
    assert not _CIDR_IN_IOS.search(configgen.render(_rich_cisco_node("ios"), "ios"))


def test_iosxe_rich_intent():
    out = configgen.render(_rich_cisco_node("ios"), "ios")
    for line in (
        " network 10.0.12.0 0.0.0.3 area 0",
        "  network 172.16.4.0 mask 255.255.255.0",
        "ip route 192.168.100.0 255.255.255.0 10.0.20.2",
        " is-type level-2-only",  # IOS has no plain `level-2`
        " address-family ipv4\n  route-target import 65000:100",
    ):
        assert line in out
    assert "interface GigabitEthernet0/1\n vrf forwarding CUST-A\n no ip address" in out


def test_iosxr_rich_intent():
    out = configgen.render(_rich_cisco_node("iosxr"), "iosxr")
    for line in (
        "router ospf 1\n router-id 10.255.255.1\n area 0\n  interface Loopback0\n  !\n  interface GigabitEthernet0/0",
        "  network 172.16.4.0/24",
        "router static\n address-family ipv4 unicast\n  192.168.100.0/24 10.0.20.2",
        "vrf CUST-A\n address-family ipv4 unicast\n  import route-target\n   65000:100",
        " vrf CUST-A\n  rd 65000:100",
        "interface GigabitEthernet0/1\n vrf CUST-A\n",
        "  remote-as 65001\n  address-family ipv4 unicast\n   route-policy PASS in",
        "route-policy PASS\n  pass\nend-policy",
        " is-type level-2-only",
        "router hsrp\n interface GigabitEthernet0/0\n  address-family ipv4\n   hsrp 1\n    address 10.0.12.254",
    ):
        assert line in out
    assert "route-policy PASS" not in configgen.render(_node(*_PE), "iosxr")  # iBGP only: none needed


def test_nxos_rich_intent():
    out = configgen.render(_rich_cisco_node("nxos"), "nxos")
    for line in (
        "feature ospf\nfeature bgp\nfeature isis\nfeature hsrp\n",
        "  ip router ospf 1 area 0.0.0.0",
        "    network 172.16.4.0/24",
        "ip route 192.168.100.0/24 10.0.20.2",
        "vrf context CUST-A\n  rd 65000:100\n  address-family ipv4 unicast\n    route-target import 65000:100",
        "interface GigabitEthernet0/1\n  vrf member CUST-A\n",
        "interface GigabitEthernet0/0\n  ip router isis 1",
        "  hsrp 1\n    ip 10.0.12.254",
    ):
        assert line in out
    assert "bgp router-id" not in out  # NX-OS: `router-id`
