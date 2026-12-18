"""Shared pieces of the simulated Linux / Windows host shells (founder request 27 Nov).

Not a real OS: a per-session in-memory filesystem, a pipe/redirect splitter and thin helpers over the sim
(``Network.ping`` / ``traceroute`` / DNS / DHCP). The per-OS command tables live in :mod:`.linuxhost` and
:mod:`.winhost`; every number they print (TTL, RTT, MAC, uptime, listeners) comes from the simulator.
Output wording is our own, shaped like Ubuntu 22.04 (iproute2, iputils, coreutils) and Windows 11 cmd.

shortcut: the filesystem lives with the session, so a lab rebuild (topology change) resets it; persist it in
``Node.intent`` when students need files to survive.
"""
from __future__ import annotations

import re
import shlex
from datetime import datetime, timedelta
from ipaddress import IPv4Address, IPv6Address, ip_address
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession
    from engine.netstack.iface import Interface

BOOT_AGE_S = 300          # every host booted five minutes before simulated t=0
BOOT = datetime.now().replace(microsecond=0) - timedelta(seconds=BOOT_AGE_S)  # noqa: DTZ005 - local wall clock, as a host shows it (R19-19)


# =============================== filesystem ======================================
class Fs:
    """Case-aware tree of files (``str`` content) and directories (content ``None``)."""

    def __init__(self, win: bool) -> None:
        self.win = win
        self.sep = "\\" if win else "/"
        self.root = "C:\\" if win else "/"
        self.n: dict[str, list] = {}          # key -> [real path, content | None, mtime]
        self.dyn: dict = {}                   # key -> callable giving generated content until the file is written
        self.n[self.key(self.root)] = [self.root, None, BOOT]

    def key(self, p: str) -> str:
        return p.casefold() if self.win else p

    def norm(self, cwd: str, p: str) -> str:
        if self.win:
            p = p.replace("/", "\\")
            if p.startswith("\\"):
                p = "C:" + p
            absolute = bool(re.match(r"^[A-Za-z]:", p))
        else:
            absolute = p.startswith("/")
        out: list[str] = []
        for part in (p if absolute else cwd + self.sep + p).split(self.sep):
            if part in ("", "."):
                continue
            if part == ".." and len(out) > (1 if self.win else 0):
                out.pop()
            elif part != "..":
                out.append(part)
        if self.win:
            if not out:
                return self.root
            drive = out[0][:2].upper() + out[0][2:]
            return drive + "\\" + "\\".join(out[1:]) if len(out) > 1 else drive + "\\"
        return "/" + "/".join(out)

    def parent(self, p: str) -> str:
        head = p.rstrip(self.sep).rsplit(self.sep, 1)[0]
        return self.root if head in ("", "C:") else head

    def get(self, p: str):
        return self.n.get(self.key(p))

    def isdir(self, p: str) -> bool:
        e = self.get(p)
        return e is not None and e[1] is None

    def read(self, p: str) -> str | None:
        e = self.get(p)
        if e is None or e[1] is None:
            return None
        gen = self.dyn.get(self.key(p))
        return gen() if gen else e[1]

    def put(self, p: str, text: str, when: datetime, append: bool = False) -> str | None:
        """Write a file. Returns ``noent`` / ``isdir`` on failure."""
        if not self.isdir(self.parent(p)):
            return "noent"
        e = self.get(p)
        if e is not None and e[1] is None:
            return "isdir"
        old = (self.read(p) or "") if append and e is not None else ""
        self.dyn.pop(self.key(p), None)
        self.n[self.key(p)] = [p if e is None else e[0], old + text, when]
        return None

    def mkdir(self, p: str, when: datetime) -> str | None:
        if self.get(p) is not None:
            return "exists"
        if not self.isdir(self.parent(p)):
            return "noent"
        self.n[self.key(p)] = [p, None, when]
        return None

    def remove(self, p: str) -> None:
        k = self.key(p)
        prefix = k.rstrip(self.sep) + self.sep
        for key in [x for x in self.n if x == k or x.startswith(prefix)]:
            self.n.pop(key, None)
            self.dyn.pop(key, None)

    def children(self, p: str) -> list[tuple[str, bool, int, datetime]]:
        k = self.key(self.root if p == self.root else p)
        out = []
        for key, (real, content, mtime) in self.n.items():
            if key != k and self.key(self.parent(real)) == k and real != self.root:
                size = len(self.read(real) or "") if content is not None else 0
                out.append((real.rstrip(self.sep).rsplit(self.sep, 1)[-1], content is None, size, mtime))
        return sorted(out, key=lambda e: e[0].casefold())

    def mkfile(self, p: str, text: str = "", dyn=None) -> None:
        """Seed helper: create the parents, then the file."""
        self.mkdirs(self.parent(p))
        self.n[self.key(p)] = [p, text, BOOT]
        if dyn:
            self.dyn[self.key(p)] = dyn

    def mkdirs(self, p: str) -> None:
        parts = [x for x in re.split(r"[\\/]", p) if x]
        cur = self.root
        for part in parts[1:] if self.win else parts:
            cur = cur.rstrip(self.sep) + self.sep + part
            self.n.setdefault(self.key(cur), [cur, None, BOOT])


