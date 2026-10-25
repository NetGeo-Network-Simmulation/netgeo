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
from app.services.ifnames import native_name, pack_port_names

_GOLDEN = Path(__file__).parent / "golden"
_EXAMPLES = configgen._CONFIGGEN_DIR / "forgeos" / "examples"

# vendor -> (example intent, golden case name). EVPN-VXLAN is only rendered by EOS.
_PE = ("pe-router-bgp-ospf", "pe1")
CASES = {
    "ios": _PE, "iosxr": _PE, "nxos": _PE, "junos": _PE, "routeros": _PE, "vyos": _PE,
    "frr": _PE, "bird": _PE, "sros": _PE, "srl": _PE, "vrp": _PE, "zxr-os": _PE, "forgeos": _PE,
    "eos": ("leaf-evpn-vxlan", "leaf1"),
}

# xfail-known: text in the frozen goldens that is WRONG for the real device.
# vendor -> [(exact substring of the golden, item, why)]. `item` is the number in
# research/nos-vendor-fidelity-plan-2026-10-10.md §1.5; 0 = new finding NOT in the
# audit (item 0, glued lines, is fixed: test_one_statement_per_line guards it).
# Not asserted as correct: test_known_wrong_lines_still_frozen only checks the text
# is still present, so fixing it forces removing the entry (next to the golden diff).
KNOWN_WRONG: dict[str, list[tuple[str, int, str]]] = {}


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
    assert {configgen._TEMPLATE_MAP[k] for k in configgen.targets()} == on_disk  # 14 templates
    for key, t in configgen.targets().items():
        assert t["oracle"] in {"batfish", "vtysh", "birdp", "yang", "none"}, key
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
            "\n".join(t["doc_urls"] or ["TODO: no primary doc URL cited in config-gen/targets.yaml"]) + "\n",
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
    "srl": re.compile(r"(?:^|\s)set /\s"),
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
        # the VIP must sit inside the interface's own subnet (a /30 has no room): a dedicated /24 LAN port
        "fhrp": {"interface": "GigabitEthernet0/2", "group": 1, "vip": "10.0.60.254"},
    }
    node.interfaces.append(Interface(id="if-lan", node_id=node.id, name="GigabitEthernet0/2", type="eth", ip=["10.0.60.1/24"], mtu=1500))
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
    assert "interface GigabitEthernet0/0/1\n vrf forwarding CUST-A\n no ip address" in out


def test_iosxr_rich_intent():
    out = configgen.render(_rich_cisco_node("iosxr"), "iosxr")
    for line in (
        "router ospf 1\n router-id 10.255.255.1\n area 0\n  interface Loopback0\n  !\n  interface GigabitEthernet0/0/0/0",
        "  network 172.16.4.0/24",
        "router static\n address-family ipv4 unicast\n  192.168.100.0/24 10.0.20.2",
        "vrf CUST-A\n address-family ipv4 unicast\n  import route-target\n   65000:100",
        " vrf CUST-A\n  rd 65000:100",
        "interface GigabitEthernet0/0/0/1\n vrf CUST-A\n",
        "  remote-as 65001\n  address-family ipv4 unicast\n   route-policy PASS in",
        "route-policy PASS\n  pass\nend-policy",
        " is-type level-2-only",
        "router hsrp\n interface GigabitEthernet0/0/0/2\n  address-family ipv4\n   hsrp 1\n    address 10.0.60.254",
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
        "interface Ethernet1/2\n  no switchport\n  vrf member CUST-A\n",
        "interface Ethernet1/1\n  ip router isis 1",
        "  hsrp 1\n    ip 10.0.60.254",
    ):
        assert line in out
    assert "bgp router-id" not in out  # NX-OS: `router-id`
    # IS-IS p2p on NX-OS is `medium p2p` (Unicast Routing guide, "Configure IS-IS on an Interface")
    assert "interface Ethernet1/1\n  ip router isis 1\n  isis metric 10\n  medium p2p" in out
    assert "isis network point-to-point" not in out


def test_fhrp_on_a_vlan_interface_is_skipped_where_the_dialect_has_none():
    leaf = _node("leaf-evpn-vxlan", "x")  # fhrp on SVI `Vlan10`, which is not one of the node's interfaces
    junos = configgen.render(leaf, "junos")
    assert "0.0.0.0/24" not in junos and "# vrrp-group 10 skipped" in junos  # no invented address
    xr = configgen.render(leaf, "iosxr")
    assert "! hsrp 10 skipped" in xr and "router hsrp" not in xr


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
        "/ip vrf add name=CUST-A interfaces=ether2",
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
        'remote.as=65000 local.role=ibgp local.address=10.255.255.1 output.network=bgp-networks comment="iBGP to PE2 (RR or full-mesh)"'),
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
        "interface GigabitEthernet0/0/1\n ip binding vpn-instance CUST-A\n undo shutdown",
        "ip route-static 192.168.100.0 255.255.255.0 10.0.20.2",
        "ip route-static vpn-instance CUST-A 172.20.0.0 255.255.0.0 10.0.20.2",
    ):
        assert line in out, line
    assert out.index("ip vpn-instance CUST-A") < out.index("interface LoopBack0")  # instance before binding
    assert not re.search(r"^\s*network \d+\.\d+\.\d+\.\d+/\d+|^ip route-static \S+/\d+", out, re.MULTILINE)


