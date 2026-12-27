"""Slot modules, transceivers and the rack power budget (MODULES.md).

GET    /api/module-types                       — module catalogue of the enabled packs
GET    /api/nodes/{id}/modules                 — slots / cages / installed list / warnings
GET    /api/nodes/{id}/modules/compatible      — ?slot_id= | ?port= (&include_incompatible=1)
GET    /api/device-types/{id}/compatible-modules — same rules for a bare device type (no node)
POST   /api/nodes/{id}/modules                 — install {part, slot_id?|port?, licenses?}
DELETE /api/nodes/{id}/modules                 — remove ?slot_id= | ?port=
GET    /api/racks/{id}/power                   — typical/max W, BTU/h, PSU redundancy, feed redundancy, headroom

Installing a slot module adds its ports to ``node.interfaces`` (``module_ref`` =
slot id); removing it deletes them (refused while cabled). Rules and error codes
live in ``app/services/modules.py``; the node is persisted with one
``update_node`` call (atomic state.json write in the store).
"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from pydantic import ValidationError as PydanticValidationError

from app.api import device_types as dt
from app.api.deps import repo, translate_not_found
from app.exceptions.base import ValidationError
from app.models import Node
from app.services import notify
from app.services.events import get_bus
from app.services.modules import (
    Catalog,
    ModuleError,
    ModuleType,
    blank_node,
    check_hot_swap,
    compatible_modules,
    install_module,
    install_transceiver,
    node_state,
    power_health,
    remove_module,
    remove_transceiver,
)
from app.services.rack_power import rack_power
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound

router = APIRouter(tags=["modules"])
logger = logging.getLogger(__name__)


class InstallRequest(BaseModel):
    part: str
    slot_id: str | None = Field(default=None, description="Target slot; omit to auto-place (PSU/fan/NIC)")
    port: str | None = Field(default=None, description="Cage interface name for a transceiver/DAC/AOC")
    licenses: list[str] = Field(default_factory=list, description="Activated licence names (un-gates ports)")
    replace: bool = Field(default=False, description="Take out what the slot or cage holds first, in the same step")


def load_catalog() -> Catalog:
    out: Catalog = {}
    for raw in dt._load_enabled_pack_modules():
        try:
            out[raw["part"]] = ModuleType.model_validate(raw)
        except PydanticValidationError as exc:
            logger.warning("module %s skipped: %s", raw.get("part"), exc)
    return out


def _device(node: Node) -> dt.DeviceType | None:
    return dt.device_index().get(node.device_type_id or "")


async def _node(r: MemoryRepository, node_id: str) -> Node:
    try:
        return await r.get_node(node_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


def _need_device(node: Node) -> dt.DeviceType:
    device = _device(node)
    if device is None:
        raise ModuleError("unknown_device", f"{node.name} has no pack device (device_type_id "
                          f"{node.device_type_id!r}) to install modules into", 409)
    return device


async def _save(r: MemoryRepository, new: Node, warnings: list[str] | None = None,
                before: Node | None = None, slot_id: str | None = None, action: str | None = None) -> dict:
    fields = {"installed_modules": new.installed_modules, "interfaces": new.interfaces}
    device, catalog = _device(new), load_catalog()
    had, has = (power_health(before, device, catalog)["powered"] if before else True), power_health(new, device, catalog)["powered"]
    if had and not has:
        fields["power_state"] = "off"      # last PSU pulled: the chassis goes dark
    elif has and not had:
        fields["power_state"] = "on"       # a PSU back in a dead chassis powers it up (feeds permitting)
    saved = await r.update_node(new.id, fields)
    await notify.node_changed(r, saved)
    if action:
        try:
            get_bus().publish({"type": "node.hotswap", "node_id": saved.id, "slot_id": slot_id, "action": action,
                               "power": power_health(saved, device, catalog)}, saved.project_id)
        except Exception:  # pragma: no cover - broadcast is best-effort
            logger.exception("hotswap broadcast failed for %s", saved.id)
    return {"node": saved, "modules": node_state(saved, _device(saved), load_catalog()),
            "warnings": warnings or []}


@router.get("/module-types", response_model=list[ModuleType])
async def list_module_types(category: str | None = None, pack: str | None = None) -> list[ModuleType]:
    return [m for m in load_catalog().values()
            if (category is None or m.category == category) and (pack is None or m.pack_id == pack)]


@router.get("/nodes/{node_id}/modules")
async def get_node_modules(node_id: str, r: Annotated[MemoryRepository, Depends(repo)]) -> dict:
    node = await _node(r, node_id)
    return node_state(node, _device(node), load_catalog())


def _emptied(r: MemoryRepository, node: Node, device: dt.DeviceType, catalog: Catalog,
             slot_id: str | None, port: str | None, dry: bool = False) -> Node:
    """``node`` with that slot or cage empty; unchanged when it already is. ``dry`` only asks what would fit, so cabled ports do not count."""
    if port is not None:
        held = any(c["port"] == port and c["part"] for c in node_state(node, device, catalog)["cages"])
        return remove_transceiver(node, device, catalog, port) if held else node
    held = any(s["id"] == slot_id and s["state"] == "installed" for s in node_state(node, device, catalog)["slots"])
    cabled = set() if dry else {i for link in r._links.values() for i in (link.a_iface, link.b_iface)}
    return remove_module(node, device, catalog, slot_id or "", cabled) if held else node


@router.get("/nodes/{node_id}/modules/compatible")
async def get_compatible_modules(
    node_id: str, r: Annotated[MemoryRepository, Depends(repo)],
    slot_id: str | None = None, port: str | None = None,
    include_incompatible: Annotated[bool, Query()] = False,
    replacing: Annotated[bool, Query(description="What fits once the slot or cage is emptied")] = False,
) -> list[dict]:
    if (slot_id is None) == (port is None):
        raise ValidationError("give exactly one of slot_id / port")
    node = await _node(r, node_id)
    device, catalog = _need_device(node), load_catalog()
    if replacing:
        node = _emptied(r, node, device, catalog, slot_id, port, dry=True)
    return compatible_modules(node, device, catalog, slot_id=slot_id, port=port,
                              include_incompatible=include_incompatible)


@router.get("/device-types/{device_type_id}/compatible-modules")
async def get_device_type_compatible_modules(
    device_type_id: str, slot_id: str | None = None, port: str | None = None,
    include_incompatible: Annotated[bool, Query()] = False,
) -> list[dict]:
    """Same rows as ``/nodes/{id}/modules/compatible`` for a device type with no node yet (library
    view): every slot counts as empty, ports are the chassis ports."""
    if (slot_id is None) == (port is None):
        raise ValidationError("give exactly one of slot_id / port")
    device = dt.device_index().get(device_type_id)
    if device is None:
        raise ModuleError("unknown_device", f"no pack device '{device_type_id}' (is its pack enabled?)", 404)
    return compatible_modules(blank_node(device), device, load_catalog(), slot_id=slot_id, port=port,
                              include_incompatible=include_incompatible)


@router.post("/nodes/{node_id}/modules", status_code=201)
async def install(node_id: str, body: InstallRequest, r: Annotated[MemoryRepository, Depends(repo)]) -> dict:
    if body.slot_id is not None and body.port is not None:
        raise ValidationError("give slot_id or port, not both")
    node = await _node(r, node_id)
    device, catalog = _need_device(node), load_catalog()
    base = _emptied(r, node, device, catalog, body.slot_id, body.port) if body.replace and (body.slot_id or body.port) else node
    if body.port is not None:
        new = install_transceiver(base, device, catalog, body.part, body.port)
    else:
        new = install_module(base, device, catalog, body.part, body.slot_id, body.licenses)
        # the rejection already happened in install_module; this only collects the "unknown" warning
        return await _save(r, new, check_hot_swap(node, device, new.installed_modules[-1].slot_id),
                           node, new.installed_modules[-1].slot_id, "insert")
    return await _save(r, new)


@router.delete("/nodes/{node_id}/modules")
async def remove(node_id: str, r: Annotated[MemoryRepository, Depends(repo)],
                 slot_id: str | None = None, port: str | None = None) -> dict:
    if (slot_id is None) == (port is None):
        raise ValidationError("give exactly one of slot_id / port")
    node = await _node(r, node_id)
    device, catalog = _need_device(node), load_catalog()
    if port is not None:
        new = remove_transceiver(node, device, catalog, port)
    else:
        cabled = {i for link in r._links.values() for i in (link.a_iface, link.b_iface)}
        new = remove_module(node, device, catalog, slot_id, cabled)
        record = next((m for m in node_state(node, device, catalog)["installed_modules"]
                       if slot_id in (m.occupies or [m.slot_id])), None)
        return await _save(r, new, check_hot_swap(node, device, record.slot_id) if record else None,
                           node, slot_id, "remove")
    return await _save(r, new)


@router.get("/racks/{rack_id}/power")
async def get_rack_power(rack_id: str, r: Annotated[MemoryRepository, Depends(repo)]) -> dict:
    try:
        rack = await r.get_rack(rack_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    nodes = [n for n in r._nodes.values() if n.project_id == rack.project_id]   # the whole project: feeds cross racks
    devices = dt.device_index()
    return rack_power(rack, nodes, devices, load_catalog(), await r.list_power_feeds(rack.project_id),
                      [k for k in r._racks.values() if k.project_id == rack.project_id])
