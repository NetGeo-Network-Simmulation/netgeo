"""Running-config text -> sim state for the text dialects that keep only statements (IOS-XE, FRR, Junos).

``router ospf`` + ``network`` statements (and ``ip ospf hello-interval``/``dead-interval`` under an interface) become the
device's :class:`OspfProcess`, the same way RouterOS' ``_sync_ospf`` does it from its rows. Re-run whenever the text changed.

Interface ``ip ospf hello-interval|dead-interval|cost|authentication|message-digest-key|authentication-key`` and
``area A authentication [message-digest]`` are per-interface on the live process (:func:`apply_ospf_iface`, N-65).
"""
from __future__ import annotations

import re
from ipaddress import IPv4Address, IPv4Interface, IPv4Network, ip_network
from typing import TYPE_CHECKING

from engine.netstack.addr import parse_ip_interface6
from engine.netstack.protocols.bgp import (
    BgpProcess,
    PrefixRule,
    RouteMap,
    RouteMapEntry,
)
from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.routing import Router

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession

_NOS = ("ios", "frr", "junos", "eos", "nxos", "iosxr", "vrp", "zxr-os")
_HEAD = re.compile(r"router ospf(?: \d+)?")


def _area(text: str) -> int:
    return int(IPv4Address(text)) if "." in text else int(text)


def _net(addr: str, mask: str | None) -> IPv4Network:
    """``10.0.0.0 0.0.0.3`` (IOS wildcard) or ``10.0.0.0/30`` (FRR)."""
    if mask is None:
        return IPv4Network(addr, strict=False)
    return IPv4Network((addr, str(IPv4Address(int(IPv4Address(mask)) ^ 0xFFFFFFFF))), strict=False)


_REDIST = {"connected": ("connected",), "direct": ("connected",), "static": ("static",), "bgp": ("ebgp", "ibgp"), "isis": ("isis",), "rip": ("rip",)}


def _all_routes(lines: list[str], w: list[str]) -> bool:
    """A ``redistribute`` without a route-map, or with one that permits everything (no ``match``): the simulation has no redistribution filter."""
    if "route-map" not in w[:-1]:
        return True
    head, on, seen = ["route-map", w[w.index("route-map") + 1]], False, False
    for raw in lines:
        t = raw.split()
        if not raw.startswith(" "):
            on = t[:2] == head and t[2:3] != ["deny"]
            seen |= on
            if t[:2] == head and t[2:3] == ["deny"]:
                return False
        elif on and t[:1] == ["match"]:
            return False
    return seen


def parse_ospf(lines: list[str]) -> dict | None:
    """``{"router_id", "nets": [(IPv4Network, area)], "hello", "dead", "iface_timers"}`` or None without ``router ospf``."""
    out: dict = {"router_id": None, "nets": [], "hello": None, "dead": None, "passive": set(), "active": set(), "default": None,
                 "iface": {}, "area_auth": {}, "ifaces": {}, "redistribute": {}, "stub": {}, "ranges": {}}
    on, ctx = False, ""
    default_cost: dict[int, int] = {}
    for raw in lines:
        st = raw.strip()
        if not st or st.startswith("!"):
            continue
        if not raw.startswith(" "):
            ctx = st
            if _HEAD.fullmatch(st):
                on, out["pid"] = True, out.get("pid") or (st.split()[2:] or ["1"])[0]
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
                elif w[:2] == ["no", "passive-interface"]:
                    out["active"].add(w[-1])
                elif w[0] == "area" and len(w) >= 3 and w[2] == "authentication":
                    out["area_auth"][_area(w[1])] = "md5" if w[3:4] == ["message-digest"] else "text"
                elif w[0] == "area" and w[2:3] == ["stub"]:
                    out["stub"][_area(w[1])] = (w[3:4] == ["no-summary"], 1)
                elif w[0] == "area" and w[2:3] == ["default-cost"]:
                    default_cost[_area(w[1])] = int(w[3])
                elif w[0] == "area" and w[2:3] == ["range"] and len(w) > 3:
                    out["ranges"].setdefault(_area(w[1]), []).append(IPv4Network(w[3] if "/" in w[3] else f"{w[3]}/{w[4]}", strict=False))
                elif w[0] == "redistribute" and len(w) >= 2 and _all_routes(lines, w):
                    for src in _REDIST.get(w[1], ()):
                        out["redistribute"][src] = {"metric": int(w[w.index("metric") + 1]) if "metric" in w[:-1] else 1 if w[1] == "bgp" else 20,
                                                    "metric_type": int(w[w.index("metric-type") + 1][-1]) if "metric-type" in w[:-1] else 2}
                elif w[:2] == ["default-information", "originate"]:
                    out["default"] = ("always" in w, int(w[w.index("metric") + 1]) if "metric" in w else 1,
                                      int(w[w.index("metric-type") + 1]) if "metric-type" in w else 2)
            elif ctx.startswith("interface ") and w[:2] == ["ip", "ospf"] and len(w) == 5 and w[3] == "area":
                out["ifaces"][ctx.split()[1]] = _area(w[4])  # `ip ospf PID area A` (IOS; NX-OS/XR via as_ios)
            elif ctx.startswith("interface ") and w[:2] == ["ip", "ospf"] and len(w) >= 3:
                d = out["iface"].setdefault(ctx.split()[1], {})
                if w[2] in ("hello-interval", "dead-interval") and len(w) == 4:
                    d[w[2][0]] = float(w[3])
                elif w[2] in ("passive", "passive-interface") and len(w) == 3:
                    out["passive"].add(ctx.split()[1])
                elif w[2] == "cost" and len(w) == 4:
                    d["cost"] = int(w[3])
                elif w[2] == "authentication":
                    d["type"] = {"message-digest": "md5", "null": "null"}.get(w[3] if len(w) > 3 else "", "text")
                elif w[2] == "message-digest-key" and len(w) >= 6 and w[4] == "md5":
                    d["md5"] = f"{w[3]}:{w[-1]}"
                elif w[2] == "authentication-key" and len(w) >= 4:
                    d["key"] = w[-1]
        except ValueError:
            continue  # a statement the console accepted but that is not an address: no sim effect
    out["stub"] = {a: (closed, default_cost.get(a, cost)) for a, (closed, cost) in out["stub"].items()}
    return out if on else None


def as_ios(nos: str, lines: list[str]) -> list[str]:
    """NX-OS / IOS-XR / VRP running-config -> the flat IOS statements :func:`parse_ospf` / :func:`parse_bgp` read (N-63).

    NX-OS ``ip router ospf N area A``, XR ``router ospf N / area A / interface IF`` and nested ``neighbor X / remote-as Y``,
    VRP ``ospf N [router-id X] / area A / network ADDR WILDCARD`` and ``bgp ASN / peer X as-number Y``."""
    if nos not in ("nxos", "iosxr", "vrp"):
        return lines
    out: list[str] = []
    tail: list[str] = []
    top, area, nbr = "", "", ""
    for raw in lines:
        st = raw.strip()
        w = st.split()
        if not w or st[0] in "!#":
            continue
        if not raw.startswith(" "):
            top, area, nbr = st, "", ""
            if nos == "vrp" and w[0] == "ospf":
                pid = w[1] if len(w) > 1 and w[1].isdigit() else "1"
                top = f"router ospf {pid}"
                out += [top, *([f" router-id {w[w.index('router-id') + 1]}"] if "router-id" in w[:-1] else [])]
            elif nos == "vrp" and w[0] == "bgp" and len(w) == 2:
                top = f"router bgp {w[1]}"
                out.append(top)
            else:
                out.append(st)
            continue
        if top.startswith("router ospf") and w[0] == "area" and len(w) == 2:
            area = w[1]
        elif area and nos == "iosxr" and w[0] == "interface" and len(w) == 2:
            tail += [f"interface {w[1]}", f" ip ospf {(top.split()[2:] or ['1'])[0]} area {area}"]
        elif area and nos == "iosxr" and tail and w in (["passive"], ["passive", "enable"]):
            tail.append(" ip ospf passive")
        elif top.startswith("router ospf") and nos == "vrp" and w[0] == "silent-interface" and len(w) == 2:
            out.append(f" passive-interface {'default' if w[1] == 'all' else w[1]}")
        elif top.startswith("router ospf") and nos == "vrp" and w[:2] == ["undo", "silent-interface"] and len(w) == 3:
            out.append(f" no passive-interface {w[2]}")
        elif top.startswith("router ospf") and area and nos in ("iosxr", "vrp") and w[0] in ("stub", "default-cost", "range", "abr-summary"):
            out.append(f" area {area} {st.replace('abr-summary', 'range')}")
        elif area and nos == "vrp" and w[0] == "network" and len(w) == 3:
            out.append(f" network {w[1]} {w[2]} area {area}")
        elif top.startswith("interface ") and w[:3] == ["ip", "router", "ospf"] and w[4:5] == ["area"] and len(w) == 6:
            out.append(f" ip ospf {w[3]} area {w[5]}")
        elif top.startswith("router bgp") and nos == "vrp" and w[0] == "peer" and w[2:3] == ["as-number"] and len(w) == 4:
            out.append(f" neighbor {w[1]} remote-as {w[3]}")
        elif top.startswith("router bgp") and nos == "vrp" and w[0] == "network" and len(w) == 3:
            out.append(f" network {w[1]}/{w[2]}" if w[2].isdigit() else f" network {w[1]} mask {w[2]}")
        elif top.startswith("router bgp") and nos == "vrp" and w[0] == "peer" and w[2:] == ["advertise-community"]:
            out.append(f" neighbor {w[1]} send-community")
        elif top.startswith("router bgp") and nos == "vrp" and w[0] == "peer" and len(w) >= 3 and (what := {
                "next-hop-local": "next-hop-self", "reflect-client": "route-reflector-client", "ignore": "shutdown"}.get(w[2])):
            out.append(f" neighbor {w[1]} {what}")
        elif top.startswith("router bgp") and nos == "vrp" and w[0] == "peer" and w[2:3] == ["connect-interface"] and len(w) >= 4:
            out.append(f" neighbor {w[1]} update-source {w[3]}")
        elif top.startswith("router ospf") and nos == "vrp" and w[0] == "import-route" and len(w) >= 2:
            src = {"direct": "connected", "static": "static", "bgp": "bgp", "isis": "isis", "rip": "rip"}.get(w[1])
            if src and "route-policy" not in w:
                cost = f" metric {w[w.index('cost') + 1]}" if "cost" in w[:-1] else " metric 1"
                out.append(f" redistribute {src}{cost}" + (f" metric-type {w[w.index('type') + 1]}" if "type" in w[:-1] else ""))
        elif top.startswith("router ospf") and nos == "vrp" and w[:1] == ["default-route-advertise"]:
            out.append(" default-information originate" + (" always" if "always" in w else ""))
        elif top.startswith("interface ") and nos == "vrp" and w[0] == "ospf" and len(w) >= 3:
            if w[1] == "cost":
                out.append(f" ip ospf cost {w[2]}")
            elif w[1] == "timer" and w[2:3] in (["hello"], ["dead"]) and len(w) == 4:
                out.append(f" ip ospf {w[2]}-interval {w[3]}")
            elif w[1] == "authentication-mode" and w[2] in ("md5", "hmac-md5") and len(w) >= 5:
                out += [" ip ospf authentication message-digest", f" ip ospf message-digest-key {w[3]} md5 {w[-1]}"]
            elif w[1] == "authentication-mode" and w[2] == "simple" and len(w) >= 4:
                out += [" ip ospf authentication", f" ip ospf authentication-key {w[-1]}"]
        elif top.startswith("router bgp") and nbr and w[0] in ("send-community", "next-hop-self", "route-reflector-client", "update-source", "shutdown"):
            out.append(f" neighbor {nbr} {st}")
        elif top.startswith("router bgp") and w[0] == "neighbor" and len(w) == 2:
            nbr = w[1]
        elif top.startswith("router bgp") and nbr and w[0] == "remote-as" and len(w) == 2:
            out.append(f" neighbor {nbr} remote-as {w[1]}")
        else:
            out.append(" " + st)
    return out + tail


def live_junos(lines: list[str]) -> list[str]:
    """``set`` lines without those a ``deactivate`` line switches off."""
    off = [tuple(ln.split()[1:]) for ln in lines if ln.startswith("deactivate ")]
    return [ln for ln in lines if not any(tuple(ln.split()[1:len(p) + 1]) == p for p in off)] if off else lines


