"""Power feed graph (PWR-2a): feed validation, load propagation, redundancy, failure simulation.

A ``PowerFeed`` is an edge ``outlet of a power device (or a named utility) -> inlet of a consumer``. Pure functions only:
callers pass the project's nodes / feeds, the pack devices and the module catalog (``rack_power.project_power`` is the glue).

This file is built up in groups: feed validation first (connectors, counts, cycles), then propagation, then redundancy.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.exceptions.base import Conflict, NotFound, ValidationError
from app.models import Node, PowerFeed

if TYPE_CHECKING:  # pragma: no cover
    from app.api.device_types import DeviceType

Devices = "dict[str, DeviceType]"


# --- device facts read from the pack --------------------------------------------------------------------------------
def _ps(device: "DeviceType | None") -> dict | None:
    return getattr(device, "power_source", None) or None


def _psu_slots(device: "DeviceType | None") -> list[str]:
    return [s["id"] for s in (device.slots if device else None) or [] if "psu" in s.get("accepts", [])]


def _psu_capacity(device: "DeviceType | None") -> int | None:
    """How many supplies a consumer can take: its PSU bays, else the pack's ``power_supply.count``; None = unknown."""
    if not device:
        return None
    return len(_psu_slots(device)) or (device.power_supply or {}).get("count")


# --- connector compatibility ----------------------------------------------------------------------------------------
_IEC_ACCEPTS = {"c13": {"c14"}, "c19": {"c20", "c14"}, "c13|c19": {"c14", "c20"}}   # outlet class -> inlet classes


def _norm(token: str) -> tuple[str, str] | None:
    """(family, key) of a pack connector token, or None when the token is too generic to judge (``iec``, ``hardwire-3w``)."""
    t = token.strip().lower()
    if t.startswith("iec-60309"):
        return "60309", t
    if t.startswith("iec-cx"):
        return "iec", "c13|c19"
    if t.startswith("iec-c"):
        digits = t[5:].split("-")[0]               # iec-c13-locking -> 13, iec-c19-c21 -> 19, iec-c20 -> 20
        return ("iec", f"c{digits}") if digits.isdigit() else None
    if t.startswith("nema-") and t[-1] in "rp":
        return "nema", t
    if t.startswith("dc-"):
        return "dc", t
    return None


def connector_compat(outlet: str, inlet: str) -> bool | None:
    """True / False when both pack tokens are known connectors, None (unverified) when either is not.

    IEC: a C13 outlet cord fits C14 only, a C19 outlet fits C20 (and C14: a C19 to C14 cord exists), a combined C13/C19 outlet
    (``iec-cx``) fits both. NEMA: a socket (``...r``) takes the plug (``...p``) of the same blade layout, and a 5-20R also takes
    a 5-15P. IEC 60309 must match exactly (keying). DC takes DC. Different families never mate.
    """
    o, i = _norm(outlet), _norm(inlet)
    if o is None or i is None:
        return None
    if o[0] != i[0]:
        return False
    if o[0] == "iec":
        if o[1] not in _IEC_ACCEPTS:               # an inlet-side class given as an outlet: not judgeable
            return None
        return i[1] in _IEC_ACCEPTS[o[1]]
    if o[0] == "nema":
        if not (o[1].endswith("r") and i[1].endswith("p")):
            return None
        return o[1][:-1] == i[1][:-1] or (o[1] == "nema-5-20r" and i[1] == "nema-5-15p")
    if o[0] == "60309":
        return o[1] == i[1]
    return True


def _same(a: str | None, b: str | None) -> bool:
    return a is None or b is None or a == b


def _only(types: set[str]) -> str | None:
    return next(iter(types)) if len(types) == 1 else None


def feed_connectors(feed: PowerFeed, source: "DeviceType | None", target: "DeviceType | None") -> tuple[str | None, str | None]:
    """The outlet / inlet connector types of a feed: the explicit field, else the device's only type of that kind."""
    out = feed.from_outlet or _only({o["type"] for o in (_ps(source) or {}).get("outlets") or []})
    inp = feed.to_inlet or _only({i["type"] for i in (_ps(target) or {}).get("inlets") or []})
    return out, inp


