"""First-lab CLIs for FortiOS, PAN-OS and VyOS (RC24 N-05): modes, config/commit, interfaces, static routes, system, ping.

Grammar and output shapes from the public references (docs.fortinet.com FortiOS CLI reference: ``config``/``edit``/``set``/
``next``/``end``, ``get system status``, ``get router info routing-table all``, ``execute ping``; docs.paloaltonetworks.com
PAN-OS CLI quick start: operational ``>`` vs configuration ``#``, ``set network interface ethernet ... layer3 ip``,
``set network virtual-router ... static-route``, ``commit``, ``show system info``; docs.vyos.io: ``configure``, ``set``/
``delete``, ``commit``/``save``, ``show interfaces``). Facts only, shape replicas over the sim.

Each dialect keeps the configuration as set-style token lists (FortiOS: ``config`` path + ``edit`` key + ``set`` key);
a commit (FortiOS ``next``/``end``; PAN-OS/VyOS ``commit``) pushes interface addresses, static routes and the hostname
into the sim. Anything else is stored and shown, not simulated.
shortcut: policies/zones/NAT/VPN are stored text only (a FortiGate/PA forwards like a router here), upgrade with the
firewall policy engine.
"""
from __future__ import annotations

import itertools
import re
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
from typing import TYPE_CHECKING

from engine.netstack.addr import parse_ip_interface6
from engine.netstack.cli import cfgsim, vshow
from engine.netstack.iface import SubInterface
from engine.netstack.routing import Route, Router

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


# =============================== shared sim effects ================================
def _host(s: CliSession) -> str:
    return getattr(s, "fw_host", None) or s.device.name


def _loopback(s: CliSession, name: str) -> None:
    """A loopback/dummy exists by being configured."""
    if name not in s.device.interfaces:
        s.net.add_iface(s.device, name).virtual = True


def _set_ip(s: CliSession, ifname: str, cidr: str | None) -> str | None:
    i = s.device.interfaces.get(ifname)
    if i is None:
        return f"interface {ifname} not found"
    try:
        i.ips = [IPv4Interface(cidr)] if cidr else []
    except ValueError as e:
        return str(e)
    if isinstance(s.device, Router):
        s.device.sync_connected_routes()
    return None


def _set_static(s: CliSession, key: str, dst: str | None, gw: str | None, dev: str | None, dist: str | None = None) -> str | None:
    """Replace the static route this CLI entry (``key``) installed; ``dst=None`` only removes it."""
    d = s.device
    if not isinstance(d, Router):
        return "this device does not route"
    mine = s.__dict__.setdefault("fw_routes", {})
    old = mine.pop(key, None)
    if old is not None:
        d.routes = [r for r in d.routes if r is not old]
    if dst is None:
        return None
    try:
        r = Route(IPv4Network(dst, strict=False), IPv4Address(gw) if gw else None, dev, "static", distance=int(dist) if dist else None)
    except ValueError as e:
        return str(e)
    mine[key] = r
    # the stored topology (intent.static_routes) may already hold this route: one row, owned by this CLI entry
    d.routes = [x for x in d.routes if not (x.source == "static" and x.prefix == r.prefix and x.next_hop == r.next_hop)] + [r]
    return None


def _adopt_statics(s: CliSession, name: str) -> None:
    """The stored topology's static routes belong to the CLI entries :func:`_static_rows` lists, so deleting one removes it."""
    rows = [r for r in getattr(s.device, "routes", ()) if r.source == "static" and r.next_hop]
    s.fw_routes = {f"{name}{n}": r for n, r in enumerate(rows, 1)}


def _keep_subifs(s: CliSession, want: dict[str, tuple[str, int]]) -> None:
    """The router has exactly these 802.1Q sub-interfaces: ``{name: (parent port, VLAN)}``."""
    for name in [n for n, i in s.device.interfaces.items() if isinstance(i, SubInterface) and n not in want]:
        s.device.interfaces.pop(name).release()
    for name, (port, vlan) in want.items():
        s.net.add_subif(s.device, name, port, vlan)
    s.device.sync_connected_routes()


def _drop_loopback(s: CliSession, name: str) -> None:
    if (i := s.device.interfaces.get(name)) is not None and i.virtual:
        del s.device.interfaces[name]
        if isinstance(s.device, Router):
            s.device.sync_connected_routes()


def _no_port(s: CliSession, old: list[list[str]], new: list[list[str]], at: int) -> str:
    """Refusal for a commit that configures an ethernet port (path word ``at``) this device does not have."""
    bad = next((c[at] for c in new if c not in old and c[0] in ("network", "interfaces") and c[at - 1 : at] == ["ethernet"]
                and len(c) > at and c[at] not in s.device.interfaces), None)
    return f"NetGeo: interface {bad} does not exist on this device\nCommit failed\n" if bad else ""


def _ping(s: CliSession, dst: str, count: int = 5) -> dict | None:
    try:
        return s.net.ping(s.device.name, IPv4Address(dst), count=count).as_dict()
    except ValueError:
        return None


def _linux_ping(dst: str, d: dict | None, head: str) -> str:
    if d is None:
        return f"ping: {dst}: Name or service not known\n" if head != "fortios" else "Unable to resolve hostname.\n"
    out = [f"PING {dst} ({dst}): 56 data bytes" if head == "fortios" else f"PING {dst} ({dst}) 56(84) bytes of data."]
    out += [f"64 bytes from {dst}: icmp_seq={n} ttl=64 time={r:.1f} ms" for n, r in enumerate(d["rtts_ms"], 0 if head == "fortios" else 1)]
    out += ["", f"--- {dst} ping statistics ---",
            f"{d['sent']} packets transmitted, {d['received']} packets received, {d['loss_pct']:.0f}% packet loss"]
    if d["min_ms"] is not None:
        out.append(f"round-trip min/avg/max = {d['min_ms']:.1f}/{d['avg_ms']:.1f}/{d['max_ms']:.1f} ms")
    return "\n".join(out) + "\n"


def _trace(s: CliSession, dst: str) -> str:
    try:
        tr = s.net.traceroute(s.device.name, IPv4Address(dst)).as_dict()
    except ValueError:
        return f"traceroute: unknown host {dst}\n"
    out = [f"traceroute to {dst} ({dst}), 30 hops max, 60 byte packets"]
    for h in tr["hops"]:
        out.append(f" {h['hop']}  {h['address']}  {h['rtt_ms']:.3f} ms" if h["address"] else f" {h['hop']}  * * *")
    return "\n".join(out) + "\n"


def _routes(s: CliSession) -> list[dict]:
    d = s.device
    return [r for r in d.route_table_rows() if r["active"]] if isinstance(d, Router) else []


# =============================== shared: pipes and `?` ============================
def fw_pipe(out: str, segs: list[str], dialect: str) -> str:
    """``| grep|match|include [-i] [-v] RE``, ``| except|no-match|exclude RE``, ``| count``, ``| head|tail|last N`` (FortiOS ``grep``,
    PAN-OS/VyOS ``match``); an unknown filter is refused like the dialect's parse error."""
    for seg in segs:
        kind, _, arg = seg.strip().partition(" ")
        kind, arg = kind.lower(), arg.strip()
        lines = out.splitlines()
        if kind in ("grep", "match", "include", "except", "no-match", "exclude"):
            drop = kind in ("except", "no-match", "exclude")
            flags = 0
            while arg.startswith("-") and arg.split(" ", 1)[0] in ("-i", "-v", "-c"):
                flag, _, arg = arg.partition(" ")
                flags |= re.IGNORECASE if flag == "-i" else 0
                drop = drop or flag == "-v"
                arg = arg.strip()
            try:
                rx = re.compile(arg.strip("\"'"), flags)
            except re.error:
                return {"fg": "command parse error before '|'\nCommand fail. Return code -61\n",
                        "pa": "Invalid regular expression\n"}.get(dialect, f"\n  Invalid value: [{arg}]\n\n")
            lines = [ln for ln in lines if bool(rx.search(ln)) != drop]
        elif kind == "count":
            return f"{'Count: ' if dialect == 'pa' else ''}{len(lines)}\n"
        elif kind == "begin":
            n = next((i for i, ln in enumerate(lines) if re.search(arg, ln)), len(lines))
            lines = lines[n:]
        elif kind in ("head", "tail", "last"):
            n = int(arg) if arg.isdigit() else 10
            lines = lines[:n] if kind == "head" else lines[-n:]
        elif kind in ("no-more", "more", "less"):
            pass
        else:
            return {"fg": "command parse error before '|'\nCommand fail. Return code -61\n",
                    "pa": f"Invalid syntax: {kind}\n"}.get(dialect, f"\n  Invalid command: [{kind}]\n\n")
        out = "".join(ln + "\n" for ln in lines)
    return out