# --- Junos 26.2, Arista EOS 4.36, SR OS 26.7 MD-CLI, VyOS 1.5, BIRD 3.3, FRR 10.7 (Slice 1.4) ---
def test_junos_rich_intent():
    out = configgen.render(_rich_node("junos"), "junos")
    for line in (
        "set interfaces lo0 unit 0 family inet address 10.255.255.1/32",
        "set routing-options router-id 10.255.255.1",
        "set routing-options autonomous-system 65000",
        "set protocols ospf area 0.0.0.0 interface lo0.0 passive",
        "set protocols ospf area 0.0.0.0 interface ge-0/0/0.0",
        "set protocols bgp group IBGP type internal",
        "set protocols bgp group IBGP local-address 10.255.255.1",
        "set protocols bgp group IBGP neighbor 10.255.255.2",
        "set protocols bgp group EBGP-65001 type external",
        "set protocols bgp group EBGP-65001 peer-as 65001",
        "set protocols bgp group EBGP-65001 neighbor 10.0.12.2",
        "set protocols bgp group IBGP export NETGEO-NETWORKS",
        "set policy-options policy-statement NETGEO-NETWORKS term 1 from route-filter 172.16.4.0/24 exact",
        "set routing-instances CUST-A instance-type vrf",
        "set routing-instances CUST-A route-distinguisher 65000:100",
        "set routing-instances CUST-A interface ge-0/0/1.0",
        "set routing-instances CUST-A vrf-target target:65000:100",
        "set routing-instances CUST-A routing-options static route 172.20.0.0/16 next-hop 10.0.20.2",
        "set routing-options static route 192.168.100.0/24 next-hop 10.0.20.2",
        "set interfaces ge-0/0/2 unit 0 family inet address 10.0.60.1/24 vrrp-group 1 virtual-address 10.0.60.254",
    ):
        assert line in out.splitlines(), line
    for gone in ("vrf-import 65000", "vrf-export 65000", "protocols ospf router-id", "bgp group ext ", "interface all", "0.0.0.0/24"):
        assert gone not in out, gone
    sets = [ln for ln in out.splitlines() if ln.startswith("set ")]
    assert len(sets) == len(set(sets))  # the old template repeated `area 0 interface all`
    assert "set interfaces lo0 mtu" not in out


def test_junos_route_targets_one_or_many():
    def render_vrf(**vrf) -> str:
        n = _rich_node("junos")
        n.intent = {**n.intent, "vrfs": [{**n.intent["vrfs"][0], **vrf}]}
        return configgen.render(n, "junos")

    split = render_vrf(**{"import": ["65000:1"], "export": ["65000:2"]})
    assert "vrf-target import target:65000:1" in split and "vrf-target export target:65000:2" in split
    assert "vrf-target target:" not in split
    many = render_vrf(**{"import": ["65000:1", "65000:3"], "export": ["65000:2", "65000:4"]})
    for line in (
        "set policy-options community CUST-A-IMP2 members target:65000:3",
        "set policy-options policy-statement CUST-A-IMPORT term 2 from community CUST-A-IMP2",
        "set policy-options policy-statement CUST-A-IMPORT term reject-rest then reject",
        "set routing-instances CUST-A vrf-import CUST-A-IMPORT",
        "set policy-options policy-statement CUST-A-EXPORT term 1 then community add CUST-A-EXP2",
        "set routing-instances CUST-A vrf-export CUST-A-EXPORT",
    ):
        assert line in many.splitlines(), line
    assert "vrf-target" not in many


def test_eos_rich_intent():
    out = configgen.render(_rich_node("eos"), "eos")
    lines = out.splitlines()
    for line in (
        "ip routing",
        "vrf instance CUST-A",
        "ip routing vrf CUST-A",
        "   network 10.255.255.1/32 area 0",
        "   network 10.0.30.4/30 area 10",  # host bits cleared
        "   network 172.16.4.9/24",
        "   neighbor 10.0.12.2 remote-as 65001",
        "   vrf CUST-A",
        "      rd 65000:100",
        "ip route 192.168.100.0/24 10.0.20.2",
        "ip route vrf CUST-A 172.20.0.0/16 10.0.20.2",
    ):
        assert line in lines, line
    assert lines.index("ip routing") < lines.index("vrf instance CUST-A") < lines.index("ip routing vrf CUST-A")
    assert "vrf definition" not in out