def parse_junos(lines: list[str]) -> dict | None:
    """Same shape as :func:`parse_ospf` from committed ``set protocols ospf area A interface IF [hello-interval|dead-interval N]``
    lines (``nets`` is empty, ``ifaces`` maps port -> area)."""
    out: dict = {"router_id": None, "nets": [], "ifaces": {}, "hello": None, "dead": None, "passive": set(), "iface": {}, "redistribute": {}, "stub": {}, "ranges": {}}
    on, export = False, set()
    for raw in lines:
        w = raw.split()
        try:
            if w[:3] == ["set", "routing-options", "router-id"]:
                out["router_id"] = w[3]
            elif w[:4] == ["set", "protocols", "ospf", "area"] and w[5:6] == ["stub"]:  # Junos gives no default without default-metric
                closed, cost = out["stub"].get(_area(w[4]), (False, None))
                out["stub"][_area(w[4])] = (closed or "no-summaries" in w, int(w[w.index("default-metric") + 1]) if "default-metric" in w[:-1] else cost)
            elif w[:4] == ["set", "protocols", "ospf", "area"] and w[5:6] == ["area-range"] and len(w) > 6:
                out["ranges"].setdefault(_area(w[4]), []).append(IPv4Network(w[6], strict=False))
            elif w[:4] == ["set", "protocols", "ospf", "export"]:
                export.update(x.strip("[]") for x in w[4:] if x.strip("[]"))
            elif w[:4] == ["set", "protocols", "ospf", "area"] and w[5:6] == ["interface"] and len(w) >= 7:
                on = True
                port = re.sub(r"\.0$", "", w[6])
                out["ifaces"][port] = _area(w[4])
                if w[7:8] == ["passive"]:
                    out["passive"].add(port)
                elif w[7:8] in (["hello-interval"], ["dead-interval"]) and len(w) == 9:
                    out["iface"].setdefault(port, {})[w[7][0]] = float(w[8])
                elif w[7:8] == ["metric"] and len(w) == 9:
                    out["iface"].setdefault(port, {})["cost"] = int(w[8])
                elif w[7:9] == ["authentication", "simple-password"] and len(w) >= 10:
                    out["iface"].setdefault(port, {}).update(type="text", key=w[-1].strip('"'))
                elif w[7:9] == ["authentication", "md5"] and w[10:11] == ["key"] and len(w) >= 12:
                    out["iface"].setdefault(port, {}).update(type="md5", md5=f"{w[9]}:{w[11].strip(chr(34))}")
        except (ValueError, IndexError):
            continue
    terms: dict[tuple, list[list[str]]] = {}
    for w in map(str.split, lines):
        if w[:3] == ["set", "policy-options", "policy-statement"] and len(w) > 5 and w[3] in export:
            key, rest = ((w[3], w[5]), w[6:]) if w[4] == "term" else ((w[3], ""), w[4:])
            terms.setdefault(key, []).append(rest)
    for rows in terms.values():  # a term that takes every route of a protocol; one that selects prefixes announces nothing
        if ["then", "accept"] in rows and all(r[:2] == ["from", "protocol"] or r[:1] == ["then"] for r in rows):
            metric = next((int(r[2]) for r in rows if r[:2] == ["then", "metric"] and r[2:3] and r[2].isdigit()), 0)
            kind = 1 if ["then", "external", "type", "1"] in rows else 2
            for word in [x.strip("[]") for r in rows if r[:1] == ["from"] for x in r[2:]]:
                for src in _REDIST.get({"direct": "connected"}.get(word, word), ()):
                    out["redistribute"][src] = {"metric": metric, "metric_type": kind}
    return out if on else None


_LAG_MODE = {"active": "lacp", "desirable": "lacp", "passive": "passive", "auto": "passive", "on": "static"}


_LAG_NAME = {"eos": "Port-Channel", "nxos": "port-channel"}


def parse_lags(lines: list[str], nos: str = "ios") -> dict[str, tuple[str, list[str]]]:
    """``{"Port-channel1": ("lacp", ["Gi1/0/5", ...])}`` from ``channel-group N mode M`` under ``interface`` blocks (IOS, EOS,
    NX-OS), IOS-XR ``bundle id N mode M``, VRP ``eth-trunk N`` + the trunk's own ``mode``, Junos ``ether-options 802.3ad aeN`` + ``aggregated-ether-options lacp``."""
    out: dict[str, tuple[str, list[str]]] = {}
    port, modes = None, {}
    for raw in lines:
        w = raw.split()
        if nos == "junos":
            if w[:2] == ["set", "interfaces"] and len(w) == 6 and w[3].endswith("ether-options") and w[4] == "802.3ad":
                out.setdefault(w[5], ("static", []))[1].append(w[2])
            elif w[:2] == ["set", "interfaces"] and w[3:5] == ["aggregated-ether-options", "lacp"] and w[5:6] in (["active"], ["passive"]):
                modes[w[2]] = _LAG_MODE[w[5]]
        elif not raw.startswith(" "):
            port = w[1] if w[:1] == ["interface"] and len(w) > 1 else None
        elif port and nos == "iosxr" and w[:2] == ["bundle", "id"] and w[3:4] == ["mode"] and w[4:] in (["on"], ["active"], ["passive"]):
            out.setdefault(f"Bundle-Ether{w[2]}", (_LAG_MODE[w[4]], []))[1].append(port)
        elif port and nos == "vrp":
            if w[:1] == ["eth-trunk"] and len(w) == 2:
                out.setdefault(f"Eth-Trunk{w[1]}", ("static", []))[1].append(port)
            elif w[:1] == ["mode"] and w[1:2] in (["lacp"], ["lacp-static"]):
                modes[port] = "lacp"
        elif port and nos == "nxos" and w[:1] == ["channel-group"] and len(w) in (2, 3) and w[2:] in ([], ["force"]):
            out.setdefault(f"port-channel{w[1]}", ("static", []))[1].append(port)  # NX-OS: no mode means `on`
        elif port and w[:1] == ["channel-group"] and len(w) >= 4 and w[2] == "mode" and w[3] in _LAG_MODE:
            out.setdefault(f"{_LAG_NAME.get(nos, 'Port-channel')}{w[1]}", (_LAG_MODE[w[3]], []))[1].append(port)
    return {n: (modes.get(n, mode), members) for n, (mode, members) in out.items()}


def _replay_block(s: CliSession, name: str) -> None:
    """A port-channel built after its own ``interface`` block was typed: run that block's lines on the new port."""
    rc = s.runcfg
    at = next((n for n, ln in enumerate(rc.lines) if ln == f"interface {name}"), None)
    if at is None:
        return
    block = []
    for ln in rc.lines[at + 1:]:
        if not ln.startswith(" "):
            break
        block.append(ln.strip())
    saved, lines = (list(s.stack), s.mode, s.current_iface, getattr(s, "if_range", None)), list(rc.lines)
    s.stack.clear()
    s.mode, s.current_iface = "system" if s.device.nos == "vrp" else "config", None
    for ln in (f"interface {name}", *block):
        s.dialect.run(s, ln)
    rc.lines[:] = lines  # only the simulation changes, never the text
    s.stack[:], s.mode, s.current_iface = saved[:3]
    if hasattr(s, "if_range"):
        s.if_range = saved[3]


def _sync_lags(s: CliSession) -> None:
    from engine.netstack.lag import LagInterface

    dev, want = s.device, parse_lags(s.runcfg.lines, s.device.nos)
    have = {n: i for n, i in dev.interfaces.items() if isinstance(i, LagInterface)}
    for name, lag in have.items():
        if name not in want or (lag.mode, [m.name for m in lag.members]) != (want[name][0], [m for m in want[name][1] if m in dev.interfaces]):
            lag.dissolve()
    for name, (mode, members) in want.items():
        members = [m for m in members if m in dev.interfaces]
        if members and name not in dev.interfaces:
            lag = dev.create_lag(name, members, mode=mode)
            if s.net._started:
                lag.start(s.net)
            if dev.nos == "junos":
                from engine.netstack.cli import junos

                junos.sim_port(s, name)
            elif dev.nos == "iosxr":  # a staged console: the committed block is read, not replayed
                from engine.netstack.cli import ciscofam

                got = ciscofam.facts(s.runcfg.lines)[0].get(name, {})
                lag.ips, lag.enabled = list(got.get("ips", ())), not got.get("shut")
            else:
                if dev.nos == "ios" and f"interface {name}" not in s.runcfg.lines:  # IOS creates the port-channel with its first member's settings
                    at = next((i for i, ln in enumerate(s.runcfg.lines) if ln == f"interface {members[0]}"), None)
                    block = []
                    for ln in s.runcfg.lines[at + 1:] if at is not None else ():
                        if not ln.startswith(" "):
                            break
                        if ln.split()[:1] == ["switchport"] or ln.strip() == "no switchport":
                            block.append(ln)
                    s.runcfg.lines[at if at is not None else len(s.runcfg.lines):at if at is not None else len(s.runcfg.lines)] = [f"interface {name}", *block, "!"]
                _replay_block(s, name)


def subif_name(s: CliSession, tok: str, canon) -> str | None:
    """``g0/0.10`` -> ``GigabitEthernet0/0.10`` when the router has the parent port; ``canon`` = the dialect's port-name reader."""
    head, _, unit = tok.rpartition(".")
    if not head or not unit.isdigit() or not isinstance(s.device, Router):
        return None
    port = s.device.interfaces.get(canon(s, head) or "")
    return f"{port.name}.{unit}" if port is not None and not port.virtual and not port.broadcast else None


_VID = re.compile(r"(?i)(?:encapsulation[ -]dot1q(?: vlan)?|dot1q termination vid|vlan-type dot1q) (\d+)( native)?\b")


def _sync_subifs(s: CliSession) -> None:
    """``interface X.N`` blocks and their ``encapsulation dot1q V`` are the router's 802.1Q sub-interfaces (router on a stick)."""
    from engine.netstack.iface import SubInterface

    dev, want, name = s.device, {}, None
    if not isinstance(dev, Router):
        return
    ips: dict[str, list] = {}
    ips6: dict[str, list] = {}
    down = set()
    for raw in s.runcfg.lines:
        if not raw.startswith(" "):
            w = raw.split()
            name = w[1] if len(w) == 2 and w[0] == "interface" and re.search(r"\.\d+$", w[1]) else None
            if name:  # FRR names the kernel's own VLAN port: eth0.10 is VLAN 10
                want[name] = (int(name.rpartition(".")[2]) if dev.nos == "frr" else None, False)
        elif name and (m := _VID.match(raw.strip())):
            want[name] = (int(m[1]), bool(m[2]))
        elif name and (w := raw.split())[:2] in (["ip", "address"], ["ipv4", "address"]) and len(w) > 2:
            try:
                ips.setdefault(name, []).append(IPv4Interface(w[2] if "/" in w[2] else f"{w[2]}/{w[3]}"))
            except (ValueError, IndexError):
                continue
        elif name and w[:2] in (["ipv6", "address"],) and len(w) > 2 and "/" in w[2]:
            ips6.setdefault(name, []).append(parse_ip_interface6(w[2]))
        elif name and w == ["shutdown"]:
            down.add(name)
    have = {n for n, i in dev.interfaces.items() if isinstance(i, SubInterface)}
    for n in have - want.keys():
        dev.interfaces.pop(n).release()
    state = lambda: [(i.vlan, i.native, i.enabled, i.ips, i.ips6) for i in dev.interfaces.values() if isinstance(i, SubInterface)]
    before = state()
    for n, (vlan, native) in want.items():
        sub = s.net.add_subif(dev, n, n.rpartition(".")[0], vlan, native)
        if sub is not None:
            sub.ips, sub.ips6, sub.enabled = ips.get(n, []), ips6.get(n, []), n not in down
    if before != state():
        dev.sync_connected_routes()


_LOOP = re.compile(r"(?i)lo(?:opback)?\d*")


