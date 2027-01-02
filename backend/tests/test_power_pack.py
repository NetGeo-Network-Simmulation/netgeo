"""The shipped ``power`` pack (PWR-1 batch 1): cross-file integrity and the schema rules on real data."""
from __future__ import annotations

import pytest

from app.api import device_types as dt
from app.api.modules import load_catalog
from app.models import Node, Rack
from app.services.modules import ModuleError, install_module
from app.services.power_source import runtime
from app.services.rack_power import rack_power

DEVICES = {d.id: d for d in dt._load_enabled_pack_devices() if d.id.startswith("power:")}
CAT = load_catalog()
POWER_MODULES = {p: m for p, m in CAT.items() if m.pack_id == "power"}
GXT5 = DEVICES["power:vertiv-liebert-gxt5-3000irt2uxl"]
UPS = {"vertiv-liebert-gxt5-3000irt2uxl", "apc-srtl3krm1uic", "apc-srt5krmxli", "apc-smt3000rmi2uc", "cyberpower-ol3000ertxl2u",
       "cyberpower-ol3000rtxl2u", "delta-modulon-dph-80k", "huawei-ups5000-e-120k-fm",
       "eaton-5px1500rtng2", "eaton-9px3000rt", "eaton-9px3000irt2u"}


def node(did, nid="n", ru=1):
    return Node(id=nid, project_id="p", name=nid, device_type_id=did, rack_id="r1", ru_start=ru)


def test_pack_devices_are_power_category_without_chassis_asset():
    assert len(DEVICES) == 23 and len(POWER_MODULES) == 18
    for d in DEVICES.values():
        assert d.category == "power" and d.power_source and d.chassis_asset is None, d.id
    kinds = {d.power_source["kind"] for d in DEVICES.values()}
    assert kinds == {"ups", "pdu", "ats", "rectifier-plant", "inverter", "battery", "dc-pdu"}
    assert {i.split(":", 1)[1] for i, d in DEVICES.items() if d.power_source["kind"] == "ups"} == UPS


def test_every_module_has_a_real_host_and_every_ebm_part_resolves_back():
    for part, m in POWER_MODULES.items():
        hosts = [h for h in m.compatible_hosts]
        assert hosts, part                                              # never "any host" for power parts
        for ref in hosts:
            assert ref.removeprefix("device:") in DEVICES, (part, ref)
    for d in DEVICES.values():
        for pn in (d.battery or {}).get("ebm", {}).get("pn", []):
            assert pn in CAT and f"device:{d.id}" in CAT[pn].compatible_hosts, (d.id, pn)
        for s in d.slots or []:
            if s.get("default_module"):
                assert s["default_module"] in CAT and CAT[s["default_module"]].category in s["accepts"], (d.id, s["id"])


def test_gxt5_runtime_table_matches_the_vendor_rows():
    t = GXT5.battery["runtime_table"]
    assert dict(map(tuple, t["0"]))[10] == 78.9 and dict(map(tuple, t["1"]))[100] == 19.1 and dict(map(tuple, t["2"]))[50] == 89.6
    assert runtime(GXT5.battery, GXT5.power_source["rated_w"], 1500, 1)["runtime_min"] == 47.5
    ebc = CAT["GXT5-EBC72VRT2U"]
    one = runtime({**GXT5.battery, "runtime_table": {"0": t["0"]}}, 3000, 3000, 1, ebc.battery["strings"])
    assert one["runtime_min"] == pytest.approx(19.1, rel=0.02)          # string rule reproduces the 1-EBC vendor row


def test_ebm_install_exact_part_and_max_count_on_real_devices():
    n = node(GXT5.id)
    for i in range(10):
        n = install_module(n, GXT5, CAT, "GXT5-EBC72VRT2U")
    assert len(n.installed_modules) == 10
    with pytest.raises(ModuleError) as over:
        install_module(n, GXT5, CAT, "GXT5-EBC72VRT2U")
    assert over.value.code == "no_free_slot"
    for wrong in ("SRT192RMBP", "BP72V60ART2U", "BPE72V60ART2U"):         # other vendors' packs, even at the same 72 V
        with pytest.raises(ModuleError) as err:
            install_module(node(GXT5.id), GXT5, CAT, wrong)
        assert err.value.code == "host_incompatible", wrong
    ol = DEVICES["power:cyberpower-ol3000ertxl2u"]
    with pytest.raises(ModuleError):                                      # the 120 V model's pack is not the 230 V model's
        install_module(node(ol.id), ol, CAT, "BP72V60ART2U")
    assert install_module(node(ol.id), ol, CAT, "BPE72V60ART2U").installed_modules[0].slot_id == "ebm1"


