"""Per-rack power and heat budget (MODULES.md "PSU and fan FRUs").

Pure: ``rack_power(rack, nodes, devices, catalog)`` folds the placed nodes' device
wattage, installed-module wattage and installed PSUs into rack totals, BTU/h and
a per-node PSU redundancy verdict.

Never guessed: a wattage that is not published (``null``), is marked UNVERIFIED in
the pack's field_provenance, or belongs to a node with no known pack device is
*excluded from the totals* and listed under ``unknown`` instead (UNVERIFIED rows
carry the claimed figure so the operator can see it). The built-in device classes
are class-level estimates, not vendor data, so they are reported the same way.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.models import Node, Rack
from app.services.modules import Catalog, effective_installed
from app.services.power_source import runtime, source_heat

if TYPE_CHECKING:  # pragma: no cover
    from app.api.device_types import DeviceType

BTU_PER_WATT_HOUR = 3.412


def _watts(value: object, status: str | None, unknown: list, ctx: dict, field: str) -> float:
    """Counted watts for one figure, or 0.0 after recording why it is not counted."""
    if value is None:
        unknown.append({**ctx, "field": field, "reason": "not-published"})
    elif status == "UNVERIFIED":
        unknown.append({**ctx, "field": field, "reason": "unverified", "claimed_w": value})
    else:
        return float(value)
    return 0.0


def _redundancy(rated: list[float], load: float | None, slots_empty: int) -> dict:
    cap = sum(rated)
    out = {"psu_count": len(rated), "capacity_w": cap or None, "load_w": load, "psu_slots_empty": slots_empty}
    if load is None or not rated:
        return {**out, "status": "unknown", "n_plus_1": None, "two_n": None}
    ordered = sorted(rated)
    n_plus_1 = len(rated) >= 2 and cap - ordered[-1] >= load
    two_n = len(rated) >= 2 and len(rated) % 2 == 0 and sum(ordered[:len(rated) // 2]) >= load
    status = "insufficient" if cap < load else "redundant" if n_plus_1 else "non-redundant"
    return {**out, "status": status, "n_plus_1": n_plus_1, "two_n": two_n}


def node_power(node: Node, device: "DeviceType | None", catalog: Catalog, unknown: list) -> dict:
    ctx = {"node_id": node.id, "node": node.name}
    typical = max_w = 0.0
    if device is None:
        unknown.append({**ctx, "item": node.device_type_id or "device", "field": "typical_w/max_w",
                        "reason": "no-pack-device"})
    else:
        c = {**ctx, "item": device.id}
        prov = device.power_provenance or {}
        typical += _watts(device.power_watts_idle, prov.get("typical_w"), unknown, c, "typical_w")
        max_w += _watts(device.power_watts_max, prov.get("max_w"), unknown, c, "max_w")
    rated: list[float] = []
    for rec in effective_installed(node, device, catalog):
        module = catalog.get(rec.part)
        c = {**ctx, "item": rec.part}
        if module is None:
            unknown.append({**c, "field": "typical_w/max_w", "reason": "part-not-in-catalog"})
            continue
        power = module.power or {}
        status = (module.field_provenance.get("power") or {}).get("status")
        if module.category == "psu":
            if power.get("rated_w") is not None and status != "UNVERIFIED":
                rated.append(float(power["rated_w"]))
            else:
                unknown.append({**c, "field": "rated_w", "reason": "unverified" if status == "UNVERIFIED" else "not-published"})
        for key in ("typical_w", "max_w"):
            if module.category == "psu" and power.get(key) is None:
                continue  # a PSU's own draw is part of the chassis figure
            w = _watts(power.get(key), status, unknown, c, key)
            if key == "typical_w":
                typical += w
            else:
                max_w += w
    psu_slots = [s for s in (device.slots if device else None) or [] if "psu" in s["accepts"]]
    load = max_w or typical or None
    return {"node_id": node.id, "name": node.name, "device_type_id": node.device_type_id,
            "typical_w": typical, "max_w": max_w,
            "psu": _redundancy(rated, load, max(len(psu_slots) - len(rated), 0)) if psu_slots
            else {"status": "unmodeled", "psu_count": 0, "capacity_w": None, "load_w": load,
                  "n_plus_1": None, "two_n": None, "psu_slots_empty": 0}}


def source_row(node: Node, device: "DeviceType", catalog: Catalog, it_typical: float, it_max: float, unknown: list) -> dict:
    """A UPS / PDU / ATS / plant / inverter node: its own loss heat (counted in the totals as typical_w/max_w) and runtime.

    ponytail: the load is the rack's own IT draw (as counted above); the feeds graph (PWR-2) will replace it with the real
    downstream load (every source in the rack sees the whole IT draw). A power source's draw is its loss, not the load it carries, so the load is never counted twice.
    """
    ps, ctx = device.power_source, {"node_id": node.id, "node": node.name, "item": device.id}
    installed = [(r, catalog.get(r.part)) for r in effective_installed(node, device, catalog)]
    units = [m.power_source for _, m in installed if m and m.category == "power-module"]
    ebm = [m for _, m in installed if m and m.category == "battery-module"]
    ebm_strings = sum((m.battery or {}).get("strings") or 0 for m in ebm)
    out: dict = {"kind": ps["kind"], "load_basis": "rack-it-draw"}
    heat = {}
    for label, load in (("typical", it_typical), ("max", it_max)):
        h = heat[label] = source_heat(ps, load, units)
        out[label] = {**h, **({"runtime": runtime(device.battery, ps.get("rated_w"), load, len(ebm), ebm_strings or None)}
                              if device.battery else {})}
        if h["heat_w"] is None:
            unknown.append({**ctx, "field": f"heat_w ({label})", "reason": h["reason"]})
    if device.battery:
        out["ebm_installed"] = len(ebm)
    return {"node_id": node.id, "name": node.name, "device_type_id": node.device_type_id,
            "typical_w": heat["typical"]["heat_w"] or 0.0, "max_w": heat["max"]["heat_w"] or 0.0,
            "psu": {"status": "unmodeled", "psu_count": 0, "capacity_w": None, "load_w": None, "n_plus_1": None,
                    "two_n": None, "psu_slots_empty": 0},
            "power_source": out}


def rack_power(rack: Rack, nodes: list[Node], devices: dict[str, "DeviceType"], catalog: Catalog) -> dict:
    unknown: list[dict] = []
    mine = sorted((n for n in nodes if n.rack_id == rack.id), key=lambda n: (n.ru_start or 0, n.name))
    source = {n.id for n in mine if getattr(devices.get(n.device_type_id or ""), "power_source", None)}
    done = {n.id: node_power(n, devices.get(n.device_type_id or ""), catalog, unknown) for n in mine if n.id not in source}
    it_typical = sum(r["typical_w"] for r in done.values())
    it_max = sum(r["max_w"] for r in done.values())
    rows = [done[n.id] if n.id in done else source_row(n, devices[n.device_type_id], catalog, it_typical, it_max, unknown)
            for n in mine]
    typical = round(sum(r["typical_w"] for r in rows), 3)
    max_w = round(sum(r["max_w"] for r in rows), 3)
    statuses = [r["psu"]["status"] for r in rows]
    return {
        "rack_id": rack.id, "rack": rack.name, "node_count": len(rows),
        "totals": {"typical_w": typical, "max_w": max_w,
                   "typical_btu_h": round(typical * BTU_PER_WATT_HOUR, 1),
                   "max_btu_h": round(max_w * BTU_PER_WATT_HOUR, 1),
                   "psu_capacity_w": sum(r["psu"]["capacity_w"] or 0 for r in rows)},
        "redundancy": {s: statuses.count(s) for s in
                       ("redundant", "non-redundant", "insufficient", "unknown", "unmodeled")},
        "nodes": rows,
        "unknown": unknown,
        "unknown_count": len(unknown),
    }
