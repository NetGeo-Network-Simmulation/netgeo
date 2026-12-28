"""Auto-rack planner (UX-BE): put a project's unracked devices into its racks.

Pure and deterministic. ``plan`` is a dry run that returns placements, rejected devices (with a
machine-readable reason) and capacity violations; ``revision`` hashes exactly the state the plan
depends on, so ``confirm`` can refuse a plan that went stale. Power and heat reuse
``rack_power.node_power``, so unknown or UNVERIFIED wattage is never counted, only reported.

Order: power equipment first, then (role rank, RU span, node id); each takes the lowest free RU span
of the first rack (by name, then id) that fits it within the rack's power and heat ceilings.
"""
from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

from app.models import Node, Rack
from app.services.modules import Catalog
from app.services.power_graph import is_power_plant
from app.services.rack_power import node_power

if TYPE_CHECKING:  # pragma: no cover
    from app.api.device_types import DeviceType

ROLE_ORDER = ("router", "firewall", "olt", "switch", "server")   # top of the rack first
RACKMOUNT_KINDS = frozenset(ROLE_ORDER)
NON_RACK_FORM_FACTORS = frozenset({"pole-mount", "wall-mount", "strand-mount", "ceiling-mount"})


def is_rackable_form_factor(form_factor: str | None) -> bool:
    """Whether the pack's physical form factor is compatible with a 19-inch rack."""
    if not form_factor:
        return True
    return not form_factor.startswith("outdoor-") and form_factor not in NON_RACK_FORM_FACTORS


def _too_wide(device: DeviceType | None) -> float | None:
    """The stated rack width in inches when it is over 19, the only rack width modelled."""
    width = (device.physical or {}).get("rack_width_in") if device else None
    return width if width and width > 19 else None


def rack_placement_refusal(device: DeviceType | None, node_name: str) -> str | None:
    """Human-readable reason a catalog device cannot enter a rack, or None when it can."""
    if width := _too_wide(device):
        return f"{device.name} needs a {width}-inch rack and does not fit a 19-inch rack"
    form_factor = (device.physical or {}).get("form_factor") if device else None
    if is_rackable_form_factor(form_factor):
        return None
    return f"{device.name if device else node_name} is not rack equipment ({form_factor})"


def pack_ru_span(device: DeviceType | None) -> int | None:
    """Verified rack-unit span declared by a device pack, else None."""
    ru = (device.physical or {}).get("ru") if device else None
    if isinstance(ru, int) and not isinstance(ru, bool):
        return ru if ru >= 1 else None
    return None


def node_ru(node: Node, device: DeviceType | None) -> int | None:
    """RU span to reserve, or None when the node is not rack equipment."""
    if node.mount is not None:
        return None
    if device is not None and not is_rackable_form_factor((device.physical or {}).get("form_factor")):
        return None
    if _too_wide(device):
        return None
    if (ru := pack_ru_span(device)) is not None:
        return ru
    return max(node.ru_span or 1, 1) if node.kind in RACKMOUNT_KINDS else None


def _load_w(node: Node, device: DeviceType | None, catalog: Catalog, unknown: list) -> float:
    row = node_power(node, device, catalog, unknown)
    return row["max_w"] or row["typical_w"]


def _power_display(device: DeviceType | None) -> tuple[float | None, str]:
    """Claimed chassis draw for UI display; the verified/counted value stays in ``watts``."""
    if device is None:
        return None, "unknown"
    claimed = max(
        (v for v in (device.power_watts_max, device.power_watts_idle) if isinstance(v, (int, float))),
        default=None,
    )
    if claimed is None:
        return None, "not-published"
    provenance = device.power_provenance or {}
    statuses = {provenance.get("typical_w"), provenance.get("max_w")}
    return float(claimed), "unverified" if "UNVERIFIED" in statuses else "verified"


def _power_first(node: Node, device: DeviceType | None) -> bool:
    return bool(device and (device.category == "power" or device.power_source or device.battery))


def _weight_kg(device: DeviceType | None) -> float:
    physical = (device.physical or {}) if device else {}
    return float(physical.get("weight_kg") or physical.get("weight_max_kg") or 0)


def _fits(rack: Rack, node: Node) -> bool:
    return rack.site_id is None or node.site_id is None or rack.site_id == node.site_id


def _free_start(used: set[int], height: int, span: int) -> int | None:
    for start in range(1, height - span + 2):
        if not any(u in used for u in range(start, start + span)):
            return start
    return None


