"""Room equipment works together: cooling, UPS and batteries, with and without mains."""
from __future__ import annotations

import pytest

from app.api.device_types import DeviceType
from app.models.schemas import SiteRoom
from app.services.room import room_state, runtime_min


def room(items, **kw) -> SiteRoom:
    return SiteRoom(width_m=4.8, depth_m=4.8, items=[{"id": str(n), "x": 0, "z": 0, **i} for n, i in enumerate(items)], **kw)


COOLER = {"kind": "cooler", "capacity_w": 9000}
UPS = {"kind": "ups", "rated_w": 6000}
BATTERY = {"kind": "battery", "energy_wh": 9600}


def state(items, load=4000, devices=None, **kw):
    return room_state(room(items, **kw), load, 200, 2, devices or {})


def test_runtime_is_careful_and_falls_faster_than_the_load_rises():
    one = runtime_min([(9600, "vrla")], 4000)
    assert one == pytest.approx(60 * 9600 * 0.8 * 0.9 * 0.8 * 0.65 / 4000, rel=0.12)   # around an hour at 60-70 % usable
    assert runtime_min([(9600, "vrla")], 8000) < one / 2                                # high rate costs extra
    assert runtime_min([(9600, "lfp")], 4000) > one
    assert runtime_min([(9600, "vrla")], 0) is None


def test_mains_failure_runs_on_battery_and_stops_the_coolers():
    ok, dark = state([COOLER, UPS, BATTERY]), state([COOLER, UPS, BATTERY], mains=False)
    assert (ok["status"], ok["room_c"], ok["power"]["source"], ok["power"]["status"]) == ("N", 22, "mains", "N")
    assert (dark["power"]["source"], dark["room_c"], dark["status"]) == ("battery", None, "off")
    assert [i["state"] for i in dark["items"]] == ["no-power", "battery", "battery"]
    assert dark["power"]["runtime_min"] == ok["power"]["runtime_min"] > 0 and dark["hold_min"]


@pytest.mark.parametrize("items", [[COOLER], [COOLER, UPS], [UPS | {"on": False}, BATTERY], [UPS | {"rated_w": 3000}, BATTERY], [UPS, BATTERY | {"on": False}]])
def test_no_power_without_a_working_ups_and_battery(items):
    out = state(items, mains=False)
    assert out["power"]["source"] == "none" and out["power"]["runtime_min"] is None and out["load_w"] == 0


def test_every_switch_changes_the_result():
    assert state([COOLER, COOLER])["status"] == "N+1" and state([COOLER, COOLER | {"on": False}])["status"] == "N"
    assert state([UPS, UPS])["power"]["status"] == "N+1" and state([UPS])["ups_loss_w"] == pytest.approx(0.04 * 6000 + 0.05 * 4000)
    assert state([COOLER | {"setpoint_c": 30}])["warnings"] and not state([COOLER])["warnings"]
    big = DeviceType(id="p:big", name="Big", power_source={"kind": "ups", "rated_w": 80000})
    assert state([UPS | {"device_type_id": "p:big"}], devices={"p:big": big})["power"]["rated_w"] == 80000
    assert state([{"kind": "ups"}])["items"][0]["state"] == "setup"
