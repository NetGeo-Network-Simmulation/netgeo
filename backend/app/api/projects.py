"""Projects + topology endpoints."""

from __future__ import annotations

import gzip
import json
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import repo, translate_not_found
from app.core.config import storagehub_enabled
from app.exceptions.base import ValidationError
from app.models import (
    Annotation,
    AnnotationsUpdate,
    Project,
    ProjectCreate,
    Topology,
    project_capabilities,
)
from app.services import archive as archive_svc
from app.services import storagehub_client
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound

router = APIRouter(tags=["projects"])


@router.get("/projects", response_model=list[Project])
async def list_projects(r: Annotated[MemoryRepository, Depends(repo)]):
    return await r.list_projects()


@router.post("/projects", response_model=Project, status_code=201)
async def create_project(
    body: ProjectCreate, r: Annotated[MemoryRepository, Depends(repo)]
):
    return await r.create_project(body.name, body.description)


# --- archive (NG-WS-03): export / import round-trip -------------------------
# Declared before the ``/projects/{project_id}`` catch-all so ``/projects/import``
# is not swallowed by it (POST anyway, but keep intent obvious).
@router.post("/projects/import", response_model=Project, status_code=201)
async def import_archive(body: dict, r: Annotated[MemoryRepository, Depends(repo)]):
    """Create a brand-new project from an archive envelope, minting fresh ids
    for every entity so it cannot collide with an existing copy. Rejects a
    malformed / unknown-format envelope with a 422 before touching the store."""
    parsed = archive_svc.parse_archive(body)  # raises ValidationError -> 422
    src = parsed["project"]
    # Importing next to the original must not give two identical cards (RC23 N-16): "Lab (imported)", "Lab (imported 2)".
    taken = {p.name for p in await r.list_projects()}
    name, n = src.name, 1
    while name in taken:
        name = f"{src.name} (imported{'' if n == 1 else f' {n}'})"
        n += 1
    with r.batch():
        project = await r.create_project(name, src.description)
        await r.update_annotations(project.id, src.annotations)
        try:
            remapped = archive_svc.remap(parsed, project.id)
            for site in remapped["sites"]:
                await r.add_site(site)
            for rack in remapped["racks"]:
                await r.add_rack(rack)
            from app.api.device_types import realias_nodes

            for node in realias_nodes(remapped["nodes"]):
                await r.add_node(node)
            for link in remapped["links"]:
                await r.add_link(link)
            for cable in remapped["cables"]:  # after links: add_cable needs the link
                await r.add_cable(cable)
            for feed in remapped["power_feeds"]:  # after nodes: add_power_feed needs both ends
                await r.add_power_feed(feed)
            for scenario in remapped["scenarios"]:
                await r.add_scenario(scenario)
            for config in remapped["configs"]:
                await r.add_config(config)
            for path in remapped["fiber_paths"]:
                await r.add_fiber_path(path)
            for study in remapped["rf_studies"]:
                await r.add_rf_study(study)
            for case in remapped["whatif"]:
                await r.add_whatif(case)
        except Exception as exc:  # all-or-nothing: never leave a half-made project behind
            await r.delete_project(project.id)
            if isinstance(exc, StoreNotFound):
                raise ValidationError(f"archive references a missing entity: {exc}") from exc
            raise
    return project


@router.get("/projects/{project_id}")
async def get_project(project_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    try:
        # N-6b: go through topology() (not get_project()) so `mode` reflects
        # the project's actual nodes — see derive_project_mode.
        proj = (await r.topology(project_id)).project
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    # NG-N6: capabilities is derived from `mode`, not stored — see
    # `project_capabilities`. No response_model here (unlike every other
    # project route) specifically so this extra key isn't rejected by
    # Project's `extra="forbid"`.
    return {**proj.model_dump(mode="json"), "capabilities": project_capabilities(proj.mode)}


@router.delete("/projects/{project_id}", status_code=204)
async def delete_project(project_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    from app.services.emul_lab import get_emul_lab_manager
    from app.services.netlab import get_lab_manager, get_lab_run_manager
    from app.services.telnet_console import get_telnet_console_manager
    from app.services.vm_lab import get_vm_lab
    try:
        await r.delete_project(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    await get_emul_lab_manager().destroy(project_id)
    await get_vm_lab().stop_project(project_id)  # saved disks stay until the user erases them
    await get_telnet_console_manager().close_project(project_id)
    get_lab_run_manager().discard(project_id)  # stop a running Play
    get_lab_manager().invalidate(project_id)


@router.get("/projects/{project_id}/topology", response_model=Topology)
async def get_topology(project_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    from app.models.schemas import NodeStatus
    from app.services.netlab import get_lab_run_manager
    try:
        topo = await r.topology(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    if get_lab_run_manager().status(project_id)["state"] in ("running", "paused"):  # F22: a stepping lab is not "stopped"
        topo = topo.model_copy(update={"nodes": [
            n.model_copy(update={"status": NodeStatus.running}) if n.status == NodeStatus.stopped and n.power_state != "off" else n
            for n in topo.nodes]})
    return topo


@router.put("/projects/{project_id}/annotations", response_model=list[Annotation])
async def update_annotations(
    project_id: str,
    body: AnnotationsUpdate,
    r: Annotated[MemoryRepository, Depends(repo)],
):
    """Replace canvas annotations; Pydantic bounds lengths, geometry and palette enum."""
    try:
        return await r.update_annotations(project_id, body.annotations)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


@router.get("/projects/{project_id}/archive")
async def export_archive(
    project_id: str, r: Annotated[MemoryRepository, Depends(repo)]
) -> dict:
    """Return the whole project as a versioned JSON archive envelope (NG-WS-03)."""
    try:
        bundle = await r.export_project(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    return archive_svc.build_archive(bundle)


@router.post("/projects/{project_id}/backup-to-storagehub")
async def backup_to_storagehub(
    project_id: str, r: Annotated[MemoryRepository, Depends(repo)]
) -> dict:
    """Export the project archive (reusing the same builder as the plain
    ``/archive`` endpoint) and push it, gzip-compressed, into StorageHub
    (C-2). Disabled unless NETGEO_STORAGEHUB_URL + _API_KEY are both set."""
    if not storagehub_enabled():
        raise storagehub_client.StorageHubError(
            "StorageHub backup not configured", status_code=503
        )
    try:
        bundle = await r.export_project(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    envelope = archive_svc.build_archive(bundle)
    content = gzip.compress(json.dumps(envelope).encode("utf-8"))
    return await storagehub_client.upload(
        content=content,
        filename=f"{project_id}.netgeo-archive.json.gz",
        source=f"netgeo-{project_id}",
    )