# --- validation -----------------------------------------------------------------------------------------------------
def _reachable(start: str, edges: dict[str, set[str]]) -> set[str]:
    seen, stack = set(), [start]
    while stack:
        for nxt in edges.get(stack.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def validate_feed(feed: PowerFeed, nodes: dict[str, Node], devices: "dict[str, DeviceType]", others: list[PowerFeed]) -> dict:
    """Raise a coded error when ``feed`` cannot exist next to ``others`` (every feed of the project except ``feed`` itself).

    Codes: ``unknown_node`` 404 | ``not_a_power_source`` ``unknown_outlet`` ``unknown_outlet_group`` ``unknown_inlet``
    ``unknown_psu`` ``connector_mismatch`` ``feed_cycle`` 422 | ``outlets_exceeded`` ``inlets_exceeded`` ``psu_already_fed`` 409.
    Returns ``{"compat": "ok" | "unverified", "outlet": ..., "inlet": ...}``: ``unverified`` when a connector type is not known.
    """
    target = nodes.get(feed.to_node_id)
    source = nodes.get(feed.from_node_id) if feed.from_node_id else None
    for nid, node in ((feed.from_node_id, source), (feed.to_node_id, target)):
        if nid is not None and (node is None or node.project_id != feed.project_id):
            raise NotFound(f"node '{nid}' is not in this project", code="unknown_node")
    sdev = devices.get(source.device_type_id or "") if source else None
    tdev = devices.get(target.device_type_id or "")

    if source is not None:
        down: dict[str, set[str]] = {}
        for f in others:
            if f.from_node_id:
                down.setdefault(f.from_node_id, set()).add(f.to_node_id)
        if source.id == target.id or source.id in _reachable(target.id, down):
            raise ValidationError(f"{source.name} -> {target.name} would make a power loop", code="feed_cycle")

    if source is not None:
        ps = _ps(sdev)
        if ps is None:
            raise ValidationError(f"{source.name} is not a power device (UPS/PDU/ATS/plant/inverter): it has no outlets to feed from",
                                  code="not_a_power_source")
        outlets = ps.get("outlets") or []
        if feed.from_outlet and outlets and feed.from_outlet not in {o["type"] for o in outlets}:
            raise ValidationError(f"{source.name} has no '{feed.from_outlet}' outlet (has: {sorted({o['type'] for o in outlets})})",
                                  code="unknown_outlet")
        banks = {b["id"] for b in ps.get("banks") or []} | {o["bank"] for o in outlets if o.get("bank")}
        if feed.from_outlet_group and feed.from_outlet_group not in banks:
            raise ValidationError(f"{source.name} has no outlet group '{feed.from_outlet_group}' (has: {sorted(banks)})",
                                  code="unknown_outlet_group")
        if outlets:
            def sel(o): return ((feed.from_outlet is None or o["type"] == feed.from_outlet)
                                and (feed.from_outlet_group is None or o.get("bank") == feed.from_outlet_group))
            pool = sum(o.get("count", 1) for o in outlets if sel(o))
            # ponytail: a feed that names no type / group overlaps every selection, which can over-count a mixed
            # C13+C19 PDU by one; per-outlet indices (outlet 7 of 12) are the exact model if that ever matters.
            used = sum(1 for f in others if f.from_node_id == source.id and _same(feed.from_outlet, f.from_outlet)
                       and _same(feed.from_outlet_group, f.from_outlet_group))
            if used + 1 > pool:
                raise Conflict(f"{source.name} has {pool} matching outlet(s), all already feeding something",
                               code="outlets_exceeded")

    tps = _ps(tdev)
    mine = [f for f in others if f.to_node_id == target.id]
    if tps is not None:                                       # a power device takes feeds on its inlets
        inlets = tps.get("inlets") or []
        if feed.to_psu:
            raise ValidationError(f"{target.name} is a power device: it has inlets, not PSU bays", code="unknown_psu")
        if feed.to_inlet and inlets and feed.to_inlet not in {i["type"] for i in inlets}:
            raise ValidationError(f"{target.name} has no '{feed.to_inlet}' inlet (has: {sorted({i['type'] for i in inlets})})",
                                  code="unknown_inlet")
        if inlets:
            pool = sum(i.get("count", 1) for i in inlets if feed.to_inlet in (None, i["type"]))
            taken = sum(1 for f in mine if _same(feed.to_inlet, f.to_inlet))
            if taken + 1 > pool:
                raise Conflict(f"{target.name} has {pool} matching inlet(s), all already fed", code="inlets_exceeded")
    else:                                                     # a consumer takes feeds on its PSUs
        slots = _psu_slots(tdev)
        if feed.to_psu and feed.to_psu not in slots:
            raise ValidationError(f"{target.name} has no PSU bay '{feed.to_psu}'" + (f" (has: {slots})" if slots else ""),
                                  code="unknown_psu")
        if feed.to_psu and any(f.to_psu == feed.to_psu for f in mine):
            raise Conflict(f"PSU bay '{feed.to_psu}' of {target.name} is already fed", code="psu_already_fed")
        cap = _psu_capacity(tdev)
        if cap is not None and len(mine) + 1 > cap:
            raise Conflict(f"{target.name} has {cap} power supply(ies), all already fed", code="inlets_exceeded")

    out, inp = feed_connectors(feed, sdev, tdev)
    verdict = connector_compat(out, inp) if out and inp else None
    if verdict is False:
        raise ValidationError(f"a '{out}' outlet does not mate with a '{inp}' inlet", code="connector_mismatch")

    return {"compat": "ok" if verdict else "unverified", "outlet": out, "inlet": inp}