def fw_help(cmds: list[str], line: str) -> str:
    """``?`` after ``line``: the next word of every known command that starts with the words typed so far (a partial last
    word narrows the choices), one per line, like the vendor's inline help."""
    words = line.split()
    partial = "" if not line or line.endswith(" ") else words.pop()
    nxt: dict[str, None] = {}
    for c in cmds:
        cw = c.split()
        if cw[: len(words)] == words and len(cw) > len(words) and cw[len(words)].startswith(partial):
            nxt[cw[len(words)]] = None
    if not nxt:
        return "% Unrecognized command\n" if words or partial else ""
    return "".join(f"  {w}\n" for w in sorted(nxt)) + ("  <cr>\n" if any(c.split() == words for c in cmds) and not partial else "")


_FG_HELP = ["config system interface", "config system global", "config system dns", "config router static", "config router ospf",
            "config router bgp", "config firewall policy", "config firewall address", "config firewall vip", "config system zone",
            "get system status", "get system interface", "get system arp", "get system performance status", "get system session list",
            "get system ha status", "get hardware status", "get hardware nic", "get router info routing-table all",
            "get router info routing-table details", "get router info bgp summary", "get router info ospf neighbor",
            "show system interface", "show router static", "show firewall policy", "show full-configuration",
            "execute ping", "execute traceroute", "execute reboot", "diagnose ip arp list", "diagnose sys session list", "diagnose sys top"]
_PA_HELP = ["configure", "show system info", "show interface all", "show interface hardware", "show interface logical", "show routing route",
            "show routing summary", "show routing fib", "show routing protocol bgp", "show clock", "show session all", "show arp",
            "show jobs all", "show config running", "show running security-policy", "show running nat-policy", "ping host",
            "traceroute host", "request restart system", "exit", "quit"]
_VY_HELP = ["configure", "show interfaces", "show configuration", "show configuration commands", "show version", "show system uptime",
            "show system memory", "show log", "show ip route", "show ip bgp", "show ip ospf", "show arp", "show nat source translations",
            "ping", "traceroute", "reboot", "exit"]


# =============================== FortiOS ===========================================
def _stored(s: CliSession) -> list[str]:
    """Console text persisted by cliwriteback (``intent.console_config``): replayed so Stop/Play keeps it (N-54)."""
    return [ln.strip() for ln in (getattr(s.device, "console_text", None) or "").splitlines() if ln.strip() and not ln.startswith("#")]


def _static_rows(s: CliSession) -> list[tuple[str, str, str | None]]:
    return [(str(r.prefix), str(r.next_hop), r.iface_name) for r in getattr(s.device, "routes", ()) if r.source == "static" and r.next_hop]


def fg_start(s: CliSession) -> None:
    s.fg_path, s.fg_edit = [], None
    s.fg_cfg = {}      # (path, key) -> {attr: value}
    stored = _stored(s)
    if not stored:      # first console: the stored topology's hostname and static routes, as FortiOS shows them
        s.fg_cfg[(("system", "global"), "")] = {"hostname": f'"{s.device.name}"'}
        for n, (dst, gw, dev) in enumerate(_static_rows(s), 1):
            s.fg_cfg[(("router", "static"), str(n))] = {"dst": f"{IPv4Network(dst).network_address} {IPv4Network(dst).netmask}",
                                                         "gateway": gw, **({"device": f'"{dev}"'} if dev else {})}
        _adopt_statics(s, "")
    up = {n: i.enabled for n, i in s.device.interfaces.items()}  # the node's own admin state wins over the stored text
    for ln in stored:
        fg_run(s, ln)
    for n, on in up.items():
        s.device.interfaces[n].enabled = on
    s.fg_path, s.fg_edit = [], None


def fg_text(s: CliSession) -> str:
    """The whole FortiOS configuration (``show`` of every table): what cliwriteback stores and Export writes (N-55)."""
    paths = [("system", "global"), ("system", "interface"), *(p[:2] if p[:2] in _FG_NESTED else p for p, _ in s.fg_cfg)]
    return "".join(_fg_show(s, p) for p in dict.fromkeys(paths))


def fg_prompt(s: CliSession) -> str:
    if s.fg_edit is not None:
        return f"{_host(s)} ({s.fg_edit}) # "
    if s.fg_path:
        return f"{_host(s)} ({s.fg_path[-1]}) # "
    return f"{_host(s)} # "


_FG_TABLES = {("system", "interface"), ("router", "static"), ("firewall", "policy"), ("firewall", "address"),
              ("system", "dns"), ("system", "global"), ("router", "ospf"), ("router", "bgp"), ("system", "admin"),
              ("firewall", "vip"), ("system", "zone"), ("system", "dhcp", "server")}
_FG_SINGLE = {("system", "global"), ("system", "dns"), ("router", "ospf"), ("router", "bgp")}
# tables inside `config router ospf|bgp`
_FG_NESTED = {("router", "ospf"): ("area", "network", "ospf-interface"), ("router", "bgp"): ("neighbor", "network", "redistribute")}


def _fg_frr(s: CliSession) -> list[str]:
    """``config router ospf|bgp`` -> the statements :func:`cfgsim.apply_routing` reads."""
    rows = lambda *p: [(k, {a: v.replace('"', "") for a, v in e.items()}) for (path, k), e in s.fg_cfg.items() if path == ("router", *p)]
    prefix = lambda e: str(IPv4Network("/".join(e["prefix"].split()), strict=False))
    top = lambda p: dict(rows(p)).get("", {})
    out: list[str] = []
    try:
        if rows("ospf") or rows("ospf", "network"):
            o = top("ospf")
            out += ["router ospf", *([f" router-id {o['router-id']}"] if "router-id" in o else []),
                    *(f" network {prefix(e)} area {e.get('area', '0.0.0.0')}" for _k, e in rows("ospf", "network") if "prefix" in e),
                    *(f" passive-interface {n}" for n in o.get("passive-interface", "").split())]
            for _k, e in rows("ospf", "ospf-interface"):
                if "interface" in e:
                    out += [f"interface {e['interface']}", *(f" ip ospf {b} {e[a]}" for a, b in (("cost", "cost"), ("hello-interval", "hello-interval"), ("dead-interval", "dead-interval")) if a in e)]
        b = top("bgp")
        if "as" in b:
            out += [f"router bgp {b['as']}", *([f" bgp router-id {b['router-id']}"] if "router-id" in b else [])]
            for ip, e in rows("bgp", "neighbor"):
                if "remote-as" in e:
                    out.append(f" neighbor {ip} remote-as {e['remote-as']}")
                    out += [f" neighbor {ip} {b_}" for a, b_ in (("next-hop-self", "next-hop-self"), ("route-reflector-client", "route-reflector-client")) if e.get(a) == "enable"]
            out += [f" network {prefix(e)}" for _k, e in rows("bgp", "network") if "prefix" in e]
            out += [" redistribute connected" for k, e in rows("bgp", "redistribute") if k == "connected" and e.get("status") == "enable"]
    except ValueError:
        pass  # a prefix being typed: the entry before it stays in force
    return out


_NOT_ENFORCED = ("NetGeo: firewall policies and zones are stored and shown but not enforced in the simulation (source NAT is); "
                 "this firewall forwards like a router\n")
_FG_UNENFORCED = {("firewall", "policy"), ("firewall", "vip"), ("system", "zone")}


def _fg_err(word: str) -> str:
    return f"command parse error before '{word}'\nCommand fail. Return code -61\n"


