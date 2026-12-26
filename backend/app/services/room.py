"""What the equipment standing in a room does together: heat against cooling, load against UPS, minutes on battery.

Runtime is an energy balance, deliberately on the careful side:

``t = 60 * E * DoD * eta * k_rate(t) * k_age / P``

* ``k_rate``: lead-acid gives less energy the faster it is drained (vendor discharge tables, here 10 h 1.0, 1 h 0.6, 15 min 0.45);
  lithium barely does. ``k_age`` 0.8 is the end-of-life capacity IEEE 485 sizes for. DoD, eta and the lithium figure are rules of
  thumb. A vendor runtime table, where the catalog has one, is always better (``power_source.runtime``).
* UPS loss and lights follow the usual estimate for small server rooms (0.04 of the rating plus 0.05 of the load; 21.5 W/m2).

A generator needs an automatic transfer switch to reach the room; without one that is on and large enough it carries nothing.
It runs until its tank is empty, at the vendor's fuel figures (below half load: the half-load figure). It also carries the
coolers; where a cooler's datasheet does not state its input, a third of the heat it moves is counted (COP 3, rule of thumb).

Not modelled, and said so in the report: sun and heat through the walls, people, hot spots, refuelling.
"""
from __future__ import annotations

from itertools import pairwise
from math import log, sqrt

from app.models.schemas import SiteRoom
from app.services.cooling import (
    M3H_PER_M3S,
    RECOMMENDED_C,
    air_density,
    airflow_m3s,
    room_cooling,
)
from app.services.room_products import floor_tiles, product

ETA, AGE = 0.9, 0.8
DOD = {"vrla": 0.8, "lfp": 0.9}
VRLA_RATE = ((0.25, 0.45), (1.0, 0.6), (10.0, 1.0))   # hours of discharge -> usable share of the rated energy
LFP_RATE = 0.95
LIGHTS_W_M2 = 21.5
COP = 3.0
UNDERFLOOR_PA, RISE_K = 12.5, 12.0   # assumptions, as in cooling.rack_cooling


def _rate(hours: float, chemistry: str) -> float:
    if chemistry == "lfp":
        return LFP_RATE
    if hours <= VRLA_RATE[0][0]:
        return VRLA_RATE[0][1]
    for (h0, k0), (h1, k1) in pairwise(VRLA_RATE):
        if hours <= h1:
            return k0 + (k1 - k0) * log(hours / h0) / log(h1 / h0)
    return 1.0


def runtime_min(energy: list[tuple[float, str]], load_w: float) -> float | None:
    """Minutes the batteries ``(Wh, chemistry)`` carry ``load_w``; None without a load."""
    if load_w <= 0:
        return None
    hours = 1.0
    for _ in range(40):   # the usable energy depends on how long it lasts: a contraction, it settles in a few rounds
        hours = 0.5 * hours + 0.5 * sum(e * DOD[c] * ETA * AGE * _rate(hours, c) for e, c in energy) / load_w
    return 60.0 * hours


def fuel_min(sets: list[dict], load_w: float) -> float | None:
    """Minutes the generators run on one tank each, sharing ``load_w`` by rating; 0 when they cannot carry it."""
    rated = sum(g["rated_w"] for g in sets)
    if not sets or load_w > rated:
        return 0.0
    out = []
    for g in sets:
        share, pts = load_w * g["rated_w"] / rated, g["fuel_l_h"]
        rate = pts[0][1]
        for (w0, f0), (w1, f1) in pairwise(pts):
            if share > w0:
                rate = f0 + (f1 - f0) * min(1.0, (share - w0) / (w1 - w0))
        out.append(60.0 * g["tank_l"] / rate)
    return min(out)


def _redundancy(units: list[float], load_w: float) -> str:
    total = sum(units)
    return "overload" if total < load_w else "N+1" if total - max(units) >= load_w else "N"


