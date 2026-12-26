"""Path-addressed configuration kit shared by the Nokia dialects (SR OS MD-CLI :mod:`.sros`, SR Linux :mod:`.srl`).

Both NOSes configure a YANG-shaped tree one leaf at a time, and the config-gen render for both is one flat statement per
line (``/configure router "Base" ...`` / ``set / interface ...``). The running config therefore stays the same text store
(:class:`~engine.netstack.cli.runcfg.RunningConfig` lines); this module adds what a text store cannot do:

- a compact schema (:class:`Leaf`, :class:`Keyed`, plain ``dict`` = container) turning tokens into leaf records, with
  unknown-element / missing-value / invalid-value errors at the first bad token;
- leaf-level ``set`` (a leaf replaces its previous value even when config-gen rendered it inside a longer statement, the
  survivors of that statement are split into their own lines), ``remove`` (a path prefix) and a context-relative parse;
- the tree view (``info``) and tree diff (``compare`` / ``diff``) rendered from the leaf records;
- a per-device :class:`Store` (commit history for ``rollback`` / checkpoints, startup copy, confirmed-commit state) and
  :func:`push`, which makes a candidate the running config and pushes interface / route differences into the sim.

shortcut: statements config-gen renders in one line (``address A prefix-length N``) stay one line until a leaf of them is
edited; ``info flat`` at the root prints the stored lines as they are (comments included), a real device prints one leaf
per line. Leaf ordering in the tree view is "leaves first, then containers, each in file order", not YANG order.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from ipaddress import AddressValueError, IPv4Address, IPv4Network
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession

Rec = tuple[tuple[str, ...], "str | None"]   # (path segments incl. the leaf keyword, value text); value None = a bare entry

_TOK = re.compile(r'"(?:[^"\\]|\\.)*"|\[|\]|[^\s\[\]"]+')


def tokens(line: str) -> list[str]:
    """Words of a command line; a quoted word loses its quotes, ``[`` / ``]`` are words of their own."""
    return [t[1:-1].replace('\\"', '"') if t[0] == '"' else t for t in _TOK.findall(line)]


def quote(v: str) -> str:
    return '"' + v.replace('"', '\\"') + '"'


def pipe(out: str, stages: list[str]) -> str:
    """``show ... | grep TEXT`` (SR Linux) and ``| match TEXT`` (SR OS): the lines that contain TEXT."""
    for stage in stages:
        verb, _, want = stage.strip().partition(" ")
        if verb not in ("grep", "match") or not want:
            return f"Unknown output modifier '{stage.strip()}'\n"
        out = "".join(ln + "\n" for ln in out.splitlines() if want.strip().strip("\"'") in ln)
    return out


# =============================== schema ==========================================
@dataclass(frozen=True)
class Leaf:
    vals: frozenset[str] | None = None          # enumeration
    chk: Callable[[str], bool] | None = None
    what: str = "a valid value"                 # for the error of ``chk``
    rng: tuple[int, int] | None = None          # numeric range
    q: bool = False                             # printed in double quotes
    many: bool = False                          # leaf-list
    sample: str = "1"                           # a valid value (schema sweep against the YANG models)

    def bad(self, v: str, name: str) -> str | None:
        if self.rng:
            lo, hi = self.rng
            if not v.lstrip("-").isdigit():
                return f"'{name}' expected number '<{lo}..{hi}>'"
            if not lo <= int(v) <= hi:
                return f"{v} out of range {lo}..{hi}"
        if self.vals is not None and v not in self.vals:
            return f"'{name}' expected keyword " + " or ".join(f"'{x}'" for x in sorted(self.vals))
        if self.chk and not self.chk(v):
            return f"'{name}' expected {self.what}"
        return None


@dataclass(frozen=True)
class Keyed:
    keys: tuple[Leaf, ...]
    kids: dict = field(default_factory=dict)
    names: tuple[str, ...] = ()      # SR OS prints the name of every key after the first (``route P route-type unicast``)


def E(*vals: str, **kw) -> Leaf:
    return Leaf(frozenset(vals), sample=vals[0], **kw)


def N(lo: int, hi: int, **kw) -> Leaf:
    return Leaf(rng=(lo, hi), sample=str(lo), **kw)


def S(**kw) -> Leaf:
    return Leaf(q=True, sample=kw.pop("sample", "x"), **kw)


def R(**kw) -> Leaf:
    return Leaf(sample=kw.pop("sample", "x"), **kw)


def _ip4(v: str) -> bool:
    try:
        IPv4Address(v)
        return True
    except AddressValueError:
        return False


def _pfx4(v: str) -> bool:
    try:
        IPv4Network(v, strict=False)
        return "/" in v
    except ValueError:
        return False


IP4 = Leaf(chk=_ip4, what="an IPv4 address", sample="10.0.0.1")
PFX4 = Leaf(chk=_pfx4, what="an IPv4 prefix a.b.c.d/len", sample="10.0.0.0/24")
IPPFX4 = Leaf(chk=lambda v: _pfx4(v) and _ip4(v.split("/")[0]), what="an IPv4 address with prefix length a.b.c.d/len", sample="10.0.0.1/30")
ASN = N(1, 4294967295)
BOOL = E("true", "false")


# =============================== parsing =========================================
@dataclass
class Parsed:
    sets: list[Rec] = field(default_factory=list)
    out: list[str] = field(default_factory=list)     # the line in output form (canonical quoting)
    node: dict = field(default_factory=dict)         # container the walk ended in
    segs: tuple[str, ...] = ()                       # its path
    err: tuple[str, int, str] | None = None          # ("unknown" | "incomplete" | "value", token index, text)
    prefix: tuple[str, ...] = ()                     # delete=True: the path to remove (last element may be bare)


class Cfg:
    """One dialect's schema + statement format."""

    def __init__(self, root: dict, prefix: str, lb: str = "[", rb: str = "]", pad: str = "") -> None:
        self.root, self.pre, self.lb, self.rb, self.pad = root, prefix, lb, rb, pad
        self._memo: dict[str, list[Rec] | None] = {}

    # ----- tokens -> records ---------------------------------------------------
    def parse(self, toks: list[str], node: dict | None = None, pre: tuple[str, ...] = (), *,
              create: bool = False, delete: bool = False) -> Parsed:
        """Walk ``toks`` from ``node`` (default: the root; ``pre`` = the segments leading to it).

        A leaf ends with its value and the walk goes on among its siblings (``address A prefix-length N``). A line that ends on
        a container or list entry is navigation; with ``create`` (SR Linux ``set``) or on a list entry it also yields a bare
        entry record, as both devices create the instance. ``delete`` accepts a path that ends early."""
        cur = self.root if node is None else node
        p, path, i, n = Parsed(out=list(pre)), list(pre), 0, len(toks)
        entry = False
        while i < n:
            t = toks[i]
            spec = cur.get(t)
            if spec is None:
                p.err, p.node, p.segs = ("unknown", i, t), cur, tuple(path)
                return p
            i += 1
            if isinstance(spec, dict):
                path.append(t)
                p.out.append(t)
                cur, entry = spec, False
            elif isinstance(spec, Keyed):
                keys = []
                for j, kl in enumerate(spec.keys):
                    if j and spec.names:
                        if i < n and toks[i] != spec.names[j - 1]:
                            p.err, p.node, p.segs = ("unknown", i, toks[i]), cur, tuple(path)
                            return p
                        keys.append(spec.names[j - 1])
                        i += 1
                    if i >= n:
                        if delete:
                            p.prefix = (*path, t)
                            return self._end(p, cur, path)
                        p.err, p.node, p.segs = ("incomplete", i, t), cur, tuple(path)
                        return p
                    v = toks[i]
                    if (e := kl.bad(v, t)):
                        p.err, p.node, p.segs = ("value", i, e), cur, tuple(path)
                        return p
                    keys.append(quote(v) if kl.q else v)
                    i += 1
                path.append(" ".join([t, *keys]))
                p.out += [t, *keys]
                cur, entry = spec.kids, True
            else:
                if i >= n:
                    if delete:
                        p.prefix = (*path, t)
                        return self._end(p, cur, path)
                    p.err, p.node, p.segs = ("incomplete", i, t), cur, tuple(path)
                    return p
                items = []
                if spec.many and toks[i] == "[":
                    i += 1
                    while i < n and toks[i] != "]":
                        items.append(toks[i])
                        i += 1
                    if i >= n:
                        p.err, p.node, p.segs = ("value", n - 1, f"'{t}' unterminated [ ] list"), cur, tuple(path)
                        return p
                    i += 1
                else:
                    items = [toks[i]]
                    i += 1
                for it in items:
                    if (e := spec.bad(it, t)):
                        p.err, p.node, p.segs = ("value", i - 1, e), cur, tuple(path)
                        return p
                items = [quote(x) if spec.q else x for x in items]
                val = f"{self.lb}{self.pad}{' '.join(items)}{self.pad}{self.rb}" if spec.many else items[0]
                p.sets.append(((*path, t), val))
                p.out += [t, val]
                entry = False
        if delete:
            p.prefix = tuple(path)
        elif not p.sets and n and (create or entry):
            p.sets.append((tuple(path), None))
        return self._end(p, cur, path)

    def next_words(self, toks: list[str], node: dict | None = None) -> list[str]:
        """What may follow ``toks``: the children of the path they walk to, or the values of a leaf left open."""
        p = self.parse(toks, node, delete=False)
        if p.err is None:
            return sorted(p.node)
        if p.err[0] != "incomplete":
            return []
        spec = p.node[p.err[2]]
        return sorted((spec.keys[0] if isinstance(spec, Keyed) else spec).vals or ())

    @staticmethod
    def _end(p: Parsed, cur: dict, path: list[str]) -> Parsed:
        p.node, p.segs = cur, tuple(path)
        return p

    def recs(self, line: str) -> list[Rec] | None:
        """Leaf records of a stored statement line, None for a comment / a line outside the schema."""
        if line not in self._memo:
            r = None
            if line.startswith(self.pre):
                p = self.parse(tokens(line[len(self.pre):]), create=True)
                r = p.sets if p.err is None and p.sets else None
            self._memo[line] = r
        return self._memo[line]

    def text(self, rec: Rec) -> str:
        path, val = rec
        return self.pre + " ".join(path if val is None else (*path, val))

    # ----- statement store -----------------------------------------------------
    def leaves(self, lines: list[str]) -> list[Rec]:
        return [r for ln in lines for r in (self.recs(ln) or [])]

    def remove(self, lines: list[str], prefix: tuple[str, ...]) -> int:
        """Drop every leaf record at or below ``prefix``; the other leaves of a shared statement keep a line of their own."""
        out, gone = [], 0
        for ln in lines:
            recs = self.recs(ln)
            keep = [r for r in recs if not _under(r[0], prefix)] if recs else None
            if recs is None or len(keep) == len(recs):
                out.append(ln)
            else:
                gone += len(recs) - len(keep)
                out += [self.text(r) for r in keep]
        lines[:] = out
        return gone

    def set(self, lines: list[str], p: Parsed) -> None:
        cur = self.leaves(lines)
        have = dict(cur)
        if all(any(_under(r[0], path) for r in cur) if val is None else have.get(path) == val for path, val in p.sets):
            return
        for path, val in p.sets:
            if val is not None:
                self.remove(lines, path)
        new = self.pre + " ".join(p.out)
        first = p.sets[0][0]
        best, pos = 0, len(lines)
        for i, ln in enumerate(lines):
            recs = self.recs(ln)
            if recs:
                k = _common(recs[0][0], first)
                if k and k >= best:
                    best, pos = k, i + 1
        lines.insert(pos, new)
        # a bare entry record is implied by anything below it
        for ln in [ln for ln in lines if ln != new]:
            recs = self.recs(ln)
            if recs and len(recs) == 1 and recs[0][1] is None and any(len(q) > len(recs[0][0]) and _under(q, recs[0][0]) for q, _ in p.sets):
                lines.remove(ln)

    # ----- tree view -------------------------------------------------------------
    def tree(self, recs: list[Rec], ind: int = 0) -> str:
        return "".join(_walk(_build(recs), ind))

    def diff(self, old: list[Rec], new: list[Rec], summary: bool = False) -> str:
        """Tree of the changes: ``-`` / ``+`` in column 0 of every changed line, unchanged parents as context."""
        o, n = set(old), set(new)
        marked = [(r, "-") for r in old if r not in n] + [(r, "+") for r in new if r not in o] + [(r, " ") for r in new if r in o]
        tr: dict = {}
        for (path, val), m in marked:
            d = tr
            for seg in path[: -1 if val is not None else None]:
                d = d.setdefault((seg, True), {})
            d.setdefault(("\0" if val is None else f"{path[-1]} {val}", False), set()).add(m)
        return "".join(_dwalk(tr, 1, summary))


