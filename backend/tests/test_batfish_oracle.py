"""Batfish parse oracle: generated vendor configs must parse as the real vendor syntax.

For every target whose ``oracle`` is ``batfish`` in ``config-gen/targets.yaml``, each case
(``_cases``: the frozen golden, then the PE example, the EVPN leaf example and the "rich" intent
that exercises VRF / IS-IS / FHRP / extra OSPF areas, whenever they render differently from the
cases before) is loaded as its own one-device Batfish snapshot (hostnames collide) and checked for:
  1. parsed with the intended Batfish grammar (``FORMATS``; Batfish guesses the vendor from
     ``show running-config`` markers a paste-in config lacks, so the harness states it) and
     parse status PASSED (not PARTIALLY_UNRECOGNIZED / FAILED);
  2. no parse warnings / unrecognized lines beyond ``ALLOWED_UNRECOGNIZED``, no init error
     beyond ``ALLOWED_INIT_ERRORS``; an allowlist entry that no case of its vendor triggers
     any more FAILS (``test_allowlists_have_no_stale_entries``);
  3. interface IPs, OSPF router-id/areas and BGP peers equal to the ForgeOS intent.

Not here: ``sros``. Batfish has no Nokia SR OS parser (a SR OS file is FILE_FORMAT "UNKNOWN",
RANCID types ``sros``/``sros-md`` are on its unsupported list), so ``targets.yaml`` says
``oracle: yang`` for it (offline, ``test_sros_yang.py``); RouterOS and VRP are ``none``.

Needs Batfish (see ``batfish_support``). Locally the module SKIPs without it; CI sets
``NETGEO_BATFISH_REQUIRED=1`` so a missing oracle FAILS instead of silently testing nothing.
Do NOT hide a template error here: allowlist only valid vendor syntax that Batfish cannot parse.
"""
from __future__ import annotations

import ipaddress
import os

import pytest

from app.services import configgen
from app.services.ifnames import native_name
from tests import batfish_support as bfs
from tests.test_configgen_golden import _GOLDEN, _PE, CASES, _node, _rich_node

VENDORS = sorted(v for v, t in configgen.targets().items() if t["oracle"] == "batfish")

# vendor -> Batfish ConfigurationFormat to parse the case as (Batfish 2025.07.07).
FORMATS = {
    "eos": "ARISTA", "ios": "CISCO_IOS", "iosxr": "CISCO_IOS_XR",
    "junos": "FLAT_JUNIPER", "nxos": "CISCO_NX", "vyos": "FLAT_VYOS",
}

_NXOS_ISIS = (
    "Batfish's NX-OS grammar has no IS-IS (every `router isis` line is unrecognized). NX-OS documents it: "
    "`feature isis`, `router isis <tag>` with `net` and `is-type {level-1|level-2|level-1-2}`, interface "
    "`ip router isis <tag>`, `isis metric <n>`, `medium {broadcast|p2p}` (Cisco Nexus 9000 NX-OS Unicast Routing "
    "Configuration Guide 10.6(x), 'Configure IS-IS': cisco.com/c/en/us/td/docs/dcn/nx-os/nexus9000/106x/"
    "configuration/unicast-routing-configuration/cisco-nexus-9000-series-nx-os-unicast-routing-configuration-guide/"
    "m-n9k-configuring-is-is-101x.html)"
)
_EOS_VRRP = (
    "Batfish's Arista VRRP grammar lacks `preempt`. EOS documents `vrrp <group> preempt` "
    "(interface-vlan/ethernet/port-channel, on by default): https://www.arista.com/en/um-eos/eos-vrrp-and-varp"
)
_EOS_VPN = (
    "Batfish's Arista BGP grammar accepts only `evpn` after `route-target import|export` (warning 'Only EVPN is "
    "supported'). EOS documents `route-target import|export vpn-ipv4 <rt>` in `router bgp / vrf` for BGP/MPLS L3 VPN: "
    "https://www.arista.com/en/um-eos/eos-bgpmpls-l3-vpn"
)