def cold_air(room: SiteRoom, coolers: list[dict], rack_loads: dict[str, float], supply_c: float) -> tuple[dict, list[str]]:
    """Does the cold air reach the racks: the floor tile in front of each against the air its heat needs, and what the coolers blow.

    The maker measured the tiles at 25 Pa; flow through an opening follows the square root of the pressure. One tile per rack.
    """
    tile = next((t for t in floor_tiles() if t["id"] == room.floor_tile), floor_tiles()[0])
    each = tile["airflow_m3h"] * sqrt(UNDERFLOOR_PA / 25.0)
    rho = air_density(supply_c)
    need = {name: airflow_m3s(w, RISE_K, rho) * M3H_PER_M3S for name, w in rack_loads.items() if w > 0}
    warnings = [f"{name} needs {n:.0f} m3/h of cold air, the floor tile in front of it passes {each:.0f}" for name, n in need.items() if n > each]
    blown = [c.get("airflow_m3h") for c in coolers]
    if blown and all(blown) and sum(blown) < sum(need.values()):
        warnings.append(f"the running coolers move {sum(blown):.0f} m3/h, the racks need {sum(need.values()):.0f}")
    return {"tile": tile["id"], "tile_m3h": round(each), "need_m3h": round(sum(need.values())), "coolers_m3h": round(sum(blown)) if blown and all(blown) else None,
            "underfloor_pa": UNDERFLOOR_PA, "rise_k": RISE_K}, warnings


