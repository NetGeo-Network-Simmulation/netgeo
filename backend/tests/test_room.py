"""Room equipment works together, on real products, and takes the network with it when the power is gone."""
from __future__ import annotations

import pytest

from app.models.schemas import SiteRoom
from app.services.room import room_state, runtime_min
from app.services.room_products import products

COOLER = {"kind": "cooler"}
UPS = {"kind": "ups"}
BATTERY = {"kind": "battery"}


def room(items, **kw) -> SiteRoom:
    return SiteRoom(width_m=4.8, depth_m=4.8, items=[{"id": str(n), "x": 0, "z": 0, **i} for n, i in enumerate(items)], **kw)


def state(items, load=4000, **kw):
    return room_state(room(items, **kw), load, 200, 2)


def test_runtime_is_careful_and_falls_faster_than_the_load_rises():
    one = runtime_min([(9600, "vrla")], 4000)
    assert one == pytest.approx(60 * 9600 * 0.8 * 0.9 * 0.8 * 0.65 / 4000, rel=0.12)
    assert runtime_min([(9600, "vrla")], 8000) < one / 2
    assert runtime_min([(9600, "lfp")], 4000) > one
    assert runtime_min([(9600, "vrla")], 0) is None


def test_every_product_is_sourced_and_the_own_design_is_computed():
    for p in products().values():
        assert p["sources"] and p["vendor"] and p["weight_kg"] > 0 and (p.get("wall") or p["derived"]["floor_load_kg_m2"] > 0), p["id"]
    own = products()["netgeo-ng-bs32"]
    assert own["energy_wh"] == round(32 * 12 * 98.4) and own["nominal_v"] == 384 and {"energy_wh", "weight_kg", "ventilation_m3h"} <= set(own["computed"])
    assert own["weight_kg"] == pytest.approx(32 * 34.9 + 95, abs=20)
    assert own["ventilation_m3h"] == pytest.approx(0.05 * 192 * 98.4 / 1000, abs=0.01)   # IEC 62485-2
    # the vendor's own figure for the HPL P1 (210 kW, 13.5 min when new) is above ours, which counts ageing and depth of discharge
    assert 6 < runtime_min([(51200, "lfp")], 210000) < 13.5


def test_mains_failure_runs_on_battery_until_it_is_empty():
    ok, dark = state([COOLER, UPS, BATTERY]), state([COOLER, UPS, BATTERY], mains=False)
    assert (ok["status"], ok["room_c"], ok["power"]["source"], ok["power"]["status"]) == ("N", 22, "mains", "N")
    assert (dark["power"]["source"], dark["room_c"], dark["status"]) == ("battery", None, "off")
    assert [i["state"] for i in dark["items"]] == ["no-power", "battery", "battery"]
    full = dark["power"]["runtime_min"]
    later = state([COOLER, UPS, BATTERY], mains=False, outage_min=full / 2)
    assert later["power"]["left_min"] == pytest.approx(full / 2, abs=0.2) and later["power"]["source"] == "battery"
    assert state([COOLER, UPS, BATTERY], mains=False, outage_min=full + 1)["power"]["source"] == "none"


@pytest.mark.parametrize("items", [[COOLER], [COOLER, UPS], [UPS | {"on": False}, BATTERY], [UPS, BATTERY | {"on": False}]])
def test_no_power_without_a_working_ups_and_battery(items):
    out = state(items, mains=False)
    assert out["power"]["source"] == "none" and out["power"]["runtime_min"] is None and out["load_w"] == 0


def test_every_switch_and_model_changes_the_result():
    assert state([COOLER, COOLER])["status"] == "N+1" and state([COOLER, COOLER | {"on": False}])["status"] == "N"
    assert state([COOLER | {"model": "vertiv-pdx-px029"}])["capacity_w"] == 26800
    assert state([UPS, UPS])["power"]["status"] == "N+1" and state([UPS], load=90000)["power"]["status"] == "overload"
    assert state([UPS | {"model": "huawei-ups5000-e-120k"}], load=90000)["power"]["status"] == "N"
    assert state([{"kind": "inrow"}])["capacity_w"] == 21600 and state([{"kind": "inrow", "capacity_w": 9000}])["capacity_w"] == 9000
    assert state([COOLER | {"setpoint_c": 30}])["warnings"] and not state([COOLER])["warnings"]