def fg_run(s: CliSession, line: str) -> str:
    w = line.split()
    if s.fg_path:
        return _fg_cfg(s, line, w)
    if w[0] == "config":
        path = tuple(w[1:])
        if path not in _FG_TABLES:
            return _fg_err(w[-1])
        s.fg_path = list(path)
        if path in _FG_SINGLE:
            s.fg_edit = None
        return ""
    low = " ".join(w).lower()
    if low == "get system status":
        return (f"Version: FortiGate-{vshow.model_name(s).replace('FortiGate ', '').split()[0]} v7.4.4,build2662 (simulated)\n"
                f"Serial-Number: FG{__import__('zlib').crc32(s.device.name.encode()) % 10**10:010d}\nHostname: {_host(s)}\nOperation Mode: NAT\n"
                f"Current virtual domain: root\nMax number of virtual domains: 10\nVirtual domain configuration: disable\n"
                f"System time: {vshow.clock_text(s, 'unix')}\nLast reboot reason: power cycle\n")
    if low in ("get system interface", "get system interface physical"):
        out = []
        for i in s.device.interfaces.values():
            ip = f"{i.ips[0].ip} {i.ips[0].netmask}" if i.ips else "0.0.0.0 0.0.0.0"
            out.append(f"== [ {i.name} ]\nname: {i.name}   mode: static    ip: {ip}   status: {'up' if i.enabled else 'down'}    "
                       f"netbios-forward: disable    type: {'vlan' if isinstance(i, SubInterface) else 'loopback' if i.virtual else 'physical'}   link-status: {'up' if i.is_up else 'down'}")
        return "\n".join(out) + "\n"
    if w[:2] == ["show", "full-configuration"]:
        w, low = ["show", *w[2:]], " ".join(["show", *w[2:]]).lower()
    if low.startswith("show system interface"):
        return _fg_show(s, ("system", "interface"), w[3] if len(w) > 3 and w[0] == "show" else None)
    if low.startswith("show router static"):
        return _fg_show(s, ("router", "static"))
    if w[0] in ("show", "get") and len(w) >= 3 and tuple(w[1:3]) in {p[:2] for p in _FG_TABLES} and not low.startswith(("get router info", "get system performance")):
        return _fg_show(s, tuple(w[1:3]))
    if low in ("get router info routing-table all", "get router info routing-table details"):
        out = ["Codes: K - kernel, C - connected, S - static, R - RIP, B - BGP", "       O - OSPF, IA - OSPF inter area", "",
               "Routing table for VRF=0"]
        code = {"connected": "C", "static": "S", "ospf": "O", "ebgp": "B", "ibgp": "B", "rip": "R"}
        for r in _routes(s):
            c = code.get(r["source"], "K") + ("*" if r["prefix"] == "0.0.0.0/0" else "")
            if r["next_hop"]:
                out.append(f"{c:<8}{r['prefix']} [{r['ad']}/{r['metric']}] via {r['next_hop']}, {r['iface'] or ''}")
            else:
                out.append(f"{c:<8}{r['prefix']} is directly connected, {r['iface']}")
        return "\n".join(out) + "\n"
    if low == "get router info bgp summary":
        p = s._proc("bgp")
        return "" if p is None else s._cisco_show("show ip bgp summary")
    if low == "get router info ospf neighbor":
        return "" if s._proc("ospf") is None else s._cisco_show("show ip ospf neighbor")
    if low == "get system performance status":
        return ("CPU states: 0% user 0% system 0% nice 100% idle 0% iowait 0% irq 0% softirq\n"
                "Memory: 8000000k total, 1200000k used (15.0%), 6800000k free (85.0%)\n"
                f"Uptime: {vshow.uptime(s) // 86400} days,  {vshow.uptime(s) % 86400 // 3600} hours,  {vshow.uptime(s) % 3600 // 60} minutes\n")
    if low.startswith(("diagnose sys session list", "get system session list")):
        rows = s.device.nat_rows() if hasattr(s.device, "nat_rows") else []
        if low.startswith("get"):
            return "PROTO   EXPIRES   SOURCE(SNAT)    DESTINATION(DNAT)\n" + "".join(f"{r['proto']:<7} -         {r['inside']:<15} {r['outside']}\n" for r in rows)
        return f"total session {len(rows)}\n"
    if low in ("get system arp", "diagnose ip arp list"):
        rows = sorted(getattr(s.device, "arp_table", {}).items())
        if low.startswith("diagnose"):
            return "".join(f"index={n} ifname={ifn} {ip} {mac} state=00000002 use=0 confirm=0 update=0 ref=1\n" for n, (ip, (mac, ifn)) in enumerate(rows))
        return "Address           Age(min)   Hardware Addr      Interface\n" + "".join(f"{ip!s:<17} 0          {mac!s:<18} {ifn}\n" for ip, (mac, ifn) in rows)
    if low == "get hardware status":
        return (f"Model name: {vshow.model_name(s).replace(' ', '-', 1)}\n"
                "ASIC version: not available\nCPU: NetGeo virtual CPU\nRAM: 8000 MB\nHard disk: not available\n"
                f"Network Card chipset: NetGeo virtual NIC ({len(s.device.interfaces)} ports)\n")
    if low == "get system ha status":
        return "HA Health Status: not configured\nNetGeo: FortiGate HA is not simulated; this unit runs standalone\n"
    if low == "diagnose sys top":
        up = vshow.uptime(s)
        return (f"Run Time:  {up // 86400} days, {up % 86400 // 3600} hours and {up % 3600 // 60} minutes\n"
                "0U, 0S, 100I, 0WA, 0HI, 0SI, 0ST; 8000T, 6800F\nNetGeo: the simulated unit has no processes to list\n")
    if low == "execute reboot":
        return "NetGeo: reboot is not simulated; use Stop and Play on the toolbar to restart the node\n"
    if low.startswith("get hardware nic ") and len(w) == 4:
        i = s.device.interfaces.get(w[3])
        if i is None:
            return _fg_err(w[3])
        return f"Name: {i.name}\nCurrent_HWaddr: {i.mac}\nLink: {'up' if i.is_up else 'down'}\nSpeed: {vshow.speed_mbps(i)}Mbps\nDuplex: Full\n"
    if w[0] == "execute" and len(w) >= 3 and w[1] == "ping":
        return _linux_ping(w[2], _ping(s, w[2]), "fortios")
    if w[0] == "execute" and len(w) >= 3 and w[1] == "traceroute":
        return _trace(s, w[2])
    if w[0] in ("get", "show", "execute", "diagnose", "config"):
        return _fg_err(w[min(1, len(w) - 1)] if len(w) > 1 else w[0])
    return "Unknown action 0\n"


