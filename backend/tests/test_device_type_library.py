"""Library facets on DeviceType + device-type-scoped module compatibility (UX-BE item 5)."""
from __future__ import annotations

import pytest

from app.api import device_types as dt
from app.api.modules import load_catalog
from app.services import device_pack_archive as pack
from app.services.device_pack_archive import CAGE_MODULES
from app.services.modules import blank_node, cage_family, fixed_port

C9300 = "switches:cisco-c9300-48p-access"


def prov(*statuses):
    return {"field_provenance": {f"f{i}": {"status": s} for i, s in enumerate(statuses)}}


def test_evidence_tier_from_provenance():
    tier = dt._evidence_tier
    assert tier(prov("V", "V")) == "V"
    assert tier(prov("UNVERIFIED", "UNVERIFIED")) == "Unverified"
    assert tier(prov("V", "UNVERIFIED")) == "Mixed"
    assert tier(prov("V", "V(2nd)")) == "Mixed"
    assert tier(prov("V(2nd)")) == "Mixed"
    assert tier({}) == "Unverified"          # a pack device with no provenance is not evidence


def test_lifecycle_is_unknown_unless_the_pack_says_so():
    assert dt._lifecycle({}) == "unknown"
    assert dt._lifecycle({"lifecycle_status": "eos"}) == "eos"
    assert dt._lifecycle({"lifecycle_status": "current"}) == "current"
    assert dt._lifecycle({"lifecycle_status": "maybe", "datasheet_note": "end-of-sale"}) == "unknown"
    # prose that mentions end-of-sale never flips it (predecessors, "no EoS notice found")
    assert dt._lifecycle({"datasheet_note": "replaces the end-of-sale C320; no end-of-sale notice found"}) == "unknown"


def test_validator_wants_a_v_lifecycle_provenance_for_an_explicit_status():
    base = {"id": "d", "display_name": "d", "vendor": "v", "kind": "switch"}
    findings: list[str] = []
    pack.check_device("p", "f.json", {**base, "lifecycle_status": "eos"}, findings)
    assert any("needs field_provenance.lifecycle" in f for f in findings)
    findings.clear()
    pack.check_device("p", "f.json", {**base, "lifecycle_status": "eos",
                                      "field_provenance": {"lifecycle": {"status": "V", "source": "x"}}}, findings)
    assert not findings
    pack.check_device("p", "f.json", {**base, "lifecycle_status": "sunset"}, findings)
    assert any("lifecycle_status must be" in f for f in findings)


def test_placement_from_form_factor_and_tags():
    place = dt._placement
    assert place({"physical": {"form_factor": "pole-mount"}}) == "outdoor"
    assert place({"physical": {"form_factor": "strand-mount"}}) == "outdoor"
    assert place({"physical": {"form_factor": "outdoor-cpe"}}) == "outdoor"
    assert place({"physical": {"form_factor": "1U-fixed"}, "tags": ["outdoor"]}) == "outdoor"
    assert place({"physical": {"form_factor": "ceiling-mount"}, "tags": ["indoor"]}) == "indoor"
    assert place({}) == "indoor"


@pytest.mark.asyncio
async def test_device_types_expose_the_typed_fields(client):
    rows = (await client.get("/api/device-types")).json()
    by_id = {r["id"]: r for r in rows}
    assert {r["evidence_tier"] for r in rows} <= {"V", "Mixed", "Unverified", "Core"}
    assert {r["lifecycle_status"] for r in rows} <= {"current", "eos", "unknown"}
    router = by_id["builtin-router"]
    assert (router["evidence_tier"], router["lifecycle_status"], router["placement"]) == ("Core", "unknown", "indoor")
    assert by_id["builtin-tower"]["placement"] == "outdoor"
    assert by_id[C9300]["evidence_tier"] in ("V", "Mixed") and by_id[C9300]["placement"] == "indoor"
    outdoor = [r["id"] for r in rows if r["placement"] == "outdoor" and ":" in r["id"]]
    assert "cell-site:benetel-ran650" in outdoor and "wireless-ap:ubiquiti-u6-pro-wifi6" not in outdoor
    assert all(r["lifecycle_status"] == "unknown" for r in rows if ":" in r["id"])   # nothing is guessed from notes


@pytest.mark.asyncio
async def test_custom_device_type_defaults(client):
    created = (await client.post("/api/device-types", json={"name": "Mine"})).json()
    assert (created["evidence_tier"], created["lifecycle_status"], created["placement"]) == ("Core", "unknown", "indoor")
    await client.delete(f"/api/device-types/{created['id']}")


@pytest.mark.asyncio
async def test_compatible_modules_for_a_slot_without_a_node(client):
    rows = (await client.get(f"/api/device-types/{C9300}/compatible-modules", params={"slot_id": "psu2"})).json()
    parts = [r["module"]["part"] for r in rows]
    assert parts == sorted(parts) and "PWR-C1-715WAC-P" in parts and all(r["ok"] for r in rows)
    assert all(r["module"]["category"] in ("psu", "blank") for r in rows)
    # every slot is empty here, so a slot that ships with a default module still lists it as a fit
    nm = (await client.get(f"/api/device-types/{C9300}/compatible-modules", params={"slot_id": "nm"})).json()
    assert "C9300-NM-8X" in {r["module"]["part"] for r in nm}
    wide = (await client.get(f"/api/device-types/{C9300}/compatible-modules",
                             params={"slot_id": "nm", "include_incompatible": "true"})).json()
    assert len(wide) > len(nm) and {r["code"] for r in wide if not r["ok"]}


@pytest.mark.asyncio
async def test_matches_the_node_scoped_endpoint(client):
    pid = (await client.post("/api/projects", json={"name": "lib"})).json()["id"]
    node = (await client.post("/api/nodes", json={"project_id": pid, "name": "sw", "kind": "switch",
                                                  "device_type_id": C9300})).json()
    q = {"slot_id": "psu2", "include_incompatible": "true"}
    scoped = (await client.get(f"/api/nodes/{node['id']}/modules/compatible", params=q)).json()
    assert (await client.get(f"/api/device-types/{C9300}/compatible-modules", params=q)).json() == scoped


@pytest.mark.asyncio
async def test_compatible_transceivers_for_a_cage_port(client):
    catalog = load_catalog()
    for device in dt._load_enabled_pack_devices():
        cage = next((i.name for i in blank_node(device).interfaces
                     if cage_family(fixed_port(device, i.name) or {})), None)
        if cage is None:
            continue
        r = await client.get(f"/api/device-types/{device.id}/compatible-modules", params={"port": cage})
        assert r.status_code == 200
        rows = r.json()
        if rows:
            assert all(row["module"]["category"] in CAGE_MODULES and row["module"]["part"] in catalog for row in rows)
            return
    pytest.fail("no pack device with a cage that has a compatible transceiver")


@pytest.mark.asyncio
async def test_errors(client):
    url = f"/api/device-types/{C9300}/compatible-modules"
    assert (await client.get(url)).status_code == 422
    assert (await client.get(url, params={"slot_id": "psu1", "port": "x"})).status_code == 422
    missing = await client.get("/api/device-types/builtin-router/compatible-modules", params={"slot_id": "x"})
    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "unknown_device")
    no_slot = await client.get(url, params={"slot_id": "nope"})
    assert (no_slot.status_code, no_slot.json()["error"]["code"]) == (404, "unknown_slot")
    no_port = await client.get(url, params={"port": "nope"})
    assert (no_port.status_code, no_port.json()["error"]["code"]) == (404, "unknown_port")
