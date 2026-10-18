"""Power-source runtime interpolation and loss heat (app/services/power_source.py, GET /api/racks/{id}/power).

The runtime rows are the Vertiv Liebert GXT5-3000IRT2UXL tables (user guide Tables 7-14), the richest vendor table on record.
"""
from __future__ import annotations

import copy

import pytest

from app.api.device_types import DeviceType
from app.models import InstalledModule, Node, Rack
from app.services.modules import ModuleType
from app.services.power_source import runtime, source_heat
from app.services.rack_power import rack_power

LOADS = list(range(10, 101, 10))
GXT5 = {
    "chemistry": "vrla-agm", "nominal_v": 72, "strings": 1,
    "runtime_table": {
        "0": [[p, m] for p, m in zip(LOADS, [78.9, 36.7, 21.9, 14.9, 10.8, 8.3, 6.4, 5.1, 4.1, 3.3])],
        "1": [[p, m] for p, m in zip(LOADS, [260.2, 136.3, 88.4, 63.3, 47.5, 38.8, 31.4, 26.2, 22.4, 19.1])],
        "2": [[10, 457.8], [50, 89.6], [100, 38.7]],        # only these three are printed in the source
    },
    "ebm": {"pn": ["GXT5-EBC72VRT2U"], "max": 10},
}
RATED = 3000


def without(table_key):
    b = copy.deepcopy(GXT5)
    del b["runtime_table"][table_key]
    return b


def test_vendor_table_rows_are_returned_exactly():
    assert runtime(GXT5, RATED, 3000, 0)["runtime_min"] == 3.3
    one = runtime(GXT5, RATED, 1500, 1)
    assert (one["runtime_min"], one["status"]) == (47.5, "vendor-table")
    assert runtime(GXT5, RATED, 1500, 2)["runtime_min"] == 89.6


def test_interpolation_between_rows_is_monotone_and_close():
    mid = runtime(GXT5, RATED, 750, 0)                      # 25 % between 20 % (36.7) and 30 % (21.9)
    assert 21.9 < mid["runtime_min"] < 36.7 and mid["status"] == "vendor-table"
    assert mid["runtime_min"] == pytest.approx(36.7 * (25 / 20) ** (__import__("math").log(21.9 / 36.7) / __import__("math").log(30 / 20)), abs=0.01)


def test_string_rule_reproduces_the_vendor_rows_within_a_few_percent():
    one = runtime(without("1"), RATED, 3000, 1, ebm_strings=2)          # N = 3 strings, 1000 W per string
    assert one["status"] == "derived-string-rule"
    assert one["runtime_min"] == pytest.approx(19.1, rel=0.02)           # vendor row, 1 EBC at 100 %
    two = runtime(without("2"), RATED, 3000, 2, ebm_strings=2)           # N = 5 strings
    assert two["runtime_min"] == pytest.approx(38.7, rel=0.06)           # vendor row, 2 EBC at 100 %


def test_no_table_or_unreachable_ebm_count_is_unverified_never_a_number():
    assert runtime(None, RATED, 1000)["status"] == "unverified"
    assert runtime({"chemistry": "vrla-agm", "nominal_v": 72}, RATED, 1000)["runtime_min"] is None
    assert runtime(GXT5, None, 1000)["status"] == "unverified"
    three = runtime(GXT5, RATED, 1000, 3)                                # no table for 3 EBM and no EBM string count
    assert (three["runtime_min"], three["status"], three["reason"]) == (None, "unverified", "no-table-for-ebm-count")
    only_one = {**GXT5, "runtime_table": {"1": GXT5["runtime_table"]["1"]}}
    assert runtime(only_one, RATED, 1000, 0)["status"] == "unverified"


def test_outside_the_table_is_not_extrapolated():
    light = runtime(GXT5, RATED, 150, 0)                                 # 5 %, below the 10 % row
    assert (light["runtime_min"], light["status"], light["lower_bound_min"]) == (None, "out-of-range", 78.9)
    over = runtime(GXT5, RATED, 3600, 0)
    assert (over["runtime_min"], over["reason"]) == (None, "above-table-range")
    assert runtime(GXT5, RATED, 0, 0)["runtime_min"] is None


# --- heat --------------------------------------------------------------------------------------------------------
def test_heat_formula_flat_peak_curve_and_idle_loss():
    ups = {"kind": "ups", "rated_w": 3000, "efficiency_points": [{"load_pct": 100, "eta": 0.94}]}
    h = source_heat(ups, 2000)
    assert h["heat_w"] == pytest.approx(120.0) and h["complete"] is False       # a single peak point is a lower bound
    curve = {"kind": "ups", "rated_w": 1000, "idle_loss_w": 10,
             "efficiency_points": [{"load_pct": 50, "eta": 0.96}, {"load_pct": 100, "eta": 0.94}]}
    h = source_heat(curve, 750)                                                # 75 %: eta 0.95
    assert h["eta"] == pytest.approx(0.95) and h["heat_w"] == pytest.approx(0.05 * 750 + 10) and h["complete"] is True