def test_eos_vrf_interface_and_loopback_rules():
    n = _rich_node("eos")
    n.interfaces[2].name = "Ethernet3"
    n.interfaces[2].ip = ["10.0.50.1/30"]
    n.intent = {**n.intent, "vrfs": [{**n.intent["vrfs"][0], "interfaces": ["Ethernet3"]}]}
    out = configgen.render(n, "eos")
    assert "interface Ethernet3\n   no switchport\n   vrf CUST-A\n   ip address 10.0.50.1/30\n" in out  # vrf before address
    lo = configgen.render(_node("leaf-evpn-vxlan", "leaf1"), "eos").split("interface Ethernet1")[0]
    assert "no switchport" not in lo and "mtu" not in lo  # loopbacks take neither


def test_sros_rich_intent():
    out = configgen.render(_rich_node("sros"), "sros")
    lines = out.splitlines()
    for line in (
        '/configure router "Base" router-id 10.255.255.1',
        '/configure router "Base" interface "system" ipv4 primary address 10.255.255.1 prefix-length 32',
        '/configure router "Base" interface "1/1/1" ipv4 primary address 10.0.12.1 prefix-length 30',
        '/configure router "Base" interface "1/1/1" port 1/1/1',
        '/configure router "Base" ospf 0 admin-state enable',
        '/configure router "Base" ospf 0 area 0.0.0.0 interface "system"',
        '/configure router "Base" autonomous-system 65000',
        '/configure router "Base" bgp group "IBGP" peer-as 65000',
        '/configure router "Base" bgp group "IBGP" local-address "10.255.255.1"',
        '/configure router "Base" bgp neighbor "10.255.255.2" group "IBGP"',
        '/configure router "Base" bgp group "EBGP-65001" peer-as 65001',
        '/configure router "Base" bgp group "EBGP-65001" ebgp-default-reject-policy import false',
        '/configure router "Base" static-routes route 192.168.100.0/24 route-type unicast next-hop "10.0.20.2" admin-state enable',
        '/configure router "Base" isis 0 area-address [49.0001]',
        '/configure router "Base" isis 0 system-id 0100.0000.0001',
        '/configure service vprn "CUST-A" service-id 101',
        '/configure service vprn "CUST-A" bgp-ipvpn mpls route-distinguisher "65000:100"',
        '/configure service vprn "CUST-A" bgp-ipvpn mpls vrf-target community "target:65000:100"',
        '/configure service vprn "CUST-A" static-routes route 172.20.0.0/16 route-type unicast next-hop "10.0.20.2" admin-state enable',
    ):
        assert line in lines, line
    assert not re.search(r'^/configure router (?!"Base")', out, re.MULTILINE)  # MD-CLI needs router "Base"
    for gone in ("no shutdown", "vrf-import policy", "vprn CUST-A", "ospf 0 router-id"):
        assert gone not in out, gone
    assert "# no port binding" not in out  # the port id now comes from the naming map


_SRL_VPN = (
    "set / network-instance default protocols bgp afi-safi l3vpn-ipv4-unicast admin-state enable",
    "set / network-instance CUST-A protocols bgp-ipvpn bgp-instance 1 admin-state enable",
    "set / network-instance CUST-A protocols bgp-vpn bgp-instance 1 route-distinguisher rd 65000:100",
    "set / network-instance CUST-A protocols bgp-vpn bgp-instance 1 route-target import-rt target:65000:100",
    "set / network-instance CUST-A protocols bgp-vpn bgp-instance 1 route-target export-rt target:65000:100",
)


_SRL_L3VPN_HEADER = "# L3VPN lines: schema-checked against SR Linux YANG, not live-verified"


def _srl_pe(nos_type: str | None) -> Node:
    node = _node(*_PE)
    node.nos, node.nos_type = "srl", nos_type
    return node


def test_srl_l3vpn_lines_follow_the_chassis():
    default = configgen.render(_srl_pe(None), "srl").splitlines()  # the image default, 7220 IXR-D3L, has no ipvpn
    assert not [ln for ln in default if any(k in ln for k in ("l3vpn-ipv4-unicast", "bgp-ipvpn", "bgp-vpn")) and ln[0] != "#"]
    assert sum(ln.startswith("# L3VPN (") and "ixr-d3l" in ln for ln in default) == 1
    assert default.count(_SRL_L3VPN_HEADER) == 1  # export still works, with the honesty header
    assert "set / network-instance CUST-A type ip-vrf" in default  # the VRF itself stays
    for t in ("ixr-6", "ixr-6e", "ixr-6e-gen3-qsfpdd"):
        out = configgen.render(_srl_pe(t), "srl").splitlines()
        assert all(v in out for v in _SRL_VPN), t
        assert not any(ln.startswith("# L3VPN (") for ln in out), t  # no "omitted" note on an IP-VPN chassis
        assert out.count(_SRL_L3VPN_HEADER) == 1, t
    golden = _GOLDEN / "srl" / "pe1-ixr-6e.cfg"  # the PE golden with its VPN lines, on an IP-VPN chassis
    out = configgen.render(_srl_pe("ixr-6e"), "srl")
    if os.environ.get("NETGEO_UPDATE_GOLDEN"):
        golden.write_text(out, encoding="utf-8", newline="\n")
    assert out == golden.read_text(encoding="utf-8")


