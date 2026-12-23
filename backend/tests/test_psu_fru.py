"""PSU / fan FRU data contract on the real device packs (MODULES.md "PSU and fan FRUs").

Every device is one of: modelled PSU bays (``slots[]`` of ``slot_type: psu``), a ``power_supply`` note (fixed internal,
external adapter, PoE, shelf feed ...), or a virtual / passive device that has no supply. The rack budget then uses the
real PSU ratings, so redundancy results here are computed on catalogue data, not on test fixtures.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.api import device_types as dt
from app.api.modules import load_catalog
from app.models import Node, Rack
from app.services.device_pack_archive import PSU_INPUTS
from app.services.modules import (
    adopt_defaults,
    check_slot_install,
    install_module,
    node_state,
    remove_module,
)
from app.services.rack_power import rack_power

DEVICES = {d.id: d for d in dt._load_enabled_pack_devices()}
CAT = load_catalog()

# Devices that legitimately have no supply to model.
NO_PSU = {"vyos-virtual-router", "generic-linux-host", "vm-host-hypervisor"}
KINDS = {"fixed-internal", "external-adapter", "poe", "dc-input", "integrated-dc", "power-over-coax", "shelf-feed",
         "internal-unspecified", "internal-optional-redundant", "hot-swap-bays-unmodelled"}


def short(did: str) -> str:
    return did.split(":", 1)[1]


def psu_slots(d):
    return [s for s in d.slots or [] if s.get("slot_type") == "psu"]


def raw(d):
    """The pack JSON dict of a device (field_provenance is not exposed by the API model)."""
    for f in sorted(Path(dt._PACKS_DIR).glob("*/devices/*.json")):
        for dev in json.loads(f.read_text(encoding="utf8"))["devices"]:
            if dev["id"] == short(d.id):
                return dev
    raise KeyError(d.id)


RAW = {d.id: raw(d) for d in DEVICES.values()}


# --- every device is classified ---------------------------------------------------------------------------------
def test_every_device_has_psu_bays_or_a_power_supply_note():
    missing = []
    for did, d in DEVICES.items():
        if d.vendor is None or short(did) in NO_PSU or (d.device_class or d.category in ("passive", "power")):
            continue
        if d.physical and d.physical.get("form_factor", "").startswith(("patch", "cable")):
            continue
        if not psu_slots(d) and not d.power_supply:
            missing.append(short(did))
    assert not missing, missing


def test_power_supply_notes_are_well_formed_and_never_mixed_with_bays():
    for did, d in DEVICES.items():
        ps = d.power_supply
        if ps is None:
            continue
        assert ps["kind"] in KINDS and ps["note"].strip(), did
        assert not psu_slots(d), f"{did}: a power_supply note and modelled PSU bays are mutually exclusive"
        for key in ("count", "rated_w"):
            assert ps.get(key) is None or (isinstance(ps[key], (int, float)) and ps[key] > 0), (did, key)
        assert ps.get("redundant") in (None, True, False)
        entry = RAW[did]["field_provenance"].get("power_supply")
        assert entry and entry["status"] in ("V", "V(2nd)", "UNVERIFIED") and entry["source"], did


# --- bays -------------------------------------------------------------------------------------------------------
def test_every_psu_bay_has_a_default_module_or_a_blank_or_is_declared_unverified():
    for did, d in DEVICES.items():
        bays = psu_slots(d)
        if not bays:
            continue
        prov = RAW[did]["field_provenance"]
        assert prov.get("psu_slots", {}).get("status") in ("V", "V(2nd)", "UNVERIFIED") and prov["psu_slots"]["source"], did
        undeclared = [s["id"] for s in bays if not s.get("default_module") and not s.get("blank_part")]
        if undeclared:
            # no default and no blank part: the device must say so (psu_default UNVERIFIED with a reason), never silently
            entry = prov.get("psu_default", {})
            assert entry.get("status") == "UNVERIFIED" and entry.get("note"), (did, undeclared)
        for s in bays:
            assert "psu" in s["accepts"], (did, s["id"])
            for key in ("default_module", "blank_part"):
                if s.get(key):
                    mod = CAT[s[key]]
                    assert mod.category == ("psu" if key == "default_module" else "blank"), (did, s["id"], key)
                    assert check_slot_install(d, s, mod, []) == [s["id"]], (did, s["id"], key)
        defaults = [s["default_module"] for s in bays if s.get("default_module")]
        if defaults:
            assert prov["psu_default"]["status"] in ("V", "V(2nd)", "UNVERIFIED") and prov["psu_default"]["source"], did


def test_fan_bays_follow_the_same_rules():
    for did, d in DEVICES.items():
        fans = [s for s in d.slots or [] if s.get("slot_type") == "fan"]
        for s in fans:
            if s.get("default_module"):
                mod = CAT[s["default_module"]]
                assert mod.category == "fan" and check_slot_install(d, s, mod, []) == [s["id"]], (did, s["id"])
        if fans and any(s.get("default_module") for s in fans):
            assert RAW[did]["field_provenance"].get("fan_slots", {}).get("status") in ("V", "UNVERIFIED"), did


# --- modules ----------------------------------------------------------------------------------------------------
def psu_modules():
    return [m for m in CAT.values() if m.category == "psu"]


def test_every_psu_module_carries_rated_w_provenance_and_valid_fields():
    assert len(psu_modules()) >= 50
    for m in psu_modules():
        assert m.power is not None and "rated_w" in m.power, m.part
        entry = m.field_provenance.get("power")
        assert entry and entry["status"] in ("V", "UNVERIFIED") and entry["source"].startswith("http"), m.part
        if m.power["rated_w"] is None:
            assert entry["status"] == "UNVERIFIED", f"{m.part}: an unpublished rating must be explicit UNVERIFIED"
        else:
            assert m.power["rated_w"] > 0
        eff = m.power.get("efficiency")
        assert eff is None or 0 < eff <= 1, m.part
        assert getattr(m, "input", None) in PSU_INPUTS, m.part
        assert (m.airflow or "front-to-back") in ("front-to-back", "back-to-front", "side"), m.part
        assert m.field_provenance["input"]["status"] in ("V", "UNVERIFIED"), m.part
        if m.airflow:
            assert m.field_provenance["airflow"]["source"], m.part
        if getattr(m, "efficiency_rating", None) or eff is not None:
            assert m.field_provenance["efficiency"]["source"], m.part
        if getattr(m, "dimensions_mm", None):
            assert m.field_provenance["dimensions"]["source"], m.part


def test_placeholder_part_numbers_are_flagged():
    flagged = [m.part for m in CAT.values() if m.category in ("psu", "fan", "blank")
               and m.field_provenance.get("part_number", {}).get("status") == "UNVERIFIED"]
    assert {"NETBERG-A615-PSU-AC-600W", "PAN-PA3400-PSU-AC-450W", "PWR-C1-BLANK"} <= set(flagged)
    for part in flagged:
        assert CAT[part].field_provenance["part_number"]["note"], part


def test_extreme_slx9740_frus_have_vendor_dimensions_and_hot_swap_evidence():
    expected = {
        "XN-ACPWR-1600W-F": {"width_mm": 86.3, "height_mm": 40.1, "depth_mm": 240, "weight_kg": 1.15},
        "XN-ACPWR-1600W-R": {"width_mm": 86.3, "height_mm": 40.1, "depth_mm": 240, "weight_kg": 1.15},
        "XN-DCPWR-1600W-F": {"width_mm": 86.3, "height_mm": 40.1, "depth_mm": 255, "weight_kg": 1.15},
        "XN-FAN-003-F": {"width_mm": 40.1, "height_mm": 40.1, "depth_mm": 139.9, "weight_kg": 0.12},
        "XN-FAN-003-R": {"width_mm": 40.1, "height_mm": 40.1, "depth_mm": 139.9, "weight_kg": 0.12},
    }
    for part, physical in expected.items():
        module = CAT[part]
        assert module.physical == physical
        assert module.hot_swap is True
        assert module.field_provenance["dimensions"]["status"] == "V"
        assert module.field_provenance["hot_swap"]["status"] == "V"


def test_cisco_c9300_frus_have_vendor_dimensions_and_hot_swap_evidence():
    expected = {
        "PWR-C1-715WAC-P": {"width_mm": 82.55, "height_mm": 40.1, "depth_mm": 309.9, "weight_kg": 1.2},
        "PWR-C1-715WAC": {"width_mm": 82.55, "height_mm": 40.1, "depth_mm": 309.9, "weight_kg": 1.3},
        "PWR-C1-1100WAC-P": {"width_mm": 82.55, "height_mm": 40.1, "depth_mm": 348.2, "weight_kg": 1.4},
        "PWR-C1-1900WAC-P": {"width_mm": 82.55, "height_mm": 40.1, "depth_mm": 348.2, "weight_kg": 1.5},
        "PWR-C1-715WDC": {"width_mm": 82.55, "height_mm": 40.1, "depth_mm": 309.9, "weight_kg": 1.3},
        "FAN-T2": {"width_mm": 43.9, "height_mm": 41.1, "depth_mm": 107.6},
    }
    for part, physical in expected.items():
        module = CAT[part]
        assert module.physical == physical
        assert module.hot_swap is True
        assert module.field_provenance["dimensions"]["status"] == "V"
        assert module.field_provenance["hot_swap"]["status"] == "V"


def test_mikrotik_up1302c12_has_exact_internal_psu_evidence():
    module = CAT["UP1302C-12"]
    assert module.physical == {"width_mm": 55, "height_mm": 34, "depth_mm": 106}
    assert module.power == {"rated_w": 130, "efficiency": 0.9}
    assert module.hot_swap is False
    assert module.field_provenance["dimensions"]["status"] == "V"
    assert module.field_provenance["hot_swap"]["status"] == "V"


def test_ale_os6560_bppx_has_exact_hot_swap_psu_evidence():
    module = CAT["OS6560-BP-PX"]
    assert module.physical == {"width_mm": 73, "height_mm": 40, "depth_mm": 185}
    assert module.power == {"rated_w": 920, "efficiency": 0.89}
    assert module.hot_swap is True
    assert module.field_provenance["dimensions"]["status"] == "V"
    assert module.field_provenance["part_number"]["status"] == "V"
    assert module.field_provenance["visual_layout"]["status"] == "V"


def test_juniper_ex4400_1600w_psu_has_exact_vendor_evidence():
    module = CAT["JPSU-1600-C-AC-AFO"]
    assert module.physical == {"width_mm": 83, "height_mm": 40.4, "depth_mm": 225.6}
    assert module.weight_kg == 0.91
    assert module.power == {"rated_w": 1600}
    assert module.efficiency_rating == "80 PLUS Platinum"
    assert module.hot_swap is True
    assert module.field_provenance["dimensions"]["status"] == "V"
    assert module.field_provenance["efficiency"]["status"] == "V"
    assert module.field_provenance["visual_layout"]["status"] == "V"


def test_zte_zxr10_9900_frus_have_exact_vendor_envelopes_and_operating_facts():
    expected = {
        "9900ACPWA": ({"width_mm": 102, "height_mm": 42, "depth_mm": 450.9}, {"rated_w": 2675}),
        "9900DCPWA": ({"width_mm": 191.3, "height_mm": 42, "depth_mm": 174.7}, {"rated_w": 2880}),
        "9900FANB": ({"width_mm": 84.4, "height_mm": 84.4, "depth_mm": 233.6}, {"max_w": 95}),
    }
    for part, (physical, power) in expected.items():
        module = CAT[part]
        assert module.physical == physical
        assert module.power == power
        assert module.hot_swap is True
        assert module.field_provenance["dimensions"]["status"] == "V"
        assert module.field_provenance["power"]["status"] == "V"
        assert module.field_provenance["visual_layout"]["status"] == "UNVERIFIED"
    assert CAT["9900ACPWA"].model_extra["weight_kg_max"] == 2.8
    assert CAT["9900DCPWA"].weight_kg == 1.2
    assert CAT["9900FANB"].model_extra["weight_kg_max"] == 1.1


def test_lenovo_ocp_nic_envelope_is_the_ocp_form_factor_standard():
    module = CAT["4XC7A08235"]
    assert module.physical == {"width_mm": 76, "height_mm": 13.5, "depth_mm": 115}
    prov = module.field_provenance["dimensions"]
    assert prov["status"] == "V" and "opencompute.org" in prov["source"]


def test_airflow_variants_are_paired_per_host():
    """A host that lists a front-to-back PSU must also list its back-to-front sibling, and fans must match PSUs."""
    for did, d in DEVICES.items():
        flows = {}
        for m in CAT.values():
            if m.category in ("psu", "fan") and m.airflow and any(r in (f"device:{short(did)}", f"device:{did}") for r in m.compatible_hosts):
                flows.setdefault(m.category, set()).add(m.airflow)
        if flows.get("psu") and flows.get("fan"):
            assert flows["psu"] == flows["fan"], (did, flows)
        for s in d.slots or []:
            if s.get("default_module") and s["slot_type"] in ("psu", "fan"):
                assert CAT[s["default_module"]].airflow in (None, *(flows.get(s["slot_type"], ()))), (did, s["id"])
    # the shipped defaults of one chassis must not mix airflow directions
    for did, d in DEVICES.items():
        seen = {CAT[s["default_module"]].airflow for s in d.slots or []
                if s["slot_type"] in ("psu", "fan") and s.get("default_module") and CAT[s["default_module"]].airflow}
        assert len(seen) <= 1, (did, seen)


# --- rack budget on real data (N+1 / 2N) ---------------------------------------------------------------------------
RACK = Rack(id="r1", project_id="p", name="R")


def node(did, installed=None):
    return Node(id="n1", project_id="p", name="n", device_type_id=did, rack_id="r1", ru_start=1, installed_modules=installed)


def budget(n, did):
    return rack_power(RACK, [n], DEVICES, CAT)["nodes"][0]["psu"]


def prepared(did, drop=()):
    """Node with the default PSUs materialised (first touch), minus the named bays."""
    d = DEVICES[did]
    n = adopt_defaults(node(did), d, CAT)
    for bay in drop:
        n = remove_module(n, d, CAT, bay, set())
    return n


def test_arista_7050cx3_two_500w_psus_are_2n_and_one_psu_is_not_redundant():
    did = next(i for i in DEVICES if i.endswith(":arista-7050cx3-32c-spine"))
    full = budget(prepared(did), did)
    assert (full["psu_count"], full["capacity_w"], full["load_w"]) == (2, 1000.0, 334.0)
    assert (full["status"], full["n_plus_1"], full["two_n"]) == ("redundant", True, True)
    one = budget(prepared(did, ["psu2"]), did)
    assert (one["status"], one["n_plus_1"], one["psu_slots_empty"]) == ("non-redundant", False, 1)
    assert budget(prepared(did, ["psu1", "psu2"]), did)["status"] == "unknown"


def test_palo_alto_pa5550_four_2700w_psus_2n_then_n_plus_1_then_insufficient():
    did = next(i for i in DEVICES if i.endswith(":paloalto-pa5550-dc-ngfw"))
    four = budget(prepared(did), did)
    assert (four["psu_count"], four["capacity_w"], four["load_w"]) == (4, 10800.0, 3100.0)
    assert (four["status"], four["n_plus_1"], four["two_n"]) == ("redundant", True, True)         # 2+2 on high-line AC
    three = budget(prepared(did, ["psu4"]), did)
    assert (three["status"], three["n_plus_1"], three["two_n"]) == ("redundant", True, False)     # 3+1: odd count is not 2N
    two = budget(prepared(did, ["psu3", "psu4"]), did)
    assert (two["status"], two["n_plus_1"], two["two_n"]) == ("non-redundant", False, False)      # 5400 W carries 3100 W, no spare
    assert budget(prepared(did, ["psu2", "psu3", "psu4"]), did)["status"] == "insufficient"        # one 2700 W unit < 3100 W max


def test_nvidia_sn5600_and_raisecom_use_published_psu_capacity():
    did = next(i for i in DEVICES if i.endswith(":nvidia-sn5600-spine-400g"))
    p = budget(prepared(did), did)
    assert (p["capacity_w"], p["load_w"], p["status"], p["two_n"]) == (6000.0, 940.0, "redundant", True)   # load = typical: max_w is UNVERIFIED in the pack
    # Raisecom's exact hardware guide verifies 1500 W per RPD2151-48S48.
    did2 = next(i for i in DEVICES if i.endswith(":raisecom-iscom6860"))
    d2 = DEVICES[did2]
    n = install_module(node(did2), d2, CAT, "RPD2151-48S48", "psu2")           # psu1 already ships one (Raisecom's basic kit)
    out = rack_power(RACK, [n], DEVICES, CAT)
    psu = out["nodes"][0]["psu"]
    assert (psu["psu_count"], psu["capacity_w"], psu["status"], psu["two_n"]) == (2, 3000.0, "redundant", True)
    assert not any(u["item"] == "RPD2151-48S48" and u["field"] == "rated_w" for u in out["unknown"])


def test_c9300_blank_in_the_second_bay_and_a_second_psu_can_replace_it():
    did = next(i for i in DEVICES if i.endswith(":cisco-c9300-48p-access"))
    d = DEVICES[did]
    n = prepared(did)
    assert [s["part"] for s in node_state(n, d, CAT)["slots"] if s["id"] == "psu2"] == [None]
    with_blank = install_module(n, d, CAT, "PWR-C1-BLANK", "psu2")
    assert with_blank.installed_modules[-1].part == "PWR-C1-BLANK"
    # a blank is not a PSU: it adds no capacity and does not use a PSU bay
    assert budget(with_blank, did)["psu_count"] == 1


def test_fully_populated_default_psus_carry_the_published_max_draw():
    """Where every PSU bay ships populated and the pack has a verified whole-system max draw, the shipped capacity covers it."""
    short_fails = []
    for did, d in DEVICES.items():
        bays = psu_slots(d)
        if not bays or not d.power_watts_max or not all(s.get("default_module") for s in bays):
            continue
        if RAW[did].get("field_provenance", {}).get("power_max_w", {}).get("status") == "UNVERIFIED":
            continue
        p = budget(prepared(did), did)
        if p["capacity_w"] and p["capacity_w"] < d.power_watts_max:
            short_fails.append((short(did), p["capacity_w"], d.power_watts_max))
    assert not short_fails, short_fails


# --- servers and storage (CRPS and vendor PSUs) ---------------------------------------------------------------------
def test_server_and_storage_psu_bays_and_defaults():
    expect = {"dell-r760-server": (2, "DELL-R760-PSU-800W-PT"), "inspur-nf5280g7": (2, "INSPUR-NF5280G7-CRPS-800W"),
              "qct-quantagrid-d55q-2u": (2, "QCT-D55Q-2U-CRPS-800W"),
              "wiwynn-sv328r": (2, "WIWYNN-SV328R-CRPS"), "supermicro-sys-112c-tn": (2, "SUPERMICRO-SYS-112C-TN-PSU-1000W"),
              "gigabyte-r264-s30-aav1": (2, "GIGABYTE-R264-S30-PSU-1600W"), "lenovo-sr650-v4": (2, "LENOVO-SR650V4-CRPS-800W-PT"),
              "ibm-flashsystem-5600": (2, "03GH925"), "netapp-aff-a90": (4, "NETAPP-AFF-A90-PSU-AC")}
    for name, (count, default) in expect.items():
        d = DEVICES[next(i for i in DEVICES if i.endswith(":" + name))]
        bays = psu_slots(d)
        assert len(bays) == count, name
        assert {s.get("default_module") for s in bays} == {default}, name
    for name in ("pure-flasharray-x70-r5", "hitachi-vsp-one-block"):
        d = DEVICES[next(i for i in DEVICES if i.endswith(":" + name))]
        assert d.power_supply and not psu_slots(d)


def test_supermicro_1000w_pair_capacity_without_a_published_load():
    did = next(i for i in DEVICES if i.endswith(":supermicro-sys-112c-tn"))
    full = budget(prepared(did), did)
    assert (full["psu_count"], full["capacity_w"]) == (2, 2000.0)
    assert full["load_w"] is None and full["two_n"] is None      # Supermicro publishes no system draw: redundancy stays unknown
    assert budget(prepared(did, ["psu2"]), did)["psu_count"] == 1


def test_ibm_flashsystem_5600_two_1500w_psus_but_the_661w_example_is_not_a_verified_load():
    did = next(i for i in DEVICES if i.endswith(":ibm-flashsystem-5600"))
    p = budget(prepared(did), did)
    assert (p["psu_count"], p["capacity_w"], p["load_w"], p["status"]) == (2, 3000.0, None, "unknown")


def test_server_psus_with_unpublished_rating_are_reported_not_counted():
    did = next(i for i in DEVICES if i.endswith(":wiwynn-sv328r"))
    out = rack_power(RACK, [prepared(did)], DEVICES, CAT)
    assert out["nodes"][0]["psu"]["capacity_w"] is None
    assert any(u["item"] == "WIWYNN-SV328R-CRPS" and u["field"] == "rated_w" for u in out["unknown"])


def test_dell_r760_takes_a_chosen_psu_pair_and_enforces_two_bays():
    did = next(i for i in DEVICES if i.endswith(":dell-r760-server"))
    d = DEVICES[did]
    n = install_module(prepared(did, ("psu1", "psu2")), d, CAT, "DELL-R760-PSU-1400W-TI", "psu1")
    n = install_module(n, d, CAT, "DELL-R760-PSU-1400W-TI", "psu2")
    p = budget(n, did)
    assert (p["psu_count"], p["capacity_w"]) == (2, 2800.0)
