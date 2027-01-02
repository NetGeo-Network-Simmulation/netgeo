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

from collections.abc import Iterable
from typing import TYPE_CHECKING

from app.models import Node, PowerFeed, Rack
from app.services.cooling import rack_cooling
from app.services.modules import Catalog, effective_installed
from app.services.power_graph import (
    AB_IMBALANCE_WARN_PCT,
    BASES,
    analyze,
    implied_dc_feeds,
    is_power_plant,
    open_feeds,
    psu_inlets,
    rack_power_domain,
    simulate_failure,
    source_context,
)
from app.services.power_source import runtime, source_heat

if TYPE_CHECKING:  # pragma: no cover
    from app.api.device_types import DeviceType

BTU_PER_WATT_HOUR = 3.412
DC_NOMINAL_V, DC_MIN_V = 48.0, 40.5   # interface "A" of ETSI EN 300 132-2: nominal, and the lowest normal service voltage
DC_PROTECTION = 1.5                   # same standard, clause 4.6: protection rated 1.5 times the highest steady current
HEADROOM_WARN_PCT = 80.0      # design heuristic, not vendor data: a rack above this share of its ceiling is flagged
LOSSY_KINDS = frozenset({"ups", "inverter", "rectifier-plant"})   # sources whose loss heat and runtime depend on the load they carry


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


def equipment_mass(devices: Iterable[DeviceType | None]) -> tuple[float, int]:
    """Sum of the published masses (kg), and how many of the devices have none: the sum is then a lower bound."""
    masses = [((d.physical or {}) if d else {}).get("weight_kg") for d in devices]
    return sum(float(m) for m in masses if m), sum(1 for m in masses if not m)


def node_power(node: Node, device: DeviceType | None, catalog: Catalog, unknown: list) -> dict:
    ctx = {"node_id": node.id, "node": node.name}
    typical = max_w = 0.0
    if node.power_state == "off":   # switched off or last PSU pulled: draws nothing, counts in no total
        return {"node_id": node.id, "name": node.name, "device_type_id": node.device_type_id,
                "typical_w": 0.0, "max_w": 0.0,
                "psu": {"status": "off", "psu_count": 0, "capacity_w": None, "load_w": None, "n_plus_1": None,
                        "two_n": None, "psu_slots_empty": 0}}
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
    load = max_w or typical or None  # PSU redundancy judges the published draw only, never the PSU-rating bound below
    max_basis = "published"
    if device is not None and device.power_watts_max is None and rated:
        # No published chassis maximum: the largest installed PSU's verified rating bounds the whole node's draw
        # (modules included), so planning counts that ceiling instead of 0 W (RC4 QA F29, C9300-48P + 715 W PSU).
        max_w, max_basis = max(rated), "psu_rated"
        unknown[:] = [u for u in unknown if not (u.get("node_id") == node.id and u.get("item") == device.id
                                                 and u.get("field") == "max_w")]
    psu_slots = [s for s in (device.slots if device else None) or [] if "psu" in s["accepts"]]
    return {"node_id": node.id, "name": node.name, "device_type_id": node.device_type_id,
            "typical_w": typical, "max_w": max_w, "max_basis": max_basis,
            "psu": _redundancy(rated, load, max(len(psu_slots) - len(rated), 0)) if psu_slots
            else {"status": "unmodeled", "psu_count": 0, "capacity_w": None, "load_w": load,
                  "n_plus_1": None, "two_n": None, "psu_slots_empty": 0}}