def test_srl_unknown_chassis_is_a_config_error():
    with pytest.raises(configgen.ConfigGenError, match="unknown SR Linux type"):
        configgen.render(_srl_pe("ixr-nope"), "srl")


def test_srl_rich_intent():
    node = _rich_node("srl")
    node.nos_type = "ixr-6e"  # the chassis with the ipvpn feature, so the VPN lines are part of the output
    out = configgen.render(node, "srl")
    lines = out.splitlines()
    for line in (
        "set / system name host-name PE1",
        "set / interface system0 subinterface 0 ipv4 address 10.255.255.1/32",
        "set / network-instance default interface system0.0",
        "set / interface ethernet-1/1 admin-state enable",
        "set / interface ethernet-1/1 subinterface 0 ipv4 admin-state enable",  # defaults to disable
        "set / interface ethernet-1/1 subinterface 0 ipv4 address 10.0.12.1/30",
        "set / interface ethernet-1/1 subinterface 0 ip-mtu 1500",
        "set / network-instance default interface ethernet-1/1.0",
        "set / network-instance default protocols ospf instance NETGEO admin-state enable",
        "set / network-instance default protocols ospf instance NETGEO version ospf-v2",
        "set / network-instance default protocols ospf instance NETGEO router-id 10.255.255.1",
        "set / network-instance default protocols ospf instance NETGEO area 0.0.0.0 interface system0.0 passive true",
        "set / network-instance default protocols ospf instance NETGEO area 0.0.0.0 interface ethernet-1/1.0 admin-state enable",
        "set / network-instance default protocols bgp autonomous-system 65000",
        "set / network-instance default protocols bgp afi-safi ipv4-unicast admin-state enable",  # defaults to disable
        "set / network-instance default protocols bgp group IBGP peer-as 65000",
        "set / network-instance default protocols bgp group IBGP import-policy [ NETGEO-ACCEPT-ALL ]",
        "set / network-instance default protocols bgp group IBGP export-policy [ NETGEO-ACCEPT-ALL ]",
        "set / network-instance default protocols bgp group IBGP transport local-address 10.255.255.1",
        "set / network-instance default protocols bgp neighbor 10.255.255.2 peer-group IBGP",
        "set / network-instance default protocols bgp group EBGP-65001 peer-as 65001",
        "set / network-instance default protocols bgp group EBGP-65001 export-policy [ NETGEO-ACCEPT-ALL ]",
        "set / network-instance default protocols bgp neighbor 10.0.12.2 peer-group EBGP-65001",
        "set / routing-policy policy NETGEO-ACCEPT-ALL default-action policy-result accept",
        "set / network-instance default static-routes route 192.168.100.0/24 next-hop-group NH-10-0-20-2",
        "set / network-instance default next-hop-groups group NH-10-0-20-2 nexthop 1 ip-address 10.0.20.2",
        "set / network-instance CUST-A type ip-vrf",
        "set / network-instance CUST-A interface ethernet-1/2.0",
        "set / network-instance CUST-A protocols bgp-vpn bgp-instance 1 route-distinguisher rd 65000:100",
        "set / network-instance CUST-A protocols bgp-vpn bgp-instance 1 route-target export-rt target:65000:100",
        "set / network-instance CUST-A static-routes route 172.20.0.0/16 next-hop-group NH-10-0-20-2",
    ):
        assert line in lines, line
    # SR Linux is not SR OS, IOS or Junos: none of their syntax may leak in
    for gone in ("/configure", "router ospf", "ip address", "interface Loopback", "interface GigabitEthernet",
                 "system-as", "set protocols", "set interfaces", "network 10.", " mask ", "0.0.0.0/24"):
        assert gone not in out, gone
    assert "ethernet-1/2 subinterface 0 ipv4" not in out  # the VRF port has no address
    assert not any(ln.startswith("set / interface system0 admin-state") for ln in lines)  # system0 cannot be disabled


def test_srl_native_interface_names():
    assert native_name("Loopback0", "srl") == "system0" and native_name("Loopback3", "srl") == "lo3"
    assert native_name("GigabitEthernet0/2", "srl") == "ethernet-1/3"
    assert native_name("Ethernet10", "srl", 100000) == "ethernet-1/10"
    assert native_name("ethernet-1/7", "srl") == "ethernet-1/7"  # already native
    assert native_name("ethernet-1/3", "ios") == "GigabitEthernet0/0/2"  # and readable from the other side