def room_state(room: SiteRoom | None, it_load_w: float, equipment_kg: float, racks: int, rack_loads: dict[str, float] | None = None) -> dict:
    items = room.items if room else []
    mains = room.mains if room else True

    spec = {i.id: product(i.kind, i.model) for i in items}
    ups = [(i, spec[i.id]["rated_w"]) for i in items if i.kind == "ups"]
    live = [r for i, r in ups if i.on]
    cells = [i for i in items if i.kind == "battery" and i.on]
    if not ups:
        power = "none"
    elif not any(i.on for i, _ in ups):
        power = "off"
    else:
        power = _redundancy(live, it_load_w)
    can_hold = power in ("N", "N+1") and cells
    minutes = runtime_min([(spec[i.id]["energy_wh"], spec[i.id]["chemistry"]) for i in cells], it_load_w) if can_hold else None
    outage = 0.0 if mains or room is None else room.outage_min
    loss = 0.04 * sum(live) + 0.05 * it_load_w if live else 0.0
    cool_items = [i for i in items if i.kind in ("cooler", "inrow") and i.on]
    rule_w = (it_load_w + loss) / COP / max(1, len(cool_items))   # one cooler's share where its input is not stated
    cooling_w = sum(spec[i.id].get("input_w") or rule_w for i in cool_items)
    sets = [spec[i.id] for i in items if i.kind == "genset" and i.on]
    gen_load = it_load_w + loss + cooling_w
    switches = [spec[i.id]["rated_w"] for i in items if i.kind == "ats" and i.on]
    fits = sum(switches) >= gen_load
    fuel = fuel_min(sets, gen_load) if switches and fits else 0.0
    genset = not mains and outage < fuel
    # the batteries start to drain where the fuel ends
    elapsed = max(0.0, outage - fuel)
    # is there power for the racks at this moment (no load at all: the batteries never run down)
    held = mains or genset or bool(can_hold and (minutes is None or elapsed < minutes))
    source = "mains" if mains else "genset" if genset else "battery" if held else "none"
    dead_since = None if held else fuel + (minutes or 0.0)

    left = None if minutes is None else max(0.0, minutes - elapsed)
    lights = LIGHTS_W_M2 * room.width_m * room.depth_m if room and (mains or genset) else 0.0
    heat = (it_load_w + loss if held else 0.0) + lights
    def capacity(i) -> float | None:
        return i.capacity_w or spec[i.id]["net_sensible_w"]

    coolers = [i for i in items if i.kind in ("cooler", "inrow")]
    running = [i for i in coolers if i.on and (mains or genset)]
    setpoint = min((i.setpoint_c for i in running), default=min((i.setpoint_c for i in coolers), default=22.0))
    volume = room.width_m * room.depth_m * room.height_m if room else 7.0 * max(1, racks)
    out = room_cooling(heat, [capacity(i) for i in running], volume, equipment_kg, supply_c=setpoint)
    if coolers and not running:
        out["status"] = "off"
    warnings = []
    if coolers and not RECOMMENDED_C[0] <= setpoint <= RECOMMENDED_C[1]:
        warnings.append(f"setpoint {setpoint:g} C is outside the recommended 18-27 C inlet range")
    if not mains and coolers and not genset:
        warnings.append("coolers stop with the mains: " + ("the generator is out of fuel" if sets and fuel else "the generator is not connected" if sets and not (switches and fits) else "the generator is too small" if sets else "there is no generator"))
    if sets and not switches:
        warnings.append("the generator needs a transfer switch that is on to take over")
    elif sets and not fits:
        warnings.append(f"the transfer switch passes {sum(switches) / 1000:.0f} kW, less than the {gen_load / 1000:.0f} kW needed")
    if fuel and power not in ("N", "N+1"):
        warnings.append("without a UPS the racks restart in the seconds the generator needs to take over")
    cooling_known = sum(capacity(i) or 0 for i in running)
    air = None   # in-row coolers blow straight at the racks: with one of them running the floor is not the only way
    if room and rack_loads and held and running and all(i.kind == "cooler" for i in running):
        air, short = cold_air(room, [spec[i.id] for i in running], rack_loads, setpoint)
        warnings += short

    def panel(i) -> dict:
        if i.kind in ("cooler", "inrow"):
            state = "off" if not i.on else "no-power" if not (mains or genset) else "setup" if not capacity(i) else "overload" if out["status"] == "insufficient" else "on"
            share = heat * capacity(i) / cooling_known if state in ("on", "overload") and cooling_known else None
            return {"id": i.id, "state": state, "setpoint_c": i.setpoint_c, "load_w": round(min(share, capacity(i)), 1) if share is not None else None,
                    "load_pct": round(100 * min(1.0, share / capacity(i)), 1) if share is not None else None}
        if i.kind == "ups":
            rated = spec[i.id]["rated_w"]
            share = it_load_w * rated / sum(live) if i.on and rated and live else None
            state = "off" if not i.on else "overload" if power == "overload" else "on" if mains or genset else "battery" if held else "no-power"
            return {"id": i.id, "state": state, "rated_w": rated, "load_w": None if share is None else round(share, 1),
                    "load_pct": None if share is None else round(100 * share / rated, 1), "runtime_min": None if left is None else round(left, 1)}
        if i.kind == "genset":
            share = gen_load * spec[i.id]["rated_w"] / sum(g["rated_w"] for g in sets) if i.on else None
            state = "off" if not i.on else "not-connected" if not (switches and fits) else "overload" if not fuel else "standby" if mains else "on" if genset else "no-fuel"
            return {"id": i.id, "state": state, "rated_w": spec[i.id]["rated_w"], "load_w": None if share is None else round(share, 1),
                    "load_pct": None if share is None else round(100 * share / spec[i.id]["rated_w"], 1), "runtime_min": round(max(0.0, fuel - outage), 1)}
        if i.kind == "ats":
            share = gen_load * spec[i.id]["rated_w"] / sum(switches) if i.on and (mains or genset) else None
            state = "off" if not i.on else "overload" if not fits else "on" if mains else "genset" if genset else "no-power"
            return {"id": i.id, "state": state, "rated_w": spec[i.id]["rated_w"], "load_w": None if share is None else round(share, 1),
                    "load_pct": None if share is None else round(100 * share / spec[i.id]["rated_w"], 1)}
        state = "off" if not i.on else "on" if mains or genset else "battery" if held else "no-power"
        return {"id": i.id, "state": state, "energy_wh": spec[i.id]["energy_wh"], "runtime_min": None if left is None else round(left, 1)}

    return {**out, "it_load_w": round(it_load_w, 1), "ups_loss_w": round(loss, 1), "lights_w": round(lights, 1), "mains": mains,
            "power": {"status": power, "source": source, "rated_w": round(sum(live), 1), "runtime_min": None if minutes is None else round(minutes, 1),
                      "left_min": None if left is None else round(left, 1), "batteries": len(cells),
                      "fuel_min": round(fuel, 1) if sets else None, "fuel_left_min": round(max(0.0, fuel - outage), 1) if sets else None,
                      "dead_since_min": None if dead_since is None else round(dead_since, 1)},
            "room_c": setpoint if running and out["status"] in ("N", "N+1") else None, "warnings": warnings, "air": air, "items": [panel(i) for i in items],
            "not_included": ["sun and heat through the walls", "people", "hot spots", "refuelling"]}
