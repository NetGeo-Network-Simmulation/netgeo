"""Host system endpoints — expose the machine's real network so a cloud node
can attach the simulation to a detected ethernet adapter / the internet.

GET /api/system/interfaces  — host network adapters (name, IPs, link, speed).
GET /api/system/internet    — internet reachability + outbound source IP.

GET /api/system/wsl         — Windows app: the Linux systems in WSL 2 that can run the engine.
GET/POST /api/system/wsl/{distro} — what one of them has; install what is missing.

The GETs are read-only. POST /api/system/save retries the state write (RC24 T-08). The chosen adapter is stored on a cloud node at
``Node.intent["uplink"]`` by the frontend.
"""
from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, HTTPException

from app.core.native_session import native_session_enabled
from app.services import netbridge, wsl_host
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


@router.get("/system/wsl")
async def system_wsl() -> dict:
    usable = wsl_host.supported() and native_session_enabled()  # the desktop app only, never a server
    return {"supported": usable or wsl_host.active() is not None, "active": wsl_host.active(),
            "distros": await asyncio.to_thread(wsl_host.distros) if usable else [], "job": wsl_host.job(),
            "error": os.environ.get("NETGEO_WSL_ERROR") or None}


async def _wsl(action, distro: str) -> dict:
    if not (wsl_host.supported() and native_session_enabled()):
        raise HTTPException(404, "Only the NetGeo app on Windows can use WSL.")
    try:
        return await asyncio.to_thread(action, distro)
    except wsl_host.WslError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("/system/wsl/{distro}")
async def system_wsl_status(distro: str) -> dict:
    return await _wsl(wsl_host.status, distro)


@router.post("/system/wsl/{distro}/install", status_code=202)
async def system_wsl_install(distro: str) -> dict:
    return await _wsl(wsl_host.install, distro)
