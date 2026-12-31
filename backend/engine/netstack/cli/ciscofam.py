"""Shared command loop for the NX-OS and IOS-XR deep dialects (founder plan C9).

Both dialects are Cisco-like but differ in prompts, error wording, feature gating (NX-OS) and the two-stage commit
(IOS-XR). The loop here is the IOS-XE one (:mod:`engine.netstack.cli.iosxe`: grammar tables ``Pat``, ``_resolve``,
``Cmd`` and the running-config helpers ``_put`` / ``_del`` / ``_negate``) with three hooks a :class:`Family` supplies:

- ``fam.on(s, pat)``: is the pattern available now (NX-OS ``feature`` gating: a command of a disabled feature is not in the
  parse tree, so it fails with the plain invalid-command error, like the device);
- ``fam.staged``: IOS-XR; config handlers edit ``s.xr_cand`` (a copy of the running config) with ``s.dry`` set, and the
  family's ``commit`` applies the difference to the simulation;
- ``fam.apply``: the sim effects of a text change (:func:`apply_diff`): interface addresses, ``shutdown``, static routes.
  Handlers only edit text; this one place pushes the change into the sim. Only touched interfaces/routes change, so a
  sim that was cabled before the config was loaded keeps its state.

shortcut: statement-level only (no argument semantics beyond the handlers' own checks), exactly as the other dialects.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from ipaddress import IPv4Interface, IPv4Network
from typing import TYPE_CHECKING

from engine.netstack.cli.iosxe import (
    Bad,
    CliErr,
    Cmd,
    Err,
    Incomplete,
    Pat,
    _optional,
    _resolve,
    _slot,
    _walk,
)
from engine.netstack.iface import SubInterface
from engine.netstack.routing import Route, Router

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


@dataclass
class Family:
    name: str
    exec_: list[Pat]
    cfg: list[Pat]
    handlers: dict
    kind: Callable[[CliSession], str]
    prompt: Callable[[CliSession], str]
    canon_if: Callable[[CliSession, str], str | None]
    invalid: str                                   # the line under the caret
    incomplete: Callable[[CliSession, str], str]
    ambiguous: Callable[[CliSession, str, int], str]
    pipes: tuple[str, ...]
    on: Callable[[CliSession, Pat], bool] = lambda s, p: True
    staged: bool = False
    nostage: frozenset[str] = frozenset()          # handlers that act on the device, not on the candidate
    cfg_show: Callable[[Pat], bool] = lambda p: True   # EXEC rows reachable from config mode
    pre: Callable[[CliSession, str], str | None] | None = None   # intercepts a line (IOS-XR exit question)
    cfgset: frozenset = field(default=frozenset(), init=False)

    def __post_init__(self) -> None:
        self.cfgset = frozenset(self.cfg)


# =============================== errors ==========================================
def caret(fam: Family, s: CliSession, off: int) -> str:
    return " " * (len(fam.prompt(s)) + off) + "^\n"


def _bad(fam: Family, s: CliSession, off: int) -> CliErr:
    return CliErr(caret(fam, s, off) + fam.invalid + "\n")


def _fail(fam: Family, s: CliSession, e: Err, line: str, offs: list[int], base: int, shift: int) -> CliErr:
    if e.kind == "ambiguous":
        return CliErr(fam.ambiguous(s, line, base + offs[e.idx + shift]))
    if e.kind == "incomplete":
        return CliErr(fam.incomplete(s, line))
    return _bad(fam, s, base + offs[e.idx + shift])


# =============================== dispatch ========================================
def pats_for(fam: Family, s: CliSession) -> list[Pat]:
    if s.mode == "priv":
        return [p for p in fam.exec_ if "cfg" not in p.ctxs and fam.on(s, p)]
    k = fam.kind(s)
    cfg = [p for p in fam.cfg if (p.ctxs & {k, "*"} or "g" in p.ctxs) and fam.on(s, p)]
    return cfg + [p for p in fam.exec_ if p.toks[0] == "show" and fam.cfg_show(p) and fam.on(s, p)]


def dispatch(fam: Family, s: CliSession, line: str, base: int, pats: list[Pat], cfg: bool) -> str:
    toks = [(m.group(), m.start()) for m in re.finditer(r"\S+", line)]
    if not toks:
        return ""
    words, offs = [t for t, _ in toks], [o for _, o in toks]
    shift = int(cfg and words[0].lower() == "no")
    if shift and len(words) == 1:
        raise CliErr(fam.incomplete(s, line))
    try:
        pat, canon = _resolve(pats, words[shift:])
    except Err as e:
        if cfg and e.kind == "invalid" and not _gated(fam, s, words[shift:]) and (out := _shape_fallback(fam, s, " ".join(words))) is not None:
            return out
        raise _fail(fam, s, e, line, offs, base, shift) from None
    c = Cmd(canon, bool(shift), line, offs, base, shift, pat)
    s.last_h = pat.h
    try:
        for i, t in enumerate(pat.toks + (pat.toks[-1],) * max(0, len(canon) - len(pat.toks))):
            if t == "<if>" and i < len(canon):
                if (name := fam.canon_if(s, canon[i])) is None:
                    raise Bad(i)
                canon[i] = name
        return _run_handler(fam, s, pat, c, cfg)
    except Bad as b:
        raise _bad(fam, s, base + offs[b.i + shift]) from None
    except Incomplete:
        raise CliErr(fam.incomplete(s, line)) from None


def _gated(fam: Family, s: CliSession, words: list[str]) -> bool:
    """The statement is in the grammar but its feature is off: no config-gen shape may override that."""
    k = fam.kind(s)
    try:
        _resolve([p for p in fam.cfg if p.ctxs & {k, "*"} or "g" in p.ctxs], words)
    except Err:
        return False
    return True


def _run_handler(fam: Family, s: CliSession, pat: Pat, c: Cmd, cfg: bool) -> str:
    in_cfg = cfg and pat in fam.cfgset
    jump = in_cfg and s.stack and not (pat.ctxs & {fam.kind(s), "*"})
    saved = (list(s.stack), s.mode, s.current_iface)
    if jump:
        s.stack.clear()
        s.dialect.sync(s)
    swap = fam.staged and in_cfg and pat.h not in fam.nostage
    real = s.runcfg
    if swap:
        s.runcfg, s.dry = s.xr_cand, True
    old = list(s.runcfg.lines)
    try:
        out = fam.handlers[pat.h](s, c)
    except BaseException:
        if jump:
            s.stack[:], s.mode, s.current_iface = saved
        raise
    finally:
        if swap:
            s.runcfg, s.dry = real, False
    if jump and out:
        s.stack[:], s.mode, s.current_iface = saved
    if in_cfg and not swap and not out.startswith("%") and s.runcfg.lines != old:
        apply_diff(s, old, s.runcfg.lines)
    return out


def _shape_fallback(fam: Family, s: CliSession, stmt: str) -> str | None:
    """A statement config-gen can emit that the grammar has no rule for."""
    rc = s.runcfg if not fam.staged else (s.xr_cand if s.xr_cand is not None else s.runcfg)
    shape = rc.match(stmt, s.stack) if rc else None
    if shape is None:
        return None
    old = list(rc.lines)
    rc.feed(s.stack, stmt)
    s.dialect.sync(s)
    if not fam.staged and rc.lines != old:
        apply_diff(s, old, rc.lines)
    return ""


def help_(fam: Family, s: CliSession, text: str) -> str:
    pats = pats_for(fam, s)
    words = text.split()
    partial = "" if not text or text[-1].isspace() else words.pop()
    try:
        cands, _ = _walk(pats, words)
    except Err:
        raise _bad(fam, s, len(text.rstrip())) from None
    rows = set()
    for p in cands:
        t = _slot(p, len(words))
        if t is not None and (t[0] != "<" and t.startswith(partial.lower()) or (t[0] == "<" and not partial)):
            rows.add("LINE" if t.endswith("...>") else "WORD" if t[0] == "<" else t)
    if not partial and any(all(_optional(t) for t in p.toks[len(words):]) for p in cands):
        rows.add("<cr>")
    return "".join(f"  {r}\n" for r in sorted(rows))


def run(fam: Family, s: CliSession, line: str) -> str:
    line = line.strip()
    if line in ("^Z", "\x1a"):
        line = "end" if s.mode.startswith("config") else ""
    if fam.pre is not None and (out := fam.pre(s, line)) is not None:
        return out
    if not line or line.startswith("!"):
        return ""
    try:
        if line.endswith("?"):
            return help_(fam, s, line[:-1])
        head, sep, tail = line.partition("|")
        if sep and s.mode.startswith("config") and not re.match(r"(do|sh\w*)\b", head.strip()):
            head, sep = line, ""       # a `|` inside a config statement is part of it
        out = dispatch(fam, s, head, 0, pats_for(fam, s), cfg=s.mode != "priv")
        return pipe(fam, s, out, tail, len(head) + 1) if sep else out
    except CliErr as e:
        return e.text


def exec_(fam: Family, s: CliSession, line: str, base: int) -> str:
    """An EXEC line (``do ...`` from a config mode)."""
    head, sep, tail = line.partition("|")
    pats = [p for p in fam.exec_ if "cfg" not in p.ctxs and fam.on(s, p)]
    out = dispatch(fam, s, head, base, pats, cfg=False)
    return pipe(fam, s, out, tail, base + len(head) + 1) if sep else out


def pipe(fam: Family, s: CliSession, out: str, tail: str, base: int) -> str:
    toks = [(m.group(), m.start()) for m in re.finditer(r"\S+", tail)]
    if not toks:
        raise _bad(fam, s, base)
    word, off = toks[0]
    hit = [k for k in fam.pipes if k.startswith(word.lower())]
    if len(hit) != 1:
        raise _bad(fam, s, base + off)
    kind = hit[0]
    if kind == "no-more":
        return out
    rx = tail[off + len(word):].strip()
    if kind == "count":
        return f"Count: {len(out.splitlines())} lines\n"
    if not rx:
        raise CliErr(fam.incomplete(s, tail))
    try:
        pat = re.compile(rx)
    except re.error:
        raise CliErr("% Invalid regular expression\n") from None
    lines = out.splitlines()
    if kind in ("include", "grep"):
        keep = [ln for ln in lines if pat.search(ln)]
    elif kind == "exclude":
        keep = [ln for ln in lines if not pat.search(ln)]
    elif kind == "begin":
        i = next((n for n, ln in enumerate(lines) if pat.search(ln)), len(lines))
        keep = lines[i:]
    else:  # section: a non-indented line plus the indented lines under it
        secs: list[list[str]] = []
        for ln in lines:
            if secs and ln.startswith(" "):
                secs[-1].append(ln)
            else:
                secs.append([ln])
        keep = [ln for sec in secs if any(pat.search(x) for x in sec) for ln in sec]
    return "".join(ln + "\n" for ln in keep)


# =============================== sim effects ======================================
_ADDR = re.compile(r"(?:ip|ipv4) address (\S+)(?: (\d+\.\d+\.\d+\.\d+))?( secondary)?")
_ROUTE = re.compile(r"(?:ip route )?(\d+\.\d+\.\d+\.\d+/\d+) (\d+\.\d+\.\d+\.\d+)(?: \d+)?")


def parse_addr(stmt: str) -> IPv4Interface | None:
    m = _ADDR.fullmatch(stmt)
    if not m:
        return None
    try:
        return IPv4Interface(m[1] if "/" in m[1] else f"{m[1]}/{m[2]}")
    except ValueError:
        return None


def facts(lines: list[str]) -> tuple[dict[str, dict], set[tuple[str, str]]]:
    """Interface addresses / admin state and the global static routes a config text declares."""
    ifs: dict[str, dict] = {}
    routes: set[tuple[str, str]] = set()
    cur = top = ""
    for ln in lines:
        st = ln.strip()
        if not st or st.startswith("!"):
            continue
        if ln[0] != " ":
            top, cur = st, st.split(None, 1)[1] if st.startswith("interface ") else ""
            if cur:
                ifs.setdefault(cur, {"ips": [], "shut": None})
            elif (m := _ROUTE.fullmatch(st)) and st.startswith("ip route "):
                routes.add((m[1], m[2]))
        elif cur:
            if (ip := parse_addr(st)) is not None:
                ifs[cur]["ips"].append(ip)
            elif st in ("shutdown", "no shutdown"):
                ifs[cur]["shut"] = st == "shutdown"
        elif top == "router static" and (m := _ROUTE.fullmatch(st)) and "/" in st.split()[0]:
            routes.add((m[1], m[2]))
    return ifs, routes


def apply_diff(s: CliSession, old: list[str], new: list[str]) -> None:
    """Push what changed between two config texts into the sim (only the touched interfaces and routes)."""
    apply_facts(s, facts(old), facts(new))


def apply_facts(s: CliSession, old: tuple[dict, set], new: tuple[dict, set]) -> None:
    """The same for already extracted ``(interfaces {name: {"ips", "shut"}}, static routes {(prefix, next hop)})`` facts
    (the Nokia dialects extract their own)."""
    if getattr(s, "dry", False):
        return
    dev = s.device
    (oi, orr), (ni, nr) = old, new
    by_low = {n.lower(): i for n, i in dev.interfaces.items()}
    for name in oi.keys() | ni.keys():
        a, b = oi.get(name), ni.get(name) or {"ips": [], "shut": None}
        if a == b:
            continue
        i = by_low.get(name.lower())
        if name not in ni and isinstance(i, SubInterface):
            dev.interfaces.pop(i.name).release()
            continue
        if b.get("sub"):  # (parent port, VLAN)
            i = s.net.add_subif(dev, name, *b["sub"])
        if i is None:
            if re.search(r"\.\d+$", name):  # a sub-interface; cfgsim._sync_subifs reads its VLAN
                i = s.net.add_subif(dev, name, name.rpartition(".")[0])
            elif b.get("virtual"):
                i = s.net.add_iface(dev, name)      # a loopback exists by being configured
                i.virtual = True
            if i is None:
                continue
        if (a or {"ips": []})["ips"] != b["ips"]:
            i.ips = list(b["ips"])
        if b["shut"] is not None and b["shut"] != (a or {}).get("shut"):
            i.enabled = not b["shut"]
    if isinstance(dev, Router):
        for pfx, nh in orr - nr:
            dev.routes = [r for r in dev.routes if not (r.source == "static" and str(r.prefix) == pfx and str(r.next_hop) == nh)]
        for pfx, nh in nr - orr:
            net = IPv4Network(pfx)
            if not any(r.source == "static" and r.prefix == net and str(r.next_hop) == nh for r in dev.routes):
                dev.routes.append(Route(net, IPv4Interface(nh).ip, None, "static"))
        dev.sync_connected_routes()


# =============================== shared show helpers ==============================
def view(s: CliSession, virtual: tuple[str, ...]) -> list[dict]:
    """Interfaces for the show tables: the sim's, then ones only the running config declares."""
    from engine.netstack.cli.iosxe import (
        _iface_block,  # local: iosxe imports nothing from here
    )

    rc, dev = s.runcfg, s.device
    rows, seen = [], set()
    names = [(i.name, i) for i in dev.interfaces.values()]
    names += [(ln.split(None, 1)[1], None) for ln in rc.lines if ln.startswith("interface ")]
    slot = lambda n: (m := re.search(r"(\d+(?:/\d+)*)$", n)) and m[1]
    for name, i in names:
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        if (name.endswith("-sfp") and i is not None and i.attachment is None and  # unused combo twin of a copper port: one physical port (F-18)
                any(not o.endswith("-sfp") and (o == name[:-4] or slot(o) == slot(name[:-4])) for o, _ in names)):
            continue
        blk = _iface_block(rc, name) or []
        stmts = [b.strip() for b in blk[1:]]
        virt = name.lower().startswith(tuple(v.lower() for v in virtual))
        ip = i.ips[0] if i is not None and i.ips else next((a for a in map(parse_addr, stmts) if a is not None), None)
        enabled = i.enabled if i is not None else (virt and "shutdown" not in stmts) or "no shutdown" in stmts
        link = (enabled if virt else i.is_up) if i is not None else (enabled and virt)
        mtu = next((int(b.split()[1]) for b in stmts if re.fullmatch(r"mtu \d+", b)), None) or (
            1500 if virt else i.cable.mtu if i is not None and i.cable else 1500)
        rows.append({
            "name": name, "sim": i, "ip": ip, "enabled": enabled, "up": bool(link), "mtu": mtu, "virtual": virt,
            "desc": next((b.split(None, 1)[1] for b in stmts if b.startswith("description ")), ""),
            "routed": isinstance(dev, Router) or ip is not None or "no switchport" in stmts,
        })
    return rows


def route_rows(s: CliSession, vrf: str | None = None) -> list[dict]:
    dev = s.device
    if not isinstance(dev, Router):
        return []
    return [dict(r) for r in (dev.vrf_route_rows(vrf) if vrf else dev.route_table_rows()) if r.get("active", True)]


def uptime(s: CliSession) -> str:
    t = int(s.display_now)
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"
