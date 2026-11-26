"""Release QC gate (scripts/ngpack_qc.py): pass/fail cases on real pack devices and synthetic mutations."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import ngpack_qc as qc  # noqa: E402

BUNDLES = ROOT / "network/devices/bundles"
SR650 = "servers:lenovo-sr650-v4"


def _bundle(vendor: str) -> dict:
    return json.loads((BUNDLES / f"{vendor}.json").read_text(encoding="utf-8"))


def test_preview_device_is_excluded_with_reason():
    why = qc.check_device("wireless-ap:ruckus-r770", _bundle("ruckus"))
    assert why and "not verified" in why[0]


def test_verified_device_with_unverified_power_is_excluded():
    # CCR2004: MikroTik documents disagree on max power (60 W page vs 49 W brochure/quick guide), so power stays UNVERIFIED
    why = " ".join(qc.check_device("routers:mikrotik-ccr2004-1g-12s-2xs", _bundle("mikrotik")))
    assert "power_max_w" in why


def test_gate_is_deterministic():
    b = _bundle("lenovo")
    assert qc.check_device(SR650, b) == qc.check_device(SR650, b)


def test_ports_evidence_helper_detects_order_mismatch_and_count_gap():
    dev = {"ports": [{"pattern": "e{n}", "count": 3}], "physical": {"width_mm": 1, "depth_mm": 2, "height_mm": 3}}
    ev = "## Chassis\n| Item | Value | Status |\n|---|---|---|\n| W x D x H | 1 x 2 x 3 mm | V |\n\n## Ports\n| Ordinal | Pack ifname |\n|---|---|\n| 1-3 | e1 .. e3 |\n"
    assert qc._check_evidence(dev, ev) == []
    assert qc._check_evidence(dev, ev.replace("e1 .. e3", "e3 .. e1"))
    assert qc._check_evidence(dev, ev.replace("1-3", "1-2"))  # covers 2 of 3
    assert qc._check_evidence(dev, ev.replace("| V |", "| UNVERIFIED |"))
    assert qc._check_evidence({**dev, "physical": {"width_mm": 9, "depth_mm": 2, "height_mm": 3}}, ev)


@pytest.mark.parametrize(
    "ptype,cage,ok",
    [("eth", None, True), ("sfp", "sfp+", True), ("wifi", None, True), ("lte", None, True),
     ("eth", "weird", False), ("unknown-connector", None, False)],
)
def test_port_types_must_map_to_standard_cage(ptype, cage, ok):
    dev = {"ports": [{"pattern": "p", "type": ptype, **({"cage": cage} if cage else {})}]}
    assert (qc._check_ports_standard(dev) == []) is ok


def test_unverified_physical_provenance_blocks_but_layout_cues_do_not():
    assert qc._check_provenance({"field_provenance": {"power": {"status": "UNVERIFIED"}}})
    assert not qc._check_provenance({"field_provenance": {"front_port_arrangement": {"status": "UNVERIFIED"}, "led_names": {"status": "UNVERIFIED"}}})


def test_filter_bundle_keeps_only_shipped_devices():
    b = _bundle("mikrotik")
    keep = [b["devices"][0]]
    f = qc.filter_bundle(b, keep)
    assert f["devices"] == keep and set(f["assets"]["devices"]) == set(keep)
    assert all(keep[0] in fam["devices"] for fam in f["families"])
