"""Power feed graph (PWR-2a): feed validation, load propagation, redundancy, failure simulation.

A ``PowerFeed`` is an edge ``outlet of a power device (or a named utility) -> inlet of a consumer``. Pure functions only:
callers pass the project's nodes / feeds, the pack devices and the module catalog (``rack_power.project_power`` is the glue).

``validate_feed`` refuses an impossible edge; ``analyze`` walks the graph upstream from the consumers' PSUs (loads, runtime, loss
heat, N / N+1 / 2N, single points of failure); ``simulate_failure`` re-runs it with parts taken out of service.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from app.exceptions.base import Conflict, NotFound, ValidationError
from app.models import Node, PowerFeed, Rack
from app.services.modules import Catalog, effective_installed
from app.services.power_source import runtime, source_heat, source_input

if TYPE_CHECKING:  # pragma: no cover
    from app.api.device_types import DeviceType


# --- device facts read from the pack --------------------------------------------------------------------------------
def _ps(device: DeviceType | None) -> dict | None:
    return getattr(device, "power_source", None) or None


def _psu_slots(device: DeviceType | None) -> list[str]:
    return [s["id"] for s in (device.slots if device else None) or [] if "psu" in s.get("accepts", [])]


def _psu_capacity(device: DeviceType | None) -> int | None:
    """How many supplies a consumer can take: its PSU bays, else the pack's ``power_supply.count``; None = unknown."""
    if not device:
        return None
    return len(_psu_slots(device)) or (device.power_supply or {}).get("count")


def _is_dc_plant(device: DeviceType | None) -> bool:
    ps = _ps(device)
    return bool(ps and (str(ps.get("kind", "")).startswith("rectifier") or ps.get("kind") == "dc-pdu"))


def rack_power_domain(rack: Rack, nodes: list[Node], devices: dict[str, DeviceType]) -> str:
    """Effective v1.3 domain of one rack.

    A rectifier/DC plant physically installed in the rack makes it DC even if
    the rack still carries the legacy AC default. An explicit mixed rack stays
    mixed; otherwise the persisted choice (AC by default) wins.
    """
    if rack.power_domain == "mixed":
        return "mixed"
    mine = (n for n in nodes if n.rack_id == rack.id)
    if any(_is_dc_plant(devices.get(n.device_type_id or "")) for n in mine):
        return "dc"
    return rack.power_domain


def is_power_plant(device: DeviceType | None) -> bool:
    """Rectifier plant or battery: gear that belongs in a rack of its own. A distribution unit or a rack UPS stands with what it feeds.

    TIA-942 (as summed up by Consulting-Specifying Engineer, "Know the electrical, power components in a data center") puts UPS, batteries
    and distribution in dedicated spaces; NFPA 76 treats "power areas" (6.10) apart from "signal-processing equipment areas" (6.8);
    Vertiv's NetSure 7100 manual stands the plant on its own battery rack. One rack for both stays allowed: a shelter has no room for two."""
    return bool(_ps(device) and str(_ps(device).get("kind", "")).startswith(("rectifier", "battery")))


DC_PANEL = "DC panel"     # named source of a DC load when the site has no rectifier: the building's own -48 V panel
AUTO_FEED = "dc-auto:"    # id prefix of a feed nobody drew


