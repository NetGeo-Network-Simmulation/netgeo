"""Rack air cooling against published reference values."""
from __future__ import annotations

import pytest

from app.services.cooling import (
    CFM_PER_M3S,
    air_density,
    airflow_m3s,
    rack_cooling,
    room_cooling,
    tile_flow_m3s,
)


def test_air_density_matches_the_standard_atmosphere():
    assert air_density(15, 0) == pytest.approx(1.225, abs=1e-3)      # USSA 1976, sea level
    assert air_density(8.5, 1000) == pytest.approx(1.1117, abs=1e-3)  # 1000 m
    assert air_density(2.0, 2000) == pytest.approx(1.0066, abs=1e-3)  # 2000 m


def test_airflow_is_the_known_158_cfm_per_kw_at_20_f():
    cfm = airflow_m3s(1000, 20 / 1.8, 1.2) * CFM_PER_M3S
    assert cfm == pytest.approx(158, rel=0.01)
    assert airflow_m3s(1000, 10 / 1.8, 1.2) * CFM_PER_M3S == pytest.approx(316, rel=0.01)
    with pytest.raises(ValueError):
        airflow_m3s(1000, 0, 1.2)


def test_a_quarter_open_tile_delivers_a_few_hundred_cfm():
    assert 300 < tile_flow_m3s(12.5, 0.25, 1.2) * CFM_PER_M3S < 700


def test_rack_report():
    out = rack_cooling(3000, 6000, 200)
    assert out["max"]["airflow_m3h"] == pytest.approx(2 * out["typical"]["airflow_m3h"], rel=1e-3)
    assert (out["typical"]["tiles"], out["max"]["tiles"]) == (1, 2)
    fast, slow = out["max"]["hold_min"]
    assert 0 < fast < 1 < slow < 3                      # air alone lasts seconds; the steel is what buys time
    assert rack_cooling(0, 0, 0)["max"] == {"airflow_m3h": 0.0, "airflow_cfm": 0.0, "tiles": 0, "hold_min": None}
    high = rack_cooling(3000, 3000, 200, altitude_m=2000)
    assert high["max"]["airflow_m3h"] > out["typical"]["airflow_m3h"] * 1.2   # thin air carries less heat


def test_room_balance_knows_n_plus_one_and_never_guesses():
    assert room_cooling(5000, [], 40, 200)["status"] == "none"
    assert room_cooling(5000, [6000], 40, 200)["status"] == "N"
    assert room_cooling(5000, [6000, 6000], 40, 200)["status"] == "N+1"
    assert room_cooling(5000, [2000, 2000], 40, 200)["status"] == "insufficient"
    assert room_cooling(5000, [2000, None], 40, 200)["status"] == "unknown"


async def test_site_room_is_kept_checked_and_balanced(client):
    pid = (await client.post("/api/projects", json={"name": "dc"})).json()["id"]
    site = (await client.post("/api/sites", json={"project_id": pid, "name": "HQ"})).json()["id"]
    room = {"width_m": 4.8, "depth_m": 4.8, "items": [{"id": "a", "kind": "cooler", "x": 1.5, "z": 0, "turn": 270, "capacity_w": 9000}]}
    assert (await client.patch(f"/api/sites/{site}", json={"room": room})).status_code == 200
    assert (await client.get(f"/api/sites/{site}")).json()["room"]["items"][0]["turn"] == 270
    out = (await client.get(f"/api/sites/{site}/cooling")).json()
    assert (out["units"], out["capacity_w"], out["it_load_w"]) == (1, 9000, 0)
    bad = {**room, "items": [{**room["items"][0], "turn": 45}]}
    assert (await client.patch(f"/api/sites/{site}", json={"room": bad})).status_code == 422
    assert (await client.patch(f"/api/sites/{site}", json={"room": None})).json()["room"] is None
    assert (await client.get("/api/sites/nope/cooling")).status_code == 404
