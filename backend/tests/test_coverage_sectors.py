"""Coverage follows the antenna's direction and the ground, not only the distance."""
from __future__ import annotations

import pytest

from app.models import CoverageRasterRequest, CoverageSite
from app.services import elevation
from app.services import wireless as wsvc


def raster(height=None, **site):
    req = CoverageRasterRequest(sites=[CoverageSite(lat=0, lon=0, height_m=30, tx_power_dbm=30, freq_mhz=1800, tx_gain_dbi=17, **site)],
                                rows=21, cols=21, min_lat=-0.02, min_lon=-0.02, max_lat=0.02, max_lon=0.02)
    return wsvc.coverage_raster(req, height)["values"]


def test_the_pattern_is_3_db_down_at_the_edge_of_the_beam():
    s = CoverageSite(lat=0, lon=0, azimuth_deg=350, beamwidth_deg=60, beamwidth_v_deg=8, downtilt_deg=4)
    assert wsvc.antenna_loss_db(s, 350, 4) == 0
    assert wsvc.antenna_loss_db(s, 20, 4) == pytest.approx(3) and wsvc.antenna_loss_db(s, 320, 4) == pytest.approx(3)
    assert wsvc.antenna_loss_db(s, 350, 8) == pytest.approx(3) and wsvc.antenna_loss_db(s, 350, 0) == pytest.approx(3)
    assert wsvc.antenna_loss_db(s, 170, 60) == 30
    assert wsvc.antenna_loss_db(CoverageSite(lat=0, lon=0), 170, 60) == 0


def test_a_sector_covers_the_side_it_points_to():
    allround, east = raster(), raster(azimuth_deg=90)
    assert east[10][20] == pytest.approx(allround[10][20], abs=0.2)
    assert east[10][0] < allround[10][0] - 25
    steep = raster(azimuth_deg=90, downtilt_deg=12)
    assert steep[10][20] < east[10][20] - 10   # tilted away from the far cells...
    assert steep[10][11] > east[10][11]        # ...onto the near ones


def test_a_ridge_shadows_what_lies_behind_it():
    ridge = lambda lat, lon: 120.0 if 0.008 < lon < 0.011 else 0.0
    flat, hilly = raster(lambda lat, lon: 0.0), raster(ridge)
    assert hilly[10][20] < flat[10][20] - 15
    assert hilly[10][0] == flat[10][0]


async def test_the_answer_says_whether_the_ground_was_known(client, monkeypatch):
    body = {"sites": [{"lat": -6.2, "lon": 106.8, "freq_mhz": 1800}], "rows": 9, "cols": 9, "min_lat": -6.21, "min_lon": 106.79, "max_lat": -6.19, "max_lon": 106.81}

    async def slope(pts, max_tiles=6):
        return [(lat + 7) * 1000 for lat, _, _ in pts]
    monkeypatch.setattr(elevation, "_tile_elevations", slope)
    at, source = await elevation.height_field(-6.21, 106.79, -6.19, 106.81)
    assert source == "dem" and at(-6.2, 106.8) == pytest.approx(800, abs=0.5) and at(-6.19, 106.81) == pytest.approx(810, abs=0.5)
    assert (await client.post("/api/rf/coverage", json={**body, "terrain": True})).json()["terrain_source"] == "dem"
    assert (await client.post("/api/rf/coverage", json=body)).json()["terrain_source"] is None

    async def broken(pts, max_tiles=6):
        raise ValueError("no tiles")
    monkeypatch.setattr(elevation, "_tile_elevations", broken)
    assert (await client.post("/api/rf/coverage", json={**body, "terrain": True})).json()["terrain_source"] == "flat_fallback"