def _fg_cfg(s: CliSession, line: str, w: list[str]) -> str:
    path = tuple(s.fg_path)
    if w[0] == "end":
        out = _fg_cfg(s, "next", ["next"]) if s.fg_edit is not None else ""  # `end` inside an entry saves it too
        s.fg_path, s.fg_edit = list(path[:2]) if path[:2] in _FG_NESTED and len(path) > 2 else [], None
        return out
    if w[0] == "config" and path in _FG_NESTED and len(w) > 1:
        if w[1] not in _FG_NESTED[path]:
            return f"NetGeo: 'config {' '.join(w[1:])}' of router {path[1]} is not simulated\n" + _fg_err(w[1])
        s.fg_path = [*path, w[1]]
        if w[1] == "redistribute":  # `config redistribute "connected"`: the source is part of the path
            src = w[2].strip('"') if len(w) > 2 else ""
            if src != "connected":
                s.fg_path = list(path)
                return "NetGeo: only 'connected' routes are redistributed in the simulation\n" + _fg_err(src or "redistribute")
            s.fg_edit = src
            s.fg_was = s.fg_cfg.get((tuple(s.fg_path), src))
            s.fg_cfg.setdefault((tuple(s.fg_path), src), {})
        return ""
    if w[0] == "abort":
        if s.fg_edit is not None:  # the unsaved entry goes back to what it was
            s.fg_cfg.pop((path, s.fg_edit), None)
            if s.fg_was is not None:
                s.fg_cfg[(path, s.fg_edit)] = s.fg_was
        s.fg_path, s.fg_edit = [], None
        return ""
    if w[0] == "edit" and len(w) == 2 and path not in _FG_SINGLE:
        s.fg_edit = w[1].strip('"')
        was = s.fg_cfg.get((path, s.fg_edit))
        s.fg_was = None if was is None else dict(was)
        s.fg_cfg.setdefault((path, s.fg_edit), {})
        return ""
    if w[0] == "next" and s.fg_edit is not None:
        err = _fg_apply(s, path, s.fg_edit)
        s.fg_edit = None
        return err or (_NOT_ENFORCED if path in _FG_UNENFORCED else "")  # founder rule: never accepted silently
    if w[0] in ("set", "unset", "append") and len(w) >= 2 and (s.fg_edit is not None or path in _FG_SINGLE):
        key = (path, s.fg_edit if path not in _FG_SINGLE else "")
        ent = s.fg_cfg.setdefault(key, {})
        if w[0] == "unset":
            ent.pop(w[1], None)
            if path == ("system", "interface") and w[1] in ("ip", "status"):
                ent[w[1]] = "0.0.0.0 0.0.0.0" if w[1] == "ip" else "up"  # its default, applied by next/end
        elif len(w) < 3:
            return "Command fail. Return code -61\n"
        else:
            ent[w[1]] = " ".join(w[2:]) if w[0] == "set" else (ent.get(w[1], "") + " " + " ".join(w[2:])).strip()
        if path in _FG_SINGLE:
            return _fg_apply(s, path, "")
        return ""
    if w[0] == "show":
        return _fg_show(s, path, s.fg_edit)
    if w[0] == "get" and s.fg_edit is not None:
        ent = s.fg_cfg.get((path, s.fg_edit), {})
        return "".join(f"{k:<20}: {v}\n" for k, v in ent.items())
    if w[0] == "delete" and len(w) == 2:
        key = w[1].strip('"')
        if path == ("system", "interface"):
            i = s.device.interfaces.get(key)
            if isinstance(i, SubInterface):
                s.device.interfaces.pop(key).release()
                s.device.sync_connected_routes()
            elif i is None or not i.virtual:
                return "NetGeo: only a loopback or VLAN interface can be deleted\nCommand fail. Return code -61\n"
            _drop_loopback(s, key)
        s.fg_cfg.pop((path, key), None)
        if path == ("router", "static"):
            _set_static(s, w[1], None, None, None)
        if path == ("firewall", "policy"):
            _fg_nat(s)
        if path[:2] in _FG_NESTED and isinstance(s.device, Router):
            cfgsim.apply_routing(s, _fg_frr(s))
        return ""
    return _fg_err(w[0])


def _src_nets(words: list[str]) -> list[IPv4Network] | None:
    """Prefixes named by a rule's source; None when it is any/all or names objects the sim does not resolve."""
    try:
        nets = [IPv4Network(x.strip('"'), strict=False) for x in words]
    except ValueError:
        return None
    return nets or None


def _nat_on(s: CliSession, out: str | None, inside: list[str] | None, src: list[IPv4Network] | None) -> None:
    """Source NAT (PAT) on ``out``; ``inside`` None means every other addressed port."""
    d = s.device
    if not isinstance(d, Router):
        return
    if out not in d.interfaces:
        d.disable_nat()
        return
    d.enable_nat([n for n in (inside if inside is not None else [n for n, i in d.interfaces.items() if i.ips]) if n != out], out)
    d.nat_sources = src


def _fg_nat(s: CliSession) -> None:
    """FortiOS: the first accept policy with ``set nat enable`` translates srcintf -> dstintf. shortcut: one outside port per
    device and address objects other than literal prefixes count as all, upgrade with per-policy NAT."""
    pol = next((e for (p, _k), e in s.fg_cfg.items() if p == ("firewall", "policy") and e.get("status") != "disable"  # table order
                and e.get("nat") == "enable" and e.get("action", "accept") == "accept"), None)
    if pol is None:
        _nat_on(s, None, None, None)
        return
    _nat_on(s, pol.get("dstintf", "").strip('"'), [x.strip('"') for x in pol.get("srcintf", "").split()],
            _src_nets(pol.get("srcaddr", "").split()))


def _fg_apply(s: CliSession, path: tuple, key: str) -> str:
    if path == ("firewall", "policy"):
        _fg_nat(s)
    ent = s.fg_cfg.get((path, key), {})
    if path == ("system", "interface") and ent.get("vlanid", "").isdigit() and isinstance(s.device, Router):
        s.net.add_subif(s.device, key, ent.get("interface", "").strip('"'), int(ent["vlanid"]))
    if path == ("system", "interface") and key not in s.device.interfaces:
        if ent.get("type") != "loopback":
            s.fg_cfg.pop((path, key), None)
            return (f"NetGeo: interface '{key}' does not exist; 'set type loopback', or 'set interface' to a port of this device with "
                    "'set vlanid', creates one here\nCommand fail. Return code -61\n")
        _loopback(s, key)
    if path == ("system", "interface") and "ip" in ent:
        parts = ent["ip"].split()
        cidr = parts[0] if "/" in parts[0] else f"{parts[0]}/{parts[1]}" if len(parts) > 1 else None
        if cidr is None or _set_ip(s, key, None if cidr.startswith("0.0.0.0/") else cidr):
            return "value parse error before 'ip'\nCommand fail. Return code -651\n"
        if cidr.startswith("0.0.0.0/"):
            del ent["ip"]
    if path == ("system", "interface") and "status" in ent:
        s.device.interfaces[key].enabled = ent.pop("status") != "down"  # the port holds the state, not this text
    if path == ("router", "static"):
        dst = ent.get("dst", "0.0.0.0 0.0.0.0").split()
        net = dst[0] if "/" in dst[0] else f"{dst[0]}/{dst[1] if len(dst) > 1 else '0.0.0.0'}"
        if _set_static(s, key, net, ent.get("gateway"), ent.get("device", "").strip('"') or None, ent.get("distance", "10")):
            return "Command fail. Return code -651\n"
    if path[:2] in _FG_NESTED and isinstance(s.device, Router):
        cfgsim.apply_routing(s, _fg_frr(s))
    if path == ("system", "global") and "hostname" in ent:
        s.fw_host = ent["hostname"].strip('"')
    return ""


def _fg_show(s: CliSession, path: tuple, only: str | None = None) -> str:
    out = [f"config {' '.join(path)}"]
    if path in _FG_SINGLE:
        out += [f"    set {k} {v}" for k, v in s.fg_cfg.get((path, ""), {}).items()]
        for sub in _FG_NESTED.get(path, ()):
            if sub == "redistribute":
                for (p, k), e in s.fg_cfg.items():
                    if p == (*path, sub):
                        out += [f'    config redistribute "{k}"', *(f"        set {a} {v}" for a, v in e.items()), "    end"]
            elif any(p == (*path, sub) for p, _ in s.fg_cfg):
                out += [f"    config {sub}", *("    " + ln for ln in _fg_show(s, (*path, sub)).splitlines()[1:])]
    else:
        keys = [k for (p, k) in s.fg_cfg if p == path and only in (None, k)]
        if path == ("system", "interface"):
            keys = [n for n in s.device.interfaces if only in (None, n)]
        for k in keys:
            ent = dict(s.fg_cfg.get((path, k), {}))
            if path == ("system", "interface"):
                i = s.device.interfaces[k]
                if i.ips:
                    ent["ip"] = f"{i.ips[0].ip} {i.ips[0].netmask}"
                if not i.enabled:
                    ent["status"] = "down"
                ent.setdefault("vdom", '"root"')
                ent.setdefault("type", "vlan" if isinstance(i, SubInterface) else "loopback" if i.virtual else "physical")
            out.append(f"    edit {k if k.isdigit() else repr(k).replace(chr(39), chr(34))}")
            out += [f"        set {a} {v}" for a, v in ent.items()]
            out.append("    next")
    out.append("end")
    return "\n".join(out) + "\n"