def implied_dc_feeds(nodes: list[Node], racks: list[Rack], devices: dict[str, DeviceType], catalog: Catalog,
                     feeds: list[PowerFeed]) -> list[PowerFeed]:
    """The -48 V feeds that follow from what stands where, for every DC inlet without a feed of its own.

    A DC load is never on a mains strip: it hangs on the distribution unit or rectifier of its own rack, else on a rectifier in
    another rack of the site, else on the site's DC panel. Side A takes the first rectifier and side B the second when there is one
    (dual feeding, ETSI EN 300 132-2 clause 4.3), so with a single plant the graph reports it as the shared point of failure.
    """
    by_rack: dict[str, list[Node]] = {}
    for n in nodes:
        if n.rack_id:
            by_rack.setdefault(n.rack_id, []).append(n)
    kind = {n.id: str((_ps(devices.get(n.device_type_id or "")) or {}).get("kind", "")) for n in nodes}

    def of(rack_id: str, what: str) -> list[Node]:
        return [n for n in by_rack.get(rack_id, ()) if kind[n.id].startswith(what)]

    fed = {(f.to_node_id, f.to_psu) for f in feeds}
    out: list[PowerFeed] = []

    def wire(node: Node, slot: str | None, side: str, sources: list[Node]) -> None:
        if (node.id, slot) in fed or (node.id, None) in fed:
            return
        src = sources[1 if side == "B" and len(sources) > 1 else 0] if sources else None
        out.append(PowerFeed(id=f"{AUTO_FEED}{node.id}:{slot or 'in'}", project_id=node.project_id, side=side, power_type="dc", to_psu=slot,
                             to_node_id=node.id, from_node_id=src.id if src else None, from_utility=None if src else DC_PANEL))

    for rack in racks:
        mine = by_rack.get(rack.id, [])
        if rack_power_domain(rack, mine, devices) == "ac":
            continue
        plants = of(rack.id, "rectifier") or [n for r in racks if r.site_id == rack.site_id for n in of(r.id, "rectifier")]
        panels = of(rack.id, "dc-pdu")
        for i, panel in enumerate(panels):
            wire(panel, None, "B" if i % 2 else "A", plants)
        for n in mine:
            if kind[n.id]:
                continue
            for i, inlet in enumerate(psu_inlets(n, devices.get(n.device_type_id or ""), catalog)):
                if inlet["domain"] == "dc":
                    wire(n, inlet["slot"], "B" if i % 2 else "A", panels or plants)
    return out


def open_feeds(feeds: list[PowerFeed], nodes: list[Node], racks: list[Rack]) -> set[str]:
    """Ids of the feeds an open breaker cuts. A breaker is named by what it feeds, so it does not matter in which rack it stands:
    any open one on the way (rectifier, then the distribution unit of the rack) takes the supply off."""
    cut = {c for r in racks for c, on in r.breakers.items() if not on}
    if not cut:
        return set()
    home = {n.id: n.rack_id for n in nodes}
    return {f.id for f in feeds
            if cut & {f"load:{f.to_node_id}:{f.to_psu}", f"node:{f.to_node_id}"}
            or f"rack:{home.get(f.to_node_id)}:{f.side}" in cut and home.get(f.from_node_id or "") != home.get(f.to_node_id)}


def without_supply(nodes: list[Node], racks: list[Rack], devices: dict[str, DeviceType], catalog: Catalog,
                   feeds: list[PowerFeed]) -> set[str]:
    """Loads that open breakers leave without any supply. An inlet nobody wired is on the mains, so a mixed device lives on."""
    feeds = [*feeds, *implied_dc_feeds(nodes, racks, devices, catalog, feeds)]
    cut = open_feeds(feeds, nodes, racks)
    if not cut:
        return set()
    rows = analyze({n.id: n for n in nodes}, feeds, devices, catalog, {}, failed={"feeds": cut})["nodes"]
    wired: dict[str, set] = {}
    for f in feeds:
        wired.setdefault(f.to_node_id, set()).add(f.to_psu)
    return {n.id for n in nodes if (rows.get(n.id) or {}).get("state") == "dead" and not _ps(devices.get(n.device_type_id or ""))
            and (None in wired[n.id] or all(i["slot"] in wired[n.id] for i in psu_inlets(n, devices.get(n.device_type_id or ""), catalog)))}


def _input_domain(value: str | None) -> str | None:
    return "dc" if value == "dc" else "ac" if value in ("ac", "ac-hvdc") else None


