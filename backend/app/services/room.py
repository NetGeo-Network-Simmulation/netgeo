"""What the equipment standing in a room does together: heat against cooling, load against UPS, minutes on battery.

Runtime is an energy balance, deliberately on the careful side:

``t = 60 * E * DoD * eta * k_rate(t) * k_age / P``

* ``k_rate``: lead-acid gives less energy the faster it is drained (vendor discharge tables, here 10 h 1.0, 1 h 0.6, 15 min 0.45);
  lithium barely does. ``k_age`` 0.8 is the end-of-life capacity IEEE 485 sizes for. DoD, eta and the lithium figure are rules of
  thumb. A vendor runtime table, where the catalog has one, is always better (``power_source.runtime``).
* UPS loss and lights follow the usual estimate for small server rooms (0.04 of the rating plus 0.05 of the load; 21.5 W/m2).

Not modelled, and said so in the report: sun and heat through the walls, people, hot spots, a generator.
"""
from __future__ import annotations

from itertools import pairwise
from math import log

from app.models.schemas import SiteRoom
from app.services.cooling import RECOMMENDED_C, room_cooling
from app.services.room_products import product

ETA, AGE = 0.9, 0.8
DOD = {"vrla": 0.8, "lfp": 0.9}
VRLA_RATE = ((0.25, 0.45), (1.0, 0.6), (10.0, 1.0))   # hours of discharge -> usable share of the rated energy
LFP_RATE = 0.95
LIGHTS_W_M2 = 21.5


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


def _redundancy(units: list[float], load_w: float) -> str:
    total = sum(units)
    return "overload" if total < load_w else "N+1" if total - max(units) >= load_w else "N"


def room_state(room: SiteRoom | None, it_load_w: float, equipment_kg: float, racks: int) -> dict:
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
    elapsed = 0.0 if mains or room is None else room.outage_min
    # is there power for the racks at this moment (no load at all: the batteries never run down)
    held = mains or bool(can_hold and (minutes is None or elapsed < minutes))
    source = "mains" if mains else "battery" if held else "none"

    left = None if minutes is None else max(0.0, minutes - elapsed)
    loss = 0.04 * sum(live) + 0.05 * it_load_w if live else 0.0
    lights = LIGHTS_W_M2 * room.width_m * room.depth_m if room and mains else 0.0
    heat = (it_load_w + loss if held else 0.0) + lights
    def capacity(i) -> float | None:
        return i.capacity_w or spec[i.id]["net_sensible_w"]

    coolers = [i for i in items if i.kind in ("cooler", "inrow")]
    running = [i for i in coolers if i.on and mains]
    setpoint = min((i.setpoint_c for i in running), default=min((i.setpoint_c for i in coolers), default=22.0))
    volume = room.width_m * room.depth_m * room.height_m if room else 7.0 * max(1, racks)
    out = room_cooling(heat, [capacity(i) for i in running], volume, equipment_kg, supply_c=setpoint)
    if coolers and not running:
        out["status"] = "off"
    warnings = []
    if coolers and not RECOMMENDED_C[0] <= setpoint <= RECOMMENDED_C[1]:
        warnings.append(f"setpoint {setpoint:g} C is outside the recommended 18-27 C inlet range")
    if not mains and coolers:
        warnings.append("coolers stop with the mains: no generator is assumed")
    cooling_known = sum(capacity(i) or 0 for i in running)

    def panel(i) -> dict:
        if i.kind in ("cooler", "inrow"):
            state = "off" if not i.on else "no-power" if not mains else "setup" if not capacity(i) else "overload" if out["status"] == "insufficient" else "on"
            share = heat * capacity(i) / cooling_known if state in ("on", "overload") and cooling_known else None
            return {"id": i.id, "state": state, "setpoint_c": i.setpoint_c, "load_w": round(min(share, capacity(i)), 1) if share is not None else None,
                    "load_pct": round(100 * min(1.0, share / capacity(i)), 1) if share is not None else None}
        if i.kind == "ups":
            rated = spec[i.id]["rated_w"]
            share = it_load_w * rated / sum(live) if i.on and rated and live else None
            state = "off" if not i.on else "overload" if power == "overload" else "on" if mains else "battery" if held else "no-power"
            return {"id": i.id, "state": state, "rated_w": rated, "load_w": None if share is None else round(share, 1),
                    "load_pct": None if share is None else round(100 * share / rated, 1), "runtime_min": None if left is None else round(left, 1)}
        state = "off" if not i.on else "on" if mains else "battery" if held else "no-power"
        return {"id": i.id, "state": state, "energy_wh": spec[i.id]["energy_wh"], "runtime_min": None if left is None else round(left, 1)}

    return {**out, "it_load_w": round(it_load_w, 1), "ups_loss_w": round(loss, 1), "lights_w": round(lights, 1), "mains": mains,
            "power": {"status": power, "source": source, "rated_w": round(sum(live), 1), "runtime_min": None if minutes is None else round(minutes, 1),
                      "left_min": None if left is None else round(left, 1), "batteries": len(cells)},
            "room_c": setpoint if running and out["status"] in ("N", "N+1") else None, "warnings": warnings, "items": [panel(i) for i in items],
            "not_included": ["sun and heat through the walls", "people", "hot spots", "generator"]}