def _under(path: tuple[str, ...], prefix: tuple[str, ...]) -> bool:
    if len(prefix) > len(path):
        return False
    for i, pf in enumerate(prefix):
        seg = path[i]
        if seg != pf and not (i == len(prefix) - 1 and seg.split(" ", 1)[0] == pf):
            return False
    return True


def _common(a: tuple[str, ...], b: tuple[str, ...]) -> int:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    return n


def _build(recs: list[Rec]) -> dict:
    root: dict = {}
    for path, val in recs:
        d = root
        for seg in path[: -1 if val is not None else None]:
            d = d.setdefault((seg, True), {})
        if val is not None:
            d[(f"{path[-1]} {val}", False)] = None
    return root


def _walk(d: dict, ind: int) -> list[str]:
    pad = " " * (4 * ind)
    out = [f"{pad}{k[0]}\n" for k in d if not k[1]]
    for k in (k for k in d if k[1]):
        if d[k]:
            out += [f"{pad}{k[0]} {{\n", *_walk(d[k], ind + 1), f"{pad}}}\n"]
        else:
            out.append(f"{pad}{k[0]} {{\n{pad}}}\n")
    return out


def _marks(d: dict) -> set[str]:
    out: set[str] = set()
    for k, v in d.items():
        out |= _marks(v) if k[1] else v
    return out