def psu_inlets(node: Node, device: DeviceType | None, catalog: Catalog | None) -> list[dict]:
    """Installed/default PSU inlets for one consumer.

    The module catalogue is the authority for ``input`` / ``inlet_type``. A
    fixed-supply device falls back to its pack ``power_supply`` block. Unknown
    metadata stays unknown so callers report it instead of inventing a cord.
    """
    if not device:
        return []
    slots = _psu_slots(device)
    installed = effective_installed(node, device, catalog) if catalog is not None else []
    by_slot = {r.slot_id: r.part for r in installed if r.slot_id}
    out = []
    for slot in slots:
        part = by_slot.get(slot)
        module = catalog.get(part) if catalog is not None and part else None
        if module is not None and module.category == "psu":
            out.append({"slot": slot, "part": module.part, "domain": _input_domain(module.input),
                        "inlet": module.inlet_type, "input": module.input})
    if out:
        return out
    fixed = device.power_supply or {}
    domain = _input_domain(fixed.get("input"))
    if fixed.get("kind") == "external-adapter":
        domain = "ac"  # wall-wart/brick: its mains side plugs into the rack PDU; the DC input stays inside the brick
    if domain and int(fixed.get("count") or 0) > 0:
        for i in range(int(fixed["count"])):
            out.append({"slot": f"fixed{i + 1}", "part": None, "domain": domain, "inlet": fixed.get("inlet_type"),
                        "input": fixed.get("input")})
    return out


def psu_inlet_for_slot(node: Node, device: DeviceType | None, catalog: Catalog | None,
                       slot: str | None) -> dict | None:
    rows = psu_inlets(node, device, catalog)
    if slot is not None:
        return next((row for row in rows if row["slot"] == slot), None)
    return rows[0] if len(rows) == 1 else None


def _rack_map(racks: list[Rack] | dict[str, Rack] | None) -> dict[str, Rack]:
    if racks is None:
        return {}
    return racks if isinstance(racks, dict) else {rack.id: rack for rack in racks}


# --- connector compatibility ----------------------------------------------------------------------------------------
# outlet class -> inlet classes; a C16 takes a C14-C15 cord, a C22 a C20-C21 cord
_IEC_ACCEPTS = {"c13": {"c14", "c16"}, "c19": {"c20", "c22", "c14"}, "c13|c19": {"c14", "c16", "c20", "c22"}}
_DC_BREAKER_ACCEPTS = {"dc-ring-lug", "dc-fork-lug", "dc-two-hole-lug", "dc-terminal-block", "dc-plug", "dc-dsub"}
_DC_BUSBAR_ACCEPTS = {"dc-ring-lug", "dc-two-hole-lug"}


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

    IEC: a C13 outlet cord fits C14 and C16, a C19 outlet fits C20 and C22 (and C14: a C19 to C14 cord exists), a combined C13/C19 outlet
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
    # Telecom DC terminals are not interchangeable merely because both names
    # start with ``dc-``. Legacy generic bus tokens stay unverified.
    if o[1] in ("dc-48v", "dc") or i[1] in ("dc-48v", "dc"):
        return True
    if o[1] in ("dc-breaker-load", "dc-fuse-load", "dc-breaker", "dc-fuse"):
        return i[1] in _DC_BREAKER_ACCEPTS
    if o[1] in ("dc-busbar", "dc-busbar-stud"):
        return i[1] in _DC_BUSBAR_ACCEPTS
    return None


def _same(a: str | None, b: str | None) -> bool:
    return a is None or b is None or a == b


def _only(types: set[str]) -> str | None:
    return next(iter(types)) if len(types) == 1 else None


def feed_connectors(feed: PowerFeed, source: DeviceType | None, target: DeviceType | None,
                    nodes: dict[str, Node] | None = None, catalog: Catalog | None = None) -> tuple[str | None, str | None]:
    """The outlet / inlet connector types of a feed: the explicit field, else the device's only type of that kind."""
    out = feed.from_outlet or _only({o["type"] for o in (_ps(source) or {}).get("outlets") or []})
    pin = psu_inlet_for_slot(nodes[feed.to_node_id], target, catalog, feed.to_psu) if nodes and feed.to_node_id in nodes else None
    inp = feed.to_inlet or (pin or {}).get("inlet") or _only({i["type"] for i in (_ps(target) or {}).get("inlets") or []})
    return out, inp


