"""Node endpoints. Interfaces are created with the node (ids minted here if
the client did not supply them)."""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import check_same_project, repo, translate_not_found
from app.exceptions.base import Conflict, NotFound, ValidationError
from app.models import (
    IfaceType,
    Interface,
    Node,
    NodeCreate,
    NodeKind,
    NodePower,
    NodeUpdate,
    Nos,
)
from app.services import notify
from app.services.auto_rack import pack_ru_span, rack_placement_refusal
from app.services.cliwriteback import renamed
from app.services.ifnames import native_name
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound
from app.utils.ids import new_id
from engine.emulation.kinds import check_nos_type
from engine.netstack.addr import cidr_error
from engine.netstack.cli.dialects import canonical_nos

router = APIRouter(tags=["nodes"])


def _check_nos_type(nos, nos_type) -> None:
    try:
        check_nos_type(str(nos), nos_type)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _check_ips(ifaces) -> None:
    """A bad interface address is refused at the API (422) instead of being stored and breaking the lab (T-27)."""
    for i in ifaces or []:
        name, ips = (i["name"], i.get("ip") or []) if isinstance(i, dict) else (i.name, i.ip)
        for ip in ips:
            if why := cidr_error(ip):
                raise ValidationError(f"{name}: {why}", code="bad_ip")


_GENERIC_PORTS = [(IfaceType.eth, 1_000)] * 8 + [(IfaceType.sfp, 10_000)] * 4 + [(IfaceType.qsfp, 100_000)] * 2


def _generic_ports(nid: str, nos: str) -> list[Interface]:
    """8x1G + 4x10G SFP+ + 2x100G QSFP28, named the way the node's NOS names ports (Ethernet1.. on EOS, ge-0/0/0 on Junos)."""
    return [Interface(id=new_id(), node_id=nid, name=native_name(f"eth{n}", nos, speed), type=t, speed=speed)
            for n, (t, speed) in enumerate(_GENERIC_PORTS)]


async def _exists(get, oid: str) -> bool:
    try:
        await get(oid)
    except StoreNotFound:
        return False
    return True


@router.post("/nodes", response_model=Node, status_code=201)
async def create_node(body: NodeCreate, r: Annotated[MemoryRepository, Depends(repo)]):
    _check_nos_type(body.nos, body.nos_type)
    _check_ips(body.interfaces)
    nid = str(body.id) if body.id else new_id()
    if body.id and await _exists(r.get_node, nid):
        raise Conflict(f"node {nid} already exists")
    if not await _exists(r.get_project, body.project_id):
        raise NotFound(f"project {body.project_id} not found")
    ifaces = [
        i if i.id else i.model_copy(update={"id": new_id(), "node_id": nid})
        for i in body.interfaces
    ]
    # ensure node_id is set even when client supplied iface ids
    ifaces = [i.model_copy(update={"node_id": nid}) for i in ifaces]
    dev = None
    if body.device_type_id:  # a pack node must equal the legacy palette node: same ports, kind, NOS, hostname
        from app.api.device_types import device_index
        from app.api.modules import load_catalog
        from app.services.modules import blank_node

        dev = device_index().get(body.device_type_id)
    kind, nos, name = body.kind, body.nos, body.name
    if body.seed_ports and not dev and not ifaces and kind in (NodeKind.router, NodeKind.switch):
        ifaces = _generic_ports(nid, str(nos))  # a palette router/switch is cabled to SFP+/QSFP gear too (F-15)
    if dev:
        if not ifaces:
            ifaces = [i.model_copy(update={"id": new_id(), "node_id": nid}) for i in blank_node(dev, load_catalog()).interfaces]
        if "kind" not in body.model_fields_set and dev.icon in NodeKind._value2member_map_:
            kind = NodeKind(dev.icon)
        if "nos" not in body.model_fields_set or nos == Nos.forgeos:
            nos = next((Nos(canonical_nos(n)) for n in dev.nos or [] if canonical_nos(n) in Nos._value2member_map_), nos)
        name = re.sub(r"[^A-Za-z0-9._-]", "", name) or name  # hostnames carry no spaces/brackets/'+'
    else:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]*", name):  # exported as the config hostname (F-24)
            raise ValidationError("a device name may only hold letters, digits, space, '.', '_' and '-'", code="bad_node_name")
    node = Node(
        id=nid,
        project_id=body.project_id,
        name=name,
        kind=kind,
        nos=nos,
        nos_type=body.nos_type,
        os=body.os,
        mode=body.mode,
        x=body.x,
        y=body.y,
        lat=body.lat,
        lon=body.lon,
        radio=body.radio,
        interfaces=ifaces,
        site_id=body.site_id,
        intent=body.intent,
        vm=body.vm,
        mount=body.mount,
        installed_modules=body.installed_modules,
        power_state=body.power_state,
        device_type_id=dev.id if dev else body.device_type_id,  # canonical id, not the bundle alias the picker may send
    )
    created = await r.add_node(node)
    if (intent := renamed(created.intent, created.name)) != created.intent:  # a copy: its console text still has the original's hostname
        created = await r.update_node(nid, {"intent": intent})
    await notify.node_changed(r, created)
    return created


