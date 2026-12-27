"""Front-panel state (ports, LEDs, screens) for the 3D rack view, plus the physical-button actions.

Pure reads over the store, the live lab (if one exists) and the power graph; nothing here mutates the sim.

LED rules (vendor-neutral; the 3D layer maps them onto each vendor's palette):
* ``sys``: off when unpowered, ``blink`` while booting, ``amber`` when degraded (a redundant PSU lost its feed, a UPS on
  battery, a cable errored by the physics run), else ``green``.
* ``psuN``: ``green`` = that supply is fed, ``amber`` = wired but its feed is dead, ``off`` = no feed / unpowered. Without a
  power-feed graph every supply of a powered device is ``green``.
* ``fan``: ``green`` when powered, else ``off``. ``uid``: ``blink`` when the locator is on.

Port tuple: ``[link 0/1, activity 0-3, speed_code, duplex 0/1]``. Link is up only when the port is admin-enabled, the cable is up,
the peer port is admin-enabled and both chassis are ``on``. Speed = min(port, peer port, cable bandwidth). Duplex is full (1)
unless ``node.intent.duplex[<iface>] == "half"``. Activity buckets the frames/s on the lab interface counters since the last
sample (>=250 ms apart, shared by every client): 0 idle, 1 <10/s, 2 <100/s, 3 more; 0 when no lab has been built.

ponytail: boot time and battery discharge run on the wall clock (no sim-time); the power-graph analysis is cached 1 s.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from app.models import Node
from app.services.events import get_bus
from app.services.netlab import get_lab_manager
from app.services.power_graph import (
    AUTO_FEED,
    _psu_capacity,
    implied_dc_feeds,
    open_feeds,
)

BOOT_S = 25.0               # a reset / power-on keeps the chassis "booting" (ports down) this long
SAMPLE_S = 0.25             # activity bucket window; also the WS push period (4 Hz)
PANEL_INTERVAL_S = 0.25
MAX_NODES = 500
CATALOG_TTL_S = 30.0
GRAPH_TTL_S = 1.0
NAV = ("up", "down", "ok", "esc")            # the keys beside a display
BUTTONS = ("power", "reset", "uid", "mode", *NAV)
SCREEN_KINDS = frozenset({"ups", "ats", "rectifier-plant"})   # power gear that always has a display of its own
LED_MODES = {"mikrotik": ("stat", "dark")}   # RouterOS runs a script of the user's choice; lights off and on is ours
DEFAULT_LED_MODES = ("stat", "speed", "duplex")   # a switch's MODE button; the order is UNVERIFIED
DC_NOMINAL_V = 48.0
_SPEED_STEPS = ((100_000, 7), (40_000, 6), (25_000, 5), (10_000, 4), (1_000, 3), (100, 2), (10, 1))

_clock = time.monotonic
_catalog: dict = {"t": -1e9, "devices": {}, "modules": {}}
_graph: dict[str, tuple[float, dict]] = {}
_act: dict[tuple[str, str], list] = {}      # (node id, iface) -> [frames, sampled at, level]


@dataclass
class _Rt:
    boot_until: float = 0.0
    batt_since: float | None = None
    page: int = 0                # of the display
    basis: str = "typical"       # load the display shows; OK switches to the maximum and back
    led_mode: int = 0
    timer: asyncio.TimerHandle | None = field(default=None, repr=False)


_rt: dict[str, _Rt] = {}


def reset() -> None:
    """Forget caches and runtime state (tests, project switch)."""
    _catalog["t"] = -1e9
    _graph.clear()
    _act.clear()
    for r in _rt.values():
        if r.timer:
            r.timer.cancel()
    _rt.clear()


def invalidate_catalog() -> None:
    _catalog["t"] = -1e9


def catalog() -> tuple[dict, dict]:
    """(device index, module catalog) from the packs, re-read at most every ``CATALOG_TTL_S`` (the packs are on disk)."""
    if _clock() - _catalog["t"] > CATALOG_TTL_S:
        from app.api import device_types as dt
        from app.api.modules import load_catalog
        _catalog.update(t=_clock(), devices=dt.device_index(), modules=load_catalog())
    return _catalog["devices"], _catalog["modules"]


def speed_code(mbps: float) -> int:
    return next((c for floor, c in _SPEED_STEPS if mbps >= floor), 0)


def buttons_for(device) -> tuple[str, ...]:
    """Buttons a device has: the pack's ``physical.buttons`` when it lists them, else power/reset/uid for any active device."""
    if device is not None and getattr(device, "device_class", None):
        return NAV if has_screen(device) else ()               # passive: patch panel, cable manager... a metered PDU has a display
    declared = ((device.physical or {}).get("buttons") if device is not None else None)
    if isinstance(declared, list):
        return (*(b for b in BUTTONS[:4] if b in {str(x).lower() for x in declared}), *(NAV if has_screen(device) else ()))
    return (*BUTTONS[:4], *(NAV if has_screen(device) else ()))


