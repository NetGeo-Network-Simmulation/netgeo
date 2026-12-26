"""Outdoor radio limits of the Indonesian class licence (Permen Komdigi 2/2025, appendix II) reach the planners as warnings."""
from __future__ import annotations

import pytest

from app.services.radio_rules import outdoor_warnings

JAKARTA, MUNICH = (-6.2, 106.8), (48.0, 11.0)


@pytest.mark.parametrize(("freq", "eirp", "width", "says"), [
    (5775, 36, 20, None),
    (5775, 41, 20, "turn it down by 5.0 dB"),
    (5775, 36, 40, "too wide"),
    (5730, 30, 20, "reaches outside"),
    (2437, 36, 20, None),
    (5200, 10, 20, "outdoors"),
    (6200, 14, 160, None),
    (6200, 23, 160, "14 dBm"),
    (60480, 40, 2160, "outdoors"),
    (7500, 20, 28, "station licence"),
])
def test_every_band_of_the_table(freq, eirp, width, says):
    out = outdoor_warnings(*JAKARTA, freq, [("End A", eirp, width)])
    assert (out == []) if says is None else (len(out) == 1 and says in out[0] and "Komdigi" in out[0]), out


def test_other_countries_are_left_alone():
    assert outdoor_warnings(*MUNICH, 60480, [("End A", 60, 2160)]) == []


async def test_a_link_and_a_sector_carry_the_warnings(client):
    flat = [{"lat": -6.2, "lon": 106.8, "elevation_m": 0, "distance_m": 0}, {"lat": -6.2, "lon": 106.85, "elevation_m": 0, "distance_m": 5500}]
    side = {"tx_power_dbm": 20, "gain_dbi": 16, "bandwidth_mhz": 20}
    link = {"a_lat": -6.2, "a_lon": 106.8, "b_lat": -6.2, "b_lon": 106.85, "freq_mhz": 5775, "profile": flat, "radio_a": side, "radio_b": side}
    assert (await client.post("/api/rf/ptp", json=link)).json()["rule_warnings"] == []   # the example of the regulation: 36 - 20 = 16 dBi
    loud = (await client.post("/api/rf/ptp", json={**link, "radio_b": {**side, "gain_dbi": 23}})).json()["rule_warnings"]
    assert len(loud) == 1 and loud[0].startswith("End B radiates 43.0 dBm")
    sector = {"lat": -6.2, "lon": 106.8, "azimuth_deg": 0, "beamwidth_deg": 90, "freq_mhz": 5775, "tx_power_dbm": 23, "tx_gain_dbi": 16, "cpes": [{"id": "c", "distance_m": 500, "bearing_deg": 5}]}
    assert "39.0 dBm" in (await client.post("/api/rf/ptmp", json=sector)).json()["rule_warnings"][0]


async def test_auto_select_says_which_radios_break_the_rules(client):
    ask = {"distance_m": 3000, "freq_mhz": 5775, "target_throughput_mbps": 10, "candidates": [
        {"name": "loud", "tx_power_dbm": 25, "antenna_gain_dbi": 23, "rx_sensitivity_dbm": -85, "cost": 1},
        {"name": "legal", "tx_power_dbm": 13, "antenna_gain_dbi": 23, "rx_sensitivity_dbm": -85, "cost": 1}]}
    here = {r["name"]: r["rule_warnings"] for r in (await client.post("/api/rf/product-select", json={**ask, "lat": -6.2, "lon": 106.8})).json()["ranked"]}
    assert here["legal"] == [] and here["loud"][0].startswith("It radiates 48.0 dBm")
    assert all(r["rule_warnings"] == [] for r in (await client.post("/api/rf/product-select", json=ask)).json()["ranked"])
