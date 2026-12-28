"""Datasheets of the room equipment: vendor figures as published, NetGeo's own designs computed from their parts.

Own designs (formulas in SI units):

* energy ``E = n V Ah``; mass = blocks + steel volume x 7850 kg/m3; floor load = mass / footprint
* float loss ``P = 2.27 V/cell x cells x 1 mA/Ah x Ah`` (float current of a healthy VRLA cell, rule of thumb)
* wall enclosure: mass = sheet area x thickness x 7850 kg/m3 + switch; output ``S = sqrt(3) V I pf``
* ventilation ``Q = 0.05 n I_gas C 1e-3`` m3/h with ``I_gas`` = 1 mA/Ah on float (IEC 62485-2, valve-regulated)
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from math import sqrt
from pathlib import Path

FILE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3])) / "network" / "devices" / "room_equipment.json"
DEFAULT = {"cooler": "vertiv-pdx-px011", "inrow": "apc-inrow-rc-acrc301s", "ups": "delta-modulon-dph-80k", "battery": "vertiv-hpl-p1", "genset": "fgwilson-p33-3", "ats": "netgeo-ng-ats100"}
STEEL = 7850.0
TABLE_KW = (2, 5, 10, 20, 40)


def _own(p: dict) -> dict:
    o = p["own_design"]
    w, d, h = (p[k] / 1000 for k in ("width_mm", "depth_mm", "height_mm"))
    if p["kind"] == "ats":
        return {"weight_kg": round(STEEL * 2 * (w * d + w * h + d * h) * o["sheet_mm"] / 1000 + o["switch_kg"], 1),
                "rated_w": round(sqrt(3) * p["nominal_v"] * p["rated_a"] * o["power_factor"])}
    s = o["steel"]
    a, b, t = (v / 1000 for v in s["post_mm"])
    steel = STEEL * (s["posts"] * h * (a * b - (a - 2 * t) * (b - 2 * t)) + s["shelves"] * w * d * s["shelf_mm"] / 1000)
    cells = o["count"] * o["cells_per_block"]
    return {"energy_wh": round(o["count"] * o["cell_v"] * o["cell_ah"]), "nominal_v": o["count"] * o["cell_v"], "capacity_ah": o["cell_ah"],
            "weight_kg": round(o["count"] * o["cell_kg"] + steel), "float_loss_w": round(2.27 * cells * o["cell_ah"] / 1000, 1),
            "ventilation_m3h": round(0.05 * cells * 1.0 * o["cell_ah"] / 1000, 2)}


@lru_cache(maxsize=1)
def floor_tiles() -> list[dict]:
    """Perforated floor panels that take the place of the ones in front of the racks; the first is the default."""
    data = json.loads(FILE.read_text(encoding="utf-8"))
    return [{**t, "source": data["floor_tiles_source"]} for t in data["floor_tiles"]]


@lru_cache(maxsize=1)
def products() -> dict[str, dict]:
    from app.services.room import fuel_min, runtime_min
    out = {}
    for raw in json.loads(FILE.read_text(encoding="utf-8"))["products"]:
        p = {**raw, **(_own(raw) if "own_design" in raw else {})}
        derived = {} if p.get("wall") else {"floor_load_kg_m2": round(p["weight_kg"] / (p["width_mm"] * p["depth_mm"] / 1e6))}
        if p["kind"] == "battery":
            derived["runtime_min"] = {str(kw): round(runtime_min([(p["energy_wh"], p["chemistry"])], kw * 1000)) for kw in TABLE_KW}
        if p["kind"] == "genset":
            derived["fuel_min"] = {str(kw): round(fuel_min([p], kw * 1000)) for kw in TABLE_KW if kw * 1000 <= p["rated_w"]}
        if p["kind"] == "ups":
            derived["loss_full_load_w"] = round(p["rated_w"] * (1 / p["efficiency"] - 1))
        out[p["id"]] = {**p, "computed": sorted(_own(raw)) if "own_design" in raw else [], "derived": derived}
    return out


def product(kind: str, model: str | None) -> dict:
    found = products().get(model or "")
    return found if found and found["kind"] == kind else products()[DEFAULT[kind]]
