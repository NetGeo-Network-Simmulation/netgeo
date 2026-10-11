"""Batfish parse oracle: golden vendor configs must parse as the real vendor syntax.

For every target whose ``oracle`` is ``batfish`` in ``config-gen/targets.yaml``, the frozen
golden (``tests/golden/<vendor>/<case>.cfg``) is loaded as its own one-device Batfish
snapshot (hostnames collide across vendors, so one snapshot per vendor) and checked for:
  1. parse status PASSED (not PARTIALLY_UNRECOGNIZED / FAILED);
  2. no parse warnings / unrecognized lines beyond ``ALLOWED_UNRECOGNIZED``;
  3. interface IPs, OSPF router-id/areas and BGP peers equal to the ForgeOS intent.

Needs Batfish (see ``batfish_support``). Locally the module SKIPs without it; CI sets
``NETGEO_BATFISH_REQUIRED=1`` so a missing oracle FAILS instead of silently testing nothing.
Do NOT fix a template here: a failing golden is a finding for the template owner.
"""
from __future__ import annotations

import os

import pytest

from app.services import configgen
from tests import batfish_support as bfs
from tests.test_configgen_golden import _GOLDEN, CASES, _node

VENDORS = sorted(v for v, t in configgen.targets().items() if t["oracle"] == "batfish")

# (vendor, exact config line) -> why Batfish may not recognise it although the device does.
# Keep empty unless a line is a Batfish parser gap (NOT our template bug); each entry
# needs a reason and is removed when it stops appearing.
ALLOWED_UNRECOGNIZED: dict[tuple[str, str], str] = {}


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
            cache[vendor] = bfs.analyze(bf, vendor, {f"{case}.cfg": _GOLDEN / vendor / f"{case}.cfg"})
        return cache[vendor]

    return get


def test_batfish_vendors_are_the_registry_ones():
    # keeps this file honest when targets.yaml gains/loses a batfish row
    assert VENDORS == ["eos", "ios", "iosxr", "junos", "nxos", "sros", "vyos"]


@pytest.mark.parametrize("vendor", VENDORS)
def test_parses_cleanly(vendor, analyses):
    a = analyses(vendor)
    case = f"{CASES[vendor][1]}.cfg"
    assert a.status.get(case) == "PASSED", f"{vendor}: {a.status} issues={a.issues}"
    seen = {(vendor, w["text"].strip()) for w in a.warnings}
    bad = [w for w in a.warnings if (vendor, w["text"].strip()) not in ALLOWED_UNRECOGNIZED]
    assert not bad, f"{vendor}: unrecognized/unparsed lines: {[(w['line'], w['text'], w['comment']) for w in bad]}"
    stale = sorted(k for k in ALLOWED_UNRECOGNIZED if k[0] == vendor and k not in seen)
    assert not stale, f"allowlist entries no longer needed: {stale}"
    errors = [i for i in a.issues if "error" in i["type"].lower()]
    assert not errors, f"{vendor}: init errors: {errors}"


def _norm(name: str) -> str:
    """Interface name as Batfish may print it: case-insensitive, Junos unit suffix dropped."""
    n = name.lower()
    return n.removesuffix(".0")


def _intent(vendor: str) -> dict:
    node = _node(*CASES[vendor])
    return {"intent": node.intent, "ifaces": {i.name: i.ip for i in node.interfaces}}


@pytest.mark.parametrize("vendor", VENDORS)
def test_interface_ips_match_intent(vendor, analyses):
    frame = analyses(vendor).questions("interfaceProperties")
    got = {_norm(r.Interface.interface): str(r.Primary_Address) for r in frame.itertuples()}
    want = {_norm(n): ips[0] for n, ips in _intent(vendor)["ifaces"].items() if ips}
    assert {k: got.get(k) for k in want} == want, f"{vendor}: batfish saw {got}"


@pytest.mark.parametrize("vendor", [v for v in VENDORS if "ospf" in _intent(v)["intent"]])
def test_ospf_matches_intent(vendor, analyses):
    ospf = _intent(vendor)["intent"]["ospf"]
    rows = analyses(vendor).questions("ospfProcessConfiguration")
    assert len(rows) == 1, f"{vendor}: expected one OSPF process, got\n{rows}"
    row = rows.iloc[0]
    assert str(row["Router_ID"]) == ospf["router_id"]
    assert {str(a) for a in row["Areas"]} == {str(n["area"]) for n in ospf["networks"]}


@pytest.mark.parametrize("vendor", [v for v in VENDORS if "bgp" in _intent(v)["intent"]])
def test_bgp_peers_match_intent(vendor, analyses):
    bgp = _intent(vendor)["intent"]["bgp"]
    frame = analyses(vendor).questions("bgpPeerConfiguration")
    got = {(str(r.Remote_IP), str(r.Remote_AS)) for r in frame.itertuples()}
    assert got == {(n["ip"], str(n["remote_as"])) for n in bgp["neighbors"]}
    assert {str(r.Local_AS) for r in frame.itertuples()} == {str(bgp["asn"])}