# =============================== PAN-OS ============================================
def pa_start(s: CliSession) -> None:
    s.pa_run, s.pa_cand, s.pa_jobs = [], None, 1
    stored = _stored(s)
    if stored:
        up = {n: i.enabled for n, i in s.device.interfaces.items()}  # the node's own admin state wins over the stored text
        s.pa_run = [ln.split()[1:] for ln in stored if ln.startswith("set ")]
        _pa_apply(s, [], s.pa_run)
        for n, on in up.items():
            s.device.interfaces[n].enabled = on
        s.pa_run = [c for c in s.pa_run if c[4:5] != ["link-state"]] + _pa_down(s)
        return
    s.pa_run.append(["deviceconfig", "system", "hostname", s.device.name])
    for i in s.device.interfaces.values():
        s.pa_run += [["network", "interface", "ethernet", i.name, "layer3", "ip", str(ip)] for ip in i.ips]
    for n, (dst, gw, _dev) in enumerate(_static_rows(s), 1):
        s.pa_run.append(["network", "virtual-router", "default", "routing-table", "ip", "static-route", f"route{n}",
                         "destination", dst, "nexthop", "ip-address", gw])
    s.pa_run += _pa_down(s)
    _adopt_statics(s, "route")


def _pa_down(s: CliSession) -> list[list[str]]:
    return [["network", "interface", "ethernet", i.name, "link-state", "down"] for i in s.device.interfaces.values() if not i.enabled and not i.virtual and not isinstance(i, SubInterface)]


def pa_text(s: CliSession) -> str:
    """Committed PAN-OS configuration as ``set`` commands (cliwriteback / Export, N-54/N-55)."""
    return "".join(f"set {' '.join(c)}\n" for c in s.pa_run)


def pa_prompt(s: CliSession) -> str:
    return f"admin@{_host(s)}{'#' if s.pa_cand is not None else '>'} "


def pa_run(s: CliSession, line: str) -> str:
    w = line.split()
    low = " ".join(w)
    if s.pa_cand is not None:
        if w[0] == "exit" or w[0] == "quit":
            dirty = s.pa_cand != s.pa_run   # shortcut: no y/n prompt, uncommitted changes are discarded
            s.pa_cand = None
            return ("Discarding uncommitted changes\n" if dirty else "") + "Exiting configuration mode\n"
        if w[0] == "set" and len(w) >= 3:
            s.pa_cand = [c for c in s.pa_cand if not _pa_same(c, w[1:])] + [w[1:]]
            return _NOT_ENFORCED if w[1] == "rulebase" or w[1:3] == ["zone"] or "zone" in w[1:4] else ""
        if w[0] == "delete" and len(w) >= 2:
            s.pa_cand = [c for c in s.pa_cand if c[: len(w) - 1] != w[1:]]
            return ""
        if w[0] == "commit":
            if err := _no_port(s, s.pa_run, s.pa_cand, 3):
                return err
            s.pa_jobs += 1
            _pa_apply(s, s.pa_run, s.pa_cand)
            s.pa_run = [list(c) for c in s.pa_cand]
            return (f"Commit job {s.pa_jobs} is in progress. Use Ctrl+C to return to command prompt\n"
                    "..........55%.....100%\nConfiguration committed successfully\n" + _pa_unsim(s.pa_run))
        if w[0] == "show":
            return _pa_tree([c for c in s.pa_cand if c[: len(w) - 1] == w[1:]])
        if w[0] == "run" and len(w) > 1:
            return _pa_op(s, w[1:], " ".join(w[1:]))
        if w[0] in ("edit", "up", "top"):
            return "[edit]\n"
        return "Unknown command: " + w[0] + "\n[edit]\n"
    if low == "configure":
        s.pa_cand = [list(c) for c in s.pa_run]
        return "Entering configuration mode\n[edit]\n"
    return _pa_op(s, w, low)


def _pa_same(a: list[str], b: list[str]) -> bool:
    """Single-valued leaves are replaced (hostname, ip of the same interface, nexthop of the same route)."""
    return len(a) == len(b) and a[:-1] == b[:-1]


def _pa_unit(c: list[str]) -> list[str]:
    """``network interface ethernet P layer3 units P.N ip|tag X`` as a line about the port ``P.N``."""
    return [*c[:3], c[6], "layer3", *c[7:]] if c[:3] == ["network", "interface", "ethernet"] and c[4:6] == ["layer3", "units"] and len(c) > 6 else c


def _pa_apply(s: CliSession, old: list[list[str]], cfg: list[list[str]]) -> None:
    units = {c[6]: (c[3], int(c[8])) for c in cfg if c[:3] == ["network", "interface", "ethernet"] and c[4:6] == ["layer3", "units"]
             and c[7:8] == ["tag"] and len(c) == 9 and c[8].isdigit()}
    old, cfg = [_pa_unit(c) for c in old], [_pa_unit(c) for c in cfg]
    if isinstance(s.device, Router):
        _keep_subifs(s, units)
    for c in old:   # what the commit deleted leaves the sim first
        if c in cfg:
            continue
        if c[:3] == ["network", "interface", "ethernet"] and c[4:6] == ["layer3", "ip"]:
            _set_ip(s, c[3], None)
        if c[:3] == ["network", "interface", "ethernet"] and c[4:5] == ["link-state"] and c[3] in s.device.interfaces:
            s.device.interfaces[c[3]].enabled = True
        if c[:4] == ["network", "interface", "loopback", "units"] and len(c) > 4 and not any(n[:5] == c[:5] for n in cfg):
            _drop_loopback(s, c[4])
    routes: dict[str, dict] = {}
    for c in cfg:
        if c[:3] == ["network", "interface", "ethernet"] and len(c) == 6 and c[4] == "link-state" and c[3] in s.device.interfaces:
            s.device.interfaces[c[3]].enabled = c[5] != "down"
        if c[:3] == ["deviceconfig", "system", "hostname"] and len(c) == 4:
            s.fw_host = c[3]
        if c[:3] == ["network", "interface", "ethernet"] and len(c) >= 7 and c[4:6] == ["layer3", "ip"]:
            _set_ip(s, c[3], c[6])
        if c[:4] == ["network", "interface", "loopback", "units"] and len(c) == 7 and c[5] == "ip":
            _loopback(s, c[4])
            _set_ip(s, c[4], c[6])
        if c[:2] == ["network", "virtual-router"] and "static-route" in c:
            i = c.index("static-route")
            name, rest = c[i + 1], c[i + 2:]
            kv = dict(itertools.pairwise(rest))
            dst = kv.get("destination")
            gw = kv.get("ip-address")
            if dst or gw or "admin-dist" in kv:   # destination and next hop may come from separate `set` lines
                routes.setdefault(name, {}).update({k: v for k, v in (("dst", dst), ("gw", gw), ("dev", kv.get("interface")), ("dist", kv.get("admin-dist"))) if v})
    routes = {n: r for n, r in routes.items() if r.get("dst")}
    if isinstance(s.device, Router):
        cfgsim.apply_routing(s, _pa_frr(cfg))
    zones = {c[1]: c[4:] for c in cfg if c[:1] == ["zone"] and c[2:4] == ["network", "layer3"]}
    rule = next((c for c in cfg if c[:3] == ["rulebase", "nat", "rules"] and "source-translation" in c and "interface" in c[:-1]), None)
    if rule is None:
        _nat_on(s, None, None, None)
    else:
        name = rule[3]
        body = [t for c in cfg if c[:4] == ["rulebase", "nat", "rules", name] for t in c[4:]]
        kv = dict(itertools.pairwise(body))
        src = [t for c in cfg if c[:5] == ["rulebase", "nat", "rules", name, "source"] for t in c[5:6]]
        _nat_on(s, rule[rule.index("interface") + 1], zones.get(kv.get("from", ""), []), _src_nets([x for x in src if x != "any"]))
    for name in [n for n in s.__dict__.get("fw_routes", {}) if n not in routes]:
        _set_static(s, name, None, None, None)
    for name, r in routes.items():
        _set_static(s, name, r["dst"], r.get("gw"), r.get("dev"), r.get("dist", "10"))