async def test_the_network_goes_down_with_the_room_and_comes_back(client):
    pid = (await client.post("/api/projects", json={"name": "dc"})).json()["id"]
    site = (await client.post("/api/sites", json={"project_id": pid, "name": "HQ"})).json()["id"]
    rack = (await client.post("/api/racks", json={"project_id": pid, "name": "R", "site_id": site})).json()["id"]
    ids = []
    for u in (1, 2, 3):
        ids.append((await client.post("/api/nodes", json={"project_id": pid, "name": f"r{u}", "kind": "router"})).json()["id"])
        await client.patch(f"/api/nodes/{ids[-1]}", json={"rack_id": rack, "ru_start": u, "ru_span": 1})
    await client.post(f"/api/nodes/{ids[2]}/power", json={"state": "off"})   # switched off by hand: the room must not wake it

    async def play(items=(), **kw):
        body = {"width_m": 4.8, "depth_m": 4.8, "items": [{"id": str(n), "x": 0, "z": 0, **i} for n, i in enumerate(items)], **kw}
        out = await client.patch(f"/api/sites/{site}", json={"room": body})
        assert out.status_code == 200, out.text
        return [n["power_state"] for i in ids for n in (await client.get(f"/api/projects/{pid}/topology")).json()["nodes"] if n["id"] == i]

    assert await play([UPS, BATTERY], mains=False) == ["on", "on", "off"]      # carried by the battery
    assert await play([UPS], mains=False) == ["off", "off", "off"]
    assert (await client.get(f"/api/sites/{site}/cooling")).json()["down"] == 2
    assert await play([UPS], mains=False, dark=[]) == ["off", "off", "off"]    # the client cannot make it forget them
    assert await play([UPS], mains=True) == ["on", "on", "off"]
    assert len((await client.get("/api/room-equipment")).json()) >= 7


def test_a_generator_carries_the_coolers_until_its_tank_is_empty():
    gen, ats = {"kind": "genset"}, {"kind": "ats"}
    from app.services.room import fuel_min
    p33 = products()["fgwilson-p33-3"]
    assert fuel_min([p33], 24000) == pytest.approx(60 * 71 / 7.0) and fuel_min([p33], 5000) == pytest.approx(60 * 71 / 3.8)
    assert fuel_min([p33], 30000) == 0 and fuel_min([p33, p33], 30000) > 0
    out = state([COOLER, UPS, BATTERY, gen, ats], mains=False, outage_min=60)
    assert (out["power"]["source"], out["status"], out["room_c"]) == ("genset", "N", 22) and out["items"][3]["state"] == "on"
    fuel = out["power"]["fuel_min"]
    later = state([COOLER, UPS, BATTERY, gen, ats], mains=False, outage_min=fuel + 1)
    assert later["power"]["source"] == "battery" and later["status"] == "off" and later["items"][3]["state"] == "no-fuel"
    end = state([COOLER, UPS, BATTERY, gen, ats], mains=False, outage_min=fuel + later["power"]["runtime_min"] + 1)
    assert end["power"]["source"] == "none" and end["power"]["dead_since_min"] == pytest.approx(fuel + later["power"]["runtime_min"], abs=0.2)
    assert state([gen, ats], mains=True)["items"][0]["state"] == "standby"
    assert any("restart" in w for w in state([gen, ats], mains=False)["warnings"])


def test_a_generator_reaches_the_room_through_a_transfer_switch():
    sheet = products()["netgeo-ng-ats100"]
    assert sheet["rated_w"] == round(3 ** 0.5 * 400 * 100 * 0.8) and sheet["weight_kg"] == pytest.approx(17.3, abs=0.1) and {"rated_w", "weight_kg"} == set(sheet["computed"])
    base, ats = [COOLER, UPS, BATTERY, {"kind": "genset"}], {"kind": "ats"}
    for items in (base, [*base, {**ats, "on": False}]):
        out = state(items, mains=False)
        assert out["power"]["source"] == "battery" and out["items"][3]["state"] == "not-connected"
        assert any("transfer switch" in w for w in out["warnings"]) and any("not connected" in w for w in out["warnings"])
    out = state([*base, ats], mains=False)
    assert out["power"]["source"] == "genset" and out["items"][4]["state"] == "genset" and 0 < out["items"][4]["load_pct"] < 20
    big = [COOLER, UPS, UPS, *[{"kind": "genset", "model": "fgwilson-p50-3"}] * 2]
    small = state([*big, ats], load=45000, mains=False)
    assert any("passes 55 kW" in w for w in small["warnings"]) and small["items"][5]["state"] == "overload"
    assert state([*big, ats, ats], load=45000, mains=False)["power"]["source"] == "genset"


