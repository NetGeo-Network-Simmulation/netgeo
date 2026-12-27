"""Power feed graph endpoints (PWR-2a).

POST   /api/power-feeds                  — add a feed (outlet of a power device / utility -> inlet of a consumer)
GET    /api/power-feeds?project_id=      — the project's feeds
GET    /api/power-feeds/{id}
PATCH  /api/power-feeds/{id}             — side / phase / label / connector details (the two ends stay)
DELETE /api/power-feeds/{id}
GET    /api/projects/{id}/power-graph    — per-node load / state / runtime / redundancy, per-feed watts, SPOFs, warnings, heat per rack
POST   /api/projects/{id}/power-graph/simulate — what-if: {fail_nodes, fail_feeds, fail_utilities} -> who loses power, runtime left

A feed is refused with a coded error when a connector does not mate (``connector_mismatch``), an outlet / inlet / PSU bay is
already used (``outlets_exceeded`` / ``inlets_exceeded`` / ``psu_already_fed``), an end is unknown, or the feeds would loop
(``feed_cycle``); the codes live in ``app/services/power_graph.py``.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api import device_types as dt
from app.api.deps import repo, translate_not_found
from app.api.modules import load_catalog
from app.exceptions.base import ValidationError
from app.models import PowerFeed, PowerFeedCreate, PowerFeedUpdate
from app.services.power_graph import feed_power_type, implied_dc_feeds, validate_feed
from app.services.rack_power import project_failure, project_view
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound
from app.utils.ids import new_id

router = APIRouter(tags=["power"])


async def _check(r: MemoryRepository, feed: PowerFeed) -> PowerFeed:
    """Validate ``feed`` against the rest of its project (everything but itself)."""
    topo = await r.topology(feed.project_id)
    nodes = {n.id: n for n in topo.nodes}
    others = [f for f in await r.list_power_feeds(feed.project_id) if f.id != feed.id]
    devices = dt.device_index()
    catalog = load_catalog()
    validate_feed(feed, nodes, devices, others, racks=topo.racks, catalog=catalog)
    domain = feed_power_type(feed, devices.get(nodes[feed.from_node_id].device_type_id or "") if feed.from_node_id else None,
                             devices.get(nodes[feed.to_node_id].device_type_id or ""), nodes, catalog)
    return feed if feed.power_type is not None or domain is None else feed.model_copy(update={"power_type": domain})


@router.post("/power-feeds", response_model=PowerFeed, status_code=201)
async def create_power_feed(body: PowerFeedCreate, r: Annotated[MemoryRepository, Depends(repo)]):
    feed = PowerFeed(id=new_id(), **body.model_dump())
    try:
        feed = await _check(r, feed)
        return await r.add_power_feed(feed)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


@router.get("/power-feeds", response_model=list[PowerFeed])
async def list_power_feeds(project_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    return await r.list_power_feeds(project_id)


@router.get("/power-feeds/{feed_id}", response_model=PowerFeed)
async def get_power_feed(feed_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    try:
        return await r.get_power_feed(feed_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


@router.patch("/power-feeds/{feed_id}", response_model=PowerFeed)
async def update_power_feed(feed_id: str, patch: PowerFeedUpdate, r: Annotated[MemoryRepository, Depends(repo)]):
    try:
        feed = await r.get_power_feed(feed_id)
        changes = patch.model_dump(exclude_unset=True)
        checked = await _check(r, PowerFeed.model_validate(
            {**feed.model_dump(), **{k: v for k, v in changes.items() if v is not None}}))
        if "power_type" not in changes and checked.power_type is not None:
            changes["power_type"] = checked.power_type
        return await r.update_power_feed(feed_id, changes)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


@router.delete("/power-feeds/{feed_id}", status_code=200)
async def delete_power_feed(feed_id: str, r: Annotated[MemoryRepository, Depends(repo)]) -> dict:
    try:
        await r.delete_power_feed(feed_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    return {"deleted": feed_id}


class FailureRequest(BaseModel):
    fail_nodes: list[str] = Field(default_factory=list, description="node ids taken out of service (a UPS, PDU, ATS, a server...)")
    fail_feeds: list[str] = Field(default_factory=list, description="power feed ids cut")
    fail_utilities: list[str] = Field(default_factory=list, description="utility names lost, e.g. 'PLN'")


async def _graph_inputs(r: MemoryRepository, project_id: str):
    try:
        topo = await r.topology(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    feeds, devices, catalog = await r.list_power_feeds(project_id), dt.device_index(), load_catalog()
    return topo.nodes, [*feeds, *implied_dc_feeds(topo.nodes, topo.racks, devices, catalog, feeds)], devices, catalog


@router.get("/projects/{project_id}/power-graph")
async def project_power_graph(project_id: str, r: Annotated[MemoryRepository, Depends(repo)]) -> dict:
    nodes, feeds, devices, catalog = await _graph_inputs(r, project_id)
    return project_view(project_id, nodes, feeds, devices, catalog)


@router.post("/projects/{project_id}/power-graph/simulate")
async def simulate_power_failure(project_id: str, body: FailureRequest, r: Annotated[MemoryRepository, Depends(repo)]) -> dict:
    if not (body.fail_nodes or body.fail_feeds or body.fail_utilities):
        raise ValidationError("name at least one node, feed or utility to fail", code="nothing_to_fail")
    nodes, feeds, devices, catalog = await _graph_inputs(r, project_id)
    return project_failure(nodes, feeds, devices, catalog,
                           {"nodes": body.fail_nodes, "feeds": body.fail_feeds, "utilities": body.fail_utilities})