def has_screen(device) -> bool:
    if device is None:
        return False
    return (getattr(device, "power_source", None) or {}).get("kind") in SCREEN_KINDS or bool((device.physical or {}).get("screen"))


def led_modes(device) -> tuple[str, ...]:
    return LED_MODES.get(str(getattr(device, "vendor", "") or "").lower(), DEFAULT_LED_MODES)


def press(node: Node, device, button: str) -> None:
    """A key of the display or the MODE button: changes only what the panel shows."""
    rt = _rt.setdefault(node.id, _Rt())
    if button == "mode":
        rt.led_mode = (rt.led_mode + 1) % len(led_modes(device))
    elif button == "ok":
        rt.basis = "max" if rt.basis == "typical" else "typical"
    else:
        rt.page = 0 if button == "esc" else rt.page + (1 if button == "down" else -1)


def _bucket(pps: float) -> int:
    return 0 if pps <= 0 else 1 if pps < 10 else 2 if pps < 100 else 3


def _activity(lab, nid: str, name: str, now: float) -> int:
    if lab is None:
        return 0
    dev = lab.net.devices_by_id.get(nid)
    ifc = dev.interfaces.get(getattr(dev, "iface_alias", {}).get(name, name)) if dev else None
    if ifc is None:
        return 0
    frames = ifc.counters.rx_frames + ifc.counters.tx_frames
    s = _act.get((nid, name))
    if s is None:
        if len(_act) > 200_000:
            _act.clear()
        _act[(nid, name)] = [frames, now, 0]
        return 0
    if now - s[1] >= SAMPLE_S:
        d = frames - s[0] if frames >= s[0] else frames          # a rebuilt lab restarts its counters
        s[0], s[2], s[1] = frames, _bucket(d / (now - s[1])), now
    return s[2]


def _graph_rows(repo, pid: str, feeds: list, devices: dict, modules: dict, now: float) -> dict:
    hit = _graph.get(pid)
    if hit and now - hit[0] < GRAPH_TTL_S:
        return hit[1]
    from app.services.power_graph import analyze
    from app.services.rack_power import _consumers
    nodes, racks = repo.project_nodes(pid), repo.project_racks(pid)
    feeds = [*feeds, *implied_dc_feeds(nodes, racks, devices, modules, feeds)]
    if not feeds:
        _graph[pid] = (now, {})
        return {}
    it_rows, incomplete = _consumers(nodes, devices, modules)
    off = [n.id for n in nodes if n.power_state == "off"]              # a switched-off UPS/PDU feeds nothing
    rows = analyze({n.id: n for n in nodes}, feeds, devices, modules, it_rows, incomplete,
                   {"nodes": off, "feeds": open_feeds(feeds, nodes, racks)})["nodes"]
    _graph[pid] = (now, rows)
    return rows


class _Ctx:
    __slots__ = ("devices", "lab", "now", "repo", "rows")

    def __init__(self, repo, devices, lab, rows, now):
        self.repo, self.devices, self.lab, self.rows, self.now = repo, devices, lab, rows, now

    def power(self, node: Node) -> str:
        row = self.rows.get(node.id) or {}
        # with only its -48 V side known a device may have mains besides: ``power_state`` says whether that is all it had
        if node.power_state == "off" or (row.get("state") == "dead" and not all(f.startswith(AUTO_FEED) for f in row["feeds_in"])):
            return "off"
        rt = _rt.get(node.id)
        return "booting" if rt and rt.boot_until > self.now else "on"


def _ports(node: Node, ctx: _Ctx, power: str) -> dict[str, list[int]]:
    idx = ctx.repo.iface_index()
    half = ((node.intent or {}).get("duplex") or {}) if node.intent else {}
    out: dict[str, list[int]] = {}
    for i in node.interfaces:
        link = ctx.repo.peek_link(i.peer_link_id) if i.peer_link_id else None
        peer = None
        if power == "on" and i.admin_enabled and link is not None and str(link.status) == "up":
            peer_id = link.b_iface if link.a_iface == i.id else link.a_iface
            hit = idx.get(peer_id)
            pn = ctx.repo.peek_node(hit[0]) if hit else None
            if hit and pn is not None and hit[1].admin_enabled and ctx.power(pn) == "on":
                peer = hit[1]
        if peer is None:
            out[i.name] = [0, 0, 0, 0]
            continue
        speed = speed_code(min(i.speed, peer.speed, link.bandwidth))
        out[i.name] = [1, _activity(ctx.lab, node.id, i.name, ctx.now) if speed else 0, speed,
                       0 if half.get(i.name) == "half" else 1]
    return out