def test_vyos_rich_intent():
    out = configgen.render(_rich_node("vyos"), "vyos")
    lines = out.splitlines()
    for line in (
        "set interfaces loopback lo address '10.255.255.1/32'",
        "set protocols bgp system-as '65000'",
        "set protocols bgp neighbor 10.255.255.2 address-family ipv4-unicast",
        "set protocols bgp neighbor 10.255.255.2 description 'iBGP to PE2 (RR or full-mesh)'",
        "set protocols bgp address-family ipv4-unicast network '172.16.4.0/24'",
        "set protocols ospf area '10' network '10.0.30.4/30'",
        "set vrf name CUST-A table 101",
        "set vrf name CUST-A protocols bgp address-family ipv4-unicast rd vpn export '65000:100'",
        "set vrf name CUST-A protocols bgp address-family ipv4-unicast route-target vpn import '65000:100'",
        "set vrf name CUST-A protocols bgp address-family ipv4-unicast route-target vpn export '65000:100'",
        "set vrf name CUST-A protocols bgp address-family ipv4-unicast import vpn",
        "set vrf name CUST-A protocols bgp address-family ipv4-unicast export vpn",
        "set vrf name CUST-A protocols static route 172.20.0.0/16 next-hop '10.0.20.2'",
        "set interfaces ethernet eth1 vrf 'CUST-A'",
        "set protocols static route 192.168.100.0/24 next-hop '10.0.20.2'",
    ):
        assert line in lines, line
    assert "ethernet Loopback" not in out
    assert not re.search(r"set protocols bgp \d", out)  # pre-1.4 `bgp <asn>`
    assert "protocols bgp route-distinguisher" not in out and "route-target import" not in out


def test_bird_rich_intent():
    out = configgen.render(_rich_node("bird"), "bird")
    for line in (
        "router id 10.255.255.1;",
        "protocol device { }",
        "protocol direct {\n  ipv4;\n}",
        "protocol kernel {\n  ipv4 { import none; export all; };\n}",
        "protocol static {\n  ipv4;\n  route 192.168.100.0/24 via 10.0.20.2;\n}",
        "protocol ospf v2 netgeo {",
        "  area 0.0.0.0 {",
        '    interface "*" 10.255.255.1/32 { stub yes; };',
        '    interface "*" 10.0.12.0/30 { type broadcast; };',
        '  area 0.0.0.10 {\n    interface "*" 10.0.30.4/30 { type broadcast; };',  # host bits cleared
        '  area 0.0.0.7 {\n    interface "*" 10.0.40.0/30 { type broadcast; };',
        "protocol bgp peer_10_255_255_2 {",
        "  local 10.255.255.1 as 65000;",  # iBGP: loopback as source
        "  neighbor 10.255.255.2 as 65000;",
        "  local as 65000;\n  neighbor 10.0.12.2 as 65001;\n  ipv4 { import all; export all; };",  # eBGP
    ):
        assert line in out, line
    assert 'interface "eth*"' not in out and "172.20.0.0" not in out  # VRF routes are not rendered
    assert out.count("{") == out.count("}")


def test_frr_vrf_and_ebgp_syntax():
    out = configgen.render(_rich_node("frr"), "frr")
    for line in (
        "router bgp 65000 vrf CUST-A",
        "  label vpn export auto",
        "  rd vpn export 65000:100",
        "  rt vpn import 65000:100",
        "  rt vpn export 65000:100",
        "  import vpn",
        "  export vpn",
        " no bgp ebgp-requires-policy",
        " network 10.0.30.4/30 area 10",
        "ip route 172.20.0.0/16 10.0.20.2 vrf CUST-A",
    ):
        assert line in out.splitlines(), line
    assert "route-target" not in out
    assert "ebgp-requires-policy" not in configgen.render(_node(*_PE), "frr")  # iBGP only