def _sync_loopbacks(s: CliSession, was: str) -> None:
    """Loopback config becomes a sim port (N04/E02), in both block and Junos set syntax."""
    want: dict[str, list[IPv4Interface]] = {}
    want6: dict[str, list] = {}
    if s.device.nos == "junos":
        for raw in s.runcfg.lines:
            w = raw.split()
            if w[:2] != ["set", "interfaces"] or len(w) < 9:
                continue
            name = w[2].split(".", 1)[0]
            if not _LOOP.fullmatch(name) or w[3:4] != ["unit"]:
                continue
            try:
                pos = w.index("address")
                if "inet6" in w[4:pos]:  # `family inet6 address` on lo0 (N-77)
                    want6.setdefault(name, []).append(parse_ip_interface6(w[pos + 1]))
                    want.setdefault(name, [])
                else:
                    want.setdefault(name, []).append(IPv4Interface(w[pos + 1]))
            except (ValueError, IndexError):
                continue
    else:
        name = None
        for raw in s.runcfg.lines:
            w = raw.split()
            if not raw.startswith(" "):
                name = w[1] if w[:1] == ["interface"] and len(w) == 2 and _LOOP.fullmatch(w[1]) else None
                if name:
                    want.setdefault(name, [])
            elif name and w[:2] in (["ip", "address"], ["ipv4", "address"]) and len(w) >= 3:  # XR says ipv4
                try:
                    want[name].append(IPv4Interface(w[2] if "/" in w[2] else f"{w[2]}/{w[3]}"))
                except (ValueError, IndexError):
                    continue
    dev = s.device
    for name in re.findall(r"(?mi)^interface (lo\S*)[ \r]*$", was):  # `no interface LoopbackN` takes the port away
        if name not in want and (ifc := dev.interfaces.get(name)) is not None and ifc.virtual:
            if name.lower() == "lo":  # the kernel's own loopback stays, without the address
                ifc.ips = []
            else:
                del dev.interfaces[name]
            if isinstance(dev, Router):
                dev.sync_connected_routes()
    for name, ips in want.items():
        ifc = dev.interfaces.get(name) or s.net.add_iface(dev, name)
        ifc.virtual = True
        if ifc.attachment is None and (ifc.ips != ips or ifc.ips6 != want6.get(name, ifc.ips6)):
            ifc.ips, ifc.ips6 = ips, want6.get(name, ifc.ips6)
            if isinstance(dev, Router):
                dev.sync_connected_routes()


_TUN = re.compile(r"(?i)tunnel\d+")


def _ip_of(dev, word: str) -> IPv4Address | None:
    """``tunnel source`` names a port (its first address) or an address."""
    ifc = dev.interfaces.get(word)
    if ifc is not None:
        return ifc.ips[0].ip if ifc.ips else None
    try:
        return IPv4Address(word)
    except ValueError:
        return None


def _sync_gre(s: CliSession) -> None:
    """IOS/EOS ``interface TunnelN`` + ``tunnel source``/``tunnel destination`` (``tunnel mode gre ip``, the default)
    becomes a GRE port: what routes out of it is carried in GRE toward the destination (RFC 2784). Static routes only:
    no IGP hellos ride the tunnel."""
    dev = s.device
    if not isinstance(dev, Router):
        return
    cfg: dict[str, dict] = {}
    name = None
    for raw in s.runcfg.lines:
        w = raw.split()
        if not raw.startswith(" "):
            name = w[1] if w[:1] == ["interface"] and len(w) == 2 and _TUN.fullmatch(w[1]) else None
            if name:
                cfg[name] = {"ips": [], "mode": ["gre", "ip"]}
        elif name:
            c = cfg[name]
            if w[:2] == ["ip", "address"] and len(w) >= 3:
                try:
                    c["ips"].append(IPv4Interface(w[2] if "/" in w[2] else f"{w[2]}/{w[3]}"))
                except (ValueError, IndexError):
                    continue
            elif w[:2] in (["tunnel", "source"], ["tunnel", "destination"]) and len(w) == 3:
                c[w[1]] = w[2]
            elif w[:2] == ["tunnel", "mode"]:
                c["mode"] = w[2:]
            elif w == ["shutdown"]:
                c["down"] = True
    gre: dict[str, tuple[IPv4Address, IPv4Address]] = {}
    changed = False
    for name, c in cfg.items():
        ifc = dev.interfaces.get(name) or s.net.add_iface(dev, name)
        ifc.virtual = True
        if ifc.attachment is None and ifc.ips != c["ips"]:
            ifc.ips, changed = c["ips"], True
        src, dst = _ip_of(dev, c.get("source", "")), _ip_of(dev, c.get("destination", ""))
        if src and dst and not c.get("down") and c["mode"] == ["gre", "ip"]:
            gre[name] = (src, dst)
    if changed or gre != dev.gre:
        dev.gre = gre
        dev.sync_connected_routes()


def _svi_want(lines: list[str]) -> tuple[dict[str, tuple[list[IPv4Interface], bool]], set[str]]:
    """The SVIs a config declares (``VlanN`` / ``VlanifN`` blocks, Junos ``set interfaces irb unit N``) and its routed ports."""
    from engine.netstack.l3switch import svi_vlan

    want: dict[str, tuple[list[IPv4Interface], bool]] = {}
    routed: set[str] = set()
    name = port = None
    for raw in lines:
        w = raw.split()
        if w[:4] == ["set", "interfaces", "irb", "unit"] and len(w) > 4 and w[4].isdigit():
            ips, up = want.get(f"irb.{w[4]}", ([], True))
            if w[5:8] == ["family", "inet", "address"] and len(w) > 8:
                try:
                    ips = [*ips, IPv4Interface(w[8])]
                except ValueError:
                    continue
            want[f"irb.{w[4]}"] = (ips, up and w[5:] != ["disable"])
        elif not raw.startswith(" "):
            name = w[1] if w[:1] == ["interface"] and len(w) == 2 and svi_vlan(w[1]) else None
            port = w[1] if w[:1] == ["interface"] and len(w) == 2 else None
            if name:
                want[name] = ([], True)
        elif port and w in (["no", "switchport"], ["undo", "portswitch"]):
            routed.add(port)
        elif name and w[:2] == ["ip", "address"] and len(w) >= 3:
            try:
                want[name][0].append(IPv4Interface(w[2] if "/" in w[2] else f"{w[2]}/{w[3]}"))
            except (ValueError, IndexError):
                continue
        elif name and w == ["shutdown"]:
            want[name] = (want[name][0], False)
    return want, routed


def _irb_vlan(lines: list[str], irb: str) -> int:
    """The VLAN id of the Junos VLAN whose ``l3-interface`` is this irb unit; 0 (the unit stays down) when none names it."""
    vlans = [w for w in map(str.split, lines) if w[:2] == ["set", "vlans"] and len(w) == 5]
    names = {w[2] for w in vlans if w[3:] == ["l3-interface", irb]}
    return next((int(w[4]) for w in vlans if w[3] == "vlan-id" and w[2] in names and w[4].isdigit()), 0)


def _sync_svis(s: CliSession, was: str) -> None:
    """The SVIs of the running config on a multilayer switch; one that left the config leaves the switch."""
    from engine.netstack.l3switch import L3Switch, SviInterface, svi_vlan

    dev = s.device
    if not isinstance(dev, L3Switch):
        return
    want, routed = _svi_want(s.runcfg.lines)
    for name in _svi_want(was.splitlines())[0].keys() - want.keys():
        if isinstance(dev.interfaces.get(name), SviInterface):
            del dev.interfaces[name]
    for name, (ips, enabled) in want.items():
        svi = dev.ensure_svi(s.net, svi_vlan(name), name)
        svi.ips, svi.enabled = ips, enabled
        if dev.nos == "junos":
            svi.vlan_id = _irb_vlan(s.runcfg.lines, name)
    if dev.nos != "junos":
        dev.routed_ports = {n for n in routed if n in dev.interfaces}  # a routed port stops bridging (N-02)
    if dev.nos in ("ios", "eos"):
        dev.ip_forwarding = any(ln.strip() == "ip routing" for ln in s.runcfg.lines)  # `no ip routing` stops inter-VLAN routing (N-67)
    dev.sync_connected_routes()


def _access_uses(lines: list[str], vlan: int) -> int:
    return sum(ln.split() == ["switchport", "access", "vlan", str(vlan)] for ln in lines)


def drop_vlan(s: CliSession, vlan: int) -> None:
    """``no vlan N``: the VLAN is gone. Its ports carry nothing and its SVI goes down until the VLAN is made again, by ``vlan N`` or
    by a new ``switchport access vlan N``. VLANs that never had a block of their own (labs built in the UI) are left alone."""
    gone = s.device.__dict__.setdefault("removed_vlans", {})
    gone[vlan] = _access_uses(s.runcfg.lines, vlan)
    sync(s)


def _sync_vlan_state(s: CliSession) -> None:
    """``vlan N`` / ``shutdown`` (or ``state suspend``): the VLAN stops forwarding on this switch and its SVI goes down (N-67)."""
    from engine.netstack.switching import Switch

    if not isinstance(s.device, Switch):
        return
    down, vlans = set(), []
    for raw in s.runcfg.lines:
        w = raw.split()
        if not raw.startswith(" "):
            vlans = [int(v) for v in w[1].split(",") if v.isdigit()] if w[:1] == ["vlan"] and len(w) == 2 else []
        elif vlans and (w == ["shutdown"] or w == ["state", "suspend"]):
            down.update(vlans)
    made = {int(v) for ln in s.runcfg.lines if ln.startswith("vlan ") and len(ln.split()) == 2 for v in ln.split()[1].split(",") if v.isdigit()}
    gone = s.device.__dict__.get("removed_vlans")
    if gone is None:  # a rebuilt lab: what was down without a `shutdown` in the text had been removed
        gone = s.device.removed_vlans = {v: _access_uses(s.runcfg.lines, v) for v in s.device.suspended_vlans - made}
    for v in [v for v, uses in gone.items() if v in made or _access_uses(s.runcfg.lines, v) > uses]:
        del gone[v]
    s.device.suspended_vlans = down | set(gone)


def _sync_nat_dhcp_ios(s: CliSession) -> None:
    """IOS `ip nat inside/outside` + `ip nat inside source ... interface X overload` -> PAT on X, `... pool P [overload]` and
    `... static IN OUT` -> addresses of the `ip nat outside` port; `ip dhcp pool` -> DHCP pools.
    Only sources the ACL permits are translated."""
    from engine.netstack.routing import DhcpPool

    dev = s.device
    if not isinstance(dev, Router):
        return
    out, inside, port, excluded = None, [], None, []
    static: list[tuple[str, str, int, str, int]] = []  # (outside port, proto, outside port no., inside ip, inside port no.)
    pools: dict[str, dict] = {}
    pool = None
    named: set[str] = set()  # interfaces an overload statement names
    outer, outers, nat_pools, use, fixed = None, [], {}, None, {}  # first and all `ip nat outside` ports, `ip nat pool`s, (pool, overload), 1:1 mappings
    for raw in s.runcfg.lines:
        w = raw.split()
        if not raw.startswith(" "):
            port = w[1] if w[:1] == ["interface"] and len(w) == 2 else None
            pool = pools.setdefault(w[3], {}) if w[:3] == ["ip", "dhcp", "pool"] and len(w) == 4 else None
            if w[:4] == ["ip", "nat", "inside", "source"] and "interface" in w[4:] and w[-1] == "overload":
                out = w[w.index("interface", 4) + 1]
                named.add(out)
            elif w[:5] == ["ip", "nat", "inside", "source", "list"] and w[6:7] == ["pool"] and len(w) in (8, 9):
                use = (w[7], w[-1] == "overload")
            elif w[:3] == ["ip", "nat", "pool"] and len(w) >= 6:
                nat_pools[w[3]] = w[4:6]
            elif w[:5] == ["ip", "nat", "inside", "source", "static"] and (len(w) == 7 or w[7:8] == ["vrf"]):
                fixed[w[5]] = w[6]
            elif w[:5] == ["ip", "nat", "inside", "source", "static"] and w[5:6] in (["tcp"], ["udp"]):
                if (pf := _static_pat(dev, w[5:])) is not None:
                    static.append(pf)
            elif w[:3] == ["ip", "dhcp", "excluded-address"] and len(w) in (4, 5):
                excluded.append((w[3], w[-1]))
        elif port and w[:3] == ["ip", "nat", "inside"] and len(w) == 3:
            inside.append(port)
        elif port and w == ["ip", "nat", "outside"]:
            outer = outer or port
            outers.append(port)
        elif pool is not None and w:
            pool[w[0]] = w[1:]
    sources = acl_sources(s.runcfg.lines, _nat_acl(s.runcfg.lines))
    if out is None and static:  # only published ports, no overload: nothing else is translated
        out, sources = static[0][0], []
    span = None
    try:
        if out is None and use is not None and use[0] in nat_pools:
            lo, hi = map(IPv4Address, nat_pools[use[0]])
            out, span = outer, (lo, hi) if lo <= hi else None
        one = {IPv4Address(i): IPv4Address(o) for i, o in fixed.items()}
    except ValueError:
        one = {}
    if out is None and one:
        out, sources = outer, []
    _apply_nat(dev, inside, out, sources, [pf[1:] for pf in static if pf[0] == out])
    if dev.nat_outside:
        dev.nat_outside_also = {p for p in outers if p in dev.interfaces and p != dev.nat_outside and p not in inside}
        dev.nat_own_ip = dev.nat_outside_also & named
        dev.set_nat_globals(span, use is None or span is None or use[1], one)
    dev.dhcp_pools = [p for p in dev.dhcp_pools if not p.from_cli]
    for cfg in pools.values():
        try:
            net = IPv4Network((cfg["network"][0], cfg["network"][1]), strict=False)
            gw = IPv4Address(cfg["default-router"][0]) if cfg.get("default-router") else net.network_address + 1
            dns = IPv4Address(cfg["dns-server"][0]) if cfg.get("dns-server") else None
        except (KeyError, IndexError, ValueError):
            continue
        base = int(net.network_address)
        p = DhcpPool(network=net, gateway=gw, dns=dns, from_cli=True, range_start=1, range_end=net.num_addresses - 2)  # IOS: the whole subnet
        p.excluded = tuple((int(IPv4Address(lo)) - base, int(IPv4Address(hi)) - base) for lo, hi in excluded
                           if IPv4Address(lo) in net and IPv4Address(hi) in net)
        dev.add_dhcp_pool(p)