class HostState:
    """What one console session remembers about its simulated OS."""

    def __init__(self, win: bool, home: str) -> None:
        self.win = win
        self.fs = Fs(win)
        self.home = home
        self.cwd = home
        self.root = False
        self.history: list[str] = []
        self.installed: set[str] = set()
        self.pid_base = 600


# =============================== parsing =========================================
_WIN_TOKEN = re.compile(r'"[^"]*"|>>|>|\||[^\s|>"]+')


def tokenize(line: str, win: bool) -> list[str]:
    if win:
        return [t[1:-1] if t.startswith('"') and t.endswith('"') and len(t) > 1 else t for t in _WIN_TOKEN.findall(line)]
    lex = shlex.shlex(line, posix=True, punctuation_chars="|>")
    lex.whitespace_split = True
    return list(lex)


def split_pipeline(tokens: list[str]) -> tuple[list[list[str]], tuple[str, str | None] | None]:
    stages: list[list[str]] = []
    cur: list[str] = []
    redir = None
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t == "|":
            stages.append(cur)
            cur = []
        elif t in (">", ">>"):
            redir = (t, tokens[i + 1] if i + 1 < len(tokens) else None)
            i += 1
        else:
            cur.append(t)
        i += 1
    stages.append(cur)
    return stages, redir


# =============================== clock ===========================================
def clock(s: CliSession) -> datetime:
    return BOOT + timedelta(seconds=BOOT_AGE_S + s.net.now)


def uptime_s(s: CliSession) -> int:
    return int(BOOT_AGE_S + s.net.now)


# =============================== network helpers =================================
def hosts_entries(text: str) -> dict[str, IPv4Address]:
    out: dict[str, IPv4Address] = {}
    for ln in text.splitlines():
        parts = ln.split("#")[0].split()
        if len(parts) >= 2:
            try:
                ip = ip_address(parts[0])
            except ValueError:
                continue
            if isinstance(ip, IPv4Address):
                for name in parts[1:]:
                    out.setdefault(name.casefold(), ip)
    return out


def dns_lookup(s: CliSession, name: str, qtype: str = "A") -> tuple[IPv4Address | None, int]:
    """Ask the configured resolver; returns (answer, simulated milliseconds waited)."""
    dev = s.device
    s.net.start()
    got: list = [None]
    dev.resolve(s.net, name, qtype=qtype, callback=got.append)
    steps = 0
    while len(got) == 1 and steps < 500:
        s.net.run_for(0.01)
        steps += 1
    return (got[-1] if len(got) > 1 else None), steps * 10


def resolve_name(s: CliSession, name: str, hosts_path: str) -> IPv4Address | None:
    """Literal, then the hosts file, then DNS (the order every resolver library uses)."""
    try:
        ip = ip_address(name)
        return ip if isinstance(ip, IPv4Address) else None
    except ValueError:
        pass
    hosts = hosts_entries(s.hs.fs.read(hosts_path) or "")
    if name.casefold() in hosts:
        return hosts[name.casefold()]
    return dns_lookup(s, name)[0]


def routable(s: CliSession, ip: IPv4Address | IPv6Address) -> bool:
    """This host has a route to ``ip`` (either family) or owns it."""
    dev = s.device
    if isinstance(ip, IPv6Address):
        return dev.egress_for6(ip) is not None or dev.owns_ip6(ip)
    return dev.egress_for(ip) is not None or dev.owns_ip(ip)


def probe_ping(s: CliSession, ip: IPv4Address | IPv6Address, count: int, source: IPv4Address | None = None,
               size: int = 56, df: bool = True, ttl: int = 64) -> dict | None:
    """Run the simulator's ping (IPv4 or IPv6, by ``ip``); ``None`` when this host has no route at all."""
    if not routable(s, ip):
        return None
    return s.net.ping(s.device.name, ip, count=count, source=source, size=size, df=df, ttl=ttl).as_dict()


def probe_trace(s: CliSession, ip: IPv4Address | IPv6Address, max_hops: int, probes: int = 3) -> tuple[dict[int, list], bool]:
    """``probes`` simulator traceroutes -> {hop: [(addr, rtt_ms) | None per probe]}, reached."""
    hops: dict[int, list] = {}
    reached = False
    for p in range(probes):
        rep = s.net.traceroute(s.device.name, ip, max_hops=max_hops)
        reached = reached or rep.reached
        for row in rep.as_dict()["hops"]:
            hops.setdefault(row["hop"], [None] * probes)[p] = (row["address"], row["rtt_ms"]) if row["address"] else None
    return hops, reached


def phys_ifaces(s: CliSession) -> list[Interface]:
    return [i for i in s.device.interfaces.values() if not i.virtual]


def fmt_mac(mac: str, sep: str) -> str:
    return str(mac).replace(":", sep)
