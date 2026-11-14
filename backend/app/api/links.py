"""Link endpoints.

Link creation auto-provisions device interfaces: the frontend may reference a
*node id* as an endpoint (fresh nodes have no ports yet) — in that case the
backend mints the next free ``ethN`` interface on that node, persists it, and
wires the link to it. Both endpoint interfaces get ``peer_link_id`` set so the
UI and the lab engine always see real ports; deletion clears it again.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import repo, translate_not_found
from app.api.physical import check_rollover
from app.exceptions.base import Conflict, ValidationError
from app.exceptions.base import NotFound as ApiNotFound
from app.models import Interface, Link, LinkCreate, LinkUpdate
from app.services import notify
from app.services.ifnames import native_name
from app.services.physical import _MEDIA_BY_PORT, pack_devices, port_cable_error
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound
from app.utils.ids import new_id

router = APIRouter(tags=["links"])


async def _find_iface_owner(r: MemoryRepository, project_id: str, iface_id: str):
    """(node, index) owning ``iface_id`` within the project, or None."""
    topo = await r.topology(project_id)
    for node in topo.nodes:
        for i, iface in enumerate(node.interfaces):
            if iface.id == iface_id:
                return node, i
    return None


def _port_name(node, n: int) -> str:
    """``ethN``, or the vendor name on a JunOS node (ge-0/0/N) so the UI and the console agree."""
    return native_name(f"eth{n}", "junos") if str(node.nos) == "junos" else f"eth{n}"


async def _resolve_endpoint(
    r: MemoryRepository, project_id: str, ref: str, link_id: str
) -> str:
    """Return a real interface id for a link endpoint reference.

    ``ref`` may be an existing interface id (marked attached) or a node id
    (a new ``ethN`` interface is created on that node).
    """
    hit = await _find_iface_owner(r, project_id, ref)
    if hit is not None:
        node, i = hit
        if node.interfaces[i].peer_link_id != link_id:
            ifaces = list(node.interfaces)
            ifaces[i] = ifaces[i].model_copy(update={"peer_link_id": link_id})
            await r.update_node(node.id, {"interfaces": ifaces})
        return ref
    try:
        node = await r.get_node(ref)
    except StoreNotFound:
        raise ValidationError(f"unknown link endpoint {ref!r}", code="unknown_endpoint") from None
    free = next((i for i in node.interfaces if i.peer_link_id is None and i.type != "wifi"), None)
    if free is not None:  # a node with real ports (pack device) wires its first free one, not a new ethN
        await r.update_node(node.id, {"interfaces": [i.model_copy(update={"peer_link_id": link_id}) if i is free else i
                                                      for i in node.interfaces]})
        return free.id
    existing = {i.name for i in node.interfaces}
    n = 0
    while _port_name(node, n) in existing:
        n += 1
    iface = Interface(
        id=new_id(),
        node_id=node.id,
        name=_port_name(node, n),
        peer_link_id=link_id,
    )
    await r.update_node(node.id, {"interfaces": [*node.interfaces, iface]})
    return iface.id


async def _detach_endpoint(
    r: MemoryRepository, project_id: str, iface_id: str, link_id: str
) -> None:
    hit = await _find_iface_owner(r, project_id, iface_id)
    if hit is None:
        return
    node, i = hit
    if node.interfaces[i].peer_link_id == link_id:
        ifaces = list(node.interfaces)
        ifaces[i] = ifaces[i].model_copy(update={"peer_link_id": None})
        await r.update_node(node.id, {"interfaces": ifaces})


def _check_media(nodes, refs, link_type: str) -> None:
    """A copper port never wires to an SFP cage (no transceiver): same rule as the port picker."""
    ends = [next((i for n in nodes for i in n.interfaces if i.id == ref), None) for ref in refs]
    if link_type == "wireless" or None in ends:
        return
    a, b = ends
    if "wifi" not in (a.type, b.type) and not _MEDIA_BY_PORT[a.type] & _MEDIA_BY_PORT[b.type]:
        raise ValidationError(f"{a.name} ({a.type}) and {b.name} ({b.type}) share no cable medium", code="media_port_mismatch")


@router.post("/links", response_model=Link, status_code=201)
async def create_link(body: LinkCreate, r: Annotated[MemoryRepository, Depends(repo)]):
    link_id = new_id()
    nodes = (await r.topology(body.project_id)).nodes
    known = {x for n in nodes for x in (n.id, *(i.id for i in n.interfaces))}
    by_name = {n.name: n.id for n in nodes}  # frontend fallback: a node *name* means "a new port on it"
    refs = []
    for ref in (body.a_iface, body.b_iface):  # check both ends first: resolving the 1st mutates its node
        ref = ref if ref in known else by_name.get(ref, ref)
        if ref not in known and ref not in by_name.values():
            raise ValidationError(f"unknown link endpoint {ref!r}", code="unknown_endpoint")
        refs.append(ref)
    body = body.model_copy(update={"a_iface": refs[0], "b_iface": refs[1]})
    _check_media(nodes, refs, str(body.type))
    payload = body.model_dump()
    payload["a_iface"] = await _resolve_endpoint(
        r, body.project_id, body.a_iface, link_id
    )
    payload["b_iface"] = await _resolve_endpoint(
        r, body.project_id, body.b_iface, link_id
    )
    link = Link(id=link_id, **payload)
    created = await r.add_link(link)
    await notify.link_changed(r, created)
    return created


@router.get("/links/{link_id}", response_model=Link)
async def get_link(link_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    try:
        return await r.get_link(link_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


def _owner(r: MemoryRepository, project_id: str, iface_id: str, role: str):
    """(node, interface) for a re-port target, within the link's project."""
    for node in r._nodes.values():
        if node.project_id != project_id:
            continue
        for iface in node.interfaces:
            if iface.id == iface_id:
                return node, iface
    raise ApiNotFound(f"{role} interface '{iface_id}' does not exist in this project", code="port_not_found")


