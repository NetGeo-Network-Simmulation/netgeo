"""Physical plant endpoints (NG-PH-01/02).

Sites and racks are placement containers; cables are the physical runs that
realize logical links and drive propagation delay / over-length errors
(NG-PH-03). Devices are placed into racks via the existing node PATCH
(``rack_id`` / ``ru_start`` / ``ru_span``) — no separate endpoint needed.

The physical *effect* on a link (added delay, ``errored`` state) is computed at
read time in the store, so ``GET /projects/{id}/plant`` returns the same verdict
the simulation and the canvas see.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import check_same_project, repo, translate_not_found
from app.api.device_types import device_index
from app.api.modules import load_catalog
from app.exceptions.base import Conflict, ValidationError
from app.models import (
    BreakerThrow,
    Cable,
    CableCreate,
    CableUpdate,
    Node,
    Rack,
    RackCreate,
    RackUpdate,
    Site,
    SiteCreate,
    SiteUpdate,
)
from app.services import notify
from app.services.physical import (
    is_console_port,
    pack_devices,
    plant_report,
    unracked_nodes_by_site,
)
from app.services.power_graph import is_power_plant, psu_inlets, without_supply
from app.services.rack_power import equipment_mass, rack_power
from app.services.room import room_state, runtime_min
from app.services.room_products import floor_tiles, products
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound
from app.utils.ids import new_id

router = APIRouter(tags=["physical"])


# --- sites & racks (NG-PH-01) ----------------------------------------------
@router.post("/sites", response_model=Site, status_code=201)
async def create_site(body: SiteCreate, r: Annotated[MemoryRepository, Depends(repo)]):
    await check_same_project(r, body.project_id)
    return await r.add_site(Site(id=new_id(), **body.model_dump()))


@router.get("/sites", response_model=list[Site])
async def list_sites(project_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    return await r.list_sites(project_id)


@router.get("/sites/{site_id}", response_model=Site)
async def get_site(site_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    try:
        return await r.get_site(site_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


@router.patch("/sites/{site_id}", response_model=Site)
async def update_site(
    site_id: str, body: SiteUpdate, r: Annotated[MemoryRepository, Depends(repo)]
):
    try:
        patch = body.model_dump(exclude_unset=True)
        if not patch:
            return await r.get_site(site_id)
        before = (await r.get_site(site_id)).room
        if patch.get("room"):   # the list of nodes it took down is the server's own, never the client's
            patch["room"]["dark"] = before.dark if before else []
            seen, now = patch["room"].get("rev"), (before.rev or 0) if before else 0
            if seen is not None and seen != now:
                raise HTTPException(status_code=409, detail="the room was changed by someone else in the meantime")
            patch["room"]["rev"] = now + 1
        site = await r.update_site(site_id, patch)
        return await _follow_power(r, site, before.dark if before else []) if "room" in patch else site
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


BACKED_UP = frozenset({"ups", "battery", "rectifier-plant"})


def own_runtime_min(units: list, load_w: float, report: dict) -> float | None:
    """Minutes a rack lives on the UPS or batteries inside it; None when no datasheet figure says so."""
    vendor = [r["power_source"]["max"]["runtime"].get("runtime_min") for r in report["nodes"]
              if isinstance(r.get("power_source"), dict) and isinstance(r["power_source"].get("max"), dict) and r["power_source"]["max"].get("runtime")]
    cells = [(b["nominal_v"] * b["ah"], "lfp" if "li" in str(b.get("chemistry", "")).lower() or "lfp" in str(b.get("chemistry", "")).lower() else "vrla")
             for _n, d in units if d and (d.power_source or {}).get("kind") == "battery" and (b := d.battery or {}).get("ah") and b.get("nominal_v")]
    known = [m for m in (*vendor, runtime_min(cells, load_w) if cells else None) if m is not None]
    return max(known) if known else None


async def _site_state(r: MemoryRepository, site: Site):
    """What the room does now, and the site's racked nodes with the racks that carry their own backup left out."""
    topo = await r.topology(site.project_id)
    racks = [k for k in topo.racks if k.site_id == site.id]
    here, devices = {k.id for k in racks}, device_index()
    catalog, feeds = load_catalog(), await r.list_power_feeds(site.project_id)
    reports = {k.id: rack_power(k, topo.nodes, devices, catalog, feeds, topo.racks) for k in racks}
    loads = {k: v["totals"]["max_w"] for k, v in reports.items()}
    load = sum(loads.values())
    racked = [(n, devices.get(n.device_type_id or "")) for n in topo.nodes if n.rack_id in here]
    mass, unweighed = equipment_mass(d for _n, d in racked)
    state = room_state(site.room, load, mass, len(racks), {k.name: loads[k.id] for k in racks})
    dark = set(site.room.dark) if site.room else set()   # what the room took down still counts as installed backup
    own = {n.rack_id for n, d in racked if d and (d.power_source or {}).get("kind") in BACKED_UP and (n.power_state == "on" or n.id in dark)}
    own -= {k.id for k in racks if any(c.startswith("battery:") and not on for c, on in k.breakers.items())}   # its batteries are switched off
    # a -48 V rack lives as long as the rectifier racks that feed it, and draws on their batteries
    fed = {k: s for k, v in reports.items() if v["power_domain"] == "dc" and (s := {f["rack_id"] for f in v["dc_supply"]} - {k}) and s <= own}
    for k, s in fed.items():
        for src in s:
            loads[src] += loads[k] / len(s)
    since = state["power"]["dead_since_min"]
    if since is not None:   # a rack's own batteries start where the room's supply ends; without a runtime figure it is left running
        spent = site.room.outage_min - since
        empty = {k for k in own if (m := own_runtime_min([(n, d) for n, d in racked if n.rack_id == k], loads[k], reports[k])) is not None and spent >= m}
        own -= empty
    own |= {k for k, s in fed.items() if s & own}
    return {**state, "backed_up": len(own), "mass_unpublished": unweighed,
            "lower_bound": any(v["lower_bound"]["max_w"] for v in reports.values())}, [n for n, _d in racked if n.rack_id not in own]