# (vendor, exact config line) -> why Batfish may not recognise it although the device does.
# Only for Batfish parser gaps on syntax the vendor documents (NOT our template bugs); each
# entry needs a reason + doc and is removed when it stops appearing.
ALLOWED_UNRECOGNIZED: dict[tuple[str, str], str] = {
    ("eos", "vrrp 10 preempt"): _EOS_VRRP,
    ("eos", "vrrp 1 preempt"): _EOS_VRRP,
    ("eos", "route-target import vpn-ipv4 65000:100"): _EOS_VPN,
    ("eos", "route-target export vpn-ipv4 65000:100"): _EOS_VPN,
    ("eos", "isis enable CORE"):
        "Batfish's Arista grammar has no interface-level IS-IS `isis enable`. EOS documents "
        "`isis enable <instance>` in interface config mode: https://www.arista.com/en/um-eos/eos-is-is",
    ("nxos", "end"):
        "Batfish's NX-OS grammar does not accept `end`. NX-OS has it as a global command in every "
        "config mode (returns to EXEC): Cisco Nexus 9000 NX-OS Fundamentals Configuration Guide, "
        "'Understanding the Command-Line Interface' (cisco.com/c/en/us/td/docs/dcn/nx-os/nexus9000/103x/"
        "configuration/fundamentals/cisco-nexus-9000-nx-os-fundamentals-configuration-guide-103x/m-understanding-the-cli.html)",
    **{("nxos", line): _NXOS_ISIS for line in (
        "router isis 1", "net 49.0001.0100.0000.0001.00", "is-type level-2", "ip router isis 1",
        "isis metric 10", "medium p2p",
    )},
    ("iosxr", "rd 65000:100"):
        "Batfish's IOS-XR parser answers 'This feature is not currently supported' for the route "
        "distinguisher under `router bgp / vrf`. IOS-XR documents `rd` in BGP VRF configuration mode "
        "(Cisco ASR 9000 BGP Configuration Guide, 'Implementing BGP')",
}

# (vendor, substring of the init-issue details) -> why. Init issues of type "* error" that are
# Batfish bugs, not config mistakes.
ALLOWED_INIT_ERRORS: dict[tuple[str, str], str] = {
    ("vyos", "VyosConfiguration.toInterface"):
        "Batfish 2025.07.07's VyOS converter throws UnsupportedOperationException (ImmutableCollection."
        "addAll) for ANY interface that has an address, so the whole node is dropped. Reproduces with "
        "the two lines `set system host-name PE1` + `set interfaces ethernet eth0 address 10.0.12.1/30`.",
}

# vendor -> why the intent checks (interfaces / OSPF / BGP) cannot be answered by Batfish at all.
INTENT_UNAVAILABLE = {
    "vyos": "Batfish drops the VyOS node at conversion (see ALLOWED_INIT_ERRORS), so every question is empty",
}


def _cases(vendor: str) -> dict[str, tuple[object, str]]:
    """label -> (intent node, config text); a case that renders like an earlier one is dropped."""
    golden = (_GOLDEN / vendor / f"{CASES[vendor][1]}.cfg").read_text(encoding="utf-8")
    out = {"golden": (_node(*CASES[vendor]), golden)}
    for label, node in (("pe", _node(*_PE)), ("leaf", _node("leaf-evpn-vxlan", "x")), ("rich", _rich_node(vendor))):
        text = configgen.render(node, vendor)
        if all(text != t for _, t in out.values()):
            out[label] = (node, text)
    return out


CASEMAP = {v: _cases(v) for v in VENDORS}
ALL_CASES = [(v, c) for v in VENDORS for c in CASEMAP[v]]


@pytest.fixture(scope="session")
def bf():
    try:
        return bfs.connect()
    except bfs.BatfishUnavailable as e:
        if os.environ.get("NETGEO_BATFISH_REQUIRED"):
            pytest.fail(f"Batfish oracle required but unavailable: {e}")
        pytest.skip(f"Batfish unavailable: {e}")


@pytest.fixture(scope="session")
def analyses(bf, tmp_path_factory):
    cache: dict[tuple[str, str], bfs.Analysis] = {}
    tmp = tmp_path_factory.mktemp("batfish-cases")

    def get(vendor: str, case: str) -> bfs.Analysis:
        if (vendor, case) not in cache:
            path = tmp / f"{vendor}-{case}.cfg"
            path.write_text(CASEMAP[vendor][case][1], encoding="utf-8", newline="\n")
            cache[vendor, case] = bfs.analyze(
                bf, f"{vendor}-{case}", {f"{case}.cfg": path}, FORMATS[vendor], configgen.targets()[vendor]["comment"],
            )
        return cache[vendor, case]

    return get


def test_batfish_vendors_are_the_registry_ones():
    # keeps this file honest when targets.yaml gains/loses a batfish row
    assert VENDORS == sorted(FORMATS) == ["eos", "ios", "iosxr", "junos", "nxos", "vyos"]
    assert all(c[0] == "golden" for c in (list(CASEMAP[v]) for v in VENDORS))  # the frozen golden is always case one


def _errors(a: bfs.Analysis) -> list[dict]:
    return [i for i in a.issues if "error" in i["type"].lower()]


