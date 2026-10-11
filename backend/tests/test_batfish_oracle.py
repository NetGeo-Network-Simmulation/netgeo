"""Batfish parse oracle: golden vendor configs must parse as the real vendor syntax.

For every target whose ``oracle`` is ``batfish`` in ``config-gen/targets.yaml``, the frozen
golden (``tests/golden/<vendor>/<case>.cfg``) is loaded as its own one-device Batfish
snapshot (hostnames collide across vendors, so one snapshot per vendor) and checked for:
  1. parsed with the intended Batfish grammar (``FORMATS``; Batfish guesses the vendor from
     ``show running-config`` markers a paste-in config lacks, so the harness states it) and
     parse status PASSED (not PARTIALLY_UNRECOGNIZED / FAILED);
  2. no parse warnings / unrecognized lines beyond ``ALLOWED_UNRECOGNIZED``, no init error
     beyond ``ALLOWED_INIT_ERRORS``;
  3. interface IPs, OSPF router-id/areas and BGP peers equal to the ForgeOS intent.

Not here: ``sros``. Batfish has no Nokia SR OS parser (a SR OS file is FILE_FORMAT "UNKNOWN",
RANCID types ``sros``/``sros-md`` are on its unsupported list), so ``targets.yaml`` says
``oracle: yang`` for it (offline, ``test_sros_yang.py``); RouterOS and VRP are ``none``.

Needs Batfish (see ``batfish_support``). Locally the module SKIPs without it; CI sets
``NETGEO_BATFISH_REQUIRED=1`` so a missing oracle FAILS instead of silently testing nothing.
Do NOT fix a template here: a failing golden is a finding for the template owner.
"""
from __future__ import annotations

import os

import pytest

from app.services import configgen
from app.services.ifnames import native_name
from tests import batfish_support as bfs
from tests.test_configgen_golden import _GOLDEN, CASES, _node

VENDORS = sorted(v for v, t in configgen.targets().items() if t["oracle"] == "batfish")

# vendor -> Batfish ConfigurationFormat to parse the golden as (Batfish 2025.07.07).
FORMATS = {
    "eos": "ARISTA", "ios": "CISCO_IOS", "iosxr": "CISCO_IOS_XR",
    "junos": "FLAT_JUNIPER", "nxos": "CISCO_NX", "vyos": "FLAT_VYOS",
}

