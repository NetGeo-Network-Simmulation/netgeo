"""Power-source runtime and loss heat (MODULES.md "Power sources").

Pure functions over the pack dicts (``DeviceType.power_source`` / ``.battery``, module ``battery`` / ``power_source``).

* ``runtime`` interpolates the vendor's runtime table. It never extrapolates and never invents a table: with no table (or an
  EBM count the table cannot reach) it answers ``status: "unverified"`` and ``runtime_min: None``.
* ``source_heat`` is ``heat_w = (1 - eta(load)) * P_out + idle_loss``.

The feeds graph (utility -> ATS -> UPS -> PDU -> PSU, ``power_graph.py``) supplies each source's real load; ``source_input`` is its
upstream hop. ponytail: battery aging (SOH/temperature) and alarms are PWR-2b.
"""
from __future__ import annotations

import math
from itertools import pairwise

# How a device with several power supplies shares its load across the feeds that reach it (pack device key ``psu_policy``).
# ``1+1`` is the common name of active-active 50/50; the default when a pack does not say is active-active.
PSU_POLICIES = ("1+1", "active-active", "active-standby", "n+1")


def _loglog(rows: list[list[float]], x: float) -> float:
    """Interpolate ``y(x)`` between table rows, linear in log-log (exact for the power-law shape of a runtime curve)."""
    for (x0, y0), (x1, y1) in pairwise(rows):
        if x0 <= x <= x1:
            if x in (x0, x1):
                return y0 if x == x0 else y1
            t = (math.log(x) - math.log(x0)) / (math.log(x1) - math.log(x0))
            return math.exp(math.log(y0) + t * (math.log(y1) - math.log(y0)))
    raise ValueError("outside table")


def runtime(battery: dict | None, rated_w: float | None, load_w: float, ebm_count: int = 0,
            ebm_strings: int | None = None) -> dict:
    """Minutes on battery at ``load_w`` with ``ebm_count`` external modules (each ``ebm_strings`` parallel strings).

    ``status``: ``vendor-table`` (the table has this EBM count), ``derived-string-rule`` (table for the internal battery only:
    ``runtime(N strings, P) = internal(P / N)``, derived from, and checked against, Vertiv's published tables, within ~2-5 %),
    ``out-of-range`` (load outside the tabulated range, ``lower_bound_min`` is the lowest tabulated point) or ``unverified``.
    """
    out = {"runtime_min": None, "status": "unverified", "load_w": load_w, "ebm_count": ebm_count, "load_pct": None}
    table = (battery or {}).get("runtime_table")
    if not table or not rated_w:
        return {**out, "reason": "no-vendor-table"}
    pct = out["load_pct"] = round(100 * load_w / rated_w, 3)
    if str(ebm_count) in table:
        rows, eff_pct, status = table[str(ebm_count)], pct, "vendor-table"
    elif "0" in table and (not ebm_count or ebm_strings):
        own = battery.get("strings") or 1
        rows, eff_pct, status = table["0"], pct * own / (own + ebm_count * (ebm_strings or 0)), "derived-string-rule"
    else:
        return {**out, "reason": "no-table-for-ebm-count"}
    out["table_load_pct"] = round(eff_pct, 3)
    if not rows[0][0] <= eff_pct <= rows[-1][0]:
        below = eff_pct < rows[0][0]
        return {**out, "status": "out-of-range", "reason": "below-table-range" if below else "above-table-range",
                **({"lower_bound_min": rows[0][1]} if below else {}), "table_range_pct": [rows[0][0], rows[-1][0]]}
    return {**out, "status": status, "runtime_min": round(_loglog(rows, eff_pct), 2)}