async def _follow_power(r: MemoryRepository, site: Site, dark: list[str]) -> Site:
    """Take the site's network down when its room has no power left, and bring back exactly what went down with it."""
    state, racked = await _site_state(r, site)
    known = {n.id: n for n in racked}
    if state["power"]["source"] == "none" and site.room:
        down = [n for n in racked if n.power_state == "on"]
        now = [i for i in dark if i in known] + [n.id for n in down if n.id not in dark]
    else:
        down, now = [], []
        cut = {i for k in (await r.topology(site.project_id)).racks for i in k.unfed}   # its own breaker is still open
        for i in (i for i in dark if i not in cut):
            node = (await r.topology(site.project_id)).nodes if i not in known else [known[i]]
            hit = next((n for n in node if n.id == i and n.power_state == "off"), None)
            if hit:
                await notify.node_changed(r, await r.update_node(i, {"power_state": "on"}))
    for n in down:
        await notify.node_changed(r, await r.update_node(n.id, {"power_state": "off"}))
    if site.room and now != site.room.dark:
        site = await r.update_site(site.id, {"room": {**site.room.model_dump(), "dark": now}})
    return site


@router.get("/room-equipment")
async def room_equipment() -> list[dict]:
    """Datasheets of everything that can stand in a room."""
    return list(products().values())


@router.get("/floor-tiles")
async def list_floor_tiles() -> list[dict]:
    """Perforated floor panels with the air they pass, as their maker measured it."""
    return floor_tiles()


