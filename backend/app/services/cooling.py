"""Air cooling of a rack from first principles: how much air its heat needs, how many floor tiles deliver that, and how long the
room stays usable when the cooling stops.

Every formula is textbook physics in SI units; what a project does not record is an argument with a default, and the report lists
those defaults under ``assumptions`` so nobody mistakes them for data.

* air density: ideal gas law with the pressure of the U.S. Standard Atmosphere 1976 (NOAA/NASA/USAF, public domain)
* heat balance: ``Q = rho * V * cp * dT``
* tile flow: orifice equation ``V = Cd * A * open * sqrt(2 * dp / rho)``
* loss of cooling: lumped capacity ``t = (rho * V_room * cp + f * m * c_steel) * dT / Q``

ponytail: one well-mixed node per rack, so no hot spots, no recirculation and no bypass air. Those need a zonal or CFD model;
this answers "is there enough air", not "where does it go".
"""
from __future__ import annotations

from math import ceil, sqrt

R_AIR = 287.05        # J/(kg K), dry air
CP_AIR = 1006.0       # J/(kg K) near 300 K
C_STEEL = 490.0       # J/(kg K); servers are mostly steel, aluminium (900) and copper (385)
DISCHARGE = 0.6       # sharp-edged orifice
TILE_M2 = 0.36        # 600 x 600 mm
M3H_PER_M3S = 3600.0
CFM_PER_M3S = 2118.88
RECOMMENDED_C = (18.0, 27.0)   # ASHRAE TC 9.9 recommended inlet range
ALLOWABLE_A1_C = 32.0          # ASHRAE class A1 upper allowable inlet


def air_density(temp_c: float = 20.0, altitude_m: float = 0.0) -> float:
    pressure = 101325.0 * (1.0 - 0.0065 * altitude_m / 288.15) ** 5.25588
    return pressure / (R_AIR * (temp_c + 273.15))


def airflow_m3s(heat_w: float, delta_t_k: float, rho: float) -> float:
    if delta_t_k <= 0:
        raise ValueError("the air must leave warmer than it enters")
    return heat_w / (rho * CP_AIR * delta_t_k)


def tile_flow_m3s(pressure_pa: float, open_ratio: float, rho: float) -> float:
    return DISCHARGE * TILE_M2 * open_ratio * sqrt(2.0 * pressure_pa / rho)


def minutes_to(limit_c: float, start_c: float, heat_w: float, air_m3: float, equipment_kg: float, rho: float, share: float) -> float | None:
    """Minutes until the air reaches ``limit_c`` with the cooling off; ``share`` of the equipment mass warms along with it."""
    if heat_w <= 0:
        return None
    capacity = rho * air_m3 * CP_AIR + share * equipment_kg * C_STEEL
    return max(0.0, limit_c - start_c) * capacity / heat_w / 60.0


def room_cooling(load_w: float, capacities_w: list[float | None], air_m3: float, equipment_kg: float, *, supply_c: float = 22.0) -> dict:
    """Can the room's coolers carry its heat, and still do so with the biggest one broken (N+1)?"""
    known = [c for c in capacities_w if c]
    total, unknown = sum(known), len(capacities_w) - len(known)
    if not capacities_w:
        status = "none"
    elif total >= load_w:
        status = "N+1" if total - max(known, default=0.0) >= load_w else "N"
    else:
        status = "unknown" if unknown else "insufficient"
    rho = air_density(supply_c)
    hold = [minutes_to(ALLOWABLE_A1_C, supply_c, load_w, air_m3, equipment_kg, rho, share) for share in (0.0, 0.5)]
    return {"load_w": round(load_w, 1), "capacity_w": round(total, 1), "units": len(capacities_w), "units_without_capacity": unknown,
            "status": status, "hold_min": None if hold[0] is None else [round(h, 1) for h in hold],
            "assumptions": {"supply_c": supply_c, "limit_c": ALLOWABLE_A1_C}}


def rack_cooling(typical_w: float, max_w: float, equipment_kg: float, *, supply_c: float = 22.0, delta_t_k: float = 12.0,
                 altitude_m: float = 0.0, pressure_pa: float = 12.5, open_ratio: float = 0.25, room_m3: float = 7.0) -> dict:
    rho = air_density(supply_c, altitude_m)
    tile = tile_flow_m3s(pressure_pa, open_ratio, rho)

    def need(watts: float) -> dict:
        flow = airflow_m3s(watts, delta_t_k, rho)
        fast, slow = (minutes_to(ALLOWABLE_A1_C, supply_c, watts, room_m3, equipment_kg, rho, share) for share in (0.0, 0.5))
        return {"airflow_m3h": round(flow * M3H_PER_M3S, 1), "airflow_cfm": round(flow * CFM_PER_M3S, 1),
                "tiles": ceil(flow / tile) if watts > 0 else 0,
                "hold_min": None if fast is None else [round(fast, 1), round(slow, 1)]}

    return {
        "typical": need(typical_w), "max": need(max_w), "air_density_kg_m3": round(rho, 4), "tile_m3h": round(tile * M3H_PER_M3S, 1),
        "supply_in_recommended_range": RECOMMENDED_C[0] <= supply_c <= RECOMMENDED_C[1],
        "assumptions": {"supply_c": supply_c, "delta_t_k": delta_t_k, "altitude_m": altitude_m, "underfloor_pa": pressure_pa,
                        "tile_open_ratio": open_ratio, "room_m3_per_rack": room_m3, "limit_c": ALLOWABLE_A1_C},
    }
