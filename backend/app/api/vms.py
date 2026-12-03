"""Virtual machine nodes: host facts, start/stop/reload, saved disk, idle-PC. JWT-guarded at include."""
from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.api.deps import get_current_user, repo, translate_not_found
from app.models import Topology
from app.services.vm_lab import get_vm_lab
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound

router = APIRouter(tags=["emulation"])
User = Annotated[dict, Depends(get_current_user)]
Repo = Annotated[MemoryRepository, Depends(repo)]


async def _topo(r: MemoryRepository, node_id: str) -> Topology:
    try:
        return await r.topology((await r.get_node(node_id)).project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


@router.get("/emulation/vms")
async def vm_host(user: User) -> dict:
    return await asyncio.to_thread(get_vm_lab().host, user["sub"])


@router.get("/nodes/{node_id}/vm")
async def vm_status(node_id: str, user: User, r: Repo) -> dict:
    return await asyncio.to_thread(get_vm_lab().status, await _topo(r, node_id), node_id)


@router.post("/nodes/{node_id}/vm/start")
async def vm_start(node_id: str, user: User, r: Repo) -> dict:
    return await get_vm_lab().start(await _topo(r, node_id), node_id)


@router.post("/nodes/{node_id}/vm/stop")
async def vm_stop(node_id: str, user: User, r: Repo) -> dict:
    return await get_vm_lab().stop(await _topo(r, node_id), node_id)


@router.post("/nodes/{node_id}/vm/reload")
async def vm_reload(node_id: str, user: User, r: Repo) -> dict:
    return await get_vm_lab().reload(await _topo(r, node_id), node_id)


@router.post("/nodes/{node_id}/vm/idle-pc")
async def vm_idle_pc(node_id: str, user: User, r: Repo) -> dict:
    return {"candidates": await get_vm_lab().find_idle_pc(await _topo(r, node_id), node_id)}


@router.delete("/emulation/vms/{node_id}/disk", status_code=204)
async def vm_erase_disk(node_id: str, user: User) -> Response:
    """Erase the saved disk of a stopped VM; cannot be undone. The user's image is not touched."""
    await get_vm_lab().erase_disk(node_id)
    return Response(status_code=204)