def _static_pat(dev: Router, w: list[str]) -> tuple[str, str, int, str, int] | None:
    """``tcp IN PORT interface X PORT`` or ``tcp IN PORT OUT-IP PORT``; None for a form the sim cannot map (another
    outside address, a service name)."""
    try:
        if w[3] == "interface":
            iface, oport = w[4], int(w[5])
        else:
            iface = next((n for n, i in dev.interfaces.items() if any(str(a.ip) == w[3] for a in i.ips)), None)
            oport = int(w[4])
        return (iface, w[0], oport, str(IPv4Address(w[1])), int(w[2])) if iface else None
    except (IndexError, ValueError):
        return None


def _apply_nat(dev: Router, inside: list[str], out: str | None, sources: list[IPv4Network] | None,
               forwards: list[tuple[str, int, str, int]] | None = None) -> None:
    """PAT on ``out`` for traffic from the ``inside`` ports whose source is in ``sources`` (None: every source)."""
    if out in dev.interfaces:
        dev.enable_nat([n for n in inside if n != out and n in dev.interfaces], out, forwards, from_cli=True)
        dev.nat_sources = sources
    else:
        dev.disable_nat()


def _nat_acl(lines: list[str]) -> str | None:
    """The ACL of ``ip nat inside source list ACL interface X overload`` (IOS, NX-OS)."""
    w = next((ln.split() for ln in lines if ln.startswith("ip nat inside source list ")), [])
    return w[5] if len(w) > 5 else None


def acl_sources(lines: list[str], name: str | None) -> list[IPv4Network] | None:
    """Source prefixes an IPv4 ACL permits: IOS/NX-OS/EOS numbered or named ACLs, Huawei ``acl number N`` rules.
    None for a missing name or an ACL that permits every source. First match wins: a denied source is cut out of the later
    permits. shortcut: a deny for one destination only (NAT exemption) is skipped, the sim selects on the source alone."""
    if name is None:
        return None
    out: list[IPv4Network] = []
    denied: list[IPv4Network] = []
    block = False
    for raw in lines:
        w = raw.split()
        if not raw.startswith(" "):
            block = w[-1:] == [name] and w[:2] in (["ip", "access-list"], ["acl", "number"]) or w[:3] == ["acl", "number", name]
            body = w[2:] if w[:2] == ["access-list", name] else None
        else:
            body = w if block else None
        if body and body[0].isdigit():
            body = body[1:]
        if body and body[:1] == ["rule"]:
            body = body[2:] if len(body) > 1 and body[1].isdigit() else body[1:]
        if not body or body[0] not in ("permit", "deny"):
            continue
        rest = [t for t in body[1:] if t not in ("ip", "source")]
        try:
            if not rest or rest[0] == "any":
                net, used = IPv4Network("0.0.0.0/0"), 1
            elif rest[0] == "host":
                net, used = IPv4Network(f"{rest[1]}/32"), 2
            elif "/" in rest[0]:
                net, used = IPv4Network(rest[0], strict=False), 1
            elif len(rest) > 1 and rest[1].count(".") == 3:  # wildcard mask
                net, used = IPv4Network(f"{rest[0]}/{IPv4Address(int(IPv4Address(rest[1])) ^ 0xFFFFFFFF)}", strict=False), 2
            else:
                net, used = IPv4Network(f"{rest[0]}/32"), 1
        except (ValueError, IndexError):
            continue
        if body[0] == "deny":
            if rest[used:used + 1] in ([], ["any"], ["log"]):
                denied.append(net)
            continue
        if net.prefixlen == 0 and not denied:
            return None
        out += _minus(net, denied)
    return out


def _minus(net: IPv4Network, holes: list[IPv4Network]) -> list[IPv4Network]:
    """``net`` without the addresses in ``holes``."""
    left = [net]
    for h in holes:
        left = [p for n in left if not n.subnet_of(h) for p in (n.address_exclude(h) if h.subnet_of(n) else [n])]
    return left


def _sync_nat(s: CliSession) -> None:
    """Source NAT of NX-OS (IOS shape), EOS (``ip nat source dynamic access-list ACL overload`` on the outside port), Huawei
    (``nat outbound ACL`` on the outside port) and Junos SRX (``security nat source rule-set`` from/to zones,
    ``then source-nat interface``). Every other routed port is inside, except on NX-OS where ``ip nat inside`` says it."""
    dev, lines = s.device, s.runcfg.lines
    if not isinstance(dev, Router):
        return
    out = acl = None
    inside: list[str] = []
    if dev.nos == "junos":
        zones: dict[str, list[str]] = {}
        frm, to, src, on = {}, {}, {}, set()
        for w in map(str.split, lines):
            if w[:5] == ["set", "security", "zones", "security-zone", w[4] if len(w) > 4 else ""] and w[5:6] == ["interfaces"] and len(w) > 6:
                zones.setdefault(w[4], []).append(w[6].removesuffix(".0"))
            elif w[:4] == ["set", "security", "nat", "source"] and w[4:5] == ["rule-set"] and len(w) > 8:
                rs = w[5]
                if w[6:8] == ["from", "zone"]:
                    frm[rs] = w[8]
                elif w[6:8] == ["to", "zone"]:
                    to[rs] = w[8]
                elif w[6] == "rule" and w[8:10] == ["match", "source-address"] and len(w) > 10:
                    src.setdefault(rs, []).append(w[10])
                elif w[6] == "rule" and w[8:] == ["then", "source-nat", "interface"]:
                    on.add(rs)
        rs = next((r for r in sorted(on) if r in to), None)
        if rs is not None:
            out = next((p for p in zones.get(to[rs], []) if p in dev.interfaces), None)
            inside = zones.get(frm.get(rs, ""), [])
            nets = []
            for p in src.get(rs, []):
                try:
                    nets.append(IPv4Network(p, strict=False))
                except ValueError:
                    continue
            _apply_nat(dev, inside, out, nets or None)
        else:
            _apply_nat(dev, [], None, None)
        return
    port = None
    for raw in lines:
        w = raw.split()
        if not raw.startswith(" "):
            port = w[1] if w[:1] == ["interface"] and len(w) == 2 else None
        elif port and w == ["ip", "nat", "inside"]:
            inside.append(port)
        elif port and w[:5] == ["ip", "nat", "source", "dynamic", "access-list"] and len(w) > 5 and w[-1] == "overload":
            out, acl = port, w[5]
        elif port and w[:2] == ["nat", "outbound"] and len(w) > 2:
            out, acl = port, w[2]
    if dev.nos == "nxos":
        w = next((ln.split() for ln in lines if ln.startswith("ip nat inside source list ") and " interface " in ln), [])
        out = w[w.index("interface") + 1] if "interface" in w[:-1] else None
        acl = _nat_acl(lines)
    else:
        inside = [n for n, i in dev.interfaces.items() if i.ips and n != out]
    _apply_nat(dev, inside, out, acl_sources(lines, acl) if acl else None)


def _classful(addr: str) -> IPv4Network:
    first = int(addr.split(".")[0])
    return IPv4Network(f"{addr}/{8 if first < 128 else 16 if first < 192 else 24}", strict=False)


def parse_bgp(lines: list[str]) -> dict | None:
    """``{"asn", "router_id", "neighbors": {ip: asn}, "networks": [IPv4Network], "connected": bool, "opts": {ip: {flag}},
    "cluster_id"}`` from ``router bgp``."""
    out: dict = {"asn": None, "router_id": None, "neighbors": {}, "networks": [], "connected": False, "opts": {}, "source": {}, "cluster_id": None}
    ctx = ""
    for raw in lines:
        st = raw.strip()
        if not st or st.startswith("!"):
            continue
        w = st.split()
        if not raw.startswith(" "):
            ctx = st
            if w[:2] == ["router", "bgp"] and len(w) == 3 and w[2].isdigit():
                out["asn"] = int(w[2])
            continue
        if not ctx.startswith("router bgp "):
            continue
        try:
            if w[:2] == ["bgp", "router-id"] or w[:1] == ["router-id"]:  # EOS: `router-id` inside `router bgp`
                out["router_id"] = str(IPv4Address(w[-1]))
            elif w[0] == "neighbor" and w[2:3] == ["remote-as"] and len(w) == 4:
                ras = out["asn"] if w[3] == "internal" else int(w[3])
                out["neighbors"][IPv4Address(w[1])] = ras
            elif w[0] == "neighbor" and len(w) >= 3 and w[2] in ("route-reflector-client", "next-hop-self", "shutdown"):
                flag = "shutdown" if w[2] == "shutdown" else "rr_client" if w[2][0] == "r" else "next_hop_self_all" if w[3:4] == ["all"] else "next_hop_self"
                out["opts"].setdefault(IPv4Address(w[1]), set()).add(flag)
            elif w[0] == "neighbor" and w[2:3] == ["update-source"] and len(w) >= 4:
                out["source"][IPv4Address(w[1])] = "".join(w[3:])
            elif w[0] == "neighbor" and w[2:3] == ["send-community"] and (not w[3:] or {"standard", "both"} & set(w[3:])):
                out["opts"].setdefault(IPv4Address(w[1]), set()).add("community")
            elif w[:2] == ["bgp", "cluster-id"] and len(w) == 3:
                out["cluster_id"] = str(IPv4Address(int(w[2]) if w[2].isdigit() else w[2]))
            elif w[0] == "network" and len(w) >= 2:
                out["networks"].append(IPv4Network(w[1]) if "/" in w[1] else
                                       IPv4Network(f"{w[1]}/{w[3]}") if w[2:3] == ["mask"] else _classful(w[1]))
            elif w[:2] == ["redistribute", "connected"]:
                out["connected"] = True
        except (ValueError, IndexError):
            continue
    return out if out["asn"] else None