def _dwalk(d: dict, ind: int, summary: bool) -> list[str]:
    pad = " " * (4 * ind)
    out = []
    for k in (k for k in d if not k[1] and k[0] != "\0"):
        for m in sorted(d[k] - {" "}, reverse=True):
            out.append(f"{m}{pad[1:]}{k[0]}\n")
    for k in (k for k in d if k[1]):
        ms = _marks(d[k])
        if ms - {" "} == set():
            continue
        if len(ms) == 1:       # the whole entry was added / removed
            m = next(iter(ms))
            if summary:
                out.append(f"{m}{pad[1:]}{k[0]} {{ ... }}\n")
                continue
            out += [f"{m}{pad[1:]}{k[0]} {{\n", *_dwalk(d[k], ind + 1, summary), f"{m}{pad[1:]}}}\n"]
            continue
        out += [f"{pad}{k[0]} {{\n", *_dwalk(d[k], ind + 1, summary), f"{pad}}}\n"]
    return out


# =============================== device state ===================================
@dataclass
class Store:
    """Per-device commit state, shared by every console session on the device."""

    hist: list[list[str]] = field(default_factory=list)       # running config after each commit, newest first (0 = running)
    startup: list[str] | None = None
    confirm: tuple[float, list[str]] | None = None            # (sim time the commit expires, running before it)
    checkpoints: list[dict] = field(default_factory=list)     # SR Linux: {"name", "comment", "lines"}, newest first
    commits: int = 0