def source_row(node: Node, device: DeviceType, catalog: Catalog, load: dict[str, float], load_basis: str, unknown: list,
               **extra) -> dict:
    """A UPS / PDU / ATS / plant / inverter node: its own loss heat (counted in the totals as typical_w/max_w) and runtime.

    ``load`` is what the unit carries, per basis (``typical`` / ``max``): from the feed graph (``load_basis: "feeds"``), or, for a
    rack with no feeds, the rack's IT draw (``rack-it-draw``, divided among the loss-bearing sources: ``rack-it-draw-split``).
    A power source's draw is its loss, not the load it carries, so the carried load is never added to the rack totals.
    """
    ps, ctx = device.power_source, {"node_id": node.id, "node": node.name, "item": device.id}
    units, n_ebm, strings = source_context(node, device, catalog)
    out: dict = {"kind": ps["kind"], "load_basis": load_basis, **extra}
    heat = {}
    for label in BASES:
        h = heat[label] = source_heat(ps, load[label], units)
        out[label] = {**h, **({"runtime": runtime(device.battery, ps.get("rated_w"), load[label], n_ebm, strings)}
                              if device.battery else {})}
        if h["heat_w"] is None:
            unknown.append({**ctx, "field": f"heat_w ({label})", "reason": h["reason"]})
    if device.battery:
        out["ebm_installed"] = n_ebm
    return {"node_id": node.id, "name": node.name, "device_type_id": node.device_type_id,
            "typical_w": heat["typical"]["heat_w"] or 0.0, "max_w": heat["max"]["heat_w"] or 0.0,
            "psu": {"status": "unmodeled", "psu_count": 0, "capacity_w": None, "load_w": None, "n_plus_1": None,
                    "two_n": None, "psu_slots_empty": 0},
            "power_source": out}


def _consumers(nodes: list[Node], devices: dict[str, DeviceType], catalog: Catalog) -> tuple[dict[str, dict], set[str]]:
    """``node_power`` row per consumer (non-source) node, and the ids whose draw has unpublished parts."""
    unknown: list[dict] = []
    rows = {n.id: node_power(n, devices.get(n.device_type_id or ""), catalog, unknown) for n in nodes
            if not getattr(devices.get(n.device_type_id or ""), "power_source", None)}
    return rows, {u["node_id"] for u in unknown}


def project_graph(nodes: list[Node], feeds: list[PowerFeed], devices: dict[str, DeviceType], catalog: Catalog, racks: list[Rack] = ()) -> dict:
    """The feed graph analysis (``power_graph.analyze``) over every node of a project, consumers priced by ``node_power``."""
    rows, incomplete = _consumers(nodes, devices, catalog)
    return analyze({n.id: n for n in nodes}, feeds, devices, catalog, rows, incomplete, {"feeds": open_feeds(feeds, nodes, list(racks))})


def project_view(project_id: str, nodes: list[Node], feeds: list[PowerFeed], devices: dict[str, DeviceType],
                 catalog: Catalog, racks: list[Rack] = ()) -> dict:
    """``GET /projects/{id}/power-graph``: the analysis as lists, plus a summary and the loss heat per rack.

    Loss heat of every hop is attributed to the rack where the power device sits (``heat_by_rack``, ``None`` rack = unplaced); a
    hop whose efficiency is unknown adds nothing and is counted in ``unknown_heat`` (never guessed).
    """
    g = project_graph(nodes, feeds, devices, catalog, racks)
    rows = list(g["nodes"].values())
    consumers = [r for r in rows if r["kind"] == "consumer"]
    heat: dict[str | None, dict[str, float]] = {}
    unknown_heat = []
    for r in rows:
        if r["kind"] == "consumer":
            continue
        for b in BASES:
            w = r[b]["heat_w"]
            if w is None:
                unknown_heat.append({"node_id": r["node_id"], "node": r["name"], "basis": b})
            else:
                bucket = heat.setdefault(r["rack_id"], {"typical_w": 0.0, "max_w": 0.0})
                bucket[f"{b}_w"] = round(bucket[f"{b}_w"] + w, 3)
    unfed = [{"node_id": n.id, "name": n.name, "rack_id": n.rack_id} for n in nodes
             if n.id not in g["nodes"] and not getattr(devices.get(n.device_type_id or ""), "power_source", None)] if feeds else []
    status = [r["redundancy"]["status"] for r in consumers]
    return {
        "project_id": project_id, "cycle": g["cycle"], "nodes": rows, "feeds": list(g["feeds"].values()),
        "utilities": [{"id": k, "name": k.split(":", 1)[1], **v} for k, v in g["utilities"].items()],
        "summary": {"consumers": len(consumers), "2N": status.count("2N"), "N+1": status.count("N+1"), "N": status.count("N"),
                    "single_fed": sum(1 for r in consumers if r["redundancy"]["single_fed"]),
                    "spof": sum(1 for r in consumers if r["redundancy"]["spof"]), "unfed": len(unfed)},
        "spof": [{"node_id": r["node_id"], "name": r["name"], "spof_nodes": r["redundancy"]["spof_nodes"]}
                 for r in consumers if r["redundancy"]["spof"]],
        "unfed_consumers": unfed,
        "heat_by_rack": [{"rack_id": k, **v, "typical_btu_h": round(v["typical_w"] * BTU_PER_WATT_HOUR, 1),
                          "max_btu_h": round(v["max_w"] * BTU_PER_WATT_HOUR, 1)} for k, v in sorted(heat.items(), key=lambda kv: str(kv[0]))],
        "unknown_heat": unknown_heat,
        "warnings": g["warnings"] + [{"code": "single_fed", "node_id": r["node_id"], "node": r["name"]}
                                     for r in consumers if r["redundancy"]["single_fed"]]
        + [{"code": "single_point_of_failure", "node_id": r["node_id"], "node": r["name"], "spof_nodes": r["redundancy"]["spof_nodes"]}
           for r in consumers if r["redundancy"]["spof"]],
    }


