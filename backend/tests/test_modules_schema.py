"""Slot / module / FRU pack schema (network/devices/packs/MODULES.md)."""
from __future__ import annotations

import copy
import hashlib
import io
import json
import zipfile

import pytest

from app.api import device_types as dt
from app.services.device_pack_archive import (
    check_device,
    check_module,
    install_archive,
    validate_module_documents,
)

PROV = {"ports": {"status": "V", "source": "https://example.test/ds"}}
DEVICE = {
    "id": "box", "display_name": "Box", "vendor": "Acme", "kind": "router",
    "ports": [{"pattern": "xe{n}", "count": 4, "type": "sfp", "speed_mbps": 10000, "cage": "sfp+"}],
    "slots": [
        {"id": "nim0", "slot_type": "nim", "accepts": ["nim"], "form_factor": "NIM", "name_prefix": "0/1"},
        {"id": "psu1", "slot_type": "psu", "width": "half", "position": "rear", "accepts": ["psu"]},
    ],
}
NIM = {"part": "NIM-4G", "display_name": "NIM 4G", "vendor": "Acme", "category": "nim",
       "ports": [{"pattern": "Gi{slot}/{n}", "count": 4, "type": "eth", "speed_mbps": 1000}],
       "power": {"typical_w": 5, "max_w": 9}, "field_provenance": PROV}
SFP = {"part": "SFP-SR", "display_name": "SR", "vendor": "Acme", "category": "transceiver",
       "form_factor": "sfp+", "speed_mbps": 10000, "pmd": "10GBASE-SR", "field_provenance": PROV}
PSU = {"part": "PSU-700", "display_name": "700 W", "vendor": "Acme", "category": "psu",
       "power": {"rated_w": 700, "efficiency": 0.94}, "field_provenance": PROV}


def device_findings(dev):
    out: list[str] = []
    check_device("p", "f.json", dev, out)
    return out


def module_findings(mod):
    out: list[str] = []
    check_module("p", "m.json", mod, out)
    return out


def with_(base, **changes):
    return {**copy.deepcopy(base), **changes}


def test_valid_device_and_modules():
    assert device_findings(DEVICE) == []
    assert device_findings({k: v for k, v in DEVICE.items() if k != "slots"}) == []  # additive
    for mod in (NIM, SFP, PSU):
        assert module_findings(mod) == []


def test_port_types_stay_merged_and_cage_is_a_separate_field():
    wide = with_(DEVICE, ports=[{"pattern": "q{n}", "type": "qsfp28"}])
    assert any("unknown port type 'qsfp28'" in f for f in device_findings(wide))
    for cage in ("sfp", "sfp+", "sfp28", "qsfp+", "qsfp28", "qsfp-dd", "osfp"):
        ok = with_(DEVICE, ports=[{"pattern": "p{n}", "type": "qsfp", "cage": cage}])
        assert device_findings(ok) == [], cage
    bad = with_(DEVICE, ports=[{"pattern": "p{n}", "type": "qsfp", "cage": "qsfp9000"}])
    assert any("unknown cage family" in f for f in device_findings(bad))


@pytest.mark.parametrize("slots,needle", [
    ([{"id": "a", "slot_type": "nim", "accepts": ["nim"]}, {"id": "a", "slot_type": "nim", "accepts": ["nim"]}], "duplicate slot id"),
    ([{"id": "Bad Id", "slot_type": "nim", "accepts": ["nim"]}], "invalid slot id"),
    ([{"id": "a", "accepts": ["nim"]}], "slot_type required"),
    ([{"id": "a", "slot_type": "nim", "accepts": []}], "accepts must be"),
    ([{"id": "a", "slot_type": "nim", "accepts": ["toaster"]}], "accepts must be"),
    ([{"id": "a", "slot_type": "nim", "accepts": ["nim"], "width": "triple"}], "bad width"),
    ([{"id": "a", "slot_type": "nim", "accepts": ["nim"], "position": "up"}], "bad position"),
    ([{"id": "a", "slot_type": "pcie", "accepts": ["nic-pcie"], "lanes": 0}], "lanes"),
    ("nope", "slots must be a list"),
])
def test_bad_slots_are_rejected(slots, needle):
    assert any(needle in f for f in device_findings(with_(DEVICE, slots=slots)))


def test_legacy_dict_slots_map_is_ignored():
    assert device_findings(with_(DEVICE, slots={"control": [3, 4], "power": [0]})) == []
    assert dt._device_json_to_type("p", with_(DEVICE, slots={"control": [3]})).slots is None


