"""Admin maintenance routes (JWT-guarded at router include, like every mutation route)."""
from __future__ import annotations

from fastapi import APIRouter

from app.services.emul_lab import get_emul_lab_manager

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/emul/prune")
async def prune_emulation() -> dict:
    """Destroy every NetGeo-managed emulation container (same reconciler as startup)."""
    return {"pruned": await get_emul_lab_manager().prune()}
