"""Broadcast helpers: turn a store mutation into realtime bus events.

Endpoints call these after a successful create/update/delete so connected
``/ws/topology`` clients receive both the entity delta *and* a freshly recomputed
wireless plan (links + coverage) for the affected project. Recomputing server
-side — rather than trusting each client to redo the RF math — guarantees every
viewer agrees on RSSI and which links are feasible.

All helpers are best-effort and never raise into the request path: a broadcast
failure must not fail the user's POST/PATCH.
"""
from __future__ import annotations

import logging

from app.models import Link, Node
from app.models.schemas import NODE_UI_ONLY_FIELDS
from app.services import wireless as wsvc
from app.services.events import get_bus
from app.services.netlab import get_lab_manager
from app.store import MemoryRepository, NotFound, get_repo

logger = logging.getLogger("netgeo.notify")


async def _sync_vms(repo: MemoryRepository, project_id: str) -> None:
    """Running VMs follow the topology (cables, deleted or powered-off devices) without a restart."""
    from app.services.vm_lab import get_vm_lab
    if not get_vm_lab().has_project(project_id):
        return
    try:
        await get_vm_lab().sync(await repo.topology(project_id))
    except NotFound:
        await get_vm_lab().stop_project(project_id)
    except Exception:  # pragma: no cover - never fail the user's edit
        logger.exception("VM sync failed for %s", project_id)


async def _publish_plan(repo: MemoryRepository, project_id: str) -> None:
    try:
        topo = await repo.topology(project_id)
    except NotFound:
        return
    plan = wsvc.plan_topology(topo)
    get_bus().publish(
        {"type": "wireless.plan", **plan.model_dump(mode="json")}, project_id
    )


async def node_changed(repo: MemoryRepository, node: Node, fields: set[str] | None = None) -> None:
    """A node was created or updated. ``fields`` = what a PATCH touched; a pure
    move/placement edit keeps the live emulated lab (audit #4)."""
    if fields is None or not fields <= NODE_UI_ONLY_FIELDS:
        from app.services.emul_lab import get_emul_lab_manager
        await get_emul_lab_manager().destroy(node.project_id)
        get_lab_manager().invalidate(node.project_id)  # stops a Play on the stale lab
        await _sync_vms(repo, node.project_id)
    try:
        get_bus().publish(
            {"type": "node.updated", "node": node.model_dump(mode="json")},
            node.project_id,
        )
        await _publish_plan(repo, node.project_id)
    except Exception:  # pragma: no cover - broadcast is best-effort
        logger.exception("node_changed broadcast failed for %s", node.id)
    if fields is None and any(i.peer_link_id for i in node.interfaces):
        await cable_changed(repo, node.project_id)   # power on/off flips the node's links: re-emit the topology


async def node_removed(repo: MemoryRepository, project_id: str, node_id: str) -> None:
    from app.services.emul_lab import get_emul_lab_manager
    await get_emul_lab_manager().destroy(project_id)
    get_lab_manager().invalidate(project_id)
    await _sync_vms(repo, project_id)
    try:
        get_bus().publish(
            {"type": "node.deleted", "node_id": node_id}, project_id
        )
        await _publish_plan(repo, project_id)
    except Exception:  # pragma: no cover
        logger.exception("node_removed broadcast failed for %s", node_id)


async def link_changed(repo: MemoryRepository, link: Link) -> None:
    from app.services.emul_lab import get_emul_lab_manager
    await get_emul_lab_manager().destroy(link.project_id)
    get_lab_manager().invalidate(link.project_id)
    await _sync_vms(repo, link.project_id)
    try:
        get_bus().publish(
            {"type": "link.updated", "link": link.model_dump(mode="json")},
            link.project_id,
        )
    except Exception:  # pragma: no cover
        logger.exception("link_changed broadcast failed for %s", link.id)


async def link_removed(project_id: str | None, link_id: str) -> None:
    if project_id:
        from app.services.emul_lab import get_emul_lab_manager
        await get_emul_lab_manager().destroy(project_id)
        get_lab_manager().invalidate(project_id)
        await _sync_vms(get_repo(), project_id)
    try:
        get_bus().publish({"type": "link.deleted", "link_id": link_id}, project_id)
    except Exception:  # pragma: no cover
        logger.exception("link_removed broadcast failed for %s", link_id)


async def cable_changed(repo: MemoryRepository, project_id: str) -> None:
    """A cable was created/updated/deleted — a run's physics may have changed a
    link's delay or ``errored`` state (NG-PH-03), so re-emit the topology."""
    try:
        topo = await repo.topology(project_id)
        get_bus().publish(
            {"type": "topology.updated", "topology": topo.model_dump(mode="json")},
            project_id,
        )
    except Exception:  # pragma: no cover
        logger.exception("cable_changed broadcast failed for %s", project_id)


__all__ = [
    "cable_changed",
    "link_changed",
    "link_removed",
    "node_changed",
    "node_removed",
]