def _leds(node: Node, device, ctx: _Ctx, power: str, ports: dict) -> dict[str, str]:
    row = ctx.rows.get(node.id)
    leds: dict[str, str] = {"uid": "blink" if node.uid_led else "off"}
    if (rt := _rt.get(node.id)) and rt.led_mode:
        leds["mode"] = led_modes(device)[rt.led_mode % len(led_modes(device))]
    n_psu = min(max(_psu_capacity(device) or 1, 1), 4)
    feeds_in = row["feeds_in"] if row else []
    live = set(row["feeds_live"]) if row else set()
    auto = {f.rsplit(":", 1)[1].lstrip("psufixed"): f for f in feeds_in if f.startswith(AUTO_FEED)}
    degraded = False
    for n in range(n_psu):
        if power == "off":
            state = "off"
        elif not row or not feeds_in or (len(auto) == len(feeds_in) and str(n + 1) not in auto):
            state = "green"
        elif len(auto) == len(feeds_in):
            state = "green" if auto[str(n + 1)] in live else "amber"
        elif n >= len(feeds_in):
            state = "off"
        else:
            state = "green" if feeds_in[n] in live else "amber"
        degraded |= state == "amber" and bool(live)
        leds[f"psu{n + 1}"] = state
    errored = any(
        (lk := ctx.repo.peek_link(i.peer_link_id)) is not None and str(lk.status) == "errored"
        for i in node.interfaces if i.peer_link_id)
    on_batt = bool(row and row.get("state") == "battery")
    if (getattr(device, "power_source", None) or {}).get("kind") == "ups":
        leds["batt"], leds["bypass"] = "amber" if on_batt else "off", "off"
    leds["fan"] = "green" if power != "off" else "off"
    leds["sys"] = "off" if power == "off" else "blink" if power == "booting" else \
        "amber" if (degraded or errored or on_batt) else "green"
    return leds


def _screen(node: Node, device, ctx: _Ctx, power: str, ports: dict) -> dict | None:
    if not has_screen(device) or power == "off":
        return None
    if power == "booting":
        return {"lines": ["BOOTING..."]}
    rt = _rt.setdefault(node.id, _Rt())
    pages = _pages(node, device, ctx, rt, ports)
    return {"lines": pages[rt.page % len(pages)]}


def _pages(node: Node, device, ctx: _Ctx, rt: _Rt, ports: dict) -> list[list[str]]:
    """What the display can show, page by page. Only figures that are computed or published; a voltage is not modelled, so none is shown."""
    ps = getattr(device, "power_source", None) or {}
    about = ["ABOUT", str(device.vendor or ""), str(device.name).split(" (")[0].removeprefix(f"{device.vendor} ")]
    kind = ps.get("kind") or ("pdu" if str(getattr(device, "kind", "")) == "pdu" else None)
    if kind not in SCREEN_KINDS and kind != "pdu":
        up = sum(1 for p in ports.values() if p[0])
        addresses = [f"{i.name} {i.ip[0]}" for i in node.interfaces if i.ip]
        draw = [f"{label} {w:g} W" for label, w in (("TYP", device.power_watts_idle), ("MAX", device.power_watts_max)) if w is not None]
        return [[node.name, f"PORTS UP {up}/{len(ports)}"], ["ADDRESSES", *(addresses[:4] or ["NONE SET"])], ["POWER DRAW", *(draw or ["NOT PUBLISHED"])], about]
    row = ctx.rows.get(node.id) or {}
    now, rated = row.get(rt.basis) or {}, ps.get("rated_w")
    load = now.get("p_out_w") if row else 0.0   # not in the power graph: nothing is plugged into it
    basis = "TYPICAL" if rt.basis == "typical" else "MAXIMUM"
    src = {"mains": "MAINS", "battery": "BATTERY", "dead": "NONE"}.get(row.get("state"), "MAINS")
    # something it feeds has no published draw: what is known is the least it can be, and nothing known is not zero
    low = bool(now.get("load_lower_bound"))
    if low and not load:
        load = None
    watts = "LOAD NOT PUBLISHED" if low and load is None else f"{'OVER ' if low else ''}{round(load)} W" if load is not None else "-- W"
    pct = f"{round(100 * load / rated)}%" if rated and load is not None else "--"
    output = [f"LOAD, {basis}", watts, f"{pct} OF {rated:g} W" if rated else "RATING NOT PUBLISHED"]
    if kind == "ups":
        mins = (now.get("runtime") or {}).get("runtime_min")
        if row.get("state") == "battery":
            rt.batt_since = rt.batt_since if rt.batt_since is not None else ctx.now
            batt = f"{max(0, round(100 * (1 - (ctx.now - rt.batt_since) / (mins * 60))))}%" if mins else "--"
        else:
            rt.batt_since, batt = None, "100%"
        cells = getattr(device, "battery", None) or {}
        return [[node.name, f"LOAD {pct}", f"RUNTIME {round(mins) if mins else '--'} min", f"INPUT {src}", f"BATT {batt}"], output,
                ["BATTERY", str(cells.get("chemistry") or "--").upper(), *([f"{cells['nominal_v']:g} V STRING"] if cells.get("nominal_v") else []), f"CHARGE {batt}"], about]
    feeds, live = row.get("feeds_in") or [], set(row.get("feeds_live") or [])
    if kind == "ats":
        inputs = [f"SOURCE {'AB'[k]} {'OK' if f in live else 'LOST'}" for k, f in enumerate(feeds[:2])]
        return [[node.name, *(inputs or ["NO SOURCE WIRED"]), f"LOAD {pct}"], output, about]
    if kind == "pdu":
        return [[node.name, watts, f"INPUT {src}"], output, about]
    amps = f"{load / DC_NOMINAL_V:.1f} A AT {DC_NOMINAL_V:g} V" if load is not None else "-- A"
    return [[node.name, watts, amps, f"INPUT {src}"], output, about]


