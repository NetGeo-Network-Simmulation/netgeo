"""Running-config text -> sim state for the text dialects that keep only statements (IOS-XE, FRR, Junos).

``router ospf`` + ``network`` statements (and ``ip ospf hello-interval``/``dead-interval`` under an interface) become the
device's :class:`OspfProcess`, the same way RouterOS' ``_sync_ospf`` does it from its rows. Re-run whenever the text changed.

shortcut: one Hello/Dead pair per process (the engine has no per-interface timers); the last interface value wins.
"""
from __future__ import annotations

import re
from ipaddress import IPv4Address, IPv4Network
from typing import TYPE_CHECKING

from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.routing import Router

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession

_NOS = ("ios", "frr", "junos")
_HEAD = re.compile(r"router ospf(?: \d+)?")


def _area(text: str) -> int:
    return int(IPv4Address(text)) if "." in text else int(text)


def _net(addr: str, mask: str | None) -> IPv4Network:
    """``10.0.0.0 0.0.0.3`` (IOS wildcard) or ``10.0.0.0/30`` (FRR)."""
    if mask is None:
        return IPv4Network(addr, strict=False)
    return IPv4Network((addr, str(IPv4Address(int(IPv4Address(mask)) ^ 0xFFFFFFFF))), strict=False)


def parse_ospf(lines: list[str]) -> dict | None:
    """``{"router_id", "nets": [(IPv4Network, area)], "hello", "dead", "iface_timers"}`` or None without ``router ospf``."""
    out: dict = {"router_id": None, "nets": [], "hello": None, "dead": None, "passive": set()}
    on, ctx = False, ""
    for raw in lines:
        st = raw.strip()
        if not st or st.startswith("!"):
            continue
        if not raw.startswith(" "):
            ctx = st
            on = on or bool(_HEAD.fullmatch(st))
            continue
        w = st.split()
        try:
            if _HEAD.fullmatch(ctx):
                if w[:1] == ["router-id"] or w[:2] == ["ospf", "router-id"]:
                    out["router_id"] = w[-1]
                elif w[0] == "network" and "area" in w:
                    a = w.index("area")
                    out["nets"].append((_net(w[1], w[2] if a == 3 else None), _area(w[a + 1])))
                elif w[0] == "passive-interface":
                    out["passive"].add(w[-1])
            elif ctx.startswith("interface ") and w[:2] == ["ip", "ospf"] and len(w) == 4 and w[2] in ("hello-interval", "dead-interval"):
                out["hello" if w[2][0] == "h" else "dead"] = float(w[3])
        except ValueError:
            continue  # a statement the console accepted but that is not an address: no sim effect
    return out if on else None


def parse_junos(lines: list[str]) -> dict | None:
    """Same shape as :func:`parse_ospf` from committed ``set protocols ospf area A interface IF [hello-interval|dead-interval N]``
    lines (``nets`` is empty, ``ifaces`` maps port -> area)."""
    out: dict = {"router_id": None, "nets": [], "ifaces": {}, "hello": None, "dead": None, "passive": set()}
    on = False
    for raw in lines:
        w = raw.split()
        try:
            if w[:3] == ["set", "routing-options", "router-id"]:
                out["router_id"] = w[3]
            elif w[:4] == ["set", "protocols", "ospf", "area"] and w[5:6] == ["interface"] and len(w) >= 7:
                on = True
                port = re.sub(r"\.0$", "", w[6])
                out["ifaces"][port] = _area(w[4])
                if w[7:8] == ["passive"]:
                    out["passive"].add(port)
                elif w[7:8] in (["hello-interval"], ["dead-interval"]) and len(w) == 9:
                    out["hello" if w[7][0] == "h" else "dead"] = float(w[8])
        except (ValueError, IndexError):
            continue
    return out if on else None


def sync(s: CliSession) -> None:
    dev, rc = s.device, s.runcfg
    if rc is None or not isinstance(dev, Router) or dev.nos not in _NOS or rc.text() == s.sim_text:
        return
    s.sim_text = rc.text()
    cfg = parse_junos(rc.lines) if dev.nos == "junos" else parse_ospf(rc.lines)
    cur = next((p for p in dev.processes if p.proto == "ospf"), None)
    if cfg is None:
        if cur is not None and getattr(cur, "from_cli", False):
            cur.stop()
        return
    joined = {n: a for n, i in dev.interfaces.items() for net, a in reversed(cfg["nets"]) if any(ip.ip in net for ip in i.ips)}
    joined |= {n: a for n, a in cfg.get("ifaces", {}).items() if n in dev.interfaces}
    hello = cfg["hello"] or 10.0
    dead = cfg["dead"] or hello * 4
    if cur is not None and (cur.router_id == (cfg["router_id"] or cur.router_id) and cur.areas == joined
                            and (cur.hello_interval, cur.dead_interval) == (hello, dead)
                            and set(cur.iface_names or ()) == set(joined)):
        return
    if cur is not None:
        cur.stop()
    proc = OspfProcess(dev, router_id=cfg["router_id"], hello_interval=hello, dead_interval=dead, ifaces=list(joined), areas=joined)
    if cur is not None:
        proc.replace(cur)
    proc.from_cli = True
    proc.passive = cfg["passive"]  # recorded only; the engine still sends hellos
    if s.net._started:
        proc.start(s.net)


def ospf_summary(proc, ios: bool) -> str:
    """``show ip ospf`` over the live process (shape replica, not device-exact)."""
    areas = proc.my_areas()
    head = (f' Routing Process "ospf 1" with ID {proc.router_id}' if ios else f" OSPF Routing Process, Router ID: {proc.router_id}")
    out = [head, f" Number of areas in this router is {len(areas)}", f" Hello interval {proc.hello_interval:g}s, Dead interval {proc.dead_interval:g}s"]
    for a in areas:
        ifs = [i.name for i in proc._enabled_ifaces() if proc.iface_area(i.name) == a]
        out += [f"    Area {a}", f"        Number of interfaces in this area is {len(ifs)}: {', '.join(ifs)}"]
    return "\n".join(out) + "\n"


def show_policy(lines: list[str], words: list[str]) -> str:
    """FRR ``show ip prefix-list [NAME]`` / ``show route-map [NAME]`` over the running-config statements (shape replica)."""
    plist = words[1] == "ip"
    want = words[3] if plist and len(words) > 3 else words[2] if not plist and len(words) > 2 else None
    want = want.lower() if want else None  # the console hands the lower-cased line
    out: list[str] = []
    shown: set[str] = set()
    keep = False
    for raw in lines:
        w = raw.split()
        if raw.startswith(" "):
            if keep and not plist:
                out.append("  " + raw.strip())
            continue
        keep = False
        if plist and w[:2] == ["ip", "prefix-list"] and len(w) >= 6 and want in (None, w[2].lower()):
            if w[2] not in shown:
                shown.add(w[2])
                out.append(f"ZEBRA: ip prefix-list {w[2]}: {sum(1 for x in lines if x.split()[:3] == ['ip', 'prefix-list', w[2]])} entries")
            out.append(f"   seq {w[4]} {' '.join(w[5:])}")
        elif not plist and w[:1] == ["route-map"] and len(w) >= 4 and want in (None, w[1].lower()):
            keep = True
            out.append(f"route-map: {w[1]} {w[2]}, sequence {w[3]}")
    return "\n".join(out) + "\n" if out else ""