@router.get("/sites/{site_id}/cooling")
async def site_cooling(site_id: str, r: Annotated[MemoryRepository, Depends(repo)]) -> dict:
    """The site's racks at full load against the coolers, UPS and batteries placed in its room."""
    try:
        site = await r.get_site(site_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    return {**(await _site_state(r, site))[0], "down": len(site.room.dark) if site.room else 0}


@router.delete("/sites/{site_id}", status_code=200)
async def delete_site(
    site_id: str, r: Annotated[MemoryRepository, Depends(repo)]
) -> dict:
    # Racks/nodes keep working without a site — clear the back-reference
    # rather than cascading a delete the user did not ask for.
    try:
        await r.delete_site(site_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    return {"deleted": site_id}


@router.post("/racks", response_model=Rack, status_code=201)
async def create_rack(body: RackCreate, r: Annotated[MemoryRepository, Depends(repo)]):
    await check_same_project(r, body.project_id, site_id=body.site_id)
    return await r.add_rack(Rack(id=new_id(), **body.model_dump()))


@router.patch("/racks/{rack_id}", response_model=Rack)
async def update_rack(
    rack_id: str, body: RackUpdate, r: Annotated[MemoryRepository, Depends(repo)]
):
    try:
        patch = body.model_dump(exclude_unset=True)
        if not patch:
            return await r.get_rack(rack_id)
        if (height := patch.get("ru_height")) is not None:
            rack = await r.get_rack(rack_id)
            above = [n for n in (await r.topology(rack.project_id)).nodes
                     if n.rack_id == rack_id and n.ru_start and n.ru_start + (n.ru_span or 1) - 1 > height]
            if above:
                raise ValidationError(f"{', '.join(sorted(n.name for n in above)[:3])} would stick out of a {height}U rack; move it down first",
                                      code="rack_too_low")
        return await r.update_rack(rack_id, patch)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


@router.delete("/racks/{rack_id}", status_code=200)
async def delete_rack(rack_id: str, r: Annotated[MemoryRepository, Depends(repo)]) -> dict:
    """Take a rack away. What stood in it stays in the topology, cabled as it was, and waits for another place."""
    try:
        rack = await r.get_rack(rack_id)
        inside = [n.id for n in (await r.topology(rack.project_id)).nodes if n.rack_id == rack_id]
        await r.delete_rack(rack_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    for nid in inside:
        await notify.node_changed(r, await r.get_node(nid), {"rack_id", "ru_start"})
    return {"deleted": rack_id, "unracked": len(inside)}


@router.post("/racks/{rack_id}/separate-power", response_model=Rack)
async def separate_power(rack_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    """Move the rectifiers and batteries of this rack to one of their own, batteries lowest. Its distribution unit stays."""
    try:
        rack = await r.get_rack(rack_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    topo, devices, catalog = await r.topology(rack.project_id), device_index(), load_catalog()
    of = lambda n: devices.get(n.device_type_id or "")
    mine = [n for n in topo.nodes if n.rack_id == rack_id]
    plant = sorted((n for n in mine if is_power_plant(of(n))), key=lambda n: (of(n).power_source["kind"] != "battery", -(n.ru_start or 0)))
    if not plant:
        raise ValidationError(f"{rack.name} has no rectifier or battery", code="no_power_plant")
    need, u = sum((n.ru_span or 1) for n in plant) + 2, 1
    domains = {i["domain"] for n in mine if n not in plant for i in psu_inlets(n, of(n), catalog)}
    if "dc" in domains:   # it was a -48 V rack because of the rectifier in it
        await r.update_rack(rack_id, {"power_domain": "mixed" if "ac" in domains else "dc"})
    target = await r.add_rack(Rack(id=new_id(), project_id=rack.project_id, site_id=rack.site_id, name=f"{rack.name} power", power_domain="dc",
                                   ru_height=max(rack.ru_height, need), enclosure_profile=rack.enclosure_profile, row_id=rack.row_id))
    for n in plant:
        if of(n).power_source["kind"] != "battery" and u > 1:
            u = max(u + 1, 20 if target.ru_height >= 40 else u + 1)   # the rectifier at working height
        updated = await r.update_node(n.id, {"rack_id": target.id, "ru_start": u})
        await notify.node_changed(r, updated, {"rack_id", "ru_start"})
        u += n.ru_span or 1
    return target


@router.post("/racks/{rack_id}/breakers", response_model=Rack)
async def throw_breaker(rack_id: str, body: BreakerThrow, r: Annotated[MemoryRepository, Depends(repo)]):
    """Switch a DC breaker that stands in this rack. What it alone supplies goes down, and comes back when it is closed again."""
    try:
        rack = await r.get_rack(rack_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    kind, _, rest = body.circuit.partition(":")
    topo = await r.topology(rack.project_id)
    known = {k.id for k in topo.racks} if kind == "rack" else {n.id for n in topo.nodes}
    if kind != "spare" and rest.split(":")[0] not in known:
        raise ValidationError(f"no '{body.circuit}' circuit in this project", code="unknown_circuit")
    breakers = {c: on for c, on in rack.breakers.items() if c != body.circuit}
    if body.on != (kind != "spare"):
        breakers[body.circuit] = body.on
    await r.update_rack(rack_id, {"breakers": breakers})

    topo = await r.topology(rack.project_id)
    lost = without_supply(topo.nodes, topo.racks, device_index(), load_catalog(), await r.list_power_feeds(rack.project_id))
    roomless = {i for s in topo.sites if s.room for i in s.room.dark}
    for k in topo.racks:
        mine = {n.id: n for n in topo.nodes if n.rack_id == k.id}
        down = [n for i, n in mine.items() if i in lost and n.power_state == "on"]
        up = [mine[i] for i in k.unfed if i in mine and i not in lost]
        for n, state in [*((n, "off") for n in down), *((n, "on") for n in up if n.power_state == "off" and n.id not in roomless)]:
            await notify.node_changed(r, await r.update_node(n.id, {"power_state": state}))
        unfed = sorted({i for i in k.unfed if i in mine and i in lost} | {n.id for n in down})
        if unfed != k.unfed:
            await r.update_rack(k.id, {"unfed": unfed})
    return await r.get_rack(rack_id)


# --- cables (NG-PH-02) ------------------------------------------------------
def check_rollover(r: MemoryRepository, a_iface: str, b_iface: str) -> None:
    """Rollover pin-out is for console ports only (C7-D): one end of the link must be one."""
    devices = pack_devices()
    ends = {a_iface, b_iface}
    if not any(i.id in ends and is_console_port(n, i, devices)
               for n in r._nodes.values() for i in n.interfaces):
        raise ValidationError("rollover wiring needs a console port on one end of the link",
                              code="rollover_requires_console")


@router.post("/cables", response_model=Cable, status_code=201)
async def create_cable(
    body: CableCreate, r: Annotated[MemoryRepository, Depends(repo)]
):
    try:
        link = await r.get_link(body.link_id)  # NotFound -> 404 below
        if link.project_id != body.project_id:
            raise ValidationError("the link belongs to another project", code="other_project")
        if any(c.link_id == link.id for c in (await r.topology(link.project_id)).cables):
            raise Conflict("this link has a cable already")
        if body.wiring == "rollover":
            check_rollover(r, link.a_iface, link.b_iface)
        cable = await r.add_cable(Cable(id=new_id(), **body.model_dump()))
    except StoreNotFound as exc:  # unknown link_id
        raise translate_not_found(exc) from exc
    await notify.cable_changed(r, cable.project_id)
    return cable


@router.get("/cables/{cable_id}", response_model=Cable)
async def get_cable(cable_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    try:
        return await r.get_cable(cable_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


@router.patch("/cables/{cable_id}", response_model=Cable)
async def update_cable(
    cable_id: str, patch: CableUpdate, r: Annotated[MemoryRepository, Depends(repo)]
):
    try:
        if patch.wiring == "rollover":
            link = await r.get_link((await r.get_cable(cable_id)).link_id)
            check_rollover(r, link.a_iface, link.b_iface)
        cable = await r.update_cable(cable_id, patch.model_dump(exclude_unset=True))
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    await notify.cable_changed(r, cable.project_id)
    return cable


@router.delete("/cables/{cable_id}", status_code=200)
async def delete_cable(
    cable_id: str, r: Annotated[MemoryRepository, Depends(repo)]
) -> dict:
    try:
        cable = await r.get_cable(cable_id)
        await r.delete_cable(cable_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    await notify.cable_changed(r, cable.project_id)
    return {"deleted": cable_id}


# --- diagnostics (NG-PH-03) -------------------------------------------------
@router.get("/projects/{project_id}/plant")
async def project_plant(
    project_id: str, r: Annotated[MemoryRepository, Depends(repo)]
) -> dict:
    """Per-link physical verdicts: total length, added propagation delay, and
    whether a run is over its rated max length (the teachable failure)."""
    try:
        topo = await r.topology(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    report = plant_report(topo)
    return {
        "project_id": project_id,
        "links": {
            lid: {
                "total_length_m": eff.total_length_m,
                "added_delay_ms": eff.added_delay_ms,
                "over_length": eff.over_length,
                # media is already a plain string (models use use_enum_values)
                "over_media": eff.over_media or None,
                # auto-MDIX verdict: "down" (link errored) | "unknown" (up, lint) | None
                "mdix": eff.mdix,
            }
            for lid, eff in report.items()
        },
        # Lint findings the UI lists as warnings ("cek MDIX" while auto-MDIX is unknown).
        "lint": [{"code": "check_mdix" if eff.mdix == "unknown" else "mdix_mismatch",
                  "link_id": lid, "severity": "warning" if eff.mdix == "unknown" else "error",
                  "message": eff.mdix_message}
                 for lid, eff in sorted(report.items()) if eff.mdix],
        # Outdoor placement (Slice 3): nodes with a site but no rack, so the
        # frontend's unracked-devices panel can list & edit their `mount`
        # without needing a second endpoint.
        "unracked_nodes": {
            sid: [
                {"id": n.id, "name": n.name, "mount": _mount_dict(n)}
                for n in nodes
            ]
            for sid, nodes in unracked_nodes_by_site(topo).items()
        },
    }


def _mount_dict(n: Node) -> dict | None:
    """``Node.mount`` as a plain dict, or ``None``.

    ``MemoryRepository.update_node`` patches via ``model_copy`` (no
    revalidation — see its own comment), so a PATCHed node's ``mount`` is
    already a plain dict rather than a ``NodeMount`` instance; a freshly
    created node's is a real model. Handle both instead of assuming one.
    """
    if n.mount is None:
        return None
    return n.mount.model_dump() if hasattr(n.mount, "model_dump") else n.mount
