"""WebSocket endpoints: live topology/telemetry and per-node console.

For v0.1 these are in-process broadcasters. Production fans out via Redis
pub/sub (infra/redis-design.md) so multiple API workers share one event bus.

Auth (RB-03):
  Token validation happens BEFORE ``ws.accept()``.  The JWT is supplied as the
  ``?token=<jwt>`` query parameter — browsers cannot send the Authorization
  header in the WebSocket upgrade handshake.  An invalid or missing token causes
  the handler to close the connection with code 4401 without ever accepting it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import uuid

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.api.deps import get_current_user_ws
from app.exceptions.base import Conflict, SimulationError
from app.services import console as console_service
from app.services import panel as panel_service
from app.services import wireless as wsvc
from app.services.emul_lab import get_emul_lab_manager
from app.services.events import get_bus
from app.services.vm_lab import VmRefused, is_vm
from app.store import NotFound, get_repo
from engine.netstack.cli.dialects import canonical_nos, dialect_banner

logger = logging.getLogger(__name__)

router = APIRouter()


def _banner_dialect(node) -> str:
    """Use the pack's vendor NOS for the generic-fallback notice when the API enum stores forgeos."""
    host_os = str(getattr(node.os, "value", node.os) or "")
    if str(getattr(node.kind, "value", node.kind)) == "host" and host_os in ("linux", "windows"):  # a host with an OS runs that shell, not the NOS dialect (R19-11)
        return f"{host_os} host shell"
    if str(node.nos) != "forgeos" or not node.device_type_id:
        return dialect_banner(str(node.nos))
    from app.api.device_types import device_index
    from app.models import Nos

    dev = device_index().get(str(node.device_type_id))
    vendor_nos = next((str(n) for n in (dev.nos if dev else []) if canonical_nos(str(n)) not in Nos._value2member_map_), None)
    return dialect_banner(vendor_nos) if vendor_nos else dialect_banner(str(node.nos))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _reject_ws(ws: WebSocket, code: int, reason: str) -> None:
    """Close a WebSocket before or after accept, swallowing transport errors."""
    with contextlib.suppress(Exception):
        await ws.close(code=code, reason=reason)


# ---------------------------------------------------------------------------
# /ws/topology
# ---------------------------------------------------------------------------