def test_a_cooler_without_a_stated_input_counts_its_share_by_the_rule():
    from app.services.room import fuel_min
    out = state([COOLER, {"kind": "inrow"}, {"kind": "genset"}, {"kind": "ats"}], load=15000, mains=False)
    # the in-row states 800 W; the room cooler states none, so half of the heat / COP 3 is its share
    assert out["power"]["fuel_min"] == pytest.approx(fuel_min([products()["fgwilson-p33-3"]], 15000 + 800 + 15000 / 3 / 2), abs=0.1)


def test_a_rack_lives_on_its_own_batteries_only_as_long_as_they_last():
    from types import SimpleNamespace

    from app.api.physical import own_runtime_min
    lfp = SimpleNamespace(power_source={"kind": "battery"}, battery={"chemistry": "LiFePO4", "nominal_v": 48, "ah": 50})
    assert own_runtime_min([(None, lfp)] * 3, 1000, {"nodes": []}) == pytest.approx(runtime_min([(7200, "lfp")], 1000))
    assert own_runtime_min([(None, None)], 1000, {"nodes": [{"power_source": {"max": {"runtime": {"runtime_min": 12.5}}}}]}) == 12.5
    assert own_runtime_min([], 1000, {"nodes": []}) is None


async def test_racks_stand_in_the_rows_of_their_room(client):
    pid = (await client.post("/api/projects", json={"name": "rows"})).json()["id"]
    site = (await client.post("/api/sites", json={"project_id": pid, "name": "HQ"})).json()
    rows = [{"id": "a", "z": -1.2, "turn": 0}, {"id": "b", "z": 1.2, "turn": 180}]
    saved = await client.patch(f"/api/sites/{site['id']}", json={"room": {"width_m": 6, "depth_m": 7.2, "rows": rows}})
    assert saved.json()["room"]["rows"] == rows
    rack = (await client.post("/api/racks", json={"project_id": pid, "site_id": site["id"], "name": "R1"})).json()
    assert rack["row_id"] is None   # the first row
    assert (await client.patch(f"/api/racks/{rack['id']}", json={"row_id": "b"})).json()["row_id"] == "b"
    askew = {"width_m": 6, "depth_m": 7.2, "rows": [{"id": "a", "z": 0, "turn": 90}]}
    assert (await client.patch(f"/api/sites/{site['id']}", json={"room": askew})).status_code == 422


async def test_a_save_based_on_an_older_room_is_refused(client):
    pid = (await client.post("/api/projects", json={"name": "two people"})).json()["id"]
    url = f"/api/sites/{(await client.post('/api/sites', json={'project_id': pid, 'name': 'HQ'})).json()['id']}"
    mine = (await client.patch(url, json={"room": {"width_m": 6, "depth_m": 6}})).json()["room"]
    theirs = await client.patch(url, json={"room": {**mine, "width_m": 7.2}})
    assert theirs.status_code == 200 and theirs.json()["room"]["rev"] == mine["rev"] + 1
    late = await client.patch(url, json={"room": {**mine, "depth_m": 7.2}})
    assert late.status_code == 409 and (await client.get(url)).json()["room"]["width_m"] == 7.2
    assert (await client.patch(url, json={"name": "Head office"})).status_code == 200


def test_cold_air_has_to_come_through_the_tile_in_front_of_each_rack():
    from app.services.cooling import tile_flow_m3s
    from app.services.room import room_state
    loads = {"R1": 2000.0, "R2": 9000.0}

    def air(tile=None, items=(COOLER,)):
        return room_state(room(items, floor_tile=tile), 11000, 200, 2, loads)
    out = air()
    # the maker's figure and the orifice equation agree for the 25 % open panel
    assert out["air"]["tile_m3h"] == pytest.approx(tile_flow_m3s(12.5, 0.25, 1.2) * 3600, rel=0.02)
    assert out["air"]["need_m3h"] == pytest.approx(11000 / (1.19 * 1006 * 12) * 3600, rel=0.01)
    assert [w for w in out["warnings"] if "floor tile" in w] == [next(w for w in out["warnings"] if w.startswith("R2 needs"))]
    assert not any("floor tile" in w for w in air("tate-directaire")["warnings"])
    assert air(items=({"kind": "inrow"},))["air"] is None and air(items=())["air"] is None
