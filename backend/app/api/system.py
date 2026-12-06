"""Host system endpoints — expose the machine's real network so a cloud node
can attach the simulation to a detected ethernet adapter / the internet.

GET /api/system/interfaces  — host network adapters (name, IPs, link, speed).
GET /api/system/internet    — internet reachability + outbound source IP.

The GETs are read-only. POST /api/system/save retries the state write (RC24 T-08). The chosen adapter is stored on a cloud node at
``Node.intent["uplink"]`` by the frontend.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter

from app.services import netbridge
from app.store import get_repo

router = APIRouter(tags=["system"])


@router.get("/system/interfaces")
async def system_interfaces() -> dict:
    return {"interfaces": netbridge.list_interfaces()}


@router.get("/system/internet")
async def system_internet() -> dict:
    return netbridge.internet_status()


@router.post("/system/save")
async def system_save() -> dict:
    """Retry writing the project state to disk now (RC24 T-08 banner "Retry")."""
    repo = get_repo()
    await asyncio.to_thread(repo.flush)
    return repo.save_status()