def project_failure(nodes: list[Node], feeds: list[PowerFeed], devices: dict[str, DeviceType], catalog: Catalog,
                    failed: dict) -> dict:
    """``power_graph.simulate_failure`` over a whole project."""
    rows, incomplete = _consumers(nodes, devices, catalog)
    return simulate_failure({n.id: n for n in nodes}, feeds, devices, catalog, rows, incomplete, failed)


def _dc_supply(graph: dict, ids: set[str], nodes: dict[str, Node], racks: dict[str, str]) -> list[dict]:
    """Where this rack's -48 V comes from, per side. Either side must carry everything alone when the other is lost, so the current
    and its protection are those of the whole DC load."""
    ends: dict[tuple[str, str], None] = {}
    load, unknown = 0.0, False
    for f in graph["feeds"].values():
        if f["power_type"] != "dc" or f["to"] not in ids:
            continue
        load += f["max"]
        unknown |= f["lower_bound"]["max"]
        ends[(f["side"], f["from"])] = None
    amps = load / DC_NOMINAL_V
    out = []
    for side, src in sorted(ends):
        n = nodes.get(src)
        out.append({"side": side, "source_id": src if n else None, "source": n.name if n else src.split(":", 1)[1],
                    "rack_id": n.rack_id if n else None, "rack": racks.get(n.rack_id or "") if n else None,
                    "load_w": round(load, 1), "load_a": round(amps, 2), "worst_a": round(load / DC_MIN_V, 2),
                    "protection_min_a": round(amps * DC_PROTECTION, 2), "lower_bound": unknown})
    return out


def _headroom(kind: str, capacity: float | None, load: float, warnings: list) -> dict:
    if capacity is None:
        return {"capacity_w": None, "load_w": round(load, 3), "used_pct": None, "status": "unset"}
    pct = round(100 * load / capacity, 1)
    status = "exceeded" if load > capacity else "low" if pct >= HEADROOM_WARN_PCT else "ok"
    if status != "ok":
        warnings.append({"code": f"{kind}_capacity_exceeded" if status == "exceeded" else f"{kind}_headroom_low",
                         "capacity_w": capacity, "load_w": round(load, 3), "used_pct": pct})
    return {"capacity_w": capacity, "load_w": round(load, 3), "used_pct": pct, "status": status}


def _ab_balance(feeds: list[dict]) -> dict:
    """Watts the rack's consumers pull through the feeds of side A, B and, where there is one, C, per basis."""
    out = {}
    names = ("A", "B", "C") if any(f["side"] == "C" for f in feeds) else ("A", "B")
    for basis in BASES:
        watts = {s: sum(f[basis] for f in feeds if f["side"] == s) for s in names}
        total = sum(watts.values())
        pct = round(100 * (max(watts.values()) - min(watts.values())) / total, 1) if total else 0.0
        out[basis] = {**{f"{s}_w": round(w, 3) for s, w in watts.items()}, "imbalance_pct": pct,
                      "status": "none" if not total else "single-sided" if sum(1 for w in watts.values() if w) < 2
                      else "imbalanced" if pct > AB_IMBALANCE_WARN_PCT else "balanced"}
    return out