def store(s: CliSession) -> Store:
    st = getattr(s.device, "_pathcfg", None)
    if st is None:
        st = Store(hist=[list(s.runcfg.lines)] if s.runcfg else [])
        s.device._pathcfg = st  # type: ignore[attr-defined]
    return st


def push(s: CliSession, st: Store, new: list[str], facts: Callable[[list[str]], tuple[dict, set]], routing: Callable[[list[str]], list[str]]) -> None:
    """Make ``new`` the running config; interface / route differences and the routing protocols go into the sim."""
    from engine.netstack.cli import cfgsim
    from engine.netstack.cli.ciscofam import apply_facts
    from engine.netstack.routing import Router

    rc = s.runcfg
    apply_facts(s, facts(rc.lines), facts(new))
    rc.lines = list(new)
    if isinstance(s.device, Router) and not getattr(s, "dry", False):
        cfgsim.apply_routing(s, routing(new))
    st.hist.insert(0, list(new))
    del st.hist[51:]
    st.commits += 1


def expire(s: CliSession, st: Store, facts: Callable[[list[str]], tuple[dict, set]], routing: Callable[[list[str]], list[str]]) -> bool:
    """Confirmed commit whose timer ran out on the sim clock: put the old config back. Checked at the next command."""
    if st.confirm is None or s.net.now < st.confirm[0]:
        return False
    old = st.confirm[1]
    st.confirm = None
    push(s, st, old, facts, routing)
    return True


def relative(recs: list[Rec], ctx: tuple[str, ...]) -> list[Rec]:
    """Records strictly below ``ctx`` (full segments), with the context stripped."""
    return [(p[len(ctx):], v) for p, v in recs if len(p) > len(ctx) and p[: len(ctx)] == ctx]