def _ctx(repo, pid: str, feeds: list) -> _Ctx:
    now = _clock()
    devices, modules = catalog()
    lab = get_lab_manager().peek(pid)
    rows = _graph_rows(repo, pid, feeds, devices, modules, now)
    return _Ctx(repo, devices, lab, rows, now)


async def panel_state(repo, pid: str, ids: list[str], *, ports_only: bool = False) -> dict:
    """``{"t", "nodes": {id: {...}}}``; ids that are not nodes of the project are left out. Yields to the loop every 200 nodes."""
    ctx = _ctx(repo, pid, await repo.list_power_feeds(pid))
    out: dict[str, dict] = {}
    for k, nid in enumerate(ids):
        node = repo.peek_node(nid)
        if node is None or node.project_id != pid:
            continue
        power = ctx.power(node)
        ports = _ports(node, ctx, power)
        if ports_only:
            out[nid] = {"ports": ports}
        else:
            device = ctx.devices.get(node.device_type_id or "")
            out[nid] = {"power": power, "ports": ports, "leds": _leds(node, device, ctx, power, ports),
                        "screen": _screen(node, device, ctx, power, ports)}
        if k % 200 == 199:
            await asyncio.sleep(0)
    return {"t": round(ctx.lab.net.now, 6) if ctx.lab else 0.0, "nodes": out}


class PanelStream:
    """One WebSocket client's subscription: ``delta()`` returns only the ports that changed since the last call."""

    def __init__(self, repo, pid: str) -> None:
        self.repo, self.pid = repo, pid
        self.nodes: list[str] = []
        self._sent: dict[str, dict] = {}

    def subscribe(self, ids) -> None:
        self.nodes = list(dict.fromkeys(str(i) for i in ids if i))[:MAX_NODES] if isinstance(ids, list) else []
        self._sent = {}                                # the next delta is a full baseline

    async def delta(self) -> dict | None:
        if not self.nodes:
            return None
        snap = await panel_state(self.repo, self.pid, self.nodes, ports_only=True)
        d = {}
        for nid, v in snap["nodes"].items():
            prev = self._sent.get(nid, {})
            ch = {k: p for k, p in v["ports"].items() if prev.get(k) != p}
            if ch:
                d[nid] = {"ports": ch}
        self._sent = {nid: v["ports"] for nid, v in snap["nodes"].items()}
        return {"type": "panel", "t": snap["t"], "d": d} if d else None


# --- boot / reset ------------------------------------------------------------------------------------------------------
def start_boot(node: Node) -> None:
    """Keep the chassis down for ``BOOT_S``, announce start and end on the topology bus."""
    rt = _rt.setdefault(node.id, _Rt())
    if rt.timer:
        rt.timer.cancel()
    rt.boot_until = _clock() + BOOT_S
    ev = {"type": "node.panel", "node_id": node.id}
    get_bus().publish({**ev, "phase": "booting", "boot_s": BOOT_S}, node.project_id)
    rt.timer = asyncio.get_running_loop().call_later(
        BOOT_S, lambda: get_bus().publish({**ev, "phase": "online"}, node.project_id))


def stop_boot(node_id: str) -> None:
    rt = _rt.get(node_id)
    if rt:
        rt.boot_until = 0.0
        if rt.timer:
            rt.timer.cancel()
            rt.timer = None