# (vendor, exact config line) -> why Batfish may not recognise it although the device does.
# Only for Batfish parser gaps on syntax the vendor documents (NOT our template bugs); each
# entry needs a reason + doc and is removed when it stops appearing.
ALLOWED_UNRECOGNIZED: dict[tuple[str, str], str] = {
    ("eos", "vrrp 10 preempt"):
        "Batfish's Arista VRRP grammar lacks `preempt`. EOS documents `vrrp <group> preempt` "
        "(interface-vlan/ethernet/port-channel, on by default): https://www.arista.com/en/um-eos/eos-vrrp-and-varp",
    ("nxos", "end"):
        "Batfish's NX-OS grammar does not accept `end`. NX-OS has it as a global command in every "
        "config mode (returns to EXEC): Cisco Nexus 9000 NX-OS Fundamentals Configuration Guide, "
        "'Understanding the Command-Line Interface' (cisco.com/c/en/us/td/docs/dcn/nx-os/nexus9000/103x/"
        "configuration/fundamentals/cisco-nexus-9000-nx-os-fundamentals-configuration-guide-103x/m-understanding-the-cli.html)",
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


@pytest.fixture(scope="session")
def bf():
    try:
        return bfs.connect()
    except bfs.BatfishUnavailable as e:
        if os.environ.get("NETGEO_BATFISH_REQUIRED"):
            pytest.fail(f"Batfish oracle required but unavailable: {e}")
        pytest.skip(f"Batfish unavailable: {e}")


@pytest.fixture(scope="session")
def analyses(bf):
    cache: dict[str, bfs.Analysis] = {}

    def get(vendor: str) -> bfs.Analysis:
        if vendor not in cache:
            case = CASES[vendor][1]
            cache[vendor] = bfs.analyze(
                bf, vendor, {f"{case}.cfg": _GOLDEN / vendor / f"{case}.cfg"},
                FORMATS[vendor], configgen.targets()[vendor]["comment"],
            )
        return cache[vendor]

    return get


def test_batfish_vendors_are_the_registry_ones():
    # keeps this file honest when targets.yaml gains/loses a batfish row
    assert VENDORS == sorted(FORMATS) == ["eos", "ios", "iosxr", "junos", "nxos", "vyos"]


@pytest.mark.parametrize("vendor", VENDORS)
def test_parses_cleanly(vendor, analyses):
    a = analyses(vendor)
    case = f"{CASES[vendor][1]}.cfg"
    assert a.formats.get(case) == FORMATS[vendor], f"{vendor}: Batfish parsed it as {a.formats}"
    # PARTIALLY_UNRECOGNIZED is fine only if every unrecognized line is allowlisted (checked below)
    assert a.status.get(case) in ("PASSED", "PARTIALLY_UNRECOGNIZED"), f"{vendor}: {a.status} issues={a.issues}"
    seen = {(vendor, w["text"].strip()) for w in a.warnings}
    bad = [w for w in a.warnings if (vendor, w["text"].strip()) not in ALLOWED_UNRECOGNIZED]
    assert not bad, f"{vendor}: unrecognized/unparsed lines: {[(w['line'], w['text'], w['comment']) for w in bad]}"
    stale = sorted(k for k in ALLOWED_UNRECOGNIZED if k[0] == vendor and k not in seen)
    assert not stale, f"allowlist entries no longer needed: {stale}"
    errors = [i for i in a.issues if "error" in i["type"].lower()]
    bad_errors = [i for i in errors if not any(v == vendor and sub in i["details"] for v, sub in ALLOWED_INIT_ERRORS)]
    assert not bad_errors, f"{vendor}: init errors: {bad_errors}"
    unused = [k for k in ALLOWED_INIT_ERRORS if k[0] == vendor and not any(k[1] in i["details"] for i in errors)]
    assert not unused, f"allowed init errors no longer occur: {unused}"


def _norm(name: str) -> str:
    """Interface name as Batfish prints it, case-insensitive."""
    return name.lower()


def _intent(vendor: str) -> dict:
    node = _node(*CASES[vendor])
    # the intent carries Cisco-style names; the golden uses the NOS-native ones
    return {"intent": node.intent, "ifaces": {native_name(i.name, vendor): i.ip for i in node.interfaces}}


def _params(vendors):
    """vyos: Batfish cannot build the node; strict xfail so a fixed Batfish makes the test say so."""
    return [
        pytest.param(v, id=v, marks=[pytest.mark.xfail(reason=INTENT_UNAVAILABLE[v], strict=True)] if v in INTENT_UNAVAILABLE else [])
        for v in vendors
    ]


@pytest.mark.parametrize("vendor", _params(VENDORS))
def test_interface_ips_match_intent(vendor, analyses):
    frame = analyses(vendor).questions("interfaceProperties")
    got = {_norm(r.Interface.interface): str(r.Primary_Address) for r in frame.itertuples()}
    # Junos addresses live on logical unit 0 (`ge-0/0/0.0`); the physical row has none
    unit = ".0" if vendor == "junos" else ""
    want = {_norm(n + unit): ips[0] for n, ips in _intent(vendor)["ifaces"].items() if ips}
    assert {k: got.get(k) for k in want} == want, f"{vendor}: batfish saw {got}"


@pytest.mark.parametrize("vendor", _params([v for v in VENDORS if "ospf" in _intent(v)["intent"]]))
def test_ospf_matches_intent(vendor, analyses):
    ospf = _intent(vendor)["intent"]["ospf"]
    rows = analyses(vendor).questions("ospfProcessConfiguration")
    assert len(rows) == 1, f"{vendor}: expected one OSPF process, got\n{rows}"
    row = rows.iloc[0]
    assert str(row["Router_ID"]) == ospf["router_id"]
    assert {str(a) for a in row["Areas"]} == {str(n["area"]) for n in ospf["networks"]}


@pytest.mark.parametrize("vendor", _params([v for v in VENDORS if "bgp" in _intent(v)["intent"]]))
def test_bgp_peers_match_intent(vendor, analyses):
    bgp = _intent(vendor)["intent"]["bgp"]
    frame = analyses(vendor).questions("bgpPeerConfiguration")
    got = {(str(r.Remote_IP), str(r.Remote_AS)) for r in frame.itertuples()}
    assert got == {(n["ip"], str(n["remote_as"])) for n in bgp["neighbors"]}
    assert {str(r.Local_AS) for r in frame.itertuples()} == {str(bgp["asn"])}