def parse_junos_bgp(lines: list[str]) -> dict | None:
    """Same shape as :func:`parse_bgp` from ``set routing-options autonomous-system`` + ``set protocols bgp group G ...`` lines.
    ``set protocols bgp group G cluster X`` makes every neighbor of G a route-reflector client with CLUSTER_ID X.
    ``export`` lists the group export policies' terms (see :func:`junos_export`); networks stay empty here."""
    out: dict = {"asn": None, "router_id": None, "neighbors": {}, "networks": [], "connected": False, "opts": {}, "cluster_id": None}
    groups: dict[str, dict] = {}
    policies: dict[str, dict[str, dict]] = {}  # name -> term -> {"proto", "filters", "then"}
    discard: list[IPv4Network] = []
    plists: dict[str, list[IPv4Network]] = {}
    tags: dict[str, list[str]] = {}
    for w in map(str.split, lines):
        if w[:3] == ["set", "policy-options", "prefix-list"] and len(w) == 5 and "/" in w[4] and ":" not in w[4]:
            plists.setdefault(w[3], []).append(IPv4Network(w[4], strict=False))
        elif w[:3] == ["set", "policy-options", "community"] and w[4:5] == ["members"]:
            tags.setdefault(w[3], []).extend(x.strip("[]") for x in w[5:] if re.fullmatch(r"\d+:\d+", x.strip("[]")))
    for raw in lines:
        w = raw.split()
        try:
            if w[:3] == ["set", "policy-options", "policy-statement"] and len(w) >= 6:
                term, rest = (w[5], w[6:]) if w[4] == "term" else ("", w[4:])
                t = policies.setdefault(w[3], {}).setdefault(
                    term, {"proto": set(), "filters": [], "then": None, "set": {}, "never": False, "default": None})
                if rest[:2] == ["from", "protocol"] and len(rest) >= 3:
                    t["proto"].update(x.strip("[]") for x in rest[2:] if x.strip("[]"))
                elif rest[:2] == ["from", "route-filter"] and len(rest) >= 4:
                    t["filters"].append((IPv4Network(rest[2], strict=False), rest[3], rest[4:]))
                elif rest[:2] == ["from", "prefix-list"] and len(rest) == 3:
                    t["filters"] += [(n, "exact", []) for n in plists.get(rest[2], [])]
                    t["never"] |= rest[2] not in plists
                elif rest[:2] == ["from", "community"] and tags.get(rest[2]):
                    t["match_community"] = (*t.get("match_community", ()), *tags[rest[2]])
                elif rest[:1] == ["from"]:
                    t["never"] = True  # a condition the simulation lacks matches nothing, never everything
                elif rest[:1] == ["then"] and rest[1:2] in (["accept"], ["reject"]):
                    t["then"] = rest[1]
                elif rest[:2] == ["then", "default-action"] and rest[2:3] in (["accept"], ["reject"]):
                    t["default"] = rest[2]
                elif rest[:2] == ["then", "local-preference"] and len(rest) == 3:
                    t["set"]["set_local_pref"] = int(rest[2])
                elif rest[:2] == ["then", "metric"] and len(rest) == 3:
                    t["set"]["set_med"] = int(rest[2])
                elif rest[:2] == ["then", "community"] and rest[2] in ("add", "set") and tags.get(rest[3]):
                    t["set"] |= {"set_community": (*t["set"].get("set_community", ()), *tags[rest[3]]), "community_additive": rest[2] == "add"}
                elif rest[:2] == ["then", "as-path-prepend"] and len(rest) >= 3:
                    t["set"]["set_as_path_prepend"] = tuple(int(x.strip('"')) for x in rest[2:])
            elif w[:4] == ["set", "routing-options", "static", "route"] and w[5:6] in (["discard"], ["reject"]):
                discard.append(IPv4Network(w[4], strict=False))
            elif w[:3] == ["set", "routing-options", "autonomous-system"]:
                out["asn"] = int(w[3])
            elif w[:3] == ["set", "routing-options", "router-id"]:
                out["router_id"] = str(IPv4Address(w[3]))
            elif w[:4] == ["set", "protocols", "bgp", "group"] and len(w) >= 6:
                g = groups.setdefault(w[4], {"type": None, "peer-as": None, "nbrs": {}, "cluster": None, "export": [], "import": [], "own": {}})
                if w[5] in ("export", "import"):
                    g[w[5]] += [x.strip("[]") for x in w[6:] if x.strip("[]")]
                elif w[5] == "cluster":
                    g["cluster"] = str(IPv4Address(w[6]))
                elif w[5] == "type":
                    g["type"] = w[6]
                elif w[5] == "peer-as":
                    g["peer-as"] = int(w[6])
                elif w[5] == "neighbor" and len(w) >= 7:
                    g["nbrs"].setdefault(IPv4Address(w[6]), None)
                    if w[7:8] in (["import"], ["export"]):  # replaces the group's policy for this neighbor
                        g["own"].setdefault((w[6], w[7]), []).extend(x.strip("[]") for x in w[8:] if x.strip("[]"))
                    if w[7:8] == ["peer-as"]:
                        g["nbrs"][IPv4Address(w[6])] = int(w[8])
        except (ValueError, IndexError):
            continue
    for g in groups.values():
        for ip, ras in g["nbrs"].items():
            ras = ras or g["peer-as"] or (out["asn"] if g["type"] == "internal" else None)
            if ras and out["asn"]:
                out["neighbors"][ip] = ras
                if g["cluster"]:
                    out["opts"].setdefault(ip, set()).add("rr_client")
                    out["cluster_id"] = g["cluster"]
    # shortcut: one export result for the whole speaker (the engine has one network list, not per-group Adj-RIB-Out policy)
    # the unnamed `from`/`then` of a policy runs after all its named terms
    terms = lambda names: [t for name in names for _n, t in sorted(policies.get(name, {}).items(), key=lambda kv: kv[0] == "")]
    used = [n for g in groups.values() for n in g["export"]] + [n for g in groups.values() for (_ip, k), v in g["own"].items() if k == "export" for n in v]
    out["export"] = terms(dict.fromkeys(used))
    out["policy"] = {(str(ip), d): terms(g["own"].get((str(ip), k), g[k])) for g in groups.values() for ip in g["nbrs"]
                     for k, d in (("import", "in"), ("export", "out"))}
    out["discard"] = discard
    return out if out["asn"] and out["neighbors"] else None


_JUNOS_PROTO = {"direct": "connected", "static": "static", "ospf": "ospf", "isis": "isis", "rip": "rip"}


def _rf_match(p: IPv4Network, flt: IPv4Network, how: str, arg: list[str]) -> bool:
    """Junos route-filter match types: exact / orlonger / longer / upto /N / prefix-length-range /A-/B."""
    if not p.subnet_of(flt):
        return False
    if how == "exact":
        return p == flt
    if how == "orlonger":
        return True
    if how == "longer":
        return p.prefixlen > flt.prefixlen
    if how == "upto" and arg:
        return p.prefixlen <= int(arg[0].lstrip("/"))
    if how == "prefix-length-range" and arg:
        lo, hi = (int(x) for x in arg[0].lstrip("/").split("-/"))
        return lo <= p.prefixlen <= hi
    return False


def junos_export(dev: Router, terms: list[dict], discard: list[IPv4Network]) -> list[IPv4Network]:
    """Non-BGP active routes an export policy accepts (Junos has no ``network`` statement: an export policy that accepts
    direct/static/IGP routes is how it originates prefixes). Terms run in order; first accept/reject wins."""
    cands = [(r.prefix, r.source) for r in dev.routes if r.source in _JUNOS_PROTO.values()] + [(p, "static") for p in discard]
    out: list[IPv4Network] = []
    for prefix, src in cands:
        default = None
        for t in terms:
            if t["never"]:
                continue
            if t["proto"] and src not in {_JUNOS_PROTO.get(x) for x in t["proto"]}:
                continue
            if t["filters"] and not any(_rf_match(prefix, f, how, arg) for f, how, arg in t["filters"]):
                continue
            default = t["default"] or default
            if t["then"] is None:  # next term
                continue
            if t["then"] == "accept" and prefix not in out:
                out.append(prefix)
            break
        else:  # no term decided: these routes stay out of BGP unless a default-action accepted them
            if default == "accept" and prefix not in out:
                out.append(prefix)
    return out


def _junos_rule(flt: IPv4Network, how: str, arg: list[str]) -> PrefixRule | None:
    """A route-filter as a prefix rule (same match types as :func:`_rf_match`)."""
    lens = {"exact": (flt.prefixlen, flt.prefixlen), "orlonger": (flt.prefixlen, 32), "longer": (flt.prefixlen + 1, 32)}.get(how)
    if how == "upto" and arg:
        lens = (flt.prefixlen, int(arg[0].lstrip("/")))
    elif how == "prefix-length-range" and arg:
        lens = tuple(int(x) for x in arg[0].lstrip("/").split("-/"))
    return PrefixRule("permit", flt, *lens) if lens else None


def junos_route_map(dev: Router, terms: list[dict], out: bool) -> RouteMap | None:
    """Policy terms as an ordered route-map. Junos accepts a BGP route no term decided on, so the map ends in that default
    (``default-action reject`` turns it). A term without accept/reject goes on to the next one (``then next term``).
    A term for direct/static/IGP routes applies outbound to the prefixes of those routes."""
    entries: list[RouteMapEntry] = []
    for t in terms:
        if t["never"] or (t["then"] is None and not t["set"] and not t["default"]):
            continue
        rules = [r for f in t["filters"] if (r := _junos_rule(*f))] if t["filters"] else None
        if t["proto"] and "bgp" not in t["proto"]:
            if not out:
                continue
            src = {_JUNOS_PROTO.get(x) for x in t["proto"]}
            rules = [PrefixRule("permit", r.prefix) for r in dev.routes if r.source in src
                     and (rules is None or any(q.matches(r.prefix) for q in rules))]
        entries.append(RouteMapEntry(action="deny" if t["then"] == "reject" else "permit", seq=len(entries) + 1,
                                     match_prefix_list=None if rules is None else tuple(rules),
                                     match_community=t.get("match_community"), cont=t["then"] is None, default=t["default"],
                                     **t["set"]))
    return RouteMap((*entries, RouteMapEntry("default", len(entries) + 1))) if entries else None


def sync_junos_policy(s: CliSession, cfg: dict | None = None) -> None:
    """Import/export policies of the committed config onto the live peers; Junos re-runs them at commit."""
    from engine.netstack.cli import vshow

    cfg = cfg or parse_junos_bgp(live_junos(s.runcfg.lines))
    p = next((p for p in getattr(s.device, "processes", ()) if p.proto == "bgp"), None)
    if cfg and p is not None and (any(cfg["policy"].values()) or getattr(p, "cli_policy", False)):
        p.cli_policy = True
        vshow.set_policies(s, p, {(ip, d): junos_route_map(s.device, terms, d == "out") for (ip, d), terms in cfg["policy"].items()}, auto_in=True)


def stop_bgp(proc: BgpProcess, net) -> None:
    """Take a console-removed/replaced speaker down: Cease to every peer, drop its routes, leave the router."""
    for ip in list(proc.peers):
        proc.shutdown_neighbor(net, ip)
    for src in ("ebgp", "ibgp"):
        proc.router.withdraw_routes(src)
    if proc in proc.router.processes:
        proc.router.processes.remove(proc)


def apply_bgp(s: CliSession, cfg: dict | None) -> None:
    """Make the device's BGP speaker match ``cfg`` (shape of :func:`parse_bgp`), like ``router ospf`` does for OSPF (N02)."""
    dev, net = s.device, s.net
    cur = next((p for p in dev.processes if p.proto == "bgp"), None)
    if cfg is None:
        if cur is not None and getattr(cur, "from_cli", False):
            stop_bgp(cur, net)
        return
    if cur is not None and cur.asn != cfg["asn"]:
        stop_bgp(cur, net)
        cur = None
    if cur is None:
        cur = BgpProcess(dev, asn=cfg["asn"], router_id=cfg["router_id"])
        cur.from_cli = True
    elif cfg["router_id"]:
        cur.router_id = cfg["router_id"]
    mine = getattr(cur, "from_cli", False)
    cur.strict_source = mine and dev.nos in ("ios", "eos", "nxos", "vrp")
    # a speaker built from intent.bgp only gains console peers/networks
    for ip in [ip for ip in cur.peers if mine and ip not in cfg["neighbors"]]:
        cur.shutdown_neighbor(net, ip)
        del cur.peers[ip]
    for ip, ras in cfg["neighbors"].items():
        if ip in cur.peers and cur.peers[ip].remote_asn == ras:
            continue
        if ip in cur.peers:
            cur.shutdown_neighbor(net, ip)
        cur.add_neighbor(ip, ras)
        cur.peers[ip].admin_down = "shutdown" in cfg.get("opts", {}).get(ip, ())
        cur.peers[ip].update_source = cfg.get("source", {}).get(ip)
        if cur._started:
            cur._begin_connect(net, cur.peers[ip])
    changed = mine and cur.cluster_id != cfg.get("cluster_id")
    cur.cluster_id = cfg.get("cluster_id") if mine else cfg.get("cluster_id") or cur.cluster_id
    for ip in cfg["neighbors"]:
        flags, peer = cfg.get("opts", {}).get(ip, set()), cur.peers[ip]
        if mine and "shutdown" in flags:
            cur.shutdown_neighbor(net, ip)
        elif mine:
            cur.no_shutdown_neighbor(net, ip)
        if mine and peer.update_source != (src := cfg.get("source", {}).get(ip)):  # the session moves to the new address
            peer.update_source = src
            if cur._started and not peer.admin_down:
                cur.shutdown_neighbor(net, ip)
                cur.no_shutdown_neighbor(net, ip)
        new = ("rr_client" in flags, "next_hop_self" in flags or "next_hop_self_all" in flags, "next_hop_self_all" in flags)
        if not mine:  # intent.bgp flags stay; the console only adds
            new = tuple(a or b for a, b in zip(new, (peer.rr_client, peer.next_hop_self, peer.next_hop_self_all)))
        if (peer.rr_client, peer.next_hop_self, peer.next_hop_self_all) != new:
            peer.rr_client, peer.next_hop_self, peer.next_hop_self_all = new
            changed = True
        # these NOS send no standard community until told to (Junos, RouterOS, FRR and SR OS do by default)
        if mine and dev.nos in ("ios", "nxos", "eos", "vrp") and peer.send_community != ("community" in flags):
            peer.send_community = "community" in flags
            changed = True
    if changed and cur._started:
        cur._advertise_all(net)
    if mine and dev.nos in ("ios", "nxos", "vrp"):
        cur.network_needs_route = True
    nets = list(dict.fromkeys(cfg["networks"]))
    if cfg["connected"]:
        nets += [i.network for ifc in dev.interfaces.values() if not ifc.uncabled for i in ifc.ips if i.network not in nets]
    if not mine:
        nets = list(dict.fromkeys([*(p for p, _c, _o in cur.networks), *nets]))
    if [p for p, _c, _o in cur.networks] != nets:
        keep = {p: (c, o) for p, c, o in cur.networks}
        cur.networks = [(p, *keep.get(p, ((), "igp"))) for p in nets]
        if cur._started:
            cur._decide_and_install(net)
            cur._advertise_all(net)
    if net._started and not cur._started:
        cur.start(net)


