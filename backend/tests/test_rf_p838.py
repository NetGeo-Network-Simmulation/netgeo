"""ITU-R P.838-3 (03/2005) coefficients, P.530 §2.4.1 effective path, RF-2 earth bulge."""
import math

import pytest

from engine import wireless as rf

# (GHz, kH, aH, kV, aV): ITU-R P.838-3 Table 5 reference values.
P838_REF = [
    (1, 0.0000259, 0.9691, 0.0000308, 0.8592),
    (10, 0.01217, 1.2571, 0.01129, 1.2156),
    (20, 0.09164, 1.0568, 0.09611, 0.9847),
    (23, 0.1286, 1.0214, 0.1284, 0.9630),   # interpolated row: tolerance 1e-3 rel
    (30, 0.2403, 0.9485, 0.2291, 0.9129),
    (38, 0.4001, 0.8816, 0.3844, 0.8552),
    (40, 0.4431, 0.8673, 0.4274, 0.8421),
]


@pytest.mark.parametrize("f,kh,ah,kv,av", P838_REF)
def test_p838_3_reference_values(f, kh, ah, kv, av):
    k, a = rf.p838_coefficients(f, 0.0)
    assert k == pytest.approx(kh, rel=2e-3) and a == pytest.approx(ah, abs=2e-3)
    k, a = rf.p838_coefficients(f, 90.0)
    assert k == pytest.approx(kv, rel=2e-3) and a == pytest.approx(av, abs=2e-3)


def test_p838_circular_is_mean_of_h_and_v():
    kh, _ = rf.p838_coefficients(10.0, 0.0)
    kv, _ = rf.p838_coefficients(10.0, 90.0)
    assert rf.p838_coefficients(10.0, 45.0)[0] == pytest.approx((kh + kv) / 2)


def test_specific_attenuation_38ghz_50mmh():
    # gamma = 0.4001 * 50^0.8816 (P.838-3 eq. 1) ~ 12.6 dB/km
    assert rf.rain_specific_attenuation_db_km(38.0, 50.0) == pytest.approx(12.6, abs=0.1)


def test_effective_path_shorter_than_geometric_for_long_links():
    # P.530 §2.4.1: r < 1 for a 20 km / R0.01=42 path.
    full = rf.rain_specific_attenuation_db_km(23.0, 42.0) * 20.0
    assert rf.rain_attenuation_db(23.0, 42.0, 20_000.0) < full


def test_rain_rate_capped_at_100():
    assert rf.rain_attenuation_db(23.0, 300.0, 5000.0) == rf.rain_attenuation_db(23.0, 100.0, 5000.0)


# --- RF-2: earth bulge, ITU-R P.530-19 §2.2 / P.453-14 (k_e median 4/3) ------
FLAT_20KM = [(i * 1000.0, 0.0) for i in range(21)]


def test_earth_bulge_20km_midpoint_is_5_9m_at_k_4_3():
    # h = d1*d2/(2*k*a) = 1e4*1e4 / (2 * 4/3 * 6371e3) = 5.887 m
    res = rf.line_of_sight(20_000.0, 5.8e9, 5.0, 5.0, FLAT_20KM)
    assert res.k_factor == pytest.approx(4 / 3)
    assert res.worst_obstruction_m == pytest.approx(5.887 - 5.0, abs=0.01)
    assert not res.los_clear  # 5 m masts: flat ground is no longer LoS


def test_earth_bulge_true_earth_k1_is_larger():
    res = rf.line_of_sight(20_000.0, 5.8e9, 5.0, 5.0, FLAT_20KM, k_factor=1.0)
    assert res.worst_obstruction_m == pytest.approx(1e8 / (2 * 6371e3) - 5.0, abs=0.01)


def test_tall_masts_clear_20km_with_bulge_but_fresnel_checked():
    res = rf.line_of_sight(20_000.0, 5.8e9, 40.0, 40.0, FLAT_20KM)
    assert res.los_clear
    assert res.min_clearance_ratio == pytest.approx((40.0 - 5.887) / rf.fresnel_radius_m(1e4, 1e4, 5.8e9), rel=1e-2)


def test_k_factor_must_be_positive():
    with pytest.raises(ValueError):
        rf.line_of_sight(20_000.0, 5.8e9, 5.0, 5.0, FLAT_20KM, k_factor=0.0)