def feed_power_type(feed: PowerFeed, source: DeviceType | None, target: DeviceType | None,
                    nodes: dict[str, Node], catalog: Catalog | None) -> str | None:
    """AC or DC carried by one feed, preferring the PSU module's declared input."""
    if feed.power_type:
        return feed.power_type
    pin = psu_inlet_for_slot(nodes[feed.to_node_id], target, catalog, feed.to_psu) if feed.to_node_id in nodes else None
    if pin and pin.get("domain"):
        return pin["domain"]
    source_types = {o["type"] for o in (_ps(source) or {}).get("outlets") or []}
    if source_types and all(t.startswith("dc-") for t in source_types):
        return "dc"
    if source_types and all(not t.startswith("dc-") for t in source_types):
        return "ac"
    out, inp = feed_connectors(feed, source, target, nodes, catalog)
    if (out and out.startswith("dc-")) or (inp and inp.startswith("dc-")):
        return "dc"
    if out or inp:
        return "ac"
    return None


# --- validation -----------------------------------------------------------------------------------------------------
def _reachable(start: str, edges: dict[str, set[str]]) -> set[str]:
    seen, stack = set(), [start]
    while stack:
        for nxt in edges.get(stack.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def validate_feed(feed: PowerFeed, nodes: dict[str, Node], devices: dict[str, DeviceType], others: list[PowerFeed],
                  *, racks: list[Rack] | dict[str, Rack] | None = None,
                  catalog: Catalog | None = None) -> dict:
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

    # A feed has one electrical domain. The target PSU is authoritative for a
    # consumer; the source outlet is a second check so an AC breaker cannot be
    # relabelled as a DC feed (or vice versa).
    pin = psu_inlet_for_slot(target, tdev, catalog, feed.to_psu) if target and tps is None else None
    psu_domain = pin.get("domain") if pin else None
    source_types = {o["type"] for o in (_ps(sdev) or {}).get("outlets") or []}
    source_domain = "dc" if source_types and all(t.startswith("dc-") for t in source_types) else \
        "ac" if source_types and all(not t.startswith("dc-") for t in source_types) else None
    if psu_domain and feed.power_type and feed.power_type != psu_domain:
        slot = f" PSU bay '{feed.to_psu}'" if feed.to_psu else " PSU"
        raise ValidationError(
            f"{target.name}'s{slot} is {psu_domain.upper()}-only and cannot accept an "
            f"{feed.power_type.upper()} power feed", code="power_domain_mismatch")
    if source_domain and feed.power_type and source_domain != feed.power_type:
        raise ValidationError(
            f"{source.name} supplies {source_domain.upper()} power, not {feed.power_type.upper()}",
            code="power_domain_mismatch")

    if target.rack_id:
        rack = _rack_map(racks).get(target.rack_id)
        if rack and tps is None:
            domain = rack_power_domain(rack, list(nodes.values()), devices)
            bad = [row for row in psu_inlets(target, tdev, catalog)
                   if row["domain"] and domain in ("ac", "dc") and row["domain"] != domain]
            if bad:
                row = pin if pin in bad else bad[0]
                slot = f" PSU bay '{row['slot']}'" if row.get("slot") else " PSU"
                article = "an" if domain == "ac" else "a"
                raise ValidationError(
                    f"{target.name}'s{slot} is {row['domain'].upper()}-only and cannot operate in "
                    f"{rack.name}, which is {article} {domain.upper()} rack", code="power_domain_mismatch")

    out, inp = feed_connectors(feed, sdev, tdev, nodes, catalog)
    verdict = connector_compat(out, inp) if out and inp else None
    if verdict is False:
        raise ValidationError(f"a '{out}' outlet does not mate with a '{inp}' inlet", code="connector_mismatch")

    return {"compat": "ok" if verdict else "unverified", "outlet": out, "inlet": inp}


# --- load propagation -------------------------------------------------------------------------------------------------
BASES = ("typical", "max")                       # the two load bases the rack budget reports
AB_IMBALANCE_WARN_PCT = 20.0                     # design heuristic, not vendor data: |A-B|/(A+B) above this is flagged


def _src(f: PowerFeed) -> str:
    return f.from_node_id or f"utility:{f.from_utility}"


def source_context(node: Node, device: DeviceType, catalog: Catalog) -> tuple[list[dict], int, int | None]:
    """(installed power-module dicts, EBM count, parallel strings per EBM) of a power device, as PWR-1 reads them."""
    installed = [catalog.get(r.part) for r in effective_installed(node, device, catalog)]
    ebm = [m for m in installed if m and m.category == "battery-module"]
    return ([m.power_source for m in installed if m and m.category == "power-module"], len(ebm),
            sum((m.battery or {}).get("strings") or 0 for m in ebm) or None)


def _policy(device: DeviceType | None) -> str:
    if _ps(device) and _ps(device)["kind"] == "ats":
        return "active-standby"                 # an ATS takes its preferred source (side A first) and falls back to the other
    return getattr(device, "psu_policy", None) or "active-active"


def _split(policy: str, usable: list[PowerFeed], watts: float) -> dict[str, float]:
    """Watts per feed id. ``active-active`` / ``1+1`` / ``n+1`` share equally across the live feeds (a missing feed leaves the
    survivors the whole load: single-fed); ``active-standby`` loads the first live feed (side A first), the rest idle."""
    if not usable:
        return {}
    if policy == "active-standby":
        return {f.id: watts if i == 0 else 0.0 for i, f in enumerate(usable)}
    return {f.id: watts / len(usable) for f in usable}


def _verdict(ins: list[PowerFeed], shared: list[dict], psu: dict | None) -> dict:
    """N / N+1 / 2N of one consumer from how it is wired, then capped by what its PSUs can carry."""
    k = len(ins)
    if k == 0:
        return {"status": None, "nominal": None, "feeds": 0, "single_fed": False, "spof": False, "spof_nodes": []}
    sides = [f.side for f in ins]
    nominal = "N" if k == 1 else "2N" if k % 2 == 0 and "C" not in sides and sides.count("A") == sides.count("B") else "N+1"
    status = "N" if shared else nominal
    capped = False
    if psu and (status == "2N" and psu.get("two_n") is False or status in ("2N", "N+1") and psu.get("n_plus_1") is False):
        status, capped = ("N+1" if status == "2N" and psu.get("n_plus_1") is not False else "N"), True
    return {"status": status, "nominal": nominal, "feeds": k, "single_fed": k == 1, "spof": bool(shared), "spof_nodes": shared,
            "capacity_limited": capped, "sides": {s: sides.count(s) for s in ("A", "B", *(("C",) if "C" in sides else ()))}}


def analyze(nodes: dict[str, Node], feeds: list[PowerFeed], devices: dict[str, DeviceType], catalog: Catalog,
            it_rows: dict[str, dict], incomplete: frozenset[str] | set[str] = frozenset(), failed: dict | None = None) -> dict:
    """Walk the feed graph from the consumers' PSUs up to the sources.

    ``it_rows``: ``rack_power.node_power`` row per consumer (``typical_w`` / ``max_w`` / ``psu``); ``incomplete``: consumers whose
    draw has unpublished parts (their upstream loads become lower bounds). ``failed``: ``{"nodes", "feeds", "utilities"}`` ids
    taken out of service, the what-if of :func:`simulate_failure`.

    Per hop, ``P_in = P_out / eta(load %) + idle_loss`` (``power_source.source_input``). A consumer draws its published wattage as
    the pack counts it (already the wall-side figure, so no further PSU conversion). The result is keyed by node id: state
    (mains | battery | dead), loads, loss heat, runtime at the load that actually reaches the unit, hold time on battery and the
    redundancy verdict; plus the per-feed watts and the warnings.
    """
    failed = failed or {}
    f_nodes, f_feeds, f_util = set(failed.get("nodes", ())), set(failed.get("feeds", ())), set(failed.get("utilities", ()))
    feeds = sorted((f for f in feeds if f.to_node_id in nodes and (f.from_node_id is None or f.from_node_id in nodes)),
                   key=lambda f: (f.side, f.id))
    inc: dict[str, list[PowerFeed]] = {}
    out: dict[str, list[PowerFeed]] = {}
    for f in feeds:
        inc.setdefault(f.to_node_id, []).append(f)
        out.setdefault(_src(f), []).append(f)
    verts = set(inc) | set(out)

    # topological order, parents first (Kahn). What is left over is a cycle: creation refuses one, a hand-edited state may hold one.
    indeg = {v: len(inc.get(v, ())) for v in verts}
    order, queue = [], sorted(v for v, d in indeg.items() if d == 0)
    while queue:
        v = queue.pop(0)
        order.append(v)
        for f in out.get(v, ()):
            indeg[f.to_node_id] -= 1
            if indeg[f.to_node_id] == 0:
                queue.append(f.to_node_id)
    if len(order) < len(verts):
        return {"cycle": sorted(verts - set(order)), "nodes": {}, "feeds": {}, "utilities": {}, "warnings": [{"code": "power_cycle"}]}

    dev = {v: devices.get(nodes[v].device_type_id or "") for v in order if v in nodes}
    source = {v for v in dev if _ps(dev[v]) is not None}
    pos = {v: i for i, v in enumerate(order)}

    # 1. who is energised: mains, battery (a UPS riding through, or fed from one that is) or dead
    state: dict[str, str] = {}
    for v in order:
        if v not in nodes:
            state[v] = "dead" if v.split(":", 1)[1] in f_util else "mains"
        elif v in f_nodes:
            state[v] = "dead"
        elif not inc.get(v):
            state[v] = "mains"                                    # a root nobody feeds: taken as live mains
        else:
            seen = {state[_src(f)] for f in inc[v] if f.id not in f_feeds}
            state[v] = "mains" if "mains" in seen else "battery" if "battery" in seen or getattr(dev[v], "battery", None) else "dead"

    def usable(v: str) -> list[PowerFeed]:
        return [] if state[v] == "dead" else [f for f in inc.get(v, ()) if f.id not in f_feeds and state[_src(f)] != "dead"]

    # 2. loads, consumers first, once per basis
    res: dict[str, dict[str, dict]] = {b: {} for b in BASES}
    feed_w: dict[str, dict[str, float]] = {b: {} for b in BASES}
    lower: dict[str, dict[str, bool]] = {b: {} for b in BASES}
    ctx = {v: source_context(nodes[v], dev[v], catalog) for v in source}
    for basis in BASES:
        for v in reversed(order):
            outs = out.get(v, ())
            if v not in nodes:                                    # a utility: the grid draw is what its feeds carry
                res[basis][v] = {"p_out_w": sum(feed_w[basis].get(f.id, 0.0) for f in outs)}
                continue
            below = any(lower[basis].get(f.id) for f in outs)
            if state[v] == "dead":
                row = {"p_out_w": 0.0, "p_in_w": 0.0, "heat_w": None, "eta": None, "lower_bound": False}
            elif v in source:
                ps, p_out = _ps(dev[v]), sum(feed_w[basis].get(f.id, 0.0) for f in outs)
                hop = source_input(ps, p_out, ctx[v][0])
                row = {"p_out_w": p_out, "p_in_w": hop["p_in_w"], "heat_w": hop["heat_w"], "eta": hop["eta"],
                       "lower_bound": hop["lower_bound"] or below, "load_lower_bound": below, "heat": source_heat(ps, p_out, ctx[v][0]),
                       "overload": bool(ps.get("rated_w") and p_out > ps["rated_w"])}
                if getattr(dev[v], "battery", None):
                    row["runtime"] = runtime(dev[v].battery, ps.get("rated_w"), p_out, ctx[v][1], ctx[v][2])
            else:
                row = {"p_out_w": None, "p_in_w": (it_rows.get(v) or {}).get(f"{basis}_w") or 0.0, "heat_w": None, "eta": None,
                       "lower_bound": v in incomplete}
            shares = _split(_policy(dev[v]), usable(v), row["p_in_w"])
            for f in inc.get(v, ()):
                feed_w[basis][f.id] = shares.get(f.id, 0.0)
                lower[basis][f.id] = row["lower_bound"]
            res[basis][v] = row

    # 3. how long a battery-fed node keeps power: the longest feeding chain plus its own battery (cascades add up); None = unknown
    hold: dict[str, dict[str, float | None]] = {b: {} for b in BASES}
    for basis in BASES:
        for v in order:
            if v in nodes and state[v] == "battery":
                feeding = [hold[basis].get(_src(f)) for f in usable(v)]
                own = res[basis][v].get("runtime", {}).get("runtime_min") if "runtime" in res[basis][v] else 0.0
                hold[basis][v] = None if own is None or any(h is None for h in feeding) else max(feeding, default=0.0) + own

    # 4. redundancy from the wiring: an element every path to a consumer goes through is a single point of failure
    memo: dict[str, set[str]] = {}

    def critical(v: str) -> set[str]:
        if v not in memo:
            memo[v] = {v} | (set.intersection(*[path(f) for f in inc[v]]) if inc.get(v) else set())
        return memo[v]

    def path(f: PowerFeed) -> set[str]:
        return {f.id} | critical(_src(f))

    def describe(v: str) -> dict:
        return {"id": v, "name": nodes[v].name, "kind": _ps(dev[v])["kind"] if v in source else "consumer"} if v in nodes \
            else {"id": v, "name": v.split(":", 1)[1], "kind": "utility"}

    nodes_out: dict[str, dict] = {}
    for v in order:
        if v not in nodes:
            continue
        ins = inc.get(v, [])
        shared = sorted(set.intersection(*[path(f) for f in ins]) & set(order) - {v} if len(ins) > 1 else set(), key=lambda x: -pos[x])
        row = {"node_id": v, "name": nodes[v].name, "rack_id": nodes[v].rack_id, "device_type_id": nodes[v].device_type_id,
               "kind": _ps(dev[v])["kind"] if v in source else "consumer", "state": state[v], "policy": _policy(dev[v]),
               "feeds_in": [f.id for f in ins], "feeds_live": [f.id for f in usable(v)],
               "on_battery": state[v] == "battery" and not usable(v),
               "redundancy": _verdict(ins, [describe(x) for x in shared], (it_rows.get(v) or {}).get("psu"))}
        for basis in BASES:
            r = {k: (round(x, 3) if isinstance(x, float) else x) for k, x in res[basis][v].items()}
            if state[v] == "battery":
                r["hold_min"] = None if hold[basis][v] is None else round(hold[basis][v], 2)
            row[basis] = r
        nodes_out[v] = row

    feeds_out = {}
    for f in feeds:
        o, i = feed_connectors(f, dev.get(f.from_node_id), dev.get(f.to_node_id), nodes, catalog)
        live = [u.id for u in usable(f.to_node_id)]
        feeds_out[f.id] = {"id": f.id, "from": _src(f), "to": f.to_node_id, "side": f.side, "phase": f.phase,
                           "power_type": feed_power_type(f, dev.get(f.from_node_id), dev.get(f.to_node_id), nodes, catalog),
                           "circuit_id": f.circuit_id, "breaker_rating_a": f.breaker_rating_a, "inferred": f.id.startswith(AUTO_FEED),
                           "state": "failed" if f.id in f_feeds else "dead" if state[_src(f)] == "dead" else
                           "standby" if f.id in live[1:] and _policy(dev[f.to_node_id]) == "active-standby" else
                           "live" if f.id in live else "idle",
                           "compat": "ok" if o and i and connector_compat(o, i) else "unverified",
                           **{b: round(feed_w[b].get(f.id, 0.0), 3) for b in BASES},
                           "lower_bound": {b: lower[b].get(f.id, False) for b in BASES}}
    return {"cycle": None, "nodes": nodes_out, "feeds": feeds_out,
            "utilities": {v: {"state": state[v], **{b: round(res[b][v]["p_out_w"], 3) for b in BASES}} for v in order if v not in nodes},
            "warnings": [{"code": "source_overload", "node_id": v, "node": nodes[v].name, "basis": b,
                          "load_w": round(res[b][v]["p_out_w"], 3), "rated_w": _ps(dev[v])["rated_w"]}
                         for b in BASES for v in order if v in nodes and res[b][v].get("overload")]}


# --- failure simulation -----------------------------------------------------------------------------------------------
def simulate_failure(nodes: dict[str, Node], feeds: list[PowerFeed], devices: dict[str, DeviceType], catalog: Catalog,
                     it_rows: dict[str, dict], incomplete: frozenset[str] | set[str], failed: dict) -> dict:
    """What happens when ``failed`` (``{"nodes", "feeds", "utilities"}`` ids) goes out of service.

    Returns the nodes that ``lost_power`` (energised before, dead now), the ones now ``on_battery`` with how long they hold
    (``hold_min`` per basis, None = no vendor runtime), the ones left ``single_fed``, every battery-backed ``unit`` with the load that
    reaches it now and its runtime at that load, and new ``overloaded`` sources: surviving feeds take over the load of the failed
    ones, so a UPS can end up past its rating. Raises ``unknown_failure_target`` (404) for an id that is not in the graph.
    """
    known = {"nodes": set(nodes), "feeds": {f.id for f in feeds}, "utilities": {f.from_utility for f in feeds if f.from_utility}}
    for kind, ids in failed.items():
        for x in ids:
            if x not in known.get(kind, ()):
                raise NotFound(f"{kind[:-1]} '{x}' is not part of this project's power graph", code="unknown_failure_target")
    base = analyze(nodes, feeds, devices, catalog, it_rows, incomplete)
    after = analyze(nodes, feeds, devices, catalog, it_rows, incomplete, failed)
    lost, battery, single, units = [], [], [], []
    for v, n in after["nodes"].items():
        b = base["nodes"][v]
        item = {"node_id": v, "name": n["name"], "kind": n["kind"], "rack_id": n["rack_id"]}
        if n["state"] == "dead" and b["state"] != "dead":
            lost.append(item)
        elif n["state"] == "battery" and b["state"] == "mains":
            battery.append({**item, "hold_min": {x: n[x].get("hold_min") for x in BASES}})
        elif len(n["feeds_live"]) == 1 and len(b["feeds_live"]) > 1:
            single.append(item)
        if "runtime" in n["max"] and n["state"] != "dead":
            units.append({**item, "state": n["state"], "on_battery": n["on_battery"],
                          "load_w": {x: n[x]["p_out_w"] for x in BASES},
                          "runtime_min": {x: n[x]["runtime"]["runtime_min"] for x in BASES},
                          "runtime_status": {x: n[x]["runtime"]["status"] for x in BASES}})
    old = {(w["node_id"], w["basis"]) for w in base["warnings"] if w["code"] == "source_overload"}
    return {"failed": {k: sorted(v) for k, v in failed.items() if v}, "lost_power": lost, "on_battery": battery,
            "single_fed": single, "units": units,
            "overloaded": [w for w in after["warnings"] if w["code"] == "source_overload" and (w["node_id"], w["basis"]) not in old],
            "powered": sum(1 for n in after["nodes"].values() if n["state"] != "dead"), "total": len(after["nodes"])}