def fhrp_as_ios(nos: str, lines: list[str]) -> list[str]:
    """NX-OS ``hsrp N`` blocks and VRP ``vrrp vrid N ...`` as the IOS interface lines :func:`parse_fhrp` reads."""
    if nos == "iosxr":
        return lines + _xr_fhrp(lines)
    if nos not in ("nxos", "vrp"):
        return lines
    out, grp = [], None
    for raw in lines:
        w = raw.split()
        if not raw.startswith(" ") or not w:
            out.append(raw)
            grp = None
        elif nos == "vrp":
            if w[:2] == ["vrrp", "vrid"] and len(w) >= 4:
                rest = {"virtual-ip": ["ip", *w[4:]], "priority": w[3:]}.get(w[3])
                if rest:
                    out.append(f" vrrp {w[2]} {' '.join(rest)}")
                elif w[3:5] == ["preempt-mode", "disable"]:
                    out.append(f" no vrrp {w[2]} preempt")
        elif w[0] == "hsrp" and len(w) >= 2 and w[1].isdigit():
            grp = w[1]
            out.append(f" standby {grp}")
        elif w[:2] == ["hsrp", "version"]:
            out.append(f" standby version {w[2]}")
        elif grp and raw.startswith("    "):
            out.append(f" standby {grp} {raw.strip()}")
        else:
            grp = None
    return out


def _xr_fhrp(lines: list[str]) -> list[str]:
    """IOS-XR ``router hsrp|vrrp / interface X / address-family ipv4 / hsrp|vrrp N`` blocks as IOS interface lines."""
    out: list[str] = []
    kind = port = grp = ""
    for raw in lines:
        w = raw.split()
        if not raw.startswith(" "):
            kind, port, grp = w[1] if w[:1] == ["router"] and w[1:] in (["hsrp"], ["vrrp"]) else "", "", ""
        elif not kind or not w:
            continue
        elif w[0] == "interface" and len(w) == 2:
            port, grp = w[1], ""
        elif w[0] == "address-family":
            grp = ""
        elif w[:2] == ["hsrp", "version"] and len(w) == 3:
            out += [f"interface {port}", f" standby version {w[2]}"]
        elif w[0] == kind and len(w) == 2 and port:
            grp = w[1]
        elif grp:
            cmd = "standby" if kind == "hsrp" else "vrrp"
            line = (f" {cmd} {grp} ip {w[1]}" if w[0] == "address" and len(w) == 2
                    else f" no {cmd} {grp} preempt" if w == ["preempt", "disable"]
                    else f" {cmd} {grp} {' '.join(w)}")
            out += [f"interface {port}", line]
    return out


def parse_fhrp(lines: list[str], junos: bool) -> dict[tuple[str, int, str], dict]:
    """HSRP / VRRP groups typed in the console -> ``{(iface, group, kind): {"vip", "priority", "preempt", "version"}}``.

    IOS/EOS interface lines: ``standby [N] ip|priority|preempt``, ``standby version 2``, ``vrrp N ip|ipv4 X``,
    ``vrrp N priority|priority-level P``, ``[no] vrrp N preempt``. Junos: ``set interfaces IF unit 0 family inet address A
    vrrp-group N virtual-address|priority|preempt|no-preempt``. HSRP does not preempt unless told to; VRRP does."""
    out: dict[tuple[str, int, str], dict] = {}
    hsrp_v2: set[str] = set()
    port = None

    def grp(ifn: str, n: int, kind: str) -> dict:
        return out.setdefault((ifn, n, kind), {"vip": None, "priority": 100, "preempt": kind == "vrrp", "version": 1})

    for raw in lines:
        w = raw.split()
        try:
            if junos:
                if w[:2] == ["set", "interfaces"] and "vrrp-group" in w and w[3:5] == ["unit", "0"]:
                    i = w.index("vrrp-group")
                    g, rest = grp(w[2], int(w[i + 1]), "vrrp"), w[i + 2:]
                    if rest[:1] == ["virtual-address"]:
                        g["vip"] = str(IPv4Address(rest[1]))
                    elif rest[:1] == ["priority"]:
                        g["priority"] = int(rest[1])
                    elif rest[:1] in (["preempt"], ["no-preempt"]):
                        g["preempt"] = rest[0] == "preempt"
                continue
            if not raw.startswith(" "):
                port = w[1] if w[:1] == ["interface"] and len(w) == 2 else None
                continue
            if port is None:
                continue
            neg = w[:1] == ["no"]
            w = w[1:] if neg else w
            if w[:1] == ["standby"] and len(w) >= 2:
                if w[1] == "version":
                    (hsrp_v2.discard if neg or w[2:3] != ["2"] else hsrp_v2.add)(port)
                    continue
                n, rest = (int(w[1]), w[2:]) if w[1].isdigit() else (0, w[1:])
                kind = "hsrp"
            elif w[:1] == ["vrrp"] and len(w) >= 3 and w[1].isdigit():
                n, rest, kind = int(w[1]), w[2:], "vrrp"
            else:
                continue
            g = grp(port, n, kind)
            if rest[:1] in (["ip"], ["ipv4"]) and len(rest) >= 2 and not neg:
                g["vip"] = str(IPv4Address(rest[1]))
            elif rest[:1] in (["priority"], ["priority-level"]) and len(rest) >= 2:
                g["priority"] = 100 if neg else int(rest[1])
            elif rest[:1] == ["preempt"]:
                g["preempt"] = not neg
        except (ValueError, IndexError):
            continue
    for (ifn, _n, kind), g in out.items():
        if kind == "hsrp" and ifn in hsrp_v2:
            g["version"] = 2
    return {k: v for k, v in out.items() if v["vip"]}


def _sync_fhrp(s: CliSession) -> None:
    """Make the device's console-built HSRP/VRRP groups match the running config (RC23 N-26)."""

    if isinstance(s.device, Router):
        apply_fhrp(s, parse_fhrp(fhrp_as_ios(s.device.nos, s.runcfg.lines), s.device.nos == "junos"))


def apply_fhrp(s: CliSession, want: dict[tuple[str, int, str], dict]) -> None:
    from engine.netstack.protocols.vrrp import VrrpProcess

    dev, net = s.device, s.net
    procs = [p for p in dev.processes if p.proto == "vrrp"   # a group from the topology intent is taken over, not doubled
             and (getattr(p, "from_cli", False) or (p.iface_name, p.vrid, p.kind) in want)]
    have = {(p.iface_name, p.vrid, p.kind): {"vip": str(p.vip), "priority": p.configured_priority, "preempt": p.preempt,
                                             "version": p.hsrp_version} for p in procs}
    if have == {k: v for k, v in want.items() if k[0] in dev.interfaces}:
        return
    for p in procs:
        p.stop(net)
    for (ifn, n, kind), g in want.items():
        if ifn not in dev.interfaces:
            continue
        p = VrrpProcess(dev, iface_name=ifn, vrid=n, vip=IPv4Address(g["vip"]), priority=g["priority"], preempt=g["preempt"],
                        adv_interval=3.0 if kind == "hsrp" else 1.0, kind=kind, hsrp_version=g["version"])
        p.from_cli = True
        if net._started:
            p.start(net)


def _vlans_in(text: str, vlan: int) -> bool:
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        if lo.isdigit() and int(lo) <= vlan <= int(hi or lo):
            return True
    return False


def stp_as_ios(nos: str, lines: list[str]) -> list[str]:
    """The spanning-tree statements of EOS / NX-OS / VRP / Junos as the IOS lines :func:`_sync_stp` reads (instance 0 = VLAN 1)."""
    out: list[str] = []
    port = None
    for raw in lines:
        w = raw.split()
        if nos == "junos":
            if w[:2] != ["set", "protocols"] or w[2:3] not in (["stp"], ["rstp"], ["mstp"]):
                continue
            if w[3:4] == ["bridge-priority"] and len(w) == 5:
                out.append(f"spanning-tree vlan 1 priority {int(w[4][:-1]) * 1024 if w[4][:-1].isdigit() and w[4][-1] == 'k' else w[4]}")
            elif w[3:] == ["disable"]:
                out.append("no spanning-tree vlan 1")
            elif w[3:4] == ["interface"] and len(w) == 7 and w[5] in ("cost", "priority"):
                out += [f"interface {re.sub(r'[.]0$', '', w[4])}", f" spanning-tree {'cost' if w[5] == 'cost' else 'port-priority'} {w[6]}"]
        elif not raw.startswith(" ") and w[:1] == ["interface"] and len(w) == 2:
            port = w[1]
        elif nos == "vrp":
            t = w[1:] if w[:1] in (["undo"], ["stp"]) else []
            t = t[2:] if w[:1] == ["stp"] and t[:2] == ["instance", "0"] else t
            if raw.startswith(" "):
                if w[:1] == ["stp"] and port and t[:1] == ["cost"] and len(t) == 2:
                    out += [f"interface {port}", f" spanning-tree cost {t[1]}"]
                elif w[:1] == ["stp"] and port and t[:2] == ["port", "priority"] and len(t) == 3:
                    out += [f"interface {port}", f" spanning-tree port-priority {t[2]}"]
            elif w == ["stp", "disable"] or w == ["undo", "stp", "enable"]:
                out.append("no spanning-tree vlan 1")
            elif w[:1] == ["stp"] and t[:1] == ["priority"] and len(t) == 2:
                out.append(f"spanning-tree vlan 1 priority {t[1]}")
            elif w[:1] == ["stp"] and t in (["root", "primary"], ["root", "secondary"]):
                out.append(f"spanning-tree vlan 1 priority {0 if t[1] == 'primary' else 4096}")  # VRP: 0 and 4096, fixed
        elif raw.startswith(" "):
            if port and w[:1] == ["spanning-tree"]:
                out += [f"interface {port}", raw]
        elif "spanning-tree" in w[:2]:
            no = ["no"] if w[0] == "no" else []
            t = w[len(no) + 1:]
            t = t[2:] if t[:2] == ["mst", "0"] else ["vlan", *t[1:]] if t[:1] == ["vlan-id"] else t
            if t == ["mode", "none"] and not no:
                out.append("no spanning-tree vlan 1")
            else:
                out.append(" ".join([*no, "spanning-tree", *(["vlan", "1"] if t[:1] in (["priority"], ["root"]) else []), *t]))
    return out