def test_nmc_cards_and_rectifier_modules_take_their_slots():
    smt = DEVICES["power:apc-smt3000rmi2uc"]
    assert install_module(node(smt.id), smt, CAT, "AP9641").installed_modules[0].slot_id == "card1"
    with pytest.raises(ModuleError):
        install_module(node(smt.id), smt, CAT, "RMCARD205")               # CyberPower card, not APC's
    plant = DEVICES["power:vertiv-netsure-7100-17k5"]
    n = node(plant.id)
    for _ in range(5):
        n = install_module(n, plant, CAT, "R48-3500e3")
    with pytest.raises(ModuleError) as full:
        install_module(n, plant, CAT, "R48-3500e3")
    assert full.value.code == "no_free_slot"
    with pytest.raises(ModuleError):
        install_module(node(plant.id), plant, CAT, "R48-3500e")           # that one belongs to the PSS4850 shelf


def test_huawei_pm30k_uses_the_real_bom_and_fills_four_verified_bays():
    ups = DEVICES["power:huawei-ups5000-e-120k-fm"]
    module = CAT["02312TMX"]
    assert module.physical == {"ru": 2, "width_mm": 442, "depth_mm": 620, "height_mm": 86, "weight_kg": 21}
    n = node(ups.id)
    for slot in ("pm1", "pm2", "pm3", "pm4"):
        n = install_module(n, ups, CAT, "02312TMX")
        assert n.installed_modules[-1].slot_id == slot
    with pytest.raises(ModuleError) as full:
        install_module(n, ups, CAT, "02312TMX")
    assert full.value.code == "no_free_slot"


def test_delta_dph20_uses_the_real_sku_and_verified_exact_sku_envelope():
    ups = DEVICES["power:delta-modulon-dph-80k"]
    module = CAT["3915102002-S"]
    assert module.physical == {"ru": 2, "width_mm": 445, "depth_mm": 576, "height_mm": 88, "weight_kg": 18}
    assert module.hot_swap is True
    assert "DELTA-DPH-POWER-MODULE-20KW" not in CAT
    n = node(ups.id)
    for slot in ("pm1", "pm2", "pm3", "pm4"):
        n = install_module(n, ups, CAT, "3915102002-S")
        assert n.installed_modules[-1].slot_id == slot
    with pytest.raises(ModuleError) as full:
        install_module(n, ups, CAT, "3915102002-S")
    assert full.value.code == "no_free_slot"


def test_rack_heat_with_real_ups_pdu_and_plant():
    it = dt.DeviceType(id="lab:it", name="it", power_watts_idle=1000, power_watts_max=2000, power_provenance={"typical_w": "V", "max_w": "V"})
    devices = {**DEVICES, "lab:it": it}
    rack = Rack(id="r1", project_id="p", name="R1")
    pdu = DEVICES["power:raritan-px4-5161-e7m27"]
    out = rack_power(rack, [node("lab:it", "it", 20), node(pdu.id, "pdu", 1)], devices, CAT)
    assert out["totals"]["max_w"] == 2000.0 and out["unknown_count"] == 0       # a PDU adds no heat
    ups = rack_power(rack, [node("lab:it", "it", 20), node(GXT5.id, "ups", 1)], devices, CAT)
    # the mode-less peak point is the 94 % online efficiency (98 % is ECO, a different mode): loss 6 % of 2000 W
    assert ups["totals"]["max_w"] == pytest.approx(2000 + 0.06 * 2000)
    assert ups["nodes"][0]["power_source"]["max"]["heat_w"] == pytest.approx(0.06 * 2000)
    ol = rack_power(rack, [node("lab:it", "it", 20), node("power:cyberpower-ol3000ertxl2u", "ol", 1)], devices, CAT)
    assert {u["reason"] for u in ol["unknown"]} == {"no-efficiency-points"}     # only the ECO efficiency is published
    plant = DEVICES["power:vertiv-netsure-7100-17k5"]
    n = node(plant.id, "plant", 1)
    for _ in range(2):
        n = install_module(n, plant, CAT, "R48-3500e3")
    p = rack_power(rack, [node("lab:it", "it", 20), n], devices, CAT)
    assert p["nodes"][0]["power_source"]["max"]["basis"] == "modules" and p["nodes"][0]["power_source"]["max"]["units"] == 2