@router.get("/nodes/{node_id}", response_model=Node)
async def get_node(node_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    try:
        return await r.get_node(node_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


@router.patch("/nodes/{node_id}", response_model=Node)
async def update_node(
    node_id: str, patch: NodeUpdate, r: Annotated[MemoryRepository, Depends(repo)]
):
    fields = patch.model_dump(exclude_unset=True)
    _check_ips(fields.get("interfaces"))
    if {"rack_id", "ru_start", "ru_span", "device_type_id"} & fields.keys():
        try:
            current = await r.get_node(node_id)
        except StoreNotFound as exc:
            raise translate_not_found(exc) from exc
        target_rack = fields.get("rack_id", current.rack_id)
        if target_rack is not None:
            from app.api.device_types import device_index

            device = device_index().get(fields.get("device_type_id") or current.device_type_id or "")
            refusal = rack_placement_refusal(device, current.name)
            if refusal:
                raise ValidationError(refusal, code="not_rackmountable")
            # RU span is physical device identity, not a client placement hint.
            # Older clients (and map deployment) sent 1 for every SKU; deriving
            # it here also keeps overlap validation honest for tall chassis.
            if (span := pack_ru_span(device)) is not None:
                fields["ru_span"] = span
    if fields.get("rack_id") or fields.get("site_id"):
        try:
            project_id = (await r.get_node(node_id)).project_id
        except StoreNotFound as exc:
            raise translate_not_found(exc) from exc
        await check_same_project(r, project_id, fields.get("rack_id"), fields.get("site_id"))
    if "nos" in fields or "nos_type" in fields:  # validate the pair as it will be stored
        try:
            current = await r.get_node(node_id)
        except StoreNotFound as exc:
            raise translate_not_found(exc) from exc
        _check_nos_type(fields.get("nos") or current.nos, fields.get("nos_type", current.nos_type))
    try:
        if fields.get("name"):
            current = await r.get_node(node_id)
            if (intent := renamed(fields.get("intent", current.intent), fields["name"])) != current.intent:
                fields["intent"] = intent
        updated = await r.update_node(node_id, fields)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    await notify.node_changed(r, updated, set(fields))
    return updated


@router.post("/nodes/{node_id}/power", response_model=Node)
async def set_power(
    node_id: str, body: NodePower, r: Annotated[MemoryRepository, Depends(repo)]
):
    """Power the chassis ``on`` or ``off`` (idempotent). Powered-on nodes refuse module changes in
    slots that are not hot-swappable (see app/services/modules.py)."""
    try:
        node = await r.get_node(node_id)
        if body.state == "on" and node.rack_id and node_id in (await r.get_rack(node.rack_id)).unfed:
            raise Conflict(f"'{node.name}' has no supply: its breaker is off", code="supply_off")
        updated = await r.update_node(node_id, {"power_state": body.state})
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    await notify.node_changed(r, updated)
    return updated


@router.delete("/nodes/{node_id}", status_code=200)
async def delete_node(
    node_id: str, r: Annotated[MemoryRepository, Depends(repo)]
) -> dict:
    try:
        node = await r.get_node(node_id)
        await r.delete_node(node_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    await notify.node_removed(r, node.project_id, node_id)
    return {"deleted": node_id}
