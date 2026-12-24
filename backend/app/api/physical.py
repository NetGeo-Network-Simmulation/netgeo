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

from fastapi import APIRouter, Depends

from app.api.deps import repo, translate_not_found
from app.api.device_types import device_index
from app.api.modules import load_catalog
from app.exceptions.base import ValidationError
from app.models import (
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
from app.services.cooling import room_cooling
from app.services.physical import (
    is_console_port,
    pack_devices,
    plant_report,
    unracked_nodes_by_site,
)
from app.services.rack_power import rack_power
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound
from app.utils.ids import new_id

router = APIRouter(tags=["physical"])


# --- sites & racks (NG-PH-01) ----------------------------------------------
@router.post("/sites", response_model=Site, status_code=201)
async def create_site(body: SiteCreate, r: Annotated[MemoryRepository, Depends(repo)]):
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
        return await r.update_site(site_id, patch)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


@router.get("/sites/{site_id}/cooling")
async def site_cooling(site_id: str, r: Annotated[MemoryRepository, Depends(repo)]) -> dict:
    """Heat of the site's racks at full load against the coolers placed in its room."""
    try:
        site = await r.get_site(site_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    topo = await r.topology(site.project_id)
    nodes, racks = topo.nodes, [k for k in topo.racks if k.site_id == site_id]
    devices, catalog, feeds = device_index(), load_catalog(), await r.list_power_feeds(site.project_id)
    load = sum(rack_power(k, nodes, devices, catalog, feeds)["totals"]["max_w"] for k in racks)
    here = {k.id for k in racks}
    mass = sum(float((devices[n.device_type_id].physical or {}).get("weight_kg") or 0) for n in nodes
               if n.rack_id in here and n.device_type_id in devices)
    room = site.room
    units = [i.capacity_w for i in room.items if i.kind in ("cooler", "inrow")] if room else []
    return room_cooling(load, units, room.width_m * room.depth_m * room.height_m if room else 7.0 * max(1, len(racks)), mass)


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
    return await r.add_rack(Rack(id=new_id(), **body.model_dump()))


@router.patch("/racks/{rack_id}", response_model=Rack)
async def update_rack(
    rack_id: str, body: RackUpdate, r: Annotated[MemoryRepository, Depends(repo)]
):
    try:
        patch = body.model_dump(exclude_unset=True)
        if not patch:
            return await r.get_rack(rack_id)
        return await r.update_rack(rack_id, patch)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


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
        if body.wiring == "rollover":
            link = await r.get_link(body.link_id)  # NotFound -> 404 below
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
