"""Front-panel endpoints for the 3D rack view.

GET  /api/projects/{id}/panel-state?nodes=a,b,c            — ports / LEDs / screen of up to 500 nodes (contract: README section 5)
POST /api/projects/{id}/nodes/{nid}/panel-action {button}  — physical button: power | reset | uid | mode | up | down | ok | esc

The live deltas ride the existing ``/ws/topology`` channel (``panel-sub`` in, ``panel`` out; see ``app/api/ws.py``).
"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.api.deps import get_current_user, repo, translate_not_found
from app.api.nodes import set_power
from app.exceptions.base import Conflict, NotFound, ValidationError
from app.models import NodePower
from app.services import notify, panel
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound

router = APIRouter(tags=["panel"])
audit = logging.getLogger("netgeo.audit")


@router.get("/projects/{project_id}/panel-state")
async def get_panel_state(project_id: str, r: Annotated[MemoryRepository, Depends(repo)],
                          nodes: str = Query(default="", description="comma separated node ids, max 500")) -> dict:
    ids = list(dict.fromkeys(i.strip() for i in nodes.split(",") if i.strip()))
    if len(ids) > panel.MAX_NODES:
        raise ValidationError(f"at most {panel.MAX_NODES} nodes per call", code="too_many_nodes")
    try:
        await r.get_project(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc
    return await panel.panel_state(r, project_id, ids)


class PanelAction(BaseModel):
    button: str


@router.post("/projects/{project_id}/nodes/{node_id}/panel-action")
async def panel_action(project_id: str, node_id: str, body: PanelAction, r: Annotated[MemoryRepository, Depends(repo)],
                       user: Annotated[dict, Depends(get_current_user)]) -> dict:
    node = r.peek_node(node_id)
    if node is None or node.project_id != project_id:
        raise NotFound(f"resource '{node_id}' not found")
    button = body.button.strip().lower()
    device = panel.catalog()[0].get(node.device_type_id or "")
    who = str(user.get("sub") or "?")
    if button not in panel.buttons_for(device):
        audit.warning("panel.refused user=%s node=%s button=%s", who, node_id, button)
        raise Conflict(f"'{node.name}' has no '{body.button}' button", code="unknown_button")
    if button == "power":
        node = await set_power(node_id, NodePower(state="off" if node.power_state == "on" else "on"), r)
        if node.power_state == "on":
            panel.start_boot(node)
        else:
            panel.stop_boot(node_id)
    elif button == "reset":
        if node.power_state != "on":
            raise Conflict(f"'{node.name}' is powered off", code="powered_off")
        panel.start_boot(node)
    elif button == "uid":
        try:
            node = await r.update_node(node_id, {"uid_led": not node.uid_led})
        except StoreNotFound as exc:
            raise translate_not_found(exc) from exc
        await notify.node_changed(r, node, {"uid_led"})
    else:
        if node.power_state != "on":
            raise Conflict(f"'{node.name}' is powered off", code="powered_off")
        panel.press(node, device, button)
    audit.info("panel.action user=%s node=%s button=%s power=%s uid=%s", who, node_id, button, node.power_state, node.uid_led)
    return {"ok": True, "button": button, "applied": True, "power_state": node.power_state,
            "uid_led": node.uid_led, "booting_s": panel.BOOT_S if button in ("reset", "power") and node.power_state == "on" else 0}