# --- Interface naming (Slice 1.6): intent carries Cisco names, the target NOS gets native ones ---
@pytest.mark.parametrize(("name", "nos", "speed", "want"), [
    # ports: GigabitEthernet0/1 is ordinal 1; 1-based dialects add one
    ("GigabitEthernet0/1", "ios", 1000, "GigabitEthernet0/0/1"),  # 2-component is classic IOS, not XE
    ("GigabitEthernet0/0/1", "ios", 1000, "GigabitEthernet0/0/1"),  # already native: untouched
    ("GigabitEthernet0/1", "iosxr", 1000, "GigabitEthernet0/0/0/1"),
    ("GigabitEthernet0/1", "nxos", 1000, "Ethernet1/2"),
    ("GigabitEthernet0/1", "junos", 1000, "ge-0/0/1"),
    ("GigabitEthernet0/1", "eos", 1000, "Ethernet2"),
    ("GigabitEthernet0/1", "routeros", 1000, "ether2"),
    ("GigabitEthernet0/1", "vrp", 1000, "GigabitEthernet0/0/1"),
    ("GigabitEthernet0/1", "sros", 1000, "1/1/2"),
    ("GigabitEthernet0/1", "vyos", 1000, "eth1"),
    ("GigabitEthernet0/1", "frr", 1000, "eth1"),
    ("GigabitEthernet0/1", "bird", 1000, "eth1"),
    ("GigabitEthernet0/1", "forgeos", 1000, "GigabitEthernet0/1"),  # intent echo keeps names
    # speed tiers
    ("eth0", "ios", 10000, "TenGigabitEthernet0/0/0"),
    ("eth0", "ios", 25000, "TwentyFiveGigE0/0/0"),
    ("eth0", "ios", 100000, "HundredGigE0/0/0"),
    ("eth3", "iosxr", 10000, "TenGigE0/0/0/3"),
    ("eth3", "junos", 10000, "xe-0/0/3"),
    ("eth3", "junos", 100000, "et-0/0/3"),
    ("eth3", "vrp", 10000, "10GE0/0/3"),
    # ZXROS 4-field names, ports 1-based (ntc-templates zte_zxros fixtures)
    ("GigabitEthernet0/1", "zxr-os", 1000, "gei-1/1/0/2"),
    ("eth0", "zxr-os", 10000, "xgei-1/1/0/1"),
    ("eth10", "zxr-os", 25000, "xxvgei-1/1/0/11"),
    ("eth32", "zxr-os", 100000, "cgei-1/1/0/33"),
    ("xgei-1/1/0/5", "zxr-os", 10000, "xgei-1/1/0/5"),  # already native
    ("xgei-1/1/0/5", "junos", 1000, "ge-0/0/4"),        # read back to ordinal 4 (1-based)
    ("eth0", "sros", 100000, "1/1/c1/1"),
    ("eth0", "sros", 10000, "1/1/1"),
    # other dialects' names read back to an ordinal
    ("ge-0/0/4", "ios", 1000, "GigabitEthernet0/0/4"),
    ("Ethernet1/5", "junos", 1000, "ge-0/0/4"),  # NX-OS is 1-based
    ("ether3", "eos", 1000, "Ethernet3"),
    ("1/1/c2/1", "vyos", 1000, "eth1"),
    ("Ethernet3", "nxos", 1000, "Ethernet1/3"),  # EOS Ethernet3 is not an NX-OS name
    # loopbacks
    ("Loopback0", "ios", 1000, "Loopback0"),
    ("Loopback0", "nxos", 1000, "loopback0"),
    ("Loopback0", "junos", 1000, "lo0"),
    ("Loopback2", "junos", 1000, "lo0.2"),
    ("Loopback0", "vrp", 1000, "LoopBack0"),
    ("Loopback0", "zxr-os", 1000, "Loopback0"),  # ZXROS loopback name is unsourced: verbatim
    ("Loopback0", "routeros", 1000, "lobridge"),
    ("Loopback0", "sros", 1000, "system"),
    ("Loopback2", "sros", 1000, "lo2"),
    ("Loopback0", "vyos", 1000, "lo"),
    ("Loopback2", "vyos", 1000, "dum2"),
    ("Loopback0", "frr", 1000, "lo"),
    ("lo0", "ios", 1000, "Loopback0"),
    # not a physical port: passes through
    ("Vlan10", "junos", 1000, "Vlan10"),
    ("mgmt0", "vyos", 1000, "mgmt0"),
])
def test_native_name_table(name, nos, speed, want):
    assert native_name(name, nos, speed) == want


def test_native_names_are_idempotent():
    for nos in ("ios", "iosxr", "nxos", "junos", "eos", "routeros", "vrp", "zxr-os", "sros", "vyos", "frr", "bird"):
        for src in ("GigabitEthernet0/0", "eth5", "Loopback0", "Loopback3"):
            once = native_name(src, nos, 10000)
            assert native_name(once, nos, 10000) == once, (nos, src, once)


@pytest.mark.parametrize("vendor", ["junos", "vyos", "sros", "routeros", "eos", "frr", "bird"])
def test_no_cisco_names_leak_into_other_vendors(vendor: str):
    example, case = CASES[vendor]
    for node in (_node(example, case), _rich_node(vendor)):
        out = configgen.render(node, vendor)
        assert "GigabitEthernet" not in out, vendor
        assert vendor == "eos" or "Loopback" not in out, vendor  # EOS spells it Loopback0 too


@pytest.mark.parametrize("vendor", ["iosxr", "vrp", "nxos"])
def test_cisco_style_names_are_rebuilt_for_the_family(vendor: str):
    out = configgen.render(_rich_node(vendor), vendor)
    assert not re.search(r"GigabitEthernet0/[01]$", out, re.MULTILINE), vendor  # not the 2-component form
    assert "interface Loopback0" not in out or vendor == "iosxr"


def test_sros_binds_a_real_port_for_every_physical_interface():
    out = configgen.render(_rich_node("sros"), "sros")
    assert '/configure router "Base" interface "1/1/1" port 1/1/1' in out
    assert '/configure router "Base" interface "1/1/2" port 1/1/2' not in out  # 1/1/2 is a VPRN member (Slice 1.7)
    assert '/configure router "Base" interface "1/1/2" port 1/1/2' in configgen.render(_node(*_PE), "sros")
    assert "port <port-id>" not in out and 'interface "system" port' not in out


