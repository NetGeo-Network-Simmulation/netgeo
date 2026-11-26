"""Config generation endpoints — the multi-vendor / ForgeOS output surface."""

from __future__ import annotations

import io
import logging
import zipfile
from datetime import datetime
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import repo, translate_not_found
from app.exceptions.base import AppException
from app.models import ConfigArtifact, GenerateConfigRequest
from app.services import configgen
from app.services.emul_lab import EmulationLeaseUnavailable, get_emul_lab_manager
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound
from engine.emulation.kinds import is_routing, routing_kinds_text
from engine.emulation.podman_adaptor import PodmanSocketUnreachable

router = APIRouter(tags=["configs"])
logger = logging.getLogger(__name__)


class ConfigGenFailed(AppException):
    status_code = 422
    code = "CONFIG_GEN_FAILED"


class ConfigApplyFailed(AppException):
    status_code = 422
    code = "CONFIG_APPLY_FAILED"


def _content_disposition(filename: str) -> str:
    """HTTP-safe attachment header, with the exact UTF-8 name for current browsers."""
    fallback = "".join(ch if ch.isascii() and ch not in '\\";' else "_" for ch in filename)
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"


@router.post("/projects/{project_id}/nodes/{node_id}/configs/{artifact_id}/apply")
async def apply_config(
    project_id: str,
    node_id: str,
    artifact_id: str,
    r: Annotated[MemoryRepository, Depends(repo)],
) -> dict:
    try:
        topo = await r.topology(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    node = next((n for n in topo.nodes if n.id == node_id), None)
    if node is None:
        raise ConfigApplyFailed("node does not belong to project")
    artifact = next((a for a in await r.configs_for_node(node_id) if a.id == artifact_id), None)
    if artifact is None or artifact.node_id != node_id:
        raise ConfigApplyFailed("artifact does not belong to node")
    if (topo.project.mode != "pure-emul" or str(node.mode) != "emul"
            or not is_routing(node.nos) or artifact.vendor.lower() != str(node.nos)
            or str(artifact.format) != "cli"):
        raise ConfigApplyFailed(
            f"only CLI artifacts of the node's own routing kind ({routing_kinds_text()}) can be applied to pure-emul nodes")
    try:
        result = await get_emul_lab_manager().push_config(topo, node_id, artifact.content, "cli")
    except (EmulationLeaseUnavailable, PodmanSocketUnreachable) as exc:
        raise ConfigApplyFailed(str(exc)) from exc
    except Exception as exc:
        # Podman/vtysh exceptions can contain full configuration or passwords.
        logger.warning("%s apply failed for project=%s node=%s: %s", node.nos, project_id, node_id, type(exc).__name__)
        raise ConfigApplyFailed("apply or verification failed; inspect local backend/runtime logs") from exc
    return {"project_id": project_id, "node_id": node_id, "artifact_id": artifact_id, **result}


@router.post("/configs/generate", response_model=ConfigArtifact, status_code=201)
async def generate_config(
    body: GenerateConfigRequest, r: Annotated[MemoryRepository, Depends(repo)]
):
    try:
        node = await r.get_node(body.node_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    try:
        artifact = configgen.build_artifact(node, body.vendor, body.version)
    except configgen.ConfigGenError as exc:
        raise ConfigGenFailed(str(exc)) from exc
    artifact = await r.add_config(artifact)
    # link the latest artifact back onto the node
    await r.update_node(node.id, {"config_ref": artifact.id})
    return artifact


@router.get("/configs", response_model=list[ConfigArtifact])
async def list_configs(
    r: Annotated[MemoryRepository, Depends(repo)], node_id: str = Query(...)
):
    return await r.configs_for_node(node_id)


@router.get("/nodes/{node_id}/config/diff")
async def node_config_diff(
    node_id: str,
    r: Annotated[MemoryRepository, Depends(repo)],
    vendor: str | None = Query(None),
) -> dict:
    """Unified diff of a node's stored config vs a freshly regenerated one
    (NG-CFG-03) — preview before overwrite."""
    try:
        node = await r.get_node(node_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    if vendor is not None and configgen._TEMPLATE_MAP.get(vendor.lower()) is None:
        raise ConfigGenFailed(f"no template for vendor '{vendor}'")
    try:
        new = configgen.render(node, configgen.vendor_for(node, vendor))
    except configgen.ConfigGenError as exc:
        raise ConfigGenFailed(str(exc)) from exc
    stored = await r.configs_for_node(node_id)
    old = stored[-1].content if stored else ""
    diff = configgen.config_diff(old, new, node.name)
    return {
        "node_id": node_id,
        "vendor": configgen.vendor_for(node, vendor),
        "had_stored": bool(stored),
        "changed": bool(diff),
        "diff": diff,
    }


@router.get("/nodes/{node_id}/config/download")
async def download_node_config(
    node_id: str,
    r: Annotated[MemoryRepository, Depends(repo)],
    vendor: str | None = Query(None),
) -> Response:
    """Download one device's rendered config under a vendor-standard filename."""
    try:
        node = await r.get_node(node_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    if vendor is not None and configgen._TEMPLATE_MAP.get(vendor.lower()) is None:
        raise ConfigGenFailed(f"no template for vendor '{vendor}'")
    target = configgen.vendor_for(node, vendor)
    try:
        content = configgen.live_config(node, target)
    except configgen.ConfigGenError as exc:
        raise ConfigGenFailed(str(exc)) from exc
    filename = configgen.config_filename(node.name, target)
    return Response(
        content=content.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


@router.get("/projects/{project_id}/configs/export")
async def export_project_configs(
    project_id: str,
    r: Annotated[MemoryRepository, Depends(repo)],
    vendor: str | None = Query(None),
) -> dict:
    """Whole-project vendor export (NG-CFG-01): every device's config, rendered
    to ``vendor`` (or each node's native NOS when omitted)."""
    try:
        topo = await r.topology(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    if vendor is not None and configgen._TEMPLATE_MAP.get(vendor.lower()) is None:
        raise ConfigGenFailed(f"no template for vendor '{vendor}'")
    return {
        "project_id": project_id,
        "vendor": vendor.lower() if vendor else "native",
        "configs": configgen.export_project(topo.nodes, vendor),
    }


@router.get("/projects/{project_id}/configs/download")
async def download_project_configs(
    project_id: str,
    r: Annotated[MemoryRepository, Depends(repo)],
    vendor: str | None = Query(None),
) -> Response:
    """Download a project as a ZIP of per-device, vendor-standard config files."""
    try:
        topo = await r.topology(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    if vendor is not None and configgen._TEMPLATE_MAP.get(vendor.lower()) is None:
        raise ConfigGenFailed(f"no template for vendor '{vendor}'")
    configs = configgen.export_project(topo.nodes, vendor)
    nodes = {node.name: node for node in topo.nodes}
    now = datetime.now().astimezone()
    stamp = now.strftime("%Y%m%d-%H%M")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in configs.items():
            target = configgen.vendor_for(nodes[name], vendor)
            zf.writestr(configgen.config_filename(name, target, now), content)
    filename = f"{configgen.filename_part(topo.project.name, 'project')}-configs-{stamp}.zip"
    return Response(
        content=archive.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": _content_disposition(filename)},
    )