def _pa_unsim(cfg: list[list[str]]) -> str:
    """Routing statements the commit keeps but the simulation has no model for: said, never accepted silently."""
    odd = sorted({c[4] for c in cfg if c[:2] == ["network", "virtual-router"] and c[3:4] == ["protocol"] and len(c) > 4} - {"ospf", "bgp", "redist-profile"})
    return f"NetGeo: routing protocol {', '.join(odd)} is stored but not simulated\n" if odd else ""


def _pa_frr(cfg: list[list[str]]) -> list[str]:
    """``network virtual-router VR protocol ospf|bgp|redist-profile`` -> the statements :func:`cfgsim.apply_routing` reads."""
    ospf, ifs, bgp, on, asn = [], [], [], {}, None
    peers: dict[str, dict[str, str]] = {}
    connect = {c[5] for c in cfg if c[:2] == ["network", "virtual-router"] and c[3:5] == ["protocol", "redist-profile"] and c[6:] == ["filter", "type", "connect"]}
    for c in cfg:
        if c[:2] != ["network", "virtual-router"] or c[3:4] != ["protocol"] or c[4:5] not in (["ospf"], ["bgp"]):
            continue
        kind, r = c[4], [x.strip('"') for x in c[5:]]
        if r[:1] == ["enable"]:
            on[kind] = r[1:] == ["yes"]
        elif r[:1] == ["router-id"] and len(r) == 2:
            (ospf if kind == "ospf" else bgp).append(f" {'bgp ' if kind == 'bgp' else ''}router-id {r[1]}")
        elif kind == "ospf" and r[:1] == ["area"] and r[2:3] == ["interface"] and len(r) == 6:
            if r[4:] == ["enable", "yes"]:
                ifs += [f"interface {r[3]}", f" ip ospf 1 area {r[1]}"]
            elif r[4:] == ["passive", "yes"]:
                ospf.append(f" passive-interface {r[3]}")
            elif r[4] == "metric":
                ifs += [f"interface {r[3]}", f" ip ospf cost {r[5]}"]
        elif r[:1] == ["local-as"] and len(r) == 2:
            asn = r[1]
        elif r[:1] == ["peer-group"] and r[2:3] == ["peer"] and len(r) > 5:
            peers.setdefault(r[3], {})[r[4]] = r[-1]
        elif r[:1] == ["redist-rules"] and r[-2:] == ["enable", "yes"]:
            bgp.append(" redistribute connected" if r[1] in connect else f" network {r[1]}")
    bgp += [f" neighbor {p['peer-address']} remote-as {p['peer-as']}" for p in peers.values() if {"peer-address", "peer-as"} <= p.keys() and p.get("enable") != "no"]
    return (["router ospf", *ospf, *ifs] if on.get("ospf") else []) + ([f"router bgp {asn}", *bgp] if on.get("bgp") and asn else [])


def _pa_tree(cfg: list[list[str]]) -> str:
    tree: dict = {}
    for c in cfg:
        node = tree
        for t in c[:-1]:
            node = node.setdefault(t, {})
        node[c[-1]] = None
    out: list[str] = []

    def walk(n: dict, d: int) -> None:
        for k, v in n.items():
            if isinstance(v, dict) and len(v) == 1 and next(iter(v.values())) is None:
                out.append(f"{'  ' * d}{k} {next(iter(v))};")
            elif isinstance(v, dict):
                out.append(f"{'  ' * d}{k} {{")
                walk(v, d + 1)
                out.append(f"{'  ' * d}}}")
            else:
                out.append(f"{'  ' * d}{k};")
    walk(tree, 0)
    return "\n".join(out) + "\n[edit]\n" if out else "[edit]\n"


def _pa_op(s: CliSession, w: list[str], low: str) -> str:
    if low == "show system info":
        mgmt = next((i for i in s.device.interfaces.values() if i.ips), None)
        return (f"hostname: {_host(s)}\nip-address: {mgmt.ips[0].ip if mgmt else 'unknown'}\n"
                f"netmask: {mgmt.ips[0].netmask if mgmt else 'unknown'}\nmodel: {vshow.model_name(s).split()[2] if len(vshow.model_name(s).split()) > 2 else 'PA'}\n"
                f"serial: 0{__import__('zlib').crc32(s.device.name.encode()) % 10**11:011d}\nsw-version: 11.1.0 (simulated)\n"
                f"uptime: {vshow.uptime(s) // 86400} days, {vshow.uptime(s) % 86400 // 3600}:{vshow.uptime(s) % 3600 // 60:02d}:{vshow.uptime(s) % 60:02d}\n"
                "operational-mode: normal\n")
    if low in ("show interface all", "show interface hardware", "show interface logical"):
        out = ["total configured hardware interfaces: " + str(len(s.device.interfaces)), "",
               "name                    id    speed/duplex/state            mac address", "-" * 80]
        out += [f"{i.name:<23} {n + 16:<5} {('ukn/ukn/' + ('up' if i.is_up else 'down')):<29} {i.mac}" for n, i in enumerate(s.device.interfaces.values())]
        out += ["", "name                id    vsys zone             forwarding               tag    address", "-" * 80]
        out += [f"{i.name:<19} {n + 16:<5} 1    {'':<16} {'vr:default' if i.ips else 'N/A':<24} {getattr(i, 'vlan', None) or 0:<6} {i.ips[0] if i.ips else 'N/A'}"
                for n, i in enumerate(s.device.interfaces.values())]
        return "\n".join(out) + "\n"
    if len(w) == 3 and w[:2] == ["show", "interface"]:
        i = s.device.interfaces.get(w[2])
        if i is None:
            return "Server error : interface name not found\n"
        return (f"--------------------------------------------------------------------------------\nName: {i.name}, ID: 16\n"
                f"Link status:\n  Runtime link speed/duplex/state: {vshow.speed_mbps(i) or 'unknown'}/full/{'up' if i.is_up else 'down'}\n"
                f"MAC address:\n  Port MAC address {i.mac}\nOperation mode: layer3\nVirtual router default\n"
                f"Interface IP address: {i.ips[0] if i.ips else 'N/A'}\n")
    if low in ("show routing route", "show routing route type static", "show routing fib"):
        out = ["flags: A:active, ?:loose, C:connect, H:host, S:static, ~:internal, R:rip, O:ospf, B:bgp,",
               "       Oi:ospf intra-area, Oo:ospf inter-area, O1:ospf ext-type-1, O2:ospf ext-type-2, E:ecmp, M:multicast", "",
               "VIRTUAL ROUTER: default (id 1)", "  ==========", "destination                                 nexthop                                 metric flags      age   interface          next-AS"]
        flag = {"connected": "A C", "static": "A S", "ospf": "A Oi", "ebgp": "A B", "ibgp": "A B", "rip": "A R"}
        for r in _routes(s):
            if "static" in low and r["source"] != "static":
                continue
            out.append(f"{r['prefix']:<43} {r['next_hop'] or (r['iface'] and '0.0.0.0') or '':<39} {r['metric']:<6} {flag.get(r['source'], 'A ~'):<10} {'':<5} {r['iface'] or '':<18}")
        return "\n".join(out) + f"\ntotal routes shown: {len(_routes(s))}\n"
    if low == "show routing summary":
        rows = _routes(s)
        return f"VIRTUAL ROUTER: default (id 1)\n  ==========\n  Route Table:\n    All Routes:          {len(rows)}\n    Active Routes:       {len(rows)}\n"
    if low.startswith("show routing protocol bgp"):
        return "" if s._proc("bgp") is None else s._cisco_show("show ip bgp summary")
    if w[:2] == ["ping", "host"] and len(w) >= 3:
        return _linux_ping(w[2], _ping(s, w[2]), "panos")
    if w[:2] == ["traceroute", "host"] and len(w) >= 3:
        return _trace(s, w[2])
    if low == "show clock":
        return vshow.clock_text(s, "unix") + "\n"
    if low.startswith("show session all"):
        return "--------------------------------------------------------------------------------\nNo Active Sessions\n"
    if low.startswith("show arp"):
        rows = sorted(getattr(s.device, "arp_table", {}).items())
        return ("maximum of entries supported :      2500\ndefault timeout:                     1800 seconds\n"
                f"total ARP entries in table :        {len(rows)}\n\ninterface         ip address      hw address        port              status   ttl\n"
                "--------------------------------------------------------------------------------\n"
                + "".join(f"{ifn:<17} {ip!s:<15} {mac!s:<17} {ifn:<17} c        1800\n" for ip, (mac, ifn) in rows))
    if low == "show jobs all":
        return "Enqueued              Dequeued           ID  PositionInQ                              Type                         Status Result Completed\n" + \
            "".join(f"{'':<21} {'':<18} {n:<3} {'':<40} Commit                       FIN    OK     {vshow.clock_text(s, 'unix')}\n" for n in range(2, s.pa_jobs + 1))
    if low == "show config running":
        return _pa_tree(s.pa_run).replace("[edit]\n", "")
    if low in ("show running security-policy", "show running nat-policy"):
        key = "security" if "security" in low else "nat"
        rules = [c for c in s.pa_run if c[:3] == ["rulebase", key, "rules"] and len(c) > 3]
        return _pa_tree(rules).replace("[edit]\n", "") + _NOT_ENFORCED if rules else ""
    if low == "request restart system":
        return "NetGeo: restart is not simulated; use Stop and Play on the toolbar to restart the node\n"
    if w[0] in ("exit", "quit"):
        return ""
    return f"Unknown command: {w[0] if w[0] not in ('show', 'ping', 'traceroute', 'request', 'clear', 'test', 'debug') else ' '.join(w[:2])}\n"