def test_routeros_loopback_is_an_empty_bridge_created_before_its_address():
    lines = configgen.render(_node(*_PE), "routeros").splitlines()
    assert lines.index("/interface bridge add name=lobridge comment=loopback") < lines.index(
        "/ip address add address=10.255.255.1/32 interface=lobridge")


def test_intent_references_follow_the_rename():
    assert "set protocols isis interface ge-0/0/0.0 level 2 metric 10" in configgen.render(
        _rich_node("junos"), "junos").splitlines()
    n = _rich_node("vyos")
    lines = configgen.render(n, "vyos").splitlines()
    assert "set protocols isis interface eth0" in lines
    assert "set high-availability vrrp group VRRP-1 interface 'eth2'" in lines
    assert n.intent["fhrp"]["interface"] == "GigabitEthernet0/2"  # the node's intent is not mutated


def test_pack_port_names_use_pack_numbering():
    asr = [{"pattern": "TenGigE0/0/0/{n}", "count": 2, "speed_mbps": 10000},
           {"pattern": "HundredGigE0/1/0/{n}", "count": 2, "speed_mbps": 100000}]
    assert pack_port_names(asr, "iosxr") == [
        ("TenGigE0/0/0/0", 10000), ("TenGigE0/0/0/1", 10000),
        ("HundredGigE0/1/0/0", 100000), ("HundredGigE0/1/0/1", 100000)]
    ros = [{"pattern": "ether{n}", "count": 2, "speed_mbps": 1000}, {"pattern": "console0", "count": 1}]
    assert pack_port_names(ros, "routeros") == [("ether1", 1000), ("ether2", 1000)]  # base 1, console skipped
    assert pack_port_names(asr, "junos") == []  # not native for that NOS


def test_pack_port_naming_beats_the_template(monkeypatch):
    ports = pack_port_names([{"pattern": "TenGigE0/0/0/{n}", "count": 4, "speed_mbps": 10000}], "iosxr")
    monkeypatch.setattr(configgen, "_pack_ports", lambda dtid, vendor: ports if dtid == "routers:cisco-asr9006-core" else [])
    node = _node(*_PE)
    node.nos = "iosxr"
    assert "interface GigabitEthernet0/0/0/0" in configgen.render(node, "iosxr")  # no pack: template
    node.device_type_id = "routers:cisco-asr9006-core"
    out = configgen.render(node, "iosxr")
    assert "interface TenGigE0/0/0/0\n" in out and "interface TenGigE0/0/0/1\n" in out
    assert "GigabitEthernet0/0/0" not in out


def test_real_pack_device_supplies_ports_for_its_own_nos():
    node = _node(*_PE)
    node.device_type_id = "routers:juniper-mx204-edge"
    assert "set interfaces et-0/0/0 unit 0 family inet address 10.0.12.1/30" in configgen.render(node, "junos")
    # a NOS the device does not run falls back to the template table
    assert "set interfaces ethernet eth0 address '10.0.12.1/30'" in configgen.render(node, "vyos")


# --- Pasteability (Slice 1.7): the config must come up on a factory-default box ---
def _render_rich(vendor: str) -> str:
    return configgen.render(_rich_node(vendor), vendor)


def test_sros_ports_are_enabled_before_the_router_interface_binds_them():
    out = _render_rich("sros")
    lines = out.splitlines()
    for port in ("1/1/1", "1/1/2"):
        assert f"/configure port {port} admin-state enable" in lines
    assert lines.index("/configure port 1/1/1 admin-state enable") < lines.index(
        '/configure router "Base" interface "1/1/1" port 1/1/1')
    assert "/configure port system" not in out and "/configure port lo" not in out  # loopbacks have no port
    assert "ethernet mode" in out and "/configure port 1/1/1 ethernet mode" not in out  # network is the default


def test_sros_vprn_member_port_is_access_mode_and_its_interface_is_a_sap_in_the_vprn():
    out = _render_rich("sros")
    lines = out.splitlines()
    assert "/configure port 1/1/2 ethernet mode access" in lines
    assert '/configure service vprn "CUST-A" interface "1/1/2" sap 1/1/2' in lines
    assert '/configure service vprn "CUST-A" interface "1/1/2" admin-state enable' in lines
    assert not [ln for ln in lines if ln.startswith('/configure router "Base" interface "1/1/2"')]


def test_sros_cage_port_enables_its_connector_but_never_guesses_the_breakout():
    n = _node(*_PE)
    n.interfaces[1].speed = 100000
    out = configgen.render(n, "sros")
    assert "/configure port 1/1/c1 admin-state enable" in out and "/configure port 1/1/c1/1 admin-state enable" in out
    assert "breakout" not in out.replace("breakout is hardware-specific", "")


def test_iosxe_declares_a_vrf_before_an_interface_uses_it():
    out = _render_rich("ios")
    assert out.index("vrf definition CUST-A") < out.index(" vrf forwarding CUST-A")
    assert out.index("vrf definition CUST-A") < out.index("interface Loopback0")