@pytest.mark.parametrize("mod,needle", [
    (with_(NIM, category="gizmo"), "unknown category"),
    (with_(NIM, part="bad part!"), "invalid part number"),
    (with_(NIM, consumes=0), "consumes"),
    (with_(NIM, width="huge"), "bad width"),
    (with_(NIM, ports=[{"pattern": "Gi{slot}/{n}", "type": "carrier-pigeon"}]), "unknown port type"),
    (with_(NIM, ports=[{"type": "eth", "name": "x"}]), "needs a pattern"),
    (with_(NIM, ports=[{"pattern": "a{n}", "license": ""}]), "license"),
    (with_(NIM, power={"max_w": -1}), "power.max_w"),
    (with_(NIM, compatible_hosts=["cisco-everything"]), "compatible_hosts"),
    (with_(NIM, incompatible_hosts="all"), "incompatible_hosts"),
    (with_(NIM, field_provenance={}), "field_provenance required"),
    (with_(NIM, field_provenance={"ports": {"status": "V(2nd)", "source": "x"}}), "status V|UNVERIFIED"),
    (with_(NIM, field_provenance={"ports": {"status": "V"}}), "source"),
    (with_(SFP, form_factor="qsfp9000"), "cage family"),
    (with_(SFP, speed_mbps=None), "speed_mbps"),
    (with_(SFP, ports=[{"pattern": "x"}]), "do not provide ports"),
    (with_(PSU, power={"efficiency": 0.9}), "rated_w"),
    (with_(PSU, power={"rated_w": 700, "efficiency": 1.5}), "efficiency"),
    ({k: v for k, v in PSU.items() if k != "power"}, "rated_w"),
    (with_(NIM, airflow="up"), "airflow"),
])
def test_bad_modules_are_rejected(mod, needle):
    assert any(needle in f for f in module_findings(mod)), module_findings(mod)


def test_host_reference_grammar():
    ok = with_(NIM, compatible_hosts=["*", "device:c8235", "device:routers:c8235", "slot_type:nim", "vendor:Cisco"],
               incompatible_hosts=["device:x"])
    assert module_findings(ok) == []


def docs(*modules, schema="netgeo.modules.v1"):
    return {"modules/m.json": json.dumps({"$schema": schema, "modules": list(modules)}).encode()}


def test_module_documents_count_and_duplicates():
    assert validate_module_documents("p", docs(NIM, SFP), 2) == {"NIM-4G", "SFP-SR"}
    assert validate_module_documents("p", docs(NIM), None) == {"NIM-4G"}
    with pytest.raises(ValueError, match="module_count"):
        validate_module_documents("p", docs(NIM), 5)
    with pytest.raises(ValueError, match="Duplicate module part"):
        validate_module_documents("p", docs(NIM, NIM), None)
    with pytest.raises(ValueError, match="Invalid module schema"):
        validate_module_documents("p", docs(NIM, schema="netgeo.device.v2"), None)
    with pytest.raises(ValueError, match="Empty module list"):
        validate_module_documents("p", docs(), None)


def pack_zip(modules=(NIM, SFP), *, module_count=None, with_devices=False, schema="netgeo.modules.v1"):
    files = {"modules/m.json": json.dumps({"$schema": schema, "modules": list(modules)}).encode()}
    if with_devices:
        files["devices/d.json"] = json.dumps({"$schema": "netgeo.device.v2", "devices": [DEVICE]}).encode()
    manifest = {
        "schema": "netgeo.pack.v1", "id": "optics", "name": "Optics", "version": "1.0.0", "type": "accessory",
        "app_compatibility": {"min": "1.0.0"}, "dependencies": [], "provenance": [{"source": "fixture"}],
        "licenses": [{"name": "Apache-2.0"}], "device_count": 1 if with_devices else 0, "assets": [],
        "files": [{"path": p, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()} for p, b in files.items()],
    }
    if module_count is not None:
        manifest["module_count"] = module_count
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for path, raw in files.items():
            archive.writestr(path, raw)
    return stream.getvalue()


def test_modules_only_pack_installs_and_mixed_pack_too(tmp_path):
    source = tmp_path / "p.zip"
    source.write_bytes(pack_zip(module_count=2))
    assert install_archive(source, tmp_path / "root", set())["id"] == "optics"
    assert (tmp_path / "root/optics/modules/m.json").is_file()
    source.write_bytes(pack_zip(with_devices=True, module_count=2))
    assert install_archive(source, tmp_path / "root2", set())["device_count"] == 1


def test_installer_rejects_bad_module_packs(tmp_path):
    source = tmp_path / "p.zip"
    for blob, needle in [
        (pack_zip(module_count=3), "module_count"),
        (pack_zip(modules=(with_(NIM, category="gizmo"),)), "unknown category"),
        (pack_zip(schema="netgeo.device.v2"), "Invalid module schema"),
    ]:
        source.write_bytes(blob)
        with pytest.raises(ValueError, match=needle):
            install_archive(source, tmp_path / "root", set())
    assert not (tmp_path / "root/optics").exists()


def test_device_type_exposes_slots_and_power_provenance():
    dev = with_(DEVICE, power={"typical_w": 10, "max_w": 20},
                field_provenance={"power_typical_w": {"status": "UNVERIFIED", "source": "x"},
                                  "power_max_w": {"status": "V", "source": "x"}})
    t = dt._device_json_to_type("p", dev)
    assert [s["id"] for s in t.slots] == ["nim0", "psu1"]
    assert t.power_provenance == {"typical_w": "UNVERIFIED", "max_w": "V"}
    assert dt._device_json_to_type("p", {k: v for k, v in DEVICE.items() if k != "slots"}).slots is None
