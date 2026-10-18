"""Power graph over HTTP (PWR-2a): GET /racks/{id}/power with feeds, GET /projects/{id}/power-graph, POST .../simulate."""
from __future__ import annotations

import pytest

from app.api import device_types as dt
from app.services.power_source import runtime

from tests.power_graph_support import RUNTIME, devices, ups, server

DEVS = devices(ups(), server())


async def build(client, monkeypatch, **rack_extra):
    monkeypatch.setattr(dt, "_load_enabled_pack_devices", lambda: list(DEVS.values()))
    monkeypatch.setattr(dt, "_load_enabled_pack_modules", lambda: [])
    pid = (await client.post("/api/projects", json={"name": "dc"})).json()["id"]
    rack = (await client.post("/api/racks", json={"project_id": pid, "name": "R1", **rack_extra})).json()
    ids = {}
    for ru, (key, did) in enumerate((("ua", "p:ups"), ("ub", "p:ups"), ("s1", "p:srv"), ("s2", "p:srv")), start=1):
        nid = (await client.post("/api/nodes", json={"project_id": pid, "name": key, "device_type_id": did})).json()["id"]
        placed = await client.patch(f"/api/nodes/{nid}", json={"rack_id": rack["id"], "ru_start": ru * 3, "ru_span": 2})
        assert placed.status_code == 200, placed.text
        ids[key] = nid
    wiring = [("PLN-A", "ua", "A", None), ("PLN-B", "ub", "B", None), ("ua", "s1", "A", "psu1"), ("ua", "s2", "A", "psu1"),
              ("ub", "s1", "B", "psu2"), ("ub", "s2", "B", "psu2")]
    for src, dst, side, psu in wiring:
        end = {"from_node_id": ids[src]} if src in ids else {"from_utility": src}
        r = await client.post("/api/power-feeds", json={"project_id": pid, "to_node_id": ids[dst], "side": side,
                                                         **({"to_psu": psu} if psu else {}), **end})
        assert r.status_code == 201, r.text
    return pid, rack, ids


async def test_rack_power_reports_the_feed_graph_and_keeps_its_old_fields(client, monkeypatch):
    pid, rack, ids = await build(client, monkeypatch, power_capacity_w=1000)
    out = (await client.get(f"/api/racks/{rack['id']}/power")).json()
    assert {"rack_id", "rack", "node_count", "totals", "redundancy", "nodes", "unknown", "unknown_count"} <= set(out)
    assert out["feeds_mode"] == "graph" and out["node_count"] == 4
    assert out["totals"]["max_w"] == pytest.approx(880) and out["totals"]["typical_w"] == pytest.approx(670)
    ua = next(n for n in out["nodes"] if n["node_id"] == ids["ua"])["power_source"]
    assert ua["load_basis"] == "feeds" and ua["max"]["p_out_w"] == 400
    assert ua["max"]["runtime"]["runtime_min"] == runtime(RUNTIME, 3000, 400, 0)["runtime_min"]
    assert out["feed_redundancy"] == {"2N": 2, "N+1": 0, "N": 0, "unfed": 0}
    assert out["ab_balance"]["max"]["status"] == "balanced" and out["spof"] == []
    assert out["headroom"]["power"]["status"] == "low" and [w["code"] for w in out["warnings"]] == ["power_headroom_low"]
    s1 = next(n for n in out["nodes"] if n["node_id"] == ids["s1"])
    assert s1["feeds"]["status"] == "2N" and s1["feeds"]["state"] == "mains"


async def test_project_power_graph_view(client, monkeypatch):
    pid, rack, ids = await build(client, monkeypatch)
    g = (await client.get(f"/api/projects/{pid}/power-graph")).json()
    assert g["cycle"] is None and len(g["nodes"]) == 4 and len(g["feeds"]) == 6
    assert g["summary"] == {"consumers": 2, "2N": 2, "N+1": 0, "N": 0, "single_fed": 0, "spof": 0, "unfed": 0}
    ua = next(n for n in g["nodes"] if n["node_id"] == ids["ua"])
    assert ua["kind"] == "ups" and ua["state"] == "mains" and ua["max"]["p_in_w"] == pytest.approx(400 / 0.95 + 20, abs=1e-3)
    assert {u["name"] for u in g["utilities"]} == {"PLN-A", "PLN-B"}
    assert g["heat_by_rack"] == [{"rack_id": rack["id"], "typical_w": 70.0, "max_w": 80.0,
                                  "typical_btu_h": round(70 * 3.412, 1), "max_btu_h": round(80 * 3.412, 1)}]
    assert (await client.get("/api/projects/nope/power-graph")).status_code == 404


async def test_failure_simulation_endpoint(client, monkeypatch):
    pid, rack, ids = await build(client, monkeypatch)
    url = f"/api/projects/{pid}/power-graph/simulate"
    sim = await client.post(url, json={"fail_nodes": [ids["ua"]]})
    assert sim.status_code == 200, sim.text
    body = sim.json()
    assert {n["node_id"] for n in body["lost_power"]} == {ids["ua"]} and {n["node_id"] for n in body["single_fed"]} == {ids["s1"], ids["s2"]}
    ub = next(u for u in body["units"] if u["node_id"] == ids["ub"])
    assert ub["load_w"]["max"] == 800 and ub["runtime_min"]["max"] == runtime(RUNTIME, 3000, 800, 0)["runtime_min"]
    cut = await client.post(url, json={"fail_utilities": ["PLN-A"]})
    assert [b["node_id"] for b in cut.json()["on_battery"]] == [ids["ua"]] and cut.json()["lost_power"] == []
    assert (await client.post(url, json={})).json()["error"]["code"] == "nothing_to_fail"
    ghost = await client.post(url, json={"fail_nodes": ["ghost"]})
    assert ghost.status_code == 404 and ghost.json()["error"]["code"] == "unknown_failure_target"
    # a simulation changes nothing: the live graph still has every feed
    assert len((await client.get("/api/power-feeds", params={"project_id": pid})).json()) == 6