# =============================== VyOS ==============================================
def vy_start(s: CliSession) -> None:
    s.vy_run, s.vy_cand = [], None
    if stored := _stored(s):
        up = {n: i.enabled for n, i in s.device.interfaces.items()}  # the node's own admin state wins over the stored text
        s.vy_run = [[w.strip("'") for w in ln.split()[1:]] for ln in stored if ln.startswith("set ")]
        _vy_apply(s, [], s.vy_run)
        for n, on in up.items():
            s.device.interfaces[n].enabled = on
        s.vy_run = [c for c in s.vy_run if c[:1] != ["interfaces"] or c[3:] != ["disable"]] + _vy_down(s)
        return
    if s.runcfg is not None:   # config-gen's set-command render is the running config
        s.vy_run = [[w.strip("'") for w in ln.split()[1:]] for ln in s.runcfg.lines if ln.startswith("set ")]
        host = next((c[2] for c in s.vy_run if c[:2] == ["system", "host-name"] and len(c) == 3), None)
        if host:
            s.fw_host = host
        s.vy_run += [c for c in _vy_down(s) if c not in s.vy_run]
        return
    for i in s.device.interfaces.values():
        for ip in (*i.ips, *i.ips6):
            s.vy_run.append(["interfaces", "ethernet" if i.name.startswith("eth") else "loopback", i.name, "address", str(ip)])
    s.vy_run += [["protocols", "static", "route", dst, "next-hop", gw] for dst, gw, _dev in _static_rows(s)]
    s.vy_run += [["system", "host-name", s.device.name], *_vy_down(s)]


def _vy_down(s: CliSession) -> list[list[str]]:
    return [["interfaces", "ethernet", i.name, "disable"] for i in s.device.interfaces.values() if not i.enabled and not i.virtual and not isinstance(i, SubInterface)]


def vy_text(s: CliSession) -> str:
    return "".join(f"set {' '.join(c)}\n" for c in s.vy_run)


def vy_prompt(s: CliSession) -> str:
    return f"vyos@{_host(s)}{'# ' if s.vy_cand is not None else ':~$ '}"


def vy_run(s: CliSession, line: str) -> str:
    w = line.split()
    if s.vy_cand is not None:
        if w[0] == "set" and len(w) >= 3:
            if w[1] not in ("interfaces", "protocols", "system", "service", "firewall", "nat", "policy", "vrf", "high-availability", "vpn"):
                return f"\n  Configuration path: [{w[1]}] is not valid\n  Set failed\n\n"
            if not any(c == w[1:] for c in s.vy_cand):
                multi = w[1:3] == ["interfaces", "ethernet"] and "address" in w
                s.vy_cand = [c for c in s.vy_cand if multi or not _pa_same(c, w[1:])] + [w[1:]]
            return ""
        if w[0] == "delete" and len(w) >= 2:
            n = len(s.vy_cand)
            s.vy_cand = [c for c in s.vy_cand if c[: len(w) - 1] != w[1:]]
            return "" if len(s.vy_cand) != n else "\n  Nothing to delete (the specified node does not exist)\n\n"
        if w[0] == "commit":
            if s.vy_cand == s.vy_run:
                return "No configuration changes to commit\n"
            if err := _no_port(s, s.vy_run, s.vy_cand, 2):
                return err
            _vy_apply(s, s.vy_run, s.vy_cand)
            s.vy_run = [list(c) for c in s.vy_cand]
            return ""
        if w[0] == "save":
            s.device.startup_config = _pa_tree(s.vy_run).replace("[edit]\n", "")
            return "Saving configuration to '/config/config.boot'...\nDone\n"
        if w[0] == "compare":
            add = [c for c in s.vy_cand if c not in s.vy_run]
            rem = [c for c in s.vy_run if c not in s.vy_cand]
            return "".join(f"+ {' '.join(c)}\n" for c in add) + "".join(f"- {' '.join(c)}\n" for c in rem) + "[edit]\n"
        if w[0] == "show":
            return _pa_tree([c for c in s.vy_cand if c[: len(w) - 1] == w[1:]])
        if w[0] in ("exit", "quit"):
            if s.vy_cand != s.vy_run and w[1:] != ["discard"]:
                return "Cannot exit: configuration modified.\nUse 'exit discard' to discard the changes and exit.\n[edit]\n"
            s.vy_cand = None
            return "exit\n"
        if w[0] == "run" and len(w) > 1:
            return _vy_op(s, w[1:])
        return f"\n  Invalid command: [{w[0]}]\n\n"
    if w[0] in ("configure", "conf"):
        s.vy_cand = [list(c) for c in s.vy_run]
        return "[edit]\n"
    return _vy_op(s, w)


def _vy_vif(c: list[str]) -> list[str]:
    """``interfaces ethernet eth0 vif 10 ...`` as a line about the port ``eth0.10``."""
    return [*c[:2], f"{c[2]}.{c[4]}", *c[5:]] if c[:1] == ["interfaces"] and c[3:4] == ["vif"] and len(c) > 4 else c