def rack_power(rack: Rack, nodes: list[Node], devices: dict[str, DeviceType], catalog: Catalog,
               feeds: list[PowerFeed] = (), racks: list[Rack] = ()) -> dict:
    """Power / heat budget of one rack. With ``racks`` (all of the project) its DC loads are wired to their plant by themselves.

    ``nodes`` may hold the whole project (only this rack's are listed); ``feeds`` are the project's power feeds.

    Where the rack's devices are wired with feeds (``feeds_mode: "graph"``), every power source carries exactly the load that
    flows through its feeds (``power_graph.analyze``). Without feeds (``legacy``) there is nothing to trace, so a source carries
    the rack's IT draw; with several loss-bearing sources (UPS / inverter / plant) that draw is split equally between them
    (``load_basis: "rack-it-draw-split"``, ``load_share``, warning ``unfed_sources_split``): an assumption, flagged, instead of
    giving each source the whole load, which counted the IT draw and the loss heat once per UPS. PDU / ATS keep the full draw
    for information only; they have no loss.
    """
    unknown: list[dict] = []
    warnings: list[dict] = []
    mine = sorted((n for n in nodes if n.rack_id == rack.id), key=lambda n: (n.ru_start or 0, n.name))
    domain = rack_power_domain(rack, list(nodes), devices)
    has_plant = domain == "dc" and rack.power_domain != "dc"
    mismatches = []
    if domain in ("ac", "dc"):
        for n in mine:
            device = devices.get(n.device_type_id or "")
            if device is None or getattr(device, "power_source", None):
                continue
            for inlet in psu_inlets(n, device, catalog):
                if inlet.get("domain") and inlet["domain"] != domain:
                    article = "an" if domain == "ac" else "a"
                    mismatches.append({
                        "node_id": n.id, "node": n.name, "psu_slot": inlet["slot"],
                        "part": inlet.get("part"), "psu_domain": inlet["domain"],
                        "rack_domain": domain,
                        "message": f"{n.name}'s PSU bay '{inlet['slot']}' is {inlet['domain'].upper()}-only "
                                   f"but {rack.name} is {article} {domain.upper()} rack",
                    })
    warnings.extend({"code": "power_domain_mismatch", **row} for row in mismatches)
    own = [n for n in mine if is_power_plant(devices.get(n.device_type_id or ""))]
    fed = [n for n in mine if n.device_type_id in devices and not getattr(devices[n.device_type_id], "power_source", None) and not devices[n.device_type_id].device_class]
    if own and fed:
        warnings.append({"code": "power_shares_rack", "node_ids": [n.id for n in own],
                         "message": f"{', '.join(n.name for n in own)} share{'s' if len(own) == 1 else ''} {rack.name} with network equipment"})
    ids = {n.id for n in mine}
    source = {n.id for n in mine if getattr(devices.get(n.device_type_id or ""), "power_source", None)}
    done = {n.id: node_power(n, devices.get(n.device_type_id or ""), catalog, unknown) for n in mine if n.id not in source}
    it = {b: sum(r[f"{b}_w"] for r in done.values()) for b in BASES}

    graph = None
    drawn = any(f.from_node_id in ids or f.to_node_id in ids for f in feeds)   # someone wired this rack by hand
    feeds = [*feeds, *implied_dc_feeds(list(nodes), list(racks), devices, catalog, list(feeds))]
    if any(f.from_node_id in ids or f.to_node_id in ids for f in feeds):
        graph = project_graph(list(nodes), list(feeds), devices, catalog, list(racks))
        if graph["cycle"]:
            warnings.append({"code": "power_cycle", "node_ids": graph["cycle"]})
            graph = None
    if graph and not drawn:   # only the DC side is known: the rest of the rack keeps the plain budget
        it = {b: sum(r[f"{b}_w"] for k, r in done.items() if k not in graph["nodes"]) for b in BASES}
    carriers = [n for n in mine if n.id in source and not (graph and n.id in graph["nodes"]) and devices[n.device_type_id].power_source["kind"] in LOSSY_KINDS]

    rows = []
    for n in mine:
        if n.id in done:
            row = done[n.id]
            if graph and (drawn or n.id in graph["nodes"]):
                g = graph["nodes"].get(n.id)
                row["feeds"] = g["redundancy"] | {"state": g["state"], "policy": g["policy"], "feeds_in": g["feeds_in"]} if g \
                    else {"status": None, "feeds": 0, "state": "unfed", "single_fed": False, "spof": False, "spof_nodes": []}
                if not g:
                    warnings.append({"code": "node_unfed", "node_id": n.id, "node": n.name})
            rows.append(row)
            continue
        dev = devices[n.device_type_id]
        if graph and (drawn or n.id in graph["nodes"]):
            g = graph["nodes"].get(n.id)
            load = {b: g[b]["p_out_w"] for b in BASES} if g else {b: 0.0 for b in BASES}
            extra = {"state": g["state"], "lower_bound": g["typical"]["lower_bound"] or g["max"]["lower_bound"]} if g else {}
            if not g:
                warnings.append({"code": "source_unconnected", "node_id": n.id, "node": n.name})
            rows.append(source_row(n, dev, catalog, load, "feeds" if g else "unfed", unknown, **extra))
        elif len(carriers) > 1 and n in carriers:
            share = len(carriers)
            rows.append(source_row(n, dev, catalog, {b: it[b] / share for b in BASES}, "rack-it-draw-split", unknown,
                                   load_share=round(1 / share, 6)))
        else:
            rows.append(source_row(n, dev, catalog, it, "rack-it-draw", unknown))
    if len(carriers) > 1 and not (graph and drawn):
        warnings.append({"code": "unfed_sources_split", "node_ids": [n.id for n in carriers],
                         "message": "several UPS without feeds: the IT draw is split equally between them (an assumption)"})

    typical = round(sum(r["typical_w"] for r in rows), 3)
    max_w = round(sum(r["max_w"] for r in rows), 3)
    statuses = [r["psu"]["status"] for r in rows]
    out = {
        "rack_id": rack.id, "rack": rack.name, "node_count": len(rows),
        "totals": {"typical_w": typical, "max_w": max_w,
                   "typical_btu_h": round(typical * BTU_PER_WATT_HOUR, 1),
                   "max_btu_h": round(max_w * BTU_PER_WATT_HOUR, 1),
                   "psu_capacity_w": sum(r["psu"]["capacity_w"] or 0 for r in rows)},
        "redundancy": {s: statuses.count(s) for s in
                       ("redundant", "non-redundant", "insufficient", "unknown", "unmodeled", "off")},
        "nodes": rows,
        "unknown": unknown,
        "unknown_count": len(unknown),
        "feeds_mode": "graph" if graph else "legacy",
        "power_domain": domain,
        "power_domain_source": "rectifier-in-rack" if has_plant else "configured",
        "power_domain_mismatches": mismatches,
    }
    out["lower_bound"] = {basis: any(basis in u["field"] for u in unknown) for basis in ("typical_w", "max_w")}
    mass, out["mass_unpublished"] = equipment_mass(devices.get(n.device_type_id or "") for n in mine)
    out["cooling"] = rack_cooling(typical, max_w, mass)
    load = max_w or typical
    out["headroom"] = {"power": _headroom("power", rack.power_capacity_w, load, warnings),
                       "heat": _headroom("heat", rack.heat_capacity_w, load, warnings)}
    if graph:
        mine_nodes = [r for r in (graph["nodes"].get(n.id) for n in mine if n.id in done) if r]
        feed_redundancy = {s: sum(1 for g in mine_nodes if g["redundancy"]["status"] == s) for s in ("2N", "N+1", "N")}
        feed_redundancy["unfed"] = sum(1 for n in mine if n.id in done and n.id not in graph["nodes"]) if drawn else 0
        out["feed_redundancy"] = feed_redundancy
        out["spof"] = [{"node_id": g["node_id"], "name": g["name"], "spof_nodes": g["redundancy"]["spof_nodes"]}
                       for g in mine_nodes if g["redundancy"]["spof"]]
        out["ab_balance"] = _ab_balance([f for f in graph["feeds"].values() if f["to"] in done])
        warnings += [w for w in graph["warnings"] if w.get("node_id") in ids]
        for g in mine_nodes:
            r = g["redundancy"]
            if r["single_fed"]:
                warnings.append({"code": "single_fed", "node_id": g["node_id"], "node": g["name"]})
            if r["spof"]:
                warnings.append({"code": "single_point_of_failure", "node_id": g["node_id"], "node": g["name"],
                                 "spof_nodes": r["spof_nodes"]})
        if any(b["status"] in ("imbalanced", "single-sided") for b in out["ab_balance"].values()):
            warnings.append({"code": "ab_imbalance", "ab_balance": out["ab_balance"]})
    else:
        out["feed_redundancy"] = out["spof"] = out["ab_balance"] = None
    out["dc_supply"] = _dc_supply(graph, ids, {n.id: n for n in nodes}, {r.id: r.name for r in racks}) if graph else []
    out["warnings"] = warnings
    return out