def test_vrf_static_routes_stay_in_their_vrf_on_the_cisco_dialects():
    ios, xr, nx = (_render_rich(v) for v in ("ios", "iosxr", "nxos"))
    assert "ip route vrf CUST-A 172.20.0.0 255.255.0.0 10.0.20.2" in ios
    assert "ip route 172.20.0.0" not in ios and "ip route 192.168.100.0 255.255.255.0 10.0.20.2" in ios
    assert " vrf CUST-A\n  address-family ipv4 unicast\n   172.20.0.0/16 10.0.20.2" in xr.split("router static")[1]
    assert "\n  172.20.0.0/16" not in xr and "  192.168.100.0/24 10.0.20.2" in xr
    assert "vrf context CUST-A\n  rd 65000:100\n  ip route 172.20.0.0/16 10.0.20.2\n  address-family ipv4 unicast" in nx
    assert "\nip route 172.20.0.0" not in nx and "ip route 192.168.100.0/24 10.0.20.2" in nx


def test_iosxr_header_says_to_commit_and_the_paste_has_no_commit_line():
    out = configgen.render(_node(*_PE), "iosxr")
    assert "! Apply: `configure`, paste, then `commit`" in out
    assert "\ncommit\n" not in out


# vendor -> the line carrying the iBGP update source (RouterOS: local.address on the connection)
_UPDATE_SOURCE = {
    "ios": " neighbor 10.255.255.2 update-source Loopback0",
    "iosxr": "  update-source Loopback0",
    "nxos": "    update-source loopback0",
    "eos": "   neighbor 10.255.255.2 update-source Loopback0",
    "frr": " neighbor 10.255.255.2 update-source lo",
    "vrp": " peer 10.255.255.2 connect-interface LoopBack0",
    "vyos": "set protocols bgp neighbor 10.255.255.2 update-source 'lo'",
}


@pytest.mark.parametrize("vendor", sorted(_UPDATE_SOURCE))
def test_ibgp_is_sourced_from_the_router_id_loopback_and_ebgp_is_not(vendor: str):
    lines = _render_rich(vendor).splitlines()
    assert _UPDATE_SOURCE[vendor] in lines
    assert sum(("update-source" in ln or "connect-interface" in ln) for ln in lines) == 1  # not the eBGP peer


def test_routeros_ibgp_connection_sets_local_address_but_ebgp_does_not():
    conns = [ln for ln in _render_rich("routeros").splitlines() if ln.startswith("/routing bgp connection")]
    assert "local.address=10.255.255.1" in conns[0] and "local.role=ibgp" in conns[0]
    assert "local.address" not in conns[1] and "local.role=ebgp" in conns[1]


def test_no_update_source_when_no_interface_owns_the_router_id():
    n = _rich_node("ios")
    n.interfaces[0].ip = ["10.255.255.9/32"]
    assert "update-source" not in configgen.render(n, "ios")


def test_junos_mtu_is_the_media_mtu_so_ip_mtu_1500_renders_1514():
    out = configgen.render(_node(*_PE), "junos")
    assert "set interfaces ge-0/0/0 mtu 1514" in out and "set interfaces ge-0/0/1 mtu 1514" in out
    assert "mtu 1500" not in out and "lo0 mtu" not in out
    n = _node(*_PE)
    n.interfaces[1].mtu = 9000
    assert "set interfaces ge-0/0/0 mtu 9014" in configgen.render(n, "junos")
    assert any(ln.startswith("# Fresh box") for ln in out.splitlines())  # credentials are never generated
    assert "set system root-authentication" not in out


def test_junos_isis_interfaces_carry_family_iso():
    lines = _render_rich("junos").splitlines()
    assert "set interfaces ge-0/0/0 unit 0 family iso" in lines
    assert "set interfaces lo0 unit 0 family iso address 49.0001.0100.0000.0001.00" in lines
    assert "set interfaces ge-0/0/1 unit 0 family iso" not in lines  # not an IS-IS interface


def test_vrp_isis_is_enabled_per_interface_and_blank_ports_have_nothing_to_undo():
    out = _render_rich("vrp")
    assert "interface GigabitEthernet0/0/0\n ip address 10.0.12.1 255.255.255.252\n isis enable 1\n undo shutdown" in out
    assert "isis enable" not in configgen.render(_node(*_PE), "vrp")
    assert "undo ip address" not in out and "undo ip address" not in configgen.render(_node(*_PE), "vrp")


def test_vyos_isis_uses_protocols_isis_interface_not_ip_router_isis():
    lines = _render_rich("vyos").splitlines()
    for line in ("set protocols isis interface eth0", "set protocols isis level 'level-2'",
                 "set protocols isis interface eth0 network point-to-point"):
        assert line in lines, line
    out = "\n".join(lines)
    assert "ip router isis" not in out and "level-capability" not in out