@pytest.mark.parametrize(("vendor", "case"), ALL_CASES, ids=[f"{v}-{c}" for v, c in ALL_CASES])
def test_parses_cleanly(vendor, case, analyses):
    a = analyses(vendor, case)
    name = f"{case}.cfg"
    assert a.formats.get(name) == FORMATS[vendor], f"{vendor}: Batfish parsed it as {a.formats}"
    # PARTIALLY_UNRECOGNIZED is fine only if every unrecognized line is allowlisted (checked below)
    assert a.status.get(name) in ("PASSED", "PARTIALLY_UNRECOGNIZED"), f"{vendor}: {a.status} issues={a.issues}"
    bad = [w for w in a.warnings if (vendor, w["text"].strip()) not in ALLOWED_UNRECOGNIZED]
    assert not bad, f"{vendor}/{case}: unrecognized/unparsed lines: {[(w['line'], w['text'], w['comment']) for w in bad]}"
    bad_errors = [i for i in _errors(a) if not any(v == vendor and sub in i["details"] for v, sub in ALLOWED_INIT_ERRORS)]
    assert not bad_errors, f"{vendor}/{case}: init errors: {bad_errors}"


@pytest.mark.parametrize("vendor", VENDORS)
def test_allowlists_have_no_stale_entries(vendor, analyses):
    runs = [analyses(vendor, c) for c in CASEMAP[vendor]]
    seen = {(vendor, w["text"].strip()) for a in runs for w in a.warnings}
    stale = sorted(k for k in ALLOWED_UNRECOGNIZED if k[0] == vendor and k not in seen)
    assert not stale, f"allowlist entries no longer needed: {stale}"
    errs = [i for a in runs for i in _errors(a)]
    unused = [k for k in ALLOWED_INIT_ERRORS if k[0] == vendor and not any(k[1] in i["details"] for i in errs)]
    assert not unused, f"allowed init errors no longer occur: {unused}"


def _norm(name: str) -> str:
    """Interface name as Batfish prints it, case-insensitive."""
    return name.lower()


def _area(a) -> int:
    """OSPF area as an int, whether written 10 or 0.0.0.10."""
    a = str(a)
    return int(ipaddress.ip_address(a)) if "." in a else int(a)


def _params(cases):
    """vyos: Batfish cannot build the node; strict xfail so a fixed Batfish makes the test say so."""
    return [
        pytest.param(v, c, id=f"{v}-{c}", marks=[pytest.mark.xfail(reason=INTENT_UNAVAILABLE[v], strict=True)] if v in INTENT_UNAVAILABLE else [])
        for v, c in cases
    ]


@pytest.mark.parametrize(("vendor", "case"), _params(ALL_CASES))
def test_interface_ips_match_intent(vendor, case, analyses):
    node = CASEMAP[vendor][case][0]
    frame = analyses(vendor, case).questions("interfaceProperties")
    got = {_norm(r.Interface.interface): str(r.Primary_Address) for r in frame.itertuples()}
    # Junos addresses live on logical unit 0 (`ge-0/0/0.0`); the physical row has none
    unit = ".0" if vendor == "junos" else ""
    # the intent carries Cisco-style names; the config uses the NOS-native ones
    want = {_norm(native_name(i.name, vendor) + unit): i.ip[0] for i in node.interfaces if i.ip}
    assert {k: got.get(k) for k in want} == want, f"{vendor}/{case}: batfish saw {got}"


@pytest.mark.parametrize(("vendor", "case"), _params([(v, c) for v, c in ALL_CASES if "ospf" in CASEMAP[v][c][0].intent]))
def test_ospf_matches_intent(vendor, case, analyses):
    ospf = CASEMAP[vendor][case][0].intent["ospf"]
    rows = analyses(vendor, case).questions("ospfProcessConfiguration")
    assert len(rows) == 1, f"{vendor}/{case}: expected one OSPF process, got\n{rows}"
    row = rows.iloc[0]
    assert str(row["Router_ID"]) == ospf["router_id"]
    # Batfish lists only areas that have an interface; a `network` statement matching none (the rich
    # intent's 10.0.30.4/30 and 10.0.40.0/30) opens no area on the box either
    addrs = [ipaddress.ip_interface(ip).ip for i in CASEMAP[vendor][case][0].interfaces for ip in i.ip]
    want = {_area(n["area"]) for n in ospf["networks"] if any(a in ipaddress.ip_network(n["prefix"], strict=False) for a in addrs)}
    assert {_area(a) for a in row["Areas"]} == want


@pytest.mark.parametrize(("vendor", "case"), _params([(v, c) for v, c in ALL_CASES if "bgp" in CASEMAP[v][c][0].intent]))
def test_bgp_peers_match_intent(vendor, case, analyses):
    bgp = CASEMAP[vendor][case][0].intent["bgp"]
    frame = analyses(vendor, case).questions("bgpPeerConfiguration")
    got = {(str(r.Remote_IP), str(r.Remote_AS)) for r in frame.itertuples()}
    assert got == {(n["ip"], str(n["remote_as"])) for n in bgp["neighbors"]}
    assert {str(r.Local_AS) for r in frame.itertuples()} == {str(bgp["asn"])}