def revision(nodes: list[Node], racks: list[Rack], devices: dict[str, DeviceType], catalog: Catalog) -> str:
    """Token over everything a plan reads: placement fields, RU/watts per node, rack size and ceilings."""
    rows = []
    for n in sorted(nodes, key=lambda n: n.id):
        dev = devices.get(n.device_type_id or "")
        rows.append([n.id, n.kind, n.rack_id, n.ru_start, n.ru_span, n.site_id, n.device_type_id,
                     n.mount.model_dump() if hasattr(n.mount, "model_dump") else n.mount,
                     node_ru(n, dev), _load_w(n, dev, catalog, [])])
    cells = [[r.id, r.ru_height, r.site_id, r.power_capacity_w, r.heat_capacity_w] for r in sorted(racks, key=lambda r: r.id)]
    raw = json.dumps({"nodes": rows, "racks": cells}, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def plan(nodes: list[Node], racks: list[Rack], devices: dict[str, DeviceType], catalog: Catalog,
         node_ids: set[str] | None = None, rack_ids: set[str] | None = None) -> dict:
    unknown: list[dict] = []
    targets = sorted((r for r in racks if rack_ids is None or r.id in rack_ids), key=lambda r: (r.name, r.id))
    used = {r.id: set() for r in targets}
    power = {r.id: 0.0 for r in targets}
    for n in nodes:                       # what is already racked (not just the requested racks' own)
        if n.rack_id in used and n.ru_start is not None:
            used[n.rack_id].update(range(n.ru_start, n.ru_start + (n.ru_span or 1)))
        if n.rack_id in power:
            power[n.rack_id] += _load_w(n, devices.get(n.device_type_id or ""), catalog, [])

    # rectifiers and batteries stand apart from what they feed wherever there is a rack to spare
    holds = {r.id: {is_power_plant(devices.get(n.device_type_id or "")) for n in nodes if n.rack_id == r.id} for r in targets}
    baseline = dict(power)
    candidates = [n for n in nodes if n.rack_id is None and (node_ids is None or n.id in node_ids)]
    rows = []
    for n in candidates:
        dev = devices.get(n.device_type_id or "")
        rows.append((n, dev, node_ru(n, dev)))
    # Racks fill from the bottom: batteries and UPSs go in first, the heaviest lowest, so the cabinet cannot tip.
    rows.sort(key=lambda t: (0 if _power_first(t[0], t[1]) else 1, -_weight_kg(t[1]) if _power_first(t[0], t[1]) else 0,
                             ROLE_ORDER.index(t[0].kind) if t[0].kind in ROLE_ORDER else len(ROLE_ORDER),
                             t[2] or 0, t[0].id))

    placements, rejected, violations = [], [], []
    for n, dev, ru in rows:
        base = {"node_id": n.id, "name": n.name, "kind": n.kind}
        if ru is None:
            rejected.append({**base, "reason": "not_rackmountable",
                             "message": _too_wide(dev) and rack_placement_refusal(dev, n.name) or f"{n.name} is not rack equipment ({'tower' if getattr(n, 'intent', None) and n.intent.get('map_role') == 'tower' else n.kind}, mounted outdoors or 0 RU)"})
            continue
        if not targets:
            rejected.append({**base, "reason": "no_rack", "message": "the project has no rack to place into"})
            continue
        watts = _load_w(n, dev, catalog, unknown)
        placed, why = None, "no_free_ru"
        plant = is_power_plant(dev)
        for rack in sorted(targets, key=lambda r: (not plant) in holds[r.id]):
            if not _fits(rack, n):
                continue
            start = _free_start(used[rack.id], rack.ru_height, ru)
            if start is None:
                continue
            after = power[rack.id] + watts
            over = [(kind, cap) for kind, cap in (("power", rack.power_capacity_w), ("heat", rack.heat_capacity_w))
                    if cap is not None and after > cap]
            if over:
                why = f"{over[0][0]}_capacity"
                violations.extend({"rack_id": rack.id, "rack": rack.name, "kind": kind, "capacity_w": cap,
                                   "projected_w": round(after, 3), "node_id": n.id} for kind, cap in over)
                continue
            placed = (rack, start)
            break
        if placed is None:
            rejected.append({**base, "reason": why, "message": {
                "no_free_ru": f"no rack has {ru} free RU for {n.name}",
                "power_capacity": f"{n.name} would exceed a rack's power capacity",
                "heat_capacity": f"{n.name} would exceed a rack's heat capacity"}[why]})
            continue
        rack, start = placed
        used[rack.id].update(range(start, start + ru))
        holds[rack.id].add(plant)
        power[rack.id] += watts
        power_w, power_status = _power_display(dev)
        placements.append({**base, "rack_id": rack.id, "rack": rack.name, "ru_start": start, "ru_span": ru,
                           "watts": watts, "power_w": power_w, "power_status": power_status})

    for rack in targets:   # racks already over a ceiling before any placement
        for kind, cap in (("power", rack.power_capacity_w), ("heat", rack.heat_capacity_w)):
            if cap is not None and baseline[rack.id] > cap:
                violations.append({"rack_id": rack.id, "rack": rack.name, "kind": kind, "capacity_w": cap,
                                   "projected_w": round(baseline[rack.id], 3)})
    return {
        "order": ["power", "role", "ru", "id"],
        "placements": placements,
        "rejected": rejected,
        "capacity_violations": violations,
        "racks": [{"rack_id": r.id, "name": r.name, "ru_height": r.ru_height, "ru_used": len(used[r.id]),
                   "power_w": round(power[r.id], 3), "power_capacity_w": r.power_capacity_w,
                   "heat_w": round(power[r.id], 3), "heat_capacity_w": r.heat_capacity_w} for r in targets],
        "unknown_power": sorted({u["node_id"] for u in unknown if u["field"] != "typical_w" and u["node_id"] in {p["node_id"] for p in placements}}),
    }