@router.websocket("/ws/topology")
async def ws_topology(
    ws: WebSocket,
    project: str | None = Query(default=None),
    token: str | None = Query(default=None),
):
    """Event-driven topology stream.

    Authentication: ``?token=<jwt>`` query parameter required.

    On connect we push a full ``snapshot`` (plus the current ``wireless.plan``
    when a project is scoped), then relay deltas published on the in-process bus
    by mutating endpoints — so the moment a device is placed/moved on the map,
    every open client sees the recomputed links and RSSI without polling.

    A client may scope the stream with ``?project=<id>``; otherwise it receives
    global events. ``ping`` text frames are answered with ``pong`` for heartbeat.
    """
    # --- RB-03: validate token BEFORE accepting the connection ---------------
    if not token:
        await _reject_ws(ws, code=4401, reason="Unauthorized: missing token")
        return
    try:
        _user = await get_current_user_ws(token)
    except ValueError as exc:
        logger.debug("WS topology auth failed: %s", exc)
        await _reject_ws(ws, code=4401, reason="Unauthorized: invalid token")
        return

    await ws.accept()
    repo = get_repo()
    bus = get_bus()

    # --- fan-out loop -------------------------------------------------------
    async def pump_client() -> None:
        """Relay client → server frames (ping/pong). Raises on disconnect."""
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                # Send plain-text "pong" so the frontend's ev.data === 'pong' check works.
                await ws.send_text("pong")
            elif stream is not None and msg.startswith("{"):
                with contextlib.suppress(json.JSONDecodeError):
                    data = json.loads(msg)
                    if isinstance(data, dict) and data.get("type") == "panel-sub":
                        stream.subscribe(data.get("nodes"))

    async def pump_panel() -> None:
        """Push port deltas of the subscribed nodes, at most one frame per PANEL_INTERVAL_S (coalesced)."""
        while True:
            await asyncio.sleep(panel_service.PANEL_INTERVAL_S)
            frame = await stream.delta()
            if frame:
                await ws.send_json(frame)

    stream = panel_service.PanelStream(repo, project) if project else None
    # Subscribed before the snapshot is read: an edit made while it is being sent used to reach nobody.
    async with bus.subscription(project) as events:
        # --- initial snapshot ---------------------------------------------------
        if project:
            try:
                topo = await repo.topology(project)
                await ws.send_json(
                    {"type": "snapshot", "topology": topo.model_dump(mode="json")}
                )
                plan = wsvc.plan_topology(topo)
                await ws.send_json(
                    {"type": "wireless.plan", **plan.model_dump(mode="json")}
                )
            except NotFound:
                with contextlib.suppress(Exception):
                    await ws.send_json({"type": "error", "reason": "project not found"})
            except WebSocketDisconnect:
                return

        async def pump_bus() -> None:
            async for event in events:
                await ws.send_json(event)

        client_task = asyncio.create_task(pump_client())
        bus_task = asyncio.create_task(pump_bus())
        panel_task = asyncio.create_task(pump_panel()) if stream else None
        # asyncio.wait() does NOT propagate task exceptions — each task's
        # exception is stored on the task object.  Disconnect is handled
        # implicitly: pump_client raises WebSocketDisconnect inside its task,
        # FIRST_COMPLETED fires, and the finally block cancels both tasks.
        try:
            await asyncio.wait(
                {client_task, bus_task, *([panel_task] if panel_task else [])}, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            for t in (client_task, bus_task, panel_task):
                if t is None:
                    continue
                t.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await t


# ---------------------------------------------------------------------------
# /ws/console/{node_id}
# ---------------------------------------------------------------------------


async def _pty_bridge(ws: WebSocket, session) -> str:
    """Pump bytes both ways until the PTY ends, a limit trips, or the client leaves.

    Returns why the PTY ended; raises WebSocketDisconnect if the client left.
    The session is always closed on the way out (that ends the exec).
    """

    async def pump_out() -> None:
        async for text in session.output():
            await ws.send_json({"type": "output", "text": text})

    async def pump_in() -> None:
        while True:
            raw = await ws.receive_text()
            if raw == "ping":
                await ws.send_text("pong")
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            kind = msg.get("type") if isinstance(msg, dict) else None
            if kind == "input":
                await session.write(str(msg.get("data", "")))
            elif kind == "resize":
                await session.resize(*_term_size(msg))
            elif kind == "pty_close":
                return

    tasks = [asyncio.create_task(pump_out()), asyncio.create_task(pump_in())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            t.result()
    finally:
        for t in tasks:
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        session.close()
    return session.reason or "closed"


async def _run_pty(ws: WebSocket, repo, node, msg: dict, pty_ok: bool) -> None:
    """Handle pty_open. Any refusal is a ``pty_error`` frame and the console stays
    in command-per-request mode, so the client can keep working either way."""

    async def refuse(reason: str) -> None:
        await ws.send_json({"type": "pty_error", "reason": reason})

    if not pty_ok:
        return await refuse("interactive console unavailable for this node; using command mode")
    try:
        topo = await repo.topology(node.project_id)
        if not any(n.id == node.id for n in topo.nodes):
            raise ValueError("node no longer belongs to project")
        session = await get_emul_lab_manager().open_pty(topo, node.id, *_term_size(msg))
    except Conflict as exc:
        return await refuse(exc.message)
    except VmRefused as exc:  # our own plain text: stopped, not yours
        return await refuse(exc.message)
    except Exception as exc:  # noqa: BLE001 - podman/socket/lease trouble must degrade, never crash the console
        logger.warning("PTY open failed for node=%s: %s", node.id, type(exc).__name__)
        return await refuse("interactive console unavailable; using command mode")
    await ws.send_json({"type": "pty_open", "ok": True})
    try:
        reason = await _pty_bridge(ws, session)
    except WebSocketDisconnect:
        raise
    except Exception as exc:  # noqa: BLE001 - treat any pump failure as the session ending
        logger.warning("PTY bridge failed for node=%s: %s", node.id, type(exc).__name__)
        reason = "connection error"
    await ws.send_json({"type": "pty_closed", "reason": reason})


def _term_size(msg: dict) -> tuple[int, int]:
    def clamp(v, default):
        return min(max(v, 1), 500) if isinstance(v, int) and not isinstance(v, bool) else default

    return clamp(msg.get("cols"), 80), clamp(msg.get("rows"), 24)


@router.websocket("/ws/console/{node_id}")
async def ws_console(
    ws: WebSocket,
    node_id: str,
    token: str | None = Query(default=None),
):
    """A simulated device console backed by the live packet-level lab.

    Commands run through :class:`engine.netstack.cli.CliSession` against the
    project's lab (same network the diagnostics endpoints use), so ``show ip
    route``, ``ping`` etc. reflect real simulated state. Real emul-mode will
    attach this to the container PTY instead.

    Authentication: ``?token=<jwt>`` query parameter required.
    The node_id path param is validated against the repo after auth so that
    unauthorized callers cannot probe whether a node ID exists.
    """
    # --- RB-03: validate token BEFORE accepting the connection ---------------
    if not token:
        await _reject_ws(ws, code=4401, reason="Unauthorized: missing token")
        return
    try:
        _user = await get_current_user_ws(token)
    except ValueError as exc:
        logger.debug("WS console auth failed for node=%r: %s", node_id, exc)
        await _reject_ws(ws, code=4401, reason="Unauthorized: invalid token")
        return

    await ws.accept()
    repo = get_repo()
    try:
        node = await repo.get_node(node_id)
    except NotFound:
        with contextlib.suppress(Exception):
            await ws.send_json({"type": "error", "text": "node not found"})
        with contextlib.suppress(Exception):
            await ws.close(code=4404, reason="node not found")
        return
    except WebSocketDisconnect:
        return

    emulated = str(node.mode) == "emul"
    prompt = f"{node.name}> "
    if not emulated:
        try:
            prompt = await console_service.prompt_for(repo, node) or f"{node.name}> "
        except Exception:
            logger.exception("console lab build failed for node=%s", node_id)

    # Opt-in interactive PTY: advertised here, started by the client's pty_open.
    # Everything else about the protocol is unchanged for clients that ignore it.
    pty_ok = False
    if emulated:
        with contextlib.suppress(Exception):
            pty_ok = get_emul_lab_manager().pty_supported(await repo.topology(node.project_id), node_id)
    with contextlib.suppress(WebSocketDisconnect, Exception):
        await ws.send_json(
            {
                "type": "banner",
                "text": f"{node.name} — virtual machine console\n" if is_vm(node)
                else f"{node.name} ({node.nos}) console — NetGeo [{_banner_dialect(node)}]\nType ? for help.\n",
                "prompt": "" if is_vm(node) else prompt,
                "pty": pty_ok,
                **({"vm": True} if is_vm(node) else {}),  # its console replays the screen on every open
            }
        )

    try:
        while True:
            raw = await ws.receive_text()
            if raw == "ping":
                # Channel keepalive (same convention as the other WS routes) —
                # not a CLI command. Real `ping` arrives JSON-wrapped as input.
                await ws.send_text("pong")
                continue
            # The frontend sends JSON-wrapped input: {"type":"input","data":"<cmd>"}.
            # Fall back to treating the raw string as the command if parsing fails.
            cmd = raw
            try:
                payload = json.loads(raw)
                if isinstance(payload, dict) and payload.get("type") == "input":
                    cmd = str(payload.get("data", ""))
                elif isinstance(payload, dict) and payload.get("type") == "pty_open":
                    await _run_pty(ws, repo, node, payload, pty_ok)
                    continue
                elif isinstance(payload, dict) and payload.get("type") == "complete":
                    request_id = str(payload.get("request_id", ""))
                    if emulated:
                        await ws.send_json({
                            "type": "complete",
                            "request_id": request_id,
                            "replace_start": 0,
                            "replace_end": 0,
                            "insert_text": "",
                            "items": [],
                            "help_text": "",
                        })
                        continue
                    line = str(payload.get("line", ""))
                    cursor = payload.get("cursor", len(line))
                    trigger = str(payload.get("trigger", "tab"))
                    if not isinstance(cursor, int) or isinstance(cursor, bool):
                        cursor = len(line)
                    try:
                        answer = await console_service.complete(
                            repo, node_id, line, cursor, trigger
                        )
                    except (KeyError, ValueError):
                        await ws.send_json({
                            "type": "complete",
                            "request_id": request_id,
                            "replace_start": cursor,
                            "replace_end": cursor,
                            "insert_text": "",
                            "items": [],
                            "help_text": "",
                            "prompt": prompt,
                        })
                    else:
                        await ws.send_json({
                            "type": "complete",
                            "request_id": request_id,
                            "replace_start": answer.replace_start,
                            "replace_end": answer.replace_end,
                            "insert_text": answer.insert_text,
                            "items": answer.items,
                            "help_text": answer.help_text,
                            "prompt": answer.prompt,
                        })
                    continue
            except json.JSONDecodeError:
                pass
            try:
                if emulated:
                    topo = await repo.topology(node.project_id)
                    if not any(n.id == node_id for n in topo.nodes):
                        raise ValueError("node no longer belongs to project")
                    output = await get_emul_lab_manager().command(topo, node_id, cmd)
                    prompt = f"{node.name}> "
                else:
                    try:
                        reply = await console_service.execute(repo, node_id, cmd)
                    except KeyError:
                        output, prompt = "% node not present in lab\n", f"{node.name}> "
                    else:
                        output, prompt = reply.output, reply.prompt
            except Exception as exc:
                if emulated and isinstance(exc, SimulationError):  # our own bounded text, e.g. ovs unsupported
                    output = f"% {exc.message}\n"
                elif emulated:
                    logger.warning("emulated console failed for node=%s: %s", node_id, type(exc).__name__)
                    output = "% console unavailable; check node/lab status\n"
                else:
                    logger.exception("console command failed for node=%s", node_id)
                    output = "% internal error executing command\n"
            await ws.send_json(
                {"type": "output", "node_id": node_id, "data": output, "prompt": prompt}
            )
    except WebSocketDisconnect:
        return
    except RuntimeError as exc:
        # The peer vanished mid-handshake/send: Starlette raises RuntimeError, not a disconnect (R19-17).
        if "not connected" not in str(exc) and "close message" not in str(exc):
            raise


# ---------------------------------------------------------------------------
# /ws/collab  — realtime presence (Phase 3.1 multi-user collaboration)
# ---------------------------------------------------------------------------
#
# In-process presence rooms keyed by project id.  Like the topology bus this is
# a single-worker broadcaster for v0.1; production fans out across API workers
# via Redis pub/sub (infra/redis-design.md).  Protocol mirrors the frontend
# collab store exactly (frontend/src/store/collabStore.ts + api/types.ts):
#   server → client:  presence.sync | presence.join | presence.leave
#                     presence.cursor | presence.selection | crdt.op
#   client → server:  presence.cursor | presence.selection | crdt.op  (+ ping)
#
# The server is authoritative for peer identity: it assigns each connection a
# peer_id and stamps every relayed frame with it, ignoring any client-supplied
# peer_id so a peer cannot spoof another's cursor/selection.

_collab_rooms: dict[str, dict[str, WebSocket]] = {}
_collab_meta: dict[str, dict] = {}
_collab_lock = asyncio.Lock()


async def _collab_broadcast(
    project_key: str, frame: dict, *, exclude: str | None = None
) -> None:
    """Send a JSON frame to every peer in a room except ``exclude``."""
    for pid, sock in list(_collab_rooms.get(project_key, {}).items()):
        if pid == exclude:
            continue
        with contextlib.suppress(Exception):
            await sock.send_json(frame)


@router.websocket("/ws/collab")
async def ws_collab(
    ws: WebSocket,
    project: str | None = Query(default=None),
    token: str | None = Query(default=None),
):
    """Presence channel for concurrent topology editing.

    Authentication: ``?token=<jwt>`` query parameter required (same as the
    topology channel).  Scope is per ``?project=<id>`` so peers only see others
    editing the same project.  ``ping`` text frames are answered with ``pong``.
    """
    # --- RB-03: validate token BEFORE accepting the connection ---------------
    if not token:
        await _reject_ws(ws, code=4401, reason="Unauthorized: missing token")
        return
    try:
        user = await get_current_user_ws(token)
    except ValueError as exc:
        logger.debug("WS collab auth failed: %s", exc)
        await _reject_ws(ws, code=4401, reason="Unauthorized: invalid token")
        return

    await ws.accept()
    project_key = project or "_global"
    username = str(user.get("sub") or "user")
    # uuid suffix so the same user in two tabs is two distinct peers.
    peer_id = f"{username}:{uuid.uuid4().hex[:8]}"
    peer = {
        "id": peer_id,
        "name": username,
        "color": "",
        "lastSeen": int(time.time() * 1000),
    }

    async with _collab_lock:
        room = _collab_rooms.setdefault(project_key, {})
        existing = [_collab_meta[pid] for pid in room if pid in _collab_meta]
        room[peer_id] = ws
        _collab_meta[peer_id] = peer

    # Newcomer learns the current roster; everyone else learns about the newcomer.
    with contextlib.suppress(Exception):
        await ws.send_json({"type": "presence.sync", "peers": existing})
    await _collab_broadcast(
        project_key, {"type": "presence.join", "peer": peer}, exclude=peer_id
    )

    try:
        while True:
            raw = await ws.receive_text()
            if raw == "ping":
                await ws.send_text("pong")
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("type")
            if mtype == "presence.cursor":
                await _collab_broadcast(
                    project_key,
                    {
                        "type": "presence.cursor",
                        "peer_id": peer_id,
                        "cursor": msg.get("cursor"),
                    },
                    exclude=peer_id,
                )
            elif mtype == "presence.selection":
                await _collab_broadcast(
                    project_key,
                    {
                        "type": "presence.selection",
                        "peer_id": peer_id,
                        "selection": msg.get("selection"),
                    },
                    exclude=peer_id,
                )
            elif mtype == "crdt.op":
                op = msg.get("op")
                if isinstance(op, dict):
                    await _collab_broadcast(
                        project_key, {"type": "crdt.op", "op": op}, exclude=peer_id
                    )
            # Unknown frame types are ignored (forward-compatible).
    except WebSocketDisconnect:
        pass
    finally:
        async with _collab_lock:
            room = _collab_rooms.get(project_key)
            if room is not None:
                room.pop(peer_id, None)
                if not room:
                    _collab_rooms.pop(project_key, None)
            _collab_meta.pop(peer_id, None)
        await _collab_broadcast(
            project_key, {"type": "presence.leave", "peer_id": peer_id}
        )