def _sync_stp(s: CliSession, was: str = "") -> None:
    """IOS ``spanning-tree vlan 1 priority|root`` / ``no spanning-tree vlan 1`` -> the bridge's STP (RC23 N-19).
    shortcut: the engine runs one spanning tree for all VLANs (like MST0/CST), so VLAN 1's statements drive it."""
    from engine.netstack.switching import Switch

    dev = s.device
    if not isinstance(dev, Switch):
        return
    lines = s.runcfg.lines
    if dev.nos != "ios":
        lines = stp_as_ios(dev.nos, lines)
        if lines == stp_as_ios(dev.nos, was.splitlines()):
            return  # no spanning-tree statement changed: a priority set in the inspector stays
    prio, enabled, root = 32768, True, None
    cost: dict[str, int] = {}
    pprio: dict[str, int] = {}
    guard: set[str] = set()
    port = None
    for ln in lines:
        w = ln.split()
        if not ln.startswith(" "):
            port = w[1] if w[:1] == ["interface"] and len(w) == 2 and w[1] in dev.interfaces else None
        elif port and w[:1] == ["spanning-tree"] and len(w) == 3 and w[2].isdigit() and w[1] in ("cost", "port-priority"):
            (cost if w[1] == "cost" else pprio)[port] = int(w[2])  # per-port path cost / port priority (N-41)
            continue
        elif port and w == ["spanning-tree", "bpduguard", "enable"]:
            guard.add(port)
            continue
        if w[:2] == ["no", "spanning-tree"] and w[2:3] == ["vlan"] and len(w) == 4 and _vlans_in(w[3], 1):
            enabled = False
        elif w[:2] == ["spanning-tree", "vlan"] and len(w) >= 5 and _vlans_in(w[2], 1):
            if w[3] == "priority" and w[4].isdigit():
                prio = int(w[4])
            elif w[3] == "root":
                root = w[4]
    if root == "primary":  # IOS: 24576, or 4096 below the current root when that is already lower
        cur = dev._current_root(s.net)[0] if dev.stp_enabled else 32768
        prio = 24576 if cur > 24576 or (cur, dev.bridge_mac) == (dev.priority, dev.bridge_mac) else max(0, cur - 4096)
    elif root == "secondary":
        prio = 28672
    dev.bpdu_guard = guard
    if (dev.priority, dev.stp_enabled, dev.stp_port_cost, dev.stp_port_prio) == (prio, enabled, cost, pprio):
        return
    dev.priority, dev.stp_enabled, dev.stp_port_cost, dev.stp_port_prio = prio, enabled, cost, pprio
    dev._port_best.clear()  # re-elect from fresh BPDUs: our own vector changed
    dev._recompute_roles(s.net)
    if enabled and s.net._started:
        dev.start(s.net)


def _sync_helpers(s: CliSession) -> None:
    """``ip helper-address X`` under an interface makes it a DHCP relay toward X (RC23 N-27)."""
    dev = s.device
    if not isinstance(dev, Router):
        return
    want: dict[str, list[IPv4Address]] = {}
    port = None
    for raw in s.runcfg.lines:
        w = raw.split()
        if not raw.startswith(" "):
            port = w[1] if w[:1] == ["interface"] and len(w) == 2 else None
        elif port in dev.interfaces and w[:2] == ["ip", "helper-address"] and len(w) == 3:
            try:
                want.setdefault(port, []).append(IPv4Address(w[2]))
            except ValueError:
                continue
    dev.dhcp_helpers = want


def isis_as_ios(nos: str, lines: list[str]) -> list[str]:
    """EOS ``isis enable NAME`` and VRP ``isis N`` / ``network-entity`` / ``isis enable`` / ``isis cost`` as IOS IS-IS lines."""
    if nos not in ("eos", "vrp"):
        return lines
    out, inside = [], False
    for raw in lines:
        w = raw.split()
        if not raw.startswith(" "):
            inside = nos == "vrp" and w[:1] == ["isis"]
            out.append(f"router isis {' '.join(w[1:])}".rstrip() if inside else raw)
        elif w[:2] == ["isis", "enable"]:
            out.append(" ip router isis")
        elif w[:2] == ["isis", "cost"] and len(w) >= 3:
            out.append(f" isis metric {w[2]}")
        elif inside and w[:1] == ["network-entity"]:
            out.append(f" net {w[-1]}")
        elif inside and w[:1] == ["is-level"]:
            out.append(f" is-type {w[-1]}")
        else:
            out.append(raw)
    return out


def parse_isis(lines: list[str], junos: bool) -> dict | None:
    """IOS ``router isis`` + ``net`` + interface ``ip router isis`` / Junos ``set protocols isis interface X`` (with
    ``family iso`` on the port and an ISO ``address`` on lo0) -> ``{"net", "level", "ifaces": {port: metric}}`` (RC23 N-33).
    None when the instance cannot run: IOS without ``router isis``/``net``, Junos without an isis interface."""
    out: dict = {"net": None, "level": 2, "ifaces": {}}
    on, port, iso = False, None, set()
    for raw in lines:
        w = raw.split()
        if junos:
            if w[:2] == ["set", "interfaces"] and w[3:7] == ["unit", "0", "family", "iso"] and len(w) >= 7:
                iso.add(w[2])
                if w[7:8] == ["address"] and len(w) == 9:
                    out["net"] = w[8]
            elif w[:4] == ["set", "protocols", "isis", "interface"] and len(w) >= 5:
                on = True
                name = re.sub(r"\.0$", "", w[4])
                metric = int(w[8]) if w[5:8] == ["level", "2", "metric"] and len(w) == 9 and w[8].isdigit() else None
                cur = out["ifaces"].get(name)
                out["ifaces"][name] = metric if metric is not None else cur
            continue
        if not raw.startswith(" "):
            port = w[1] if w[:1] == ["interface"] and len(w) == 2 else None
            if w[:2] == ["router", "isis"]:
                on = True
                port = "<isis>"
        elif port == "<isis>":
            if w[:1] == ["net"] and len(w) == 2:
                out["net"] = w[1]
            elif w[:1] == ["is-type"] and len(w) == 2:
                out["level"] = {"level-1": 1}.get(w[1], 2)
        elif port and w[:3] == ["ip", "router", "isis"]:
            out["ifaces"].setdefault(port, None)
        elif port and w[:2] == ["isis", "metric"] and len(w) >= 3 and w[2].isdigit():
            out["ifaces"][port] = int(w[2])
    if junos:
        out["ifaces"] = {n: m for n, m in out["ifaces"].items() if n in iso}  # Junos: no family iso, no IS-IS on the port
    if not on or (not junos and not out["net"]):
        return None
    return out


def _sync_isis(s: CliSession) -> None:
    from engine.netstack.protocols.isis import IsisProcess

    dev = s.device
    cfg = parse_isis(isis_as_ios(dev.nos, s.runcfg.lines), dev.nos == "junos")
    cur = next((p for p in dev.processes if p.proto == "isis"), None)
    if cfg is None:
        if cur is not None and getattr(cur, "from_cli", False):
            cur.stop()
        return
    parts = (cfg["net"] or "").split(".")
    sysid = ".".join(parts[-4:-1]) if len(parts) >= 6 else None
    area = ".".join(parts[:-4]) if len(parts) >= 6 else "49.0001"
    ifaces = sorted(n for n in cfg["ifaces"] if n in dev.interfaces)
    metrics = {n: m for n, m in cfg["ifaces"].items() if n in ifaces and m is not None}
    if cur is not None and (cur.system_id, cur.area_id, cur.level, sorted(cur.iface_names or ()), cur.metrics) == (
            sysid or cur.system_id, area, cfg["level"], ifaces, metrics):
        return
    if cur is not None:
        cur.stop()
    proc = IsisProcess(dev, system_id=sysid, level=cfg["level"], ifaces=ifaces, metrics=metrics, area_id=area)
    proc.from_cli = True
    if s.net._started:
        proc.start(s.net)


def sync_mtu(s: CliSession) -> None:
    """IOS / EOS ``mtu N`` / ``ip mtu N`` on a port bound the cable's MTU (the smaller end wins: a bigger frame is a giant at
    the receiver), so pings with DF set and OSPF see it (RC23 N-29). The cable's own MTU (link setting) is the ceiling.
    Junos ``set interfaces X mtu N`` is the media MTU (14-byte Ethernet header included), ``family inet mtu N`` the IP
    MTU; RouterOS ``/interface ethernet set [ find default-name=X ] mtu=N`` is the L3 MTU (N-48)."""
    want: dict[str, int] = {}
    port = None
    nos = s.device.nos
    for raw in s.runcfg.lines:
        w = raw.split()
        if nos == "junos":
            if w[:2] == ["set", "interfaces"] and len(w) >= 5 and w[-2] == "mtu" and w[-1].isdigit():
                inet = len(w) == 9 and w[3] == "unit" and w[5:7] == ["family", "inet"]
                if len(w) == 5 or inet:
                    port, n = w[2], int(w[-1]) - (0 if inet else 14)
                    want[port] = min(want.get(port, 1 << 30), n)
            continue
        if nos == "routeros":
            m = re.match(r"/interface (?:ethernet )?set \[ find default-name=(\S+) \].*\bmtu=(\d+)", raw)
            if m:
                want[m[1]] = int(m[2])
            continue
        if not raw.startswith(" "):
            port = w[1] if w[:1] == ["interface"] and len(w) == 2 else None
        elif port in s.device.interfaces and len(w) in (2, 3) and w[-2] == "mtu" and w[:-2] in ([], ["ip"]) and w[-1].isdigit():
            want[port] = min(want.get(port, 1 << 30), int(w[-1]))
    want = {k: v for k, v in want.items() if k in s.device.interfaces}
    old = getattr(s.device, "cfg_mtu", {})
    s.device.cfg_mtu = want
    for name, iface in s.device.interfaces.items():
        att = iface.attachment
        if att is None:
            continue
        if att.base_mtu is None:
            att.base_mtu = att.mtu
        peer = att.peer(iface)
        att.mtu = min(att.base_mtu, want.get(name, att.base_mtu), getattr(peer.device, "cfg_mtu", {}).get(peer.name, att.base_mtu))
        if old.get(name) != want.get(name):  # the port resets (IOS-XE bounces it): OSPF re-forms and re-checks the MTU
            for end in (iface, peer):
                for proc in getattr(end.device, "processes", ()):
                    if proc.proto == "ospf":
                        hit = {n.area for n in proc.neighbors.values() if n.iface_name == end.name and n.state != "init"}
                        for n in proc.neighbors.values():
                            if n.iface_name == end.name:
                                n.state = "init"
                        for area in hit:
                            proc._originate_lsa(s.net, area)


def _static_distances(nos: str, lines: list[str]) -> tuple[dict[tuple[str, str], int | None], dict[str, int]]:
    """``{(prefix, next hop or interface): distance}`` of the global static routes a config text declares, and
    ``{prefix: preference}`` where a route has one for all its next hops (Junos, SR Linux)."""
    out: dict[tuple[str, str], int | None] = {}
    base: dict[str, int] = {}
    static = False
    for raw in lines:
        w = raw.split()
        if nos == "junos":
            if w[:4] == ["set", "routing-options", "static", "route"] and len(w) > 6:
                if w[5] == "preference" and w[6].isdigit():
                    base[w[4]] = int(w[6])
                elif w[5] in ("next-hop", "qualified-next-hop"):
                    out[(w[4], w[6])] = int(w[8]) if w[7:8] == ["preference"] and len(w) > 8 and w[8].isdigit() else out.get((w[4], w[6]))
            continue
        if nos in ("sros", "srl"):
            if "static-routes" in w and "preference" in w[:-1]:
                p, n = w[w.index("route") + 1], int(w[w.index("preference") + 1])
                if "next-hop" in w:
                    out[(p, w[w.index("next-hop") + 1].strip('"'))] = n
                else:
                    base[p] = n
            continue
        if not raw.startswith(" "):
            static = w == ["router", "static"]
        elif w[:1] == ["vrf"]:
            static = False
        if w[:2] in (["ip", "route"], ["ip", "route-static"], ["ipv6", "route"]) and w[2:3] not in (["vrf"], ["vpn-instance"]):
            w = w[2:]
        elif not (static and w and "/" in w[0]):  # IOS-XR: `P NEXT-HOP [distance]` under `router static`
            continue
        try:
            net = str(ip_network(w[0] if "/" in w[0] else f"{w[0]}/{w[1]}", strict=False))
        except (ValueError, IndexError):
            continue
        hops, dist, rest = [], None, iter(w[1 if "/" in w[0] else 2:])
        for t in rest:
            if t in ("name", "tag", "track", "description"):
                next(rest, None)
            elif t == "preference" or t.isdigit():
                n = next(rest, "") if t == "preference" else t
                dist = int(n) if n.isdigit() else dist
            else:
                hops.append(t)
        out.update({(net, h): dist for h in hops})
    return out, base


