"""Device-pack schema v2 gate (NG-DL-01/02) — runs the repo validator in CI."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "validate_packs.py"


_spec = importlib.util.spec_from_file_location("validate_packs", _SCRIPT)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def test_packs_valid_against_schema_v2():
    findings = mod.validate()
    assert not findings, "\n".join(findings)


def _device(**changes):
    return {"vendor": "Cisco", "physical": {"ru": 1, "weight_kg": 5}, "power": {"max_w": 100}, "ports": [],
            "field_provenance": {k: {"status": "V", "source": "https://www.cisco.com/x"} for k in ("ru", "weight", "power_max_w")}, **changes}


def _entry(status, source):
    return {"status": status, "source": source}


@pytest.mark.parametrize(("change", "rule"), [
    ({}, None),
    ({"field_provenance": {}}, "R1"),
    ({"field_provenance": {**_device()["field_provenance"], "leds": _entry("V", "https://www.scribd.com/cisco.com")}}, "R1"),
    ({"field_provenance": {**_device()["field_provenance"], "leds": _entry("V", "https://notcisco.com/x")}}, "R1"),
    ({"physical": {"ru": 1, "width_mm": 440}}, "R2"),
    ({"physical": {"ru": 1, "weight_g": 5000}}, "R2"),
    ({"ports": [{"type": "eth", "speed_mbps": 25000}]}, "R2"),
    ({"field_provenance": {**_device()["field_provenance"], "power_max_w": _entry("UNVERIFIED", "https://www.cisco.com/x")}}, "R3"),
    ({"vendor": "Generic"}, "R4"),
    ({"generic": True}, "R4"),
    ({"vendor": "NetGeo"}, "R4"),
])
def test_sourcing_rules(change, rule):
    assert (rule in mod._item_rules(_device(**change), ["cisco.com"], False)) if rule else not mod._item_rules(_device(), ["cisco.com"], False)


def test_a_shared_cdn_counts_only_under_the_makers_own_path():
    hosts = ["cdn.example.com/v3/acme"]
    assert mod._allowed("https://cdn.example.com/v3/acme/a.pdf", hosts)
    assert not mod._allowed("https://cdn.example.com/v3/acme2/a.pdf", hosts)
    assert mod._allowed("https://web.archive.org/web/2025id_/https://www.cisco.com/a", ["cisco.com"])
