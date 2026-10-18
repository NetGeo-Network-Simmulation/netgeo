"""Power feed graph endpoints (PWR-2a).

POST   /api/power-feeds                  — add a feed (outlet of a power device / utility -> inlet of a consumer)
GET    /api/power-feeds?project_id=      — the project's feeds
GET    /api/power-feeds/{id}
PATCH  /api/power-feeds/{id}             — side / phase / label / connector details (the two ends stay)
DELETE /api/power-feeds/{id}

A feed is refused with a coded error when a connector does not mate (``connector_mismatch``), an outlet / inlet / PSU bay is
already used (``outlets_exceeded`` / ``inlets_exceeded`` / ``psu_already_fed``), an end is unknown, or the feeds would loop
(``feed_cycle``); the codes live in ``app/services/power_graph.py``.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api import device_types as dt
from app.api.deps import repo, translate_not_found
from app.models import PowerFeed, PowerFeedCreate, PowerFeedUpdate
from app.services.power_graph import validate_feed
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound
from app.utils.ids import new_id

router = APIRouter(tags=["power"])


async def _check(r: MemoryRepository, feed: PowerFeed) -> None:
    """Validate ``feed`` against the rest of its project (everything but itself)."""
    nodes = {n.id: n for n in (await r.topology(feed.project_id)).nodes}
    others = [f for f in await r.list_power_feeds(feed.project_id) if f.id != feed.id]
    validate_feed(feed, nodes, {d.id: d for d in dt._load_enabled_pack_devices()}, others)


@router.post("/power-feeds", response_model=PowerFeed, status_code=201)
async def create_power_feed(body: PowerFeedCreate, r: Annotated[MemoryRepository, Depends(repo)]):
    feed = PowerFeed(id=new_id(), **body.model_dump())
    try:
        await _check(r, feed)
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
        await _check(r, PowerFeed.model_validate({**feed.model_dump(), **{k: v for k, v in changes.items() if v is not None}}))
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
