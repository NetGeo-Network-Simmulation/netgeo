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
_IOS = [
    ("network 10.255.255.1/32 area 0", 1, "IOS wants network <ip> <wildcard> area"),
    ("ip route 192.168.100.0/24 10.0.20.2", 2, "IOS wants <ip> <netmask>"),
    ("vrf definition CUST-A", 3, "no address-family ipv4, no vrf forwarding on interface"),
]
_XR_NX = [*_IOS, ("router ospf 1", 4, "IOS template reused; XR/NX-OS use their own model")]
KNOWN_WRONG: dict[str, list[tuple[str, int, str]]] = {
    "ios": _IOS,
    "iosxr": _XR_NX,
    "nxos": _XR_NX,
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
    assert {configgen._TEMPLATE_MAP[k] for k in configgen.targets()} == on_disk  # 10 templates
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
