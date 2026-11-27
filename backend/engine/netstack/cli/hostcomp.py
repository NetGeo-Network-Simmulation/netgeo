"""Tab / ``?`` completion for the simulated Linux and Windows host shells.

Command names come from the shell's own dispatch table, sub-words from the small trees below, interface and unit names
from the live node, file names from the session's simulated filesystem. Reuses the shared result builder in
:mod:`engine.netstack.cli.completion`; non-mutating like every other dialect.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from engine.netstack.cli import linuxhost, winhost
from engine.netstack.cli.completion import Completion, _result, _word_span

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


def _ifs(s):
    return [i.name for i in s.device.interfaces.values()]


def _winifs(s):
    return [f'"{n}"' if " " in n else n for n, _i in winhost._adapters(s)]


def _units(s):
    return [u for u in linuxhost.UNITS]


def _pkgs(s):
    return sorted(linuxhost.CATALOG)


_ACT = {"show": None, "add": _ifs, "del": _ifs}
LINUX = {
    "ip": {"addr": {"show": None, "add": None, "del": None, "dev": _ifs}, "link": {"show": None, "set": {"dev": _ifs}},
           "route": {"show": None, "add": {"default": {"via": None}}, "del": {"default": None}, "get": None},
           "neigh": {"show": None}},
    "systemctl": {v: _units for v in ("status", "start", "stop", "restart", "enable", "disable", "is-active", "is-enabled")},
    "apt": {"update": None, "upgrade": None, "list": None, "search": None, "install": _pkgs, "remove": _pkgs, "autoremove": None},
    "dpkg": {"-l": None},
    "ping": {"-c": None, "-I": _ifs, "-i": None, "-W": None}, "traceroute": {"-m": None, "-n": None},
    "ifconfig": _ifs, "dhclient": _ifs, "uname": {"-a": None, "-r": None, "-s": None, "-m": None},
    "free": {"-h": None, "-m": None}, "df": {"-h": None}, "ss": {"-tuln": None, "-tn": None, "-l": None},
    "ls": {"-l": None, "-a": None, "-la": None}, "rm": {"-r": None, "-f": None, "-rf": None},
    "hostname": {"-I": None}, "uptime": {"-p": None}, "dig": {"A": None, "AAAA": None},
}
LINUX["apt-get"] = LINUX["apt"]
LINUX["service"] = _units
WIN = {
    "ipconfig": {"/all": None, "/release": None, "/renew": None, "/flushdns": None, "/displaydns": None, "/?": None},
    "ping": {"-n": None, "-t": None, "-l": None, "-w": None, "-4": None, "-S": None},
    "tracert": {"-d": None, "-h": None, "-w": None},
    "route": {"print": None, "add": None, "delete": None},
    "arp": {"-a": None, "-g": None},
    "netstat": {"-an": None, "-a": None, "-n": None, "-r": None},
    "netsh": {"interface": {"ip": {"show": {"config": _winifs, "addresses": _winifs},
                                    "set": {"address": _winifs, "dns": _winifs}}, "show": {"interface": None},
                            "set": {"interface": _winifs}}},
    "dir": {"/b": None, "/a": None, "/s": None}, "rmdir": {"/s": None}, "rd": {"/s": None},
    "powershell": {"-c": {"Get-NetIPAddress": None, "Get-Date": None, "hostname": None}},
    "date": {"/t": None}, "time": {"/t": None}, "findstr": {"/i": None}, "find": {"/i": None},
}
PATH_CMDS = {"ls", "ll", "cd", "cat", "rm", "cp", "mv", "mkdir", "rmdir", "touch", "grep", "head", "tail", "wc", "sort", "dir",
             "type", "chdir", "copy", "move", "del", "erase", "md", "rd", "ren", "rename", "more", "findstr", "find"}


def _children(tree, s, words):
    """Walk the sub-word tree along the words already typed; returns candidates or None."""
    node = tree
    for w in words:
        if callable(node):
            return None
        if not isinstance(node, dict):
            return None
        nxt = node.get(w) if w in node else node.get(w.lower())
        if nxt is None and "" in node and w.startswith("-") is False:
            nxt = node[""]
        if nxt is None and w in node:
            return None
        node = nxt
        if node is None:
            return None
    if callable(node):
        return node(s)
    return list(node) if isinstance(node, dict) else None


def _paths(s: CliSession, prefix: str) -> list[str]:
    fs, win = s.hs.fs, s.hs.win
    seps = "\\/" if win else "/"
    cut = max(prefix.rfind(c) for c in seps) + 1
    head, base = prefix[:cut], prefix[cut:]
    dirp = fs.norm(s.hs.cwd, head or ".") if head else s.hs.cwd
    if head.startswith("~"):
        dirp = fs.norm(s.hs.home, head[2:] or ".")
    out = [head + n + (fs.sep if d else "") for n, d, _z, _t in fs.children(dirp) if n.casefold().startswith(base.casefold())
           and (not n.startswith(".") or base.startswith("."))]
    return out


def complete(s: CliSession, line: str, cursor: int, trigger: str) -> Completion:
    win = s.hs.win
    start, end, ctx, prefix = _word_span(line, cursor)
    table = winhost.CMDS if win else linuxhost.CMDS
    ctx = list(ctx)
    while ctx and ctx[0] == "sudo" and not win:
        ctx.pop(0)
        if not ctx:                                  # `sudo <TAB>` completes a command
            return _result(line, cursor, sorted(table), trigger=trigger)
    if not ctx or ctx[-1] == "|":
        cands = sorted(table) + ([] if win or ctx else ["sudo"])
    elif ctx[-1] in (">", ">>"):
        cands = _paths(s, prefix)
    else:
        name = ctx[0].lower() if win else ctx[0]
        sub = (WIN if win else LINUX).get(name)
        cands = _children(sub, s, ctx[1:]) if sub is not None else None
        if (cands is None or not prefix.startswith("-")) and name in PATH_CMDS:
            cands = _paths(s, prefix) if not prefix.startswith(("-", "/")) or not win else cands
    if cands is None:
        return Completion(start, end, "", (), "")
    hit = [c for c in cands if c.casefold().startswith(prefix.casefold())]
    dir_only = len(hit) == 1 and hit[0].endswith(("/", "\\"))     # keep typing inside a directory: no trailing space
    return _result(line, cursor, cands, trigger=trigger, append_space=not dir_only)