def _vy_apply(s: CliSession, old: list[list[str]], new: list[list[str]]) -> None:
    vifs = {(c[2], c[4]) for c in new if c[:1] == ["interfaces"] and c[3:4] == ["vif"] and len(c) > 4 and c[4].isdigit()}
    old, new = [_vy_vif(c) for c in old], [_vy_vif(c) for c in new]
    if isinstance(s.device, Router):
        _keep_subifs(s, {f"{port}.{vid}": (port, int(vid)) for port, vid in vifs})
    for c in old:
        if c in new:
            continue
        if c[:1] == ["interfaces"] and "address" in c:
            _set_ip(s, c[2], None)
            if c[2] in s.device.interfaces:
                s.device.interfaces[c[2]].ips6 = [ip for ip in s.device.interfaces[c[2]].ips6 if str(ip) != str(c[-1]).lower()]
        if c[:1] == ["interfaces"] and c[3:] == ["disable"] and c[2] in s.device.interfaces:
            s.device.interfaces[c[2]].enabled = True
        if c[:1] == ["interfaces"] and c[1:2] in (["loopback"], ["dummy"]) and len(c) > 2 and not any(n[:3] == c[:3] for n in new):
            _drop_loopback(s, c[2])
        if c[:3] == ["protocols", "static", "route"] and len(c) > 3 and isinstance(s.device, Router):
            for k in [k for k in s.__dict__.get("fw_routes", {}) if k.split()[0] == c[3]]:
                del s.fw_routes[k]
            s.device.routes = [r for r in s.device.routes if r.source != "static" or str(r.prefix) != c[3]]
    for c in new:
        if c[:1] == ["interfaces"] and c[3:] == ["disable"] and c[2] in s.device.interfaces:
            s.device.interfaces[c[2]].enabled = False
        if c[:1] == ["interfaces"] and len(c) == 5 and c[3] == "address":
            if c[1] in ("loopback", "dummy"):
                _loopback(s, c[2])
            i = s.device.interfaces.get(c[2])
            if i is not None and c[4] != "dhcp":
                try:
                    ip = parse_ip_interface6(c[4]) if ":" in c[4] else IPv4Interface(c[4])
                except ValueError:
                    continue
                have = "ips6" if ":" in c[4] else "ips"
                if ip not in getattr(i, have):
                    setattr(i, have, [*getattr(i, have), ip])
                    if isinstance(s.device, Router):
                        s.device.sync_connected_routes()
        if c[:3] == ["system", "host-name"] or (c[:2] == ["system", "host-name"] and len(c) == 3):
            s.fw_host = c[2]
        if c[:3] == ["protocols", "static", "route"] and len(c) >= 6 and c[4] == "next-hop":
            _set_static(s, f"{c[3]} {c[5]}", c[3], c[5], None, next((x[7] for x in new if x[:7] == [*c[:6], "distance"] and len(x) > 7), None))
    if isinstance(s.device, Router):
        cfgsim.apply_routing(s, _vy_frr(new))
    rules: dict[str, dict[str, str]] = {}
    for c in new:  # `nat source rule N outbound-interface name X` / `source address P` / `translation address masquerade`
        if c[:3] == ["nat", "source", "rule"] and len(c) > 5:
            r = rules.setdefault(c[3], {})
            if c[4] == "outbound-interface":
                r["out"] = c[-1]
            elif c[4:6] == ["source", "address"] and len(c) > 6:
                r["src"] = c[6]
            elif c[4:6] == ["translation", "address"]:
                r["nat"] = c[-1]
    hit = next((r for _n, r in sorted(rules.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0)
                if r.get("nat") == "masquerade" and r.get("out")), None)
    _nat_on(s, hit and hit["out"], None, hit and _src_nets([hit["src"]] if "src" in hit else []))


def _vy_frr(cmds: list[list[str]]) -> list[str]:
    """VyOS ``set protocols ospf|bgp`` paths -> the FRR statements :func:`cfgsim.apply_routing` reads (N-42; VyOS runs FRR)."""
    ospf: list[str] = []
    ifs: list[str] = []
    bgp: list[str] = []
    asn = None
    for c in cmds:
        r = c[2:]
        if c[:2] == ["protocols", "ospf"]:
            if r[:2] == ["parameters", "router-id"] and len(r) == 3:
                ospf.append(f" router-id {r[2]}")
            elif r[:1] == ["area"] and r[2:3] == ["network"] and len(r) == 4:
                ospf.append(f" network {r[3]} area {r[1]}")
            elif r[:1] == ["interface"] and len(r) == 4 and r[2] in ("area", "hello-interval", "dead-interval", "cost"):
                ifs += [f"interface {r[1]}", f" ip ospf 1 area {r[3]}" if r[2] == "area" else f" ip ospf {r[2]} {r[3]}"]
        elif c[:2] == ["protocols", "bgp"]:
            if r[:1] and r[0].isdigit():  # VyOS 1.3 `protocols bgp ASN ...`
                asn, r = r[0], r[1:]
            if r[:1] == ["system-as"] and len(r) == 2:
                asn = r[1]
            elif r[:2] == ["parameters", "router-id"] and len(r) == 3:
                bgp.append(f" bgp router-id {r[2]}")
            elif r[:1] == ["neighbor"] and r[2:3] == ["remote-as"] and len(r) == 4:
                bgp.append(f" neighbor {r[1]} remote-as {r[3]}")
            elif r[:3] == ["address-family", "ipv4-unicast", "network"] and len(r) == 4:
                bgp.append(f" network {r[3]}")
            elif r[:4] == ["address-family", "ipv4-unicast", "redistribute", "connected"]:
                bgp.append(" redistribute connected")
    on = any(c[:2] == ["protocols", "ospf"] for c in cmds)
    return (["router ospf", *ospf] if on else []) + ifs + ([f"router bgp {asn}", *bgp] if asn else [])


def _vy_op(s: CliSession, w: list[str]) -> str:
    low = " ".join(w)
    if low == "show interfaces":
        out = ["Codes: S - State, L - Link, u - Up, D - Down, A - Admin Down", "Interface    IP Address           S/L  Description",
               "---------    ----------           ---  -----------"]
        for i in s.device.interfaces.values():
            sl = ("u" if i.enabled else "A") + "/" + ("u" if i.is_up else "D")
            out.append(f"{i.name:<12} {str(i.ips[0]) if i.ips else '-':<20} {sl:<4} {vshow.iface_desc(s, i.name)}")
            out += [f"{'':<12} {ip!s:<20}" for ip in (*i.ips[1:], *i.ips6)]
        return "\n".join(out) + "\n"
    if len(w) == 4 and w[:2] == ["show", "interfaces"]:
        i = s.device.interfaces.get(w[3])
        if i is None:
            return f"\n  Invalid value: [{w[3]}]\n\n"
        return (f"{i.name}: <BROADCAST,MULTICAST,{'UP,LOWER_UP' if i.is_up else 'DOWN'}> mtu 1500 state {'UP' if i.is_up else 'DOWN'}\n"
                f"    link/ether {i.mac} brd ff:ff:ff:ff:ff:ff\n" + "".join(f"    inet {ip} scope global {i.name}\n" for ip in i.ips)
                + f"\n    RX:  bytes  packets\n    {i.counters.rx_bytes:>11} {i.counters.rx_frames:>8}\n    TX:  bytes  packets\n    {i.counters.tx_bytes:>11} {i.counters.tx_frames:>8}\n")
    if low in ("show configuration", "show configuration commands"):
        if low.endswith("commands"):
            return "".join(f"set {' '.join(c)}\n" for c in s.vy_run)
        return _pa_tree(s.vy_run).replace("[edit]\n", "")
    if low == "show system memory":
        return "Total: 8000\nFree:  6800\nUsed:  1200\nBuffers: 0\nCached: 0\n"
    if low == "show nat source translations":
        rows = s.device.nat_rows() if hasattr(s.device, "nat_rows") else []
        return "Pre-NAT src address   Post-NAT src address   Proto\n" + "".join(f"{r['inside']:<21} {r['outside']:<21} {r['proto']}\n" for r in rows)
    if low == "reboot":
        return "NetGeo: reboot is not simulated; use Stop and Play on the toolbar to restart the node\n"
    if low == "show version":
        return f"Version:          VyOS 1.4.0 (simulated)\nRelease train:    sagitta\nHostname:         {_host(s)}\nUptime:           {vshow.duration(vshow.uptime(s))}\n"
    if low == "show system uptime":
        return f" {vshow.clock_text(s, 'junos')[11:19]} up {vshow.duration(vshow.uptime(s))},  1 user,  load average: 0.00, 0.00, 0.00\n"
    if low in ("show log", "show log tail"):
        return f"{vshow.clock_text(s, 'junos')} {_host(s)} systemd[1]: Started VyOS commit daemon.\n"
    if w[0] == "ping" and len(w) >= 2:
        n = int(w[w.index("count") + 1]) if "count" in w[:-1] and w[w.index("count") + 1].isdigit() else 5
        return _linux_ping(w[1], _ping(s, w[1], n), "vyos")
    if w[0] == "traceroute" and len(w) >= 2:
        return _trace(s, w[1])
    if w[0] == "show" and len(w) > 1:   # FRR-backed tables (show ip route|bgp|ospf, show arp) are vtysh on a real VyOS
        out = s._cisco_show(low)
        return out if not out.startswith("% Invalid show") else f"\n  Invalid command: show [{w[1]}]\n\n"
    if w[0] == "exit":
        return ""
    return f"\n  Invalid command: [{w[0]}]\n\n"