def _check_report(r: MemoryRepository, link: Link, a_id: str, b_id: str) -> None:
    """Every re-port refusal, specific and before anything is written."""
    if a_id == b_id:
        raise ValidationError("a link needs two different interfaces", code="same_port")
    ends = [_owner(r, link.project_id, a_id, "a"), _owner(r, link.project_id, b_id, "b")]
    for (node, iface) in ends:
        taken = any(o.id != link.id and iface.id in (o.a_iface, o.b_iface) for o in r._links.values())
        if taken or iface.peer_link_id not in (None, link.id) and iface.peer_link_id in r._links:
            raise Conflict(f"{node.name}:{iface.name} is already cabled to another link", code="port_occupied")
    cables = [c for c in r._cables.values() if c.link_id == link.id]
    devices = pack_devices() if cables else {}
    for cable in cables:
        for end, (node, iface) in enumerate(ends):
            if iface.id == (link.a_iface, link.b_iface)[end]:
                continue  # an unmoved end was accepted when the cable was planned
            if err := port_cable_error(cable, end, node, iface, devices):
                raise ValidationError(err[1], code=err[0])
        if cable.wiring == "rollover":
            check_rollover(r, a_id, b_id)


@router.patch("/links/{link_id}", response_model=Link)
async def update_link(
    link_id: str, patch: LinkUpdate, r: Annotated[MemoryRepository, Depends(repo)]
):
    """Link properties, and/or re-port: ``a_iface`` / ``b_iface`` move an end atomically, keeping
    the Link id and its Cable. Refusals carry a code: port_not_found (404), same_port,
    media_port_mismatch, cage_mismatch, rollover_requires_console (422), port_occupied (409)."""
    body = patch.model_dump(exclude_unset=True)
    try:
        link = await r.get_link(link_id)
        a_id, b_id = body.get("a_iface") or link.a_iface, body.get("b_iface") or link.b_iface
        moved = (a_id, b_id) != (link.a_iface, link.b_iface)
        if moved:
            _check_report(r, link, a_id, b_id)
            updated = await r.relink(link_id, a_id, b_id, body)
        else:
            updated = await r.update_link(link_id, body)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    if moved:
        await notify.cable_changed(r, link.project_id)
    await notify.link_changed(r, updated)
    return updated


@router.delete("/links/{link_id}", status_code=200)
async def delete_link(
    link_id: str, r: Annotated[MemoryRepository, Depends(repo)]
) -> dict:
    try:
        link = await r.get_link(link_id)
        await r.delete_link(link_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    await _detach_endpoint(r, link.project_id, link.a_iface, link_id)
    await _detach_endpoint(r, link.project_id, link.b_iface, link_id)
    await notify.link_removed(link.project_id, link_id)
    return {"deleted": link_id}