def test_heat_modes_pdu_and_missing_data():
    two = {"kind": "inverter", "rated_w": 2400, "heat_mode": "dc",
           "efficiency_points": [{"load_pct": 100, "eta": 0.963, "mode": "ac"}, {"load_pct": 100, "eta": 0.935, "mode": "dc"}]}
    assert source_heat(two, 1000)["eta"] == 0.935                              # the declared mode, not the best one
    assert source_heat({"kind": "pdu", "rated_w": 5000}, 3000) == {"heat_w": 0.0, "basis": "ignored", "complete": True, "p_out_w": 3000}
    none = source_heat({"kind": "ups", "rated_w": 3000}, 1000)
    assert none["heat_w"] is None and none["reason"] == "no-efficiency-points"


def test_plant_heat_comes_from_the_installed_rectifier_modules():
    rect = {"kind": "rectifier", "rated_w": 3500, "idle_loss_w": 11,
            "efficiency_points": [{"load_pct": 25, "eta": 0.9528}, {"load_pct": 50, "eta": 0.96}, {"load_pct": 75, "eta": 0.9548}]}
    h = source_heat({"kind": "rectifier-plant"}, 8750, [rect] * 5)             # 1750 W per module = 50 %
    assert h["basis"] == "modules" and h["units"] == 5
    assert h["heat_w"] == pytest.approx(5 * (0.04 * 1750 + 11))
    assert source_heat({"kind": "rectifier-plant"}, 8750)["heat_w"] is None     # no modules, no curve: unknown


# --- rack integration ---------------------------------------------------------------------------------------------
RACK = Rack(id="r1", project_id="p", name="R1")
UPS_DEV = DeviceType(
    id="power:ups", name="UPS", vendor="Acme", category="power", battery=GXT5,
    power_source={"kind": "ups", "rated_w": RATED, "efficiency_points": [{"load_pct": 100, "eta": 0.94}]},
    slots=[{"id": f"ebm{i}", "slot_type": "ebm", "accepts": ["battery-module"]} for i in range(1, 11)])
IT_DEV = DeviceType(id="lab:sw", name="sw", power_watts_idle=500, power_watts_max=1000,
                    power_provenance={"typical_w": "V", "max_w": "V"})
EBM = ModuleType.model_validate({"part": "GXT5-EBC72VRT2U", "category": "battery-module",
                                 "battery": {"chemistry": "vrla-agm", "nominal_v": 72, "strings": 2},
                                 "field_provenance": {"battery": {"status": "V", "source": "x"}}})


def node(nid, did, installed=None, ru=1):
    return Node(id=nid, project_id="p", name=nid, device_type_id=did, rack_id="r1", ru_start=ru, installed_modules=installed)


def rack(ebm=0):
    inst = [InstalledModule(part="GXT5-EBC72VRT2U", slot_id=f"ebm{i + 1}") for i in range(ebm)]
    return rack_power(RACK, [node("it", "lab:sw", ru=10), node("ups", "power:ups", inst, ru=1)],
                      {"power:ups": UPS_DEV, "lab:sw": IT_DEV}, {EBM.part: EBM})


def test_ups_in_a_rack_adds_its_loss_heat_and_the_it_load_is_not_counted_twice():
    out = rack()
    by = {r["node_id"]: r for r in out["nodes"]}
    assert by["ups"]["power_source"]["typical"]["heat_w"] == pytest.approx(0.06 * 500)
    assert by["ups"]["power_source"]["max"]["heat_w"] == pytest.approx(0.06 * 1000)
    assert out["totals"]["typical_w"] == pytest.approx(500 + 30) and out["totals"]["max_w"] == pytest.approx(1000 + 60)
    assert out["totals"]["max_btu_h"] == round(1060 * 3.412, 1)
    assert out["unknown_count"] == 0 and by["ups"]["psu"]["status"] == "unmodeled"


def test_rack_runtime_follows_installed_ebm_count():
    assert rack()["nodes"][0]["power_source"]["max"]["runtime"]["runtime_min"] == runtime(GXT5, RATED, 1000, 0)["runtime_min"]
    one = rack(1)["nodes"][0]["power_source"]
    assert one["ebm_installed"] == 1 and one["max"]["runtime"]["runtime_min"] == runtime(GXT5, RATED, 1000, 1)["runtime_min"]
    three = rack(3)["nodes"][0]["power_source"]["max"]["runtime"]                  # no vendor table for 3 EBM: string rule
    assert three["status"] == "out-of-range" and three["lower_bound_min"] == 78.9   # 1000 W / 7 strings is below the 10 % row
    heavy = runtime(GXT5, RATED, 3000, 3, ebm_strings=2)                           # 3000 W / 7 strings = 14.3 %
    assert heavy["status"] == "derived-string-rule" and heavy["runtime_min"] > runtime(GXT5, RATED, 3000, 2)["runtime_min"]


def test_source_without_efficiency_data_is_reported_unknown_not_counted():
    bare = UPS_DEV.model_copy(update={"power_source": {"kind": "ups", "rated_w": RATED}, "battery": None})
    out = rack_power(RACK, [node("it", "lab:sw", ru=2), node("ups", "power:ups")], {"power:ups": bare, "lab:sw": IT_DEV}, {})
    assert out["totals"]["typical_w"] == 500.0
    assert {(u["item"], u["field"], u["reason"]) for u in out["unknown"]} == {
        ("power:ups", "heat_w (typical)", "no-efficiency-points"), ("power:ups", "heat_w (max)", "no-efficiency-points")}
