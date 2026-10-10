"""Golden config harness (NOS vendor-fidelity Slice 1.1).

Each vendor renders one ForgeOS example intent (``config-gen/forgeos/examples``)
and is compared EXACTLY to ``tests/golden/<vendor>/<case>.cfg``. Goldens freeze
the CURRENT output, known-wrong syntax included, so a later fix slice shows up
as a golden diff. ``<case>.cfg.src`` names the primary vendor doc for the dialect.

Regenerate after an intended change:  NETGEO_UPDATE_GOLDEN=1 pytest tests/test_configgen_golden.py
Then review the git diff of the goldens like any other code change.
"""
from __future__ import annotations

import json
import os
import re
import shlex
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
    "bird": [('interface "eth*"', 18, "all links in the first area; BGP not rendered")],
    "sros": [
        ('/configure router interface "Loopback0"', 12, 'MD-CLI wants router "Base" interface'),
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
        if key != "forgeos":  # native intent echo has no vendor release
            assert t["release_notes"].startswith("https://"), key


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


# --- RouterOS 7 + Huawei VRP (Slice 1.5) ---
def _rich_node(nos: str, **extra) -> Node:
    """Cisco rich node plus a second OSPF area, a named area, a VLAN and a VRF static route."""
    node = _rich_cisco_node(nos)
    i = node.intent
    node.intent = {
        **i,
        "ospf": {**i["ospf"], "networks": [
            *i["ospf"]["networks"],
            {"prefix": "10.0.30.5/30", "area": 10},  # host bits set on purpose
            {"prefix": "10.0.40.0/30", "area": "0.0.0.7", "area_name": "branch"},
        ]},
        "static_routes": [*i["static_routes"], {"prefix": "172.20.0.0/16", "next_hop": "10.0.20.2", "vrf": "CUST-A"}],
        "vlans": [{"id": 10, "name": "WEB"}],
        **extra,
    }
    return node


def test_routeros_rich_intent():
    out = configgen.render(_rich_node("routeros"), "routeros")  # registry default version
    for line in (
        ("/interface bridge add name=bridge vlan-filtering=yes\n"
        "/interface bridge vlan add bridge=bridge vlan-ids=10 tagged=bridge\n"
        '/interface vlan add name=vlan10 vlan-id=10 interface=bridge comment="WEB"'),
        "/ip vrf add name=CUST-A interfaces=GigabitEthernet0/1",
        # OSPF multi-area: one /area per distinct area, one interface-template per network
        ("/routing ospf instance add name=default version=2 router-id=10.255.255.1\n"
        "/routing ospf area add name=backbone area-id=0.0.0.0 instance=default\n"
        "/routing ospf area add name=area10 area-id=0.0.0.10 instance=default\n"
        "/routing ospf area add name=branch area-id=0.0.0.7 instance=default"),
        "/routing ospf interface-template add area=area10 networks=10.0.30.4/30",
        "/routing ospf interface-template add area=branch networks=10.0.40.0/30",
        # eBGP + iBGP: explicit instance (7.20+), role follows remote-as
        "/routing bgp instance add name=default as=65000 router-id=10.255.255.1",
        "/ip firewall address-list add list=bgp-networks address=172.16.4.0/24",
        ("/routing bgp connection add name=peer-1 instance=default remote.address=10.255.255.2 "
        'remote.as=65000 local.role=ibgp output.network=bgp-networks comment="iBGP to PE2 (RR or full-mesh)"'),
        ("/routing bgp connection add name=peer-2 instance=default remote.address=10.0.12.2 "
        "remote.as=65001 local.role=ebgp output.network=bgp-networks"),
        # VRF: RD/RT live in /routing bgp vpn, static route resolves inside the VRF
        ("/routing bgp vpn add name=vpn-CUST-A instance=default vrf=CUST-A route-distinguisher=65000:100 label-allocation-policy=per-vrf "
        "import.route-targets=65000:100 export.route-targets=65000:100"),
        ("/ip route add dst-address=192.168.100.0/24 gateway=10.0.20.2\n"
        "/ip route add dst-address=172.20.0.0/16 gateway=10.0.20.2@CUST-A routing-table=CUST-A"),
    ):
        assert line in out, line
    assert out.index("/routing bgp instance") < out.index("/routing bgp connection")
    assert "router-id=10.255.255.1 remote.address" not in out  # router-id lives on the instance
    for gone in ("/routing ospf network", "vrf-import-rt", "vrf-export-rt", 'interfaces=""'):
        assert gone not in out


def test_routeros_vrf_without_interfaces_is_not_emitted_half_built():
    out = configgen.render(_node(*_PE), "routeros")  # golden example: VRF carries no interfaces
    assert "# VRF CUST-A not rendered" in out
    assert "/ip vrf add" not in out and "/routing bgp vpn" not in out


_ROS_ORACLE = json.loads((configgen._CONFIGGEN_DIR / "oracles" / "routeros-7.json").read_text(encoding="utf-8"))


def _ros_lint(text: str) -> list[str]:
    """Lint-grade (NOT device acceptance): every `/menu add|set k=v` line uses a known menu and known keys."""
    bad = []
    for line in text.splitlines():
        if not line.startswith("/"):
            continue
        toks = shlex.split(line)
        verb = next((n for n, t in enumerate(toks) if t in ("add", "set")), None)
        menu = " ".join(toks[:verb]) if verb else line
        if verb is None or menu not in _ROS_ORACLE["menus"]:
            bad.append(f"unknown menu: {line}")
            continue
        known = {*_ROS_ORACLE["menus"][menu], *_ROS_ORACLE["common"]}
        bad += [f"{menu}: unknown key {t!r}" for t in toks[verb + 1:] if t.partition("=")[0] not in known or "=" not in t]
    return bad


def test_routeros_oracle_catches_a_v6_style_line():
    assert _ros_lint("/routing ospf network add network=10.0.0.0/24 area=backbone")
    assert _ros_lint("/ip vrf add name=A interfaces=ether1 route-distinguisher=1:1")
    assert not _ros_lint("/ip vrf add name=A interfaces=ether1")


@pytest.mark.parametrize("example", sorted(p.stem for p in _EXAMPLES.glob("*.yaml")))
def test_routeros_output_passes_static_oracle(example: str):
    assert _ros_lint(configgen.render(_node(example, "x"), "routeros")) == []
    assert _ros_lint(configgen.render(_rich_node("routeros"), "routeros")) == []


def test_vrp_rich_intent():
    out = configgen.render(_rich_node("vrp"), "vrp")
    for line in (
        ("ospf 1 router-id 10.255.255.1\n area 0\n  network 10.255.255.1 0.0.0.0\n  network 10.0.12.0 0.0.0.3\n"
        " area 10\n  network 10.0.30.4 0.0.0.3\n area 0.0.0.7\n  network 10.0.40.0 0.0.0.3"),
        "  network 172.16.4.0 255.255.255.0",  # under `ipv4-family unicast`
        " ipv4-family unicast\n  peer 10.255.255.2 enable",
        ("ip vpn-instance CUST-A\n ipv4-family\n  route-distinguisher 65000:100\n"
        "  vpn-target 65000:100 import-extcommunity\n  vpn-target 65000:100 export-extcommunity"),
        "interface GigabitEthernet0/1\n ip binding vpn-instance CUST-A\n undo ip address",
        "ip route-static 192.168.100.0 255.255.255.0 10.0.20.2",
        "ip route-static vpn-instance CUST-A 172.20.0.0 255.255.0.0 10.0.20.2",
    ):
        assert line in out, line
    assert out.index("ip vpn-instance CUST-A") < out.index("interface Loopback0")  # instance before binding
    assert not re.search(r"^\s*network \d+\.\d+\.\d+\.\d+/\d+|^ip route-static \S+/\d+", out, re.MULTILINE)
