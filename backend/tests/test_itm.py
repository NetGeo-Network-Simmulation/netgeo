"""Longley-Rice against the reference cases NTIA ships with its own implementation, and through the planner."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine import itm
from engine.propagation import path_loss

CASES = json.loads((Path(__file__).parent / "data" / "itm_p2p.json").read_text())["cases"]


@pytest.mark.parametrize("case", CASES)
def test_matches_the_reference_implementation(case):
    got = itm.path_loss_db(case["z"], case["step_m"], case["tx"], case["rx"], case["f_mhz"], **case["params"])
    assert got == pytest.approx(case["loss_db"], abs=0.006)


def test_a_hill_costs_and_a_worse_case_costs_more():
    flat = path_loss("itm", 10_000, 900, 30, 5, profile=[10.0] * 101)
    hill = path_loss("itm", 10_000, 900, 30, 5, profile=[10.0] * 45 + [150.0] * 11 + [10.0] * 45)
    assert hill > flat + 15 and flat >= path_loss("fspl", 10_000, 900) - 1
    assert path_loss("itm", 10_000, 900, 30, 5, time=99, situation=95) > path_loss("itm", 10_000, 900, 30, 5)


@pytest.mark.parametrize("bad", [{"climate": "tropical"}, {"profile": "hills"}, {"time": 0}, {"n_0": None}, {"profile": [0.0]}])
def test_nonsense_is_refused(bad):
    with pytest.raises(ValueError):
        path_loss("itm", 10_000, 900, 30, 5, **bad)


async def test_the_planner_reads_the_ground(client):
    step = 10_000 / 100
    ground = lambda top: [{"lat": -6.2, "lon": 106.8, "elevation_m": top if 45 <= k <= 55 else 10, "distance_m": k * step} for k in range(101)]
    link = {"a_lat": 0.0, "a_lon": 0.0, "b_lat": 0.0, "b_lon": 0.0898315, "freq_mhz": 900, "tx_height_m": 30, "rx_height_m": 5, "model_id": "itm"}
    flat = (await client.post("/api/rf/ptp", json={**link, "profile": ground(10)})).json()
    hill = (await client.post("/api/rf/ptp", json={**link, "profile": ground(150)})).json()
    assert hill["path_loss_db"] > flat["path_loss_db"] + 15 and hill["terrain_loss_db"] == 0
    assert (await client.post("/api/rf/ptp", json={**link, "profile": ground(10), "freq_mhz": 60000})).status_code == 422