def _eta(points: list[dict], load_pct: float | None) -> tuple[float, bool]:
    """Efficiency at ``load_pct`` and whether it is a real interpolation (False = flat/clamped single or edge point)."""
    pts = sorted((p["load_pct"], p["eta"]) for p in points if p.get("load_pct") is not None)
    if not pts:                                     # only a vendor "up to X %" peak: flat, a lower bound on the heat
        return points[0]["eta"], False
    if len(pts) == 1 or load_pct is None:
        return pts[0][1], False
    if load_pct <= pts[0][0]:
        return pts[0][1], load_pct == pts[0][0]
    if load_pct >= pts[-1][0]:
        return pts[-1][1], load_pct == pts[-1][0]
    for (x0, y0), (x1, y1) in pairwise(pts):
        if x0 <= load_pct <= x1:
            return y0 + (y1 - y0) * (load_pct - x0) / (x1 - x0), True
    raise AssertionError("unreachable")


def source_heat(ps: dict, p_out_w: float, units: list[dict] | None = None) -> dict:
    """Loss heat of one power source delivering ``p_out_w``.

    PDU/ATS loss is not published and negligible next to the load: counted as 0 (``basis: "ignored"``). A UPS/inverter uses its own
    ``efficiency_points`` (points of ``heat_mode``). A plant with none uses its installed power-module ``units``, load shared
    equally (vendor load sharing is within +-3 %). No efficiency data -> ``heat_w: None``, never a guess. ``complete`` is False
    when the figure rests on a single/edge efficiency point or an unpublished idle loss (a lower bound).
    """
    if ps.get("kind") in ("pdu", "ats"):
        return {"heat_w": 0.0, "basis": "ignored", "complete": True, "p_out_w": p_out_w}
    if not ps.get("efficiency_points") and units:
        parts = [source_heat(u, p_out_w / len(units)) for u in units]
        if any(p["heat_w"] is None for p in parts):
            return {"heat_w": None, "reason": "no-efficiency-points", "p_out_w": p_out_w}
        return {"heat_w": round(sum(p["heat_w"] for p in parts), 3), "basis": "modules", "units": len(units),
                "complete": all(p["complete"] for p in parts), "p_out_w": p_out_w}
    mode = ps.get("heat_mode")
    points = [p for p in ps.get("efficiency_points") or [] if p.get("mode") == mode]
    if not points:
        return {"heat_w": None, "reason": "no-efficiency-points", "p_out_w": p_out_w}
    rated = ps.get("rated_w")
    pct = round(100 * p_out_w / rated, 3) if rated else None
    eta, interpolated = _eta(points, pct)
    idle = ps.get("idle_loss_w")
    return {"heat_w": round((1 - eta) * p_out_w + (idle or 0), 3), "basis": "curve", "eta": round(eta, 5),
            "load_pct": pct, "idle_loss_w": idle, "p_out_w": p_out_w,
            "complete": interpolated and idle is not None,
            "overload": bool(rated and p_out_w > rated)}


def source_input(ps: dict, p_out_w: float, units: list[dict] | None = None) -> dict:
    """What a power source draws from upstream to deliver ``p_out_w`` (PWR-2a hop of the feed graph).

    ``p_in = p_out / eta(load %) + idle_loss`` on the same curve ``source_heat`` uses; a PDU / ATS passes the power through
    unchanged. Where the efficiency is unknown the hop passes ``p_out`` through and says so: ``lower_bound: True`` (the
    real input is higher), never a guessed figure. ``heat_w`` is ``source_heat``'s (``None`` when unknown).
    """
    h = source_heat(ps, p_out_w, units)
    out = {"heat_w": h["heat_w"], "eta": h.get("eta"), "lower_bound": not h.get("complete", False)}
    if h["heat_w"] is None:
        return {**out, "p_in_w": p_out_w, "reason": h["reason"]}
    if h["basis"] == "ignored":
        return {**out, "p_in_w": p_out_w}
    if h["basis"] == "modules":
        parts = [source_input(u, p_out_w / len(units)) for u in units or []]
        return {**out, "p_in_w": sum(p["p_in_w"] for p in parts)}
    return {**out, "p_in_w": p_out_w / h["eta"] + (h["idle_loss_w"] or 0)}