def _sync_distances(s: CliSession) -> None:
    want, base = _static_distances(s.device.nos, s.runcfg.lines)
    for r in [*s.device.routes, *s.device.routes6]:
        k = (str(r.prefix), str(r.next_hop or r.iface_name))
        if r.source == "static" and (k in want or k[0] in base):
            own = want.get(k)
            r.distance = base.get(k[0]) if own is None else own


def sync(s: CliSession) -> None:
    dev, rc = s.device, s.runcfg
    if rc is None or rc.text() == s.sim_text:
        return
    was, s.sim_text = s.sim_text or "", rc.text()
    if isinstance(dev, Router):
        _sync_distances(s)
    if dev.nos in ("ios", "eos", "nxos", "vrp", "junos", "iosxr"):
        _sync_lags(s)
    if dev.nos in ("ios", "frr", "eos", "nxos", "iosxr", "vrp", "zxr-os"):
        _sync_subifs(s)
    if dev.nos in ("ios", "frr", "junos", "eos", "nxos", "iosxr", "vrp", "zxr-os"):
        _sync_loopbacks(s, was)
    if dev.nos in ("ios", "eos"):
        _sync_gre(s)
    if dev.nos in ("ios", "eos", "nxos", "vrp", "junos"):
        _sync_svis(s, was)
    if dev.nos in ("ios", "eos"):
        _sync_vlan_state(s)
    if dev.nos == "ios":
        _sync_nat_dhcp_ios(s)
    elif dev.nos in ("nxos", "eos", "vrp", "junos"):
        _sync_nat(s)
    if dev.nos in ("ios", "eos", "junos", "nxos", "vrp", "iosxr"):
        _sync_fhrp(s)
    if dev.nos in ("ios", "eos"):
        _sync_helpers(s)
    if dev.nos in ("ios", "eos", "nxos", "vrp", "junos"):
        _sync_stp(s, was)
    if dev.nos in ("ios", "eos", "junos", "routeros"):
        sync_mtu(s)
    if not isinstance(dev, Router) or dev.nos not in _NOS:
        return
    if dev.nos in ("ios", "junos", "eos", "nxos", "vrp"):
        _sync_isis(s)
    apply_routing(s, rc.lines)


def apply_routing(s: CliSession, lines: list[str]) -> None:
    """BGP + OSPF from running-config statements: IOS shape, Junos ``set`` lines, NX-OS/XR/VRP through :func:`as_ios`."""
    dev = s.device
    lines = live_junos(lines) if dev.nos == "junos" else as_ios(dev.nos, lines)
    bgp = parse_junos_bgp(lines) if dev.nos == "junos" else parse_bgp(lines)
    if bgp and dev.nos == "junos":
        bgp["networks"] = junos_export(dev, bgp.pop("export"), bgp.pop("discard"))
    apply_bgp(s, bgp)
    if bgp and dev.nos == "junos":
        sync_junos_policy(s, bgp)
    cfg = parse_junos(lines) if dev.nos == "junos" else parse_ospf(lines)
    cur = next((p for p in dev.processes if p.proto == "ospf"), None)
    if cfg is None:
        if cur is not None and getattr(cur, "from_cli", False):
            cur.stop()
        return
    joined = {n: a for n, i in dev.interfaces.items() for net, a in reversed(cfg["nets"]) if any(ip.ip in net for ip in i.ips)}
    joined |= {n: a for n, a in cfg.get("ifaces", {}).items() if n in dev.interfaces}
    hello = cfg["hello"] or 10.0
    dead = cfg["dead"] or hello * 4
    default = cfg.get("default")
    if cur is not None and getattr(cur, "pid", "1") != (cfg.get("pid") or "1"):
        cur.pid = cfg.get("pid") or "1"
    if cur is not None and (cur.router_id == (cfg["router_id"] or cur.router_id) and cur.areas == joined and cur.default_info == default
                            and (cur.hello_interval, cur.dead_interval) == (hello, dead)
                            and set(cur.iface_names or ()) == set(joined)):
        apply_ospf_iface(s.net, cur, cfg)
        if cur.redistribute != cur._parse_redistribute(cfg.get("redistribute")):
            cur.set_redistribute(s.net, cfg.get("redistribute"))
        return
    if cur is not None:
        cur.stop()
    proc = OspfProcess(dev, router_id=cfg["router_id"], hello_interval=hello, dead_interval=dead, ifaces=list(joined), areas=joined)
    if cur is not None:
        proc.replace(cur)
    proc.default_info = default
    proc.redistribute = proc._parse_redistribute(cfg.get("redistribute"))
    proc.from_cli = True
    proc.pid = cfg.get("pid") or "1"  # the configured process id, shown by `show ip ospf ...` (N-35)
    apply_ospf_iface(s.net, proc, cfg)
    if s.net._started:
        proc.start(s.net)


def apply_ospf_iface(net, proc, cfg: dict) -> None:
    """Per-interface Hello/Dead, cost and authentication on the live process (N-65): a timer or key mismatch drops only
    that interface's adjacency, a cost re-runs SPF."""
    names = set(proc.router.interfaces)
    want: dict[str, dict] = {"iface_hello": {}, "iface_dead": {}, "costs": {}, "auth": {}}
    for port in {*cfg.get("iface", {}), *(i.name for i in proc._enabled_ifaces())} & names:
        d = cfg.get("iface", {}).get(port, {})
        if "h" in d:
            want["iface_hello"][port] = d["h"]
        if "d" in d:
            want["iface_dead"][port] = d["d"]
        if "cost" in d:
            want["costs"][port] = d["cost"]
        kind = d.get("type") or cfg.get("area_auth", {}).get(proc.iface_area(port))
        if kind == "md5":
            want["auth"][port] = "md5:" + d.get("md5", "")
        elif kind == "text":
            want["auth"][port] = "text:" + d.get("key", "")
    passive = names if "default" in cfg["passive"] else cfg["passive"] & names
    proc.passive = passive - cfg.get("active", set())
    proc.set_areas(net, cfg.get("stub", {}), cfg.get("ranges", {}))
    cost_changed = want["costs"] != proc.costs
    for k, v in want.items():
        setattr(proc, k, v)
    if cost_changed and proc._started and not proc._stopped:
        for area in proc.my_areas():
            proc._originate_lsa(net, area)
        proc._schedule_spf(net)


def replay_ospf_iface(s: CliSession) -> None:
    """A rebuilt lab (Stop/Play) runs OSPF from the stored intent: put the console's per-interface settings back."""
    proc = next((p for p in getattr(s.device, "processes", ()) if p.proto == "ospf"), None)
    if proc is None or s.runcfg is None:
        return
    nos = s.device.nos
    cfg = parse_junos(live_junos(s.runcfg.lines)) if nos == "junos" else parse_ospf(as_ios(nos, s.runcfg.lines))
    if cfg is not None:
        proc.default_info = cfg.get("default")
        apply_ospf_iface(s.net, proc, cfg)


def ospf_summary(proc, ios: bool) -> str:
    """``show ip ospf`` over the live process (shape replica, not device-exact)."""
    areas = proc.my_areas()
    head = (f' Routing Process "ospf {getattr(proc, "pid", "1")}" with ID {proc.router_id}' if ios else f" OSPF Routing Process, Router ID: {proc.router_id}")
    out = [head, f" Number of areas in this router is {len(areas)}", f" Hello interval {proc.hello_interval:g}s, Dead interval {proc.dead_interval:g}s"]
    for a in areas:
        ifs = [i.name for i in proc._enabled_ifaces() if proc.iface_area(i.name) == a]
        out += [f"    Area {a}", f"        Number of interfaces in this area is {len(ifs)}: {', '.join(ifs)}"]
    return "\n".join(out) + "\n"


def ospf_interfaces(proc, brief: bool, only: str | None = None) -> str:
    """IOS ``show ip ospf interface [brief|IF]`` / FRR ``show ip ospf interface`` over the live process (shape replica)."""
    dr = {r["iface"]: r for r in proc.dr_rows()}
    rows = [(i, proc.iface_area(i.name), dr.get(i.name)) for i in proc._enabled_ifaces() if only in (None, i.name)]
    full = lambda i: sum(1 for n in proc.neighbors.values() if n.iface_name == i.name and n.state == "full")
    if brief:
        out = ["Interface    PID   Area            IP Address/Mask    Cost  State Nbrs F/C"]
        for i, a, d in rows:
            n = sum(1 for x in proc.neighbors.values() if x.iface_name == i.name)
            out.append(f"{i.name:<12} {getattr(proc, 'pid', '1'):<5} {a:<15} {str(i.ip) if i.ip else '-':<18} {proc._iface_cost(i):<5} "
                       f"{(d['state'].upper() if d else 'P2P'):<5} {full(i)}/{n}")
        return "\n".join(out) + "\n"
    out = []
    for i, a, d in rows:
        out += [f"{i.name} is {'up' if i.is_up else 'down'}", f"  Internet Address {i.ip}, Area {a}",
                f"  Router ID {proc.router_id}, Network Type {'BROADCAST' if d else 'POINTOPOINT'}, Cost: {proc._iface_cost(i)}",
                (f"  Timer intervals configured, Hello {proc.hello_for(i.name):g}, Dead {proc.dead_for(i.name):g}, "
                f"Wait {proc.dead_for(i.name):g}, Retransmit 5"),
                *({"md5": ["  Cryptographic authentication enabled", f"    Youngest key id is {proc.auth.get(i.name, '')[4:].split(':')[0]}"],
                   "tex": ["  Simple password authentication enabled"]}.get(proc.auth.get(i.name, "")[:3], [])),
                f"  Neighbor Count is {sum(1 for x in proc.neighbors.values() if x.iface_name == i.name)}, Adjacent neighbor count is {full(i)}"]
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


def ios_etherchannel(dev, now: float) -> str:
    """``show etherchannel summary`` over the live LAGs (shape replica)."""
    from engine.netstack.lag import LagInterface

    lags = [i for i in dev.interfaces.values() if isinstance(i, LagInterface)]
    if not lags:
        return "% No port-channels configured\n"
    out = ["Flags:  D - down        P - bundled in port-channel", "        I - stand-alone s - suspended", "        U - in use      S - Layer2",
           "", f"Number of channel-groups in use: {len(lags)}", f"Number of aggregators:           {len(lags)}", "",
           "Group  Port-channel  Protocol    Ports", "------+-------------+-----------+-----------------------------------------------"]
    for lag in lags:
        r = lag.status_row(now)
        ports = "  ".join(f"{m['name']}({'P' if m['bundled'] else 'D' if not m['up'] else 'I'})" for m in r["members"])
        proto = {"lacp": "LACP", "passive": "LACP", "static": "-"}[lag.mode]
        grp = re.sub(r"\D", "", lag.name) or "0"
        out.append(f"{grp:<6} {'Po' + grp + ('(SU)' if r['members'] and any(m['bundled'] for m in r['members']) else '(SD)'):<13} {proto:<11} {ports}")
    return "\n".join(out) + "\n"


def ios_lacp_neighbor(dev, now: float, net=None) -> str:
    from engine.netstack.cli.vshow import _cisco_mac, _short
    from engine.netstack.lag import LagInterface

    def partner(m) -> tuple[str, str]:
        """The wire carries node id + port-channel name; the console shows ``priority,mac`` and the numeric key like IOS."""
        peer = net.find_device(m["partner_system"]) if net is not None and m.get("partner_system") else None
        if peer is None:
            return m.get("partner_system") or "-", m.get("partner_key") or "-"
        mac = peer.bridge_mac if hasattr(peer, "bridge_mac") else str(next(iter(peer.interfaces.values())).mac)
        key = int(re.sub(r"\D", "", str(m.get("partner_key"))) or 0)
        return f"{getattr(peer, 'priority', 32768)},{_cisco_mac(mac)}", f"0x{key:X}"

    out = []
    for lag in (i for i in dev.interfaces.values() if isinstance(i, LagInterface) and i.mode != "static"):
        group = re.sub(r"\D", "", lag.name)
        out += [f"Channel group {group} neighbors", "", "Port      Partner System ID        Oper Key  State"]
        for m in lag.status_row(now)["members"]:
            sysid, key = partner(m)
            out.append(f"{_short(m['name']):<9} {sysid:<24} {key:<9} 0x{m.get('partner_state', 0):02X}")
        out.append("")
    return "\n".join(out) + "\n" if out else "% No LACP port-channels configured\n"
