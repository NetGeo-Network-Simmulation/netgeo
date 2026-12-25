"""Auto-rack (UX-BE): dry-run plan, then an atomic confirm guarded by a revision token.

POST /api/projects/{id}/auto-rack/preview   {node_ids?, rack_ids?}
     -> {revision, order, placements, rejected, capacity_violations, racks, unknown_power}
POST /api/projects/{id}/auto-rack/confirm   {revision, placements: [{node_id, rack_id, ru_start, ru_span?}]}
     -> {revision, applied: [...]}; 409 ``stale_revision`` when the topology or racks changed since
        the preview; 422 ``invalid_placement`` when any placement is invalid (nothing is applied).

Planning rules live in ``app/services/auto_rack.py``.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api import device_types as dt
from app.api.deps import repo, translate_not_found
from app.api.modules import load_catalog
from app.exceptions.base import Conflict, ValidationError
from app.services import auto_rack, notify
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound

router = APIRouter(tags=["auto-rack"])


class PreviewRequest(BaseModel):
    node_ids: list[str] | None = Field(default=None, description="Only these unracked nodes (default: all)")
    rack_ids: list[str] | None = Field(default=None, description="Only these racks (default: all)")


class PlacementIn(BaseModel):
    node_id: str
    rack_id: str
    ru_start: int
    ru_span: int = 1


class ConfirmRequest(BaseModel):
    revision: str
    placements: list[PlacementIn]


async def _state(r: MemoryRepository, project_id: str):
    try:
        await r.get_project(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    nodes = [n for n in r._nodes.values() if n.project_id == project_id]
    racks = [k for k in r._racks.values() if k.project_id == project_id]
    return nodes, racks, dt.device_index(), load_catalog()


@router.post("/projects/{project_id}/auto-rack/preview")
async def preview(project_id: str, r: Annotated[MemoryRepository, Depends(repo)],
                  body: PreviewRequest | None = None) -> dict:
    body = body or PreviewRequest()
    nodes, racks, devices, catalog = await _state(r, project_id)
    out = auto_rack.plan(nodes, racks, devices, catalog,
                         None if body.node_ids is None else set(body.node_ids),
                         None if body.rack_ids is None else set(body.rack_ids))
    return {"project_id": project_id, "revision": auto_rack.revision(nodes, racks, devices, catalog), **out}


@router.post("/projects/{project_id}/auto-rack/confirm")
async def confirm(project_id: str, body: ConfirmRequest, r: Annotated[MemoryRepository, Depends(repo)]) -> dict:
    await _state(r, project_id)
    devices, catalog = dt.device_index(), load_catalog()

    def current() -> str:
        return auto_rack.revision([n for n in r._nodes.values() if n.project_id == project_id],
                                  [k for k in r._racks.values() if k.project_id == project_id], devices, catalog)

    def guard() -> None:   # runs inside the store lock, so nothing can slip in between check and apply
        if current() != body.revision:
            raise Conflict("the topology or racks changed since the preview; preview again",
                           code="stale_revision")

    placements = []
    for p in body.placements:
        placement = p.model_dump()
        node = r._nodes.get(p.node_id)
        device = devices.get(node.device_type_id or "") if node else None
        if node and (refusal := auto_rack.rack_placement_refusal(device, node.name)):
            raise ValidationError(refusal, code="not_rackmountable")
        if (span := auto_rack.pack_ru_span(device)) is not None:
            placement["ru_span"] = span
        placements.append(placement)
    applied = await r.place_nodes(project_id, placements, guard)
    for node in applied:
        await notify.node_changed(r, node)
    return {"project_id": project_id, "revision": current(),
            "applied": [{"node_id": n.id, "rack_id": n.rack_id, "ru_start": n.ru_start, "ru_span": n.ru_span,
                         "site_id": n.site_id} for n in applied]}
