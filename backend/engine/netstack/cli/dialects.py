"""Console dialects: what a node's NOS decides about its CLI (Slice 3.1).

A dialect owns the prompt, the mode graph, the config-line handling and the
error style. :class:`~engine.netstack.cli.CliSession` keeps the live state
(mode, context stack, candidate) and the sim-backed ``show`` tables; the dialect
decides how a vendor reaches them.

Sources (prompts/modes read on 2026-10-16, facts only):
- Junos: juniper.net CLI user guide ("Getting Started: A Quick Tour of the CLI",
  "Commit the Configuration"): ``user@host>`` operational, ``configure`` ->
  ``user@host#``, ``commit`` answers ``commit complete``.
- EOS: arista.com user manual, CLI chapter: ``switch>``, ``switch#``,
  ``switch(config)#``, ``switch(config-if-Et24)#``, ``show running-config``.
- VRP: Huawei S-series basic configuration guide: user view ``<HUAWEI>``,
  ``system-view`` -> ``[HUAWEI]``, ``return`` goes straight to user view; grammar,
  display shapes and the UNVERIFIED list in :mod:`engine.netstack.cli.vrp` (Slice 3.5).
- SR OS MD-CLI: documentation.nokia.com MD-CLI command reference: ``edit-config
  private`` opens a private candidate, ``compare``, ``discard``, ``commit``;
  ``(pr)`` marks private mode in the context line.
- SR Linux: documentation.nokia.com/srlinux, "Configuration management" (config-basics book,
  25-10): ``enter candidate``, ``commit now|stay``, ``discard now|stay``, ``info``, ``info flat``,
  ``info from running``; ``diff`` in the System Management Guide; ``show interface brief`` in the
  Interfaces Guide (23-7). Details in :class:`SrlDialect`.
- IOS-XE: cisco.com CLI chapter, show/ping references; grammar and UNVERIFIED list in
  :mod:`engine.netstack.cli.iosxe` (Slice 3.4).
- NX-OS / IOS-XR: cisco.com command references; sources and UNVERIFIED lists in :mod:`engine.netstack.cli.nxos` and
  :mod:`engine.netstack.cli.iosxr` (founder plan C9).
- RouterOS: help.mikrotik.com CLI pages: ``[admin@name] /menu/path>``, ``/export``;
  menu/item depth in :mod:`engine.netstack.cli.routeros` (Slice 3.3).

Every error string below is the best documented/remembered vendor shape; the ones
not confirmed against a primary page carry ``UNVERIFIED``. Show output formats
are "shape replicas" over the sim tables, never a claim of device-exact output.
"""
from __future__ import annotations

import difflib
from typing import TYPE_CHECKING, ClassVar

from engine.netstack.cli import eos, iosxe, iosxr, junos, nxos, routeros, vrp
from engine.netstack.cli.runcfg import RunningConfig

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


def _caret(prompt: str, offset: int = 0) -> str:
    """The ``^`` line vendors print under the offending token."""
    return " " * (len(prompt) + offset) + "^\n"


def _opts(words: list[str], key: str, default: int) -> int:
    """``count 5`` / ``-c 5`` style numeric option."""
    return int(words[words.index(key) + 1]) if key in words[:-1] else default


class Dialect:
    """Base: name compares equal to its string (``session.dialect == "mikrotik"``)."""

    name = "cisco"

    def __eq__(self, other: object) -> bool:
        return self.name == other if isinstance(other, str) else self is other

    def __hash__(self) -> int:
        return hash(self.name)

    def __repr__(self) -> str:
        return f"<Dialect {self.name}>"

    def prompt(self, s: CliSession) -> str:
        raise NotImplementedError

    def run(self, s: CliSession, line: str) -> str:
        raise NotImplementedError

    # ----- shared pieces ---------------------------------------------------------
    @staticmethod
    def _sim_exec(s: CliSession, words: list[str], table: dict[str, str]) -> str | None:
        """Vendor command names over the sim tables. ``table`` maps a vendor command
        prefix to the Cisco-shaped renderer that already reads the live state.
        ponytail: output is a shape replica until the per-vendor show slices (3.4-3.6)."""
        low = " ".join(words)
        for prefix, target in table.items():
            if low == prefix or low.startswith(prefix + " "):
                return s._cisco_show(target)
        return None

    def start(self, s: CliSession) -> None:
        """Hook run once when a session opens (after ``runcfg`` is attached)."""

    def _config_text(self, s: CliSession) -> str:
        return s.runcfg.text() if s.runcfg is not None else ""


# =============================== Cisco-like =====================================
class CiscoDialect(Dialect):
    """IOS / IOS-XR / NX-OS / FRR vtysh / anything without a dedicated dialect.

    ponytail: IOS-XR and NX-OS now have their own dialects (C9, :mod:`.iosxr`, :mod:`.nxos`).
    """

    name = "cisco"
    running_cmds = ("show running-config", "show run", "show running")

    def prompt(self, s: CliSession) -> str:
        name = s.device.name
        return {
            "exec": f"{name}>",
            "priv": f"{name}#",
            "config": f"{name}(config)#",
            "config-if": f"{name}(config-{self.sub_name(s)})#",
            "config-sub": f"{name}(config-{self.sub_name(s)})#",
        }.get(s.mode, f"{name}(config-if)#")

    def sub_name(self, s: CliSession) -> str:
        if not s.stack:
            return "if"
        words = [t for _, t in s.stack]
        head = words[-1].split()[0]
        if head == "interface":
            return "if"
        kind = words[0].split()[0]
        kind = {"router": "router", "vrf": "vrf"}.get(kind, kind)
        return f"{kind}-af" if head == "address-family" and len(words) > 1 else kind

    def invalid(self, s: CliSession, line: str) -> str:
        # IOS: caret under the first bad token + "% Invalid input detected at '^' marker."
        return _caret(self.prompt(s)) + "% Invalid input detected at '^' marker.\n"

    def run(self, s: CliSession, line: str) -> str:
        return s._cisco(line)

    # config statements; called from CliSession._cisco for the config modes
    def config_line(self, s: CliSession, line: str, words: list[str]) -> str:
        rc = s.runcfg
        if rc is None:
            return s._cisco_config(line, words)
        stmt = " ".join(line.split())
        if rc.is_comment(stmt):
            return ""
        shape = rc.match(stmt, s.stack)
        ctx = tuple(t for i, t in s.stack if shape and i < shape.indent)
        if shape is not None and (ctx, stmt) in rc.statements():
            rc.feed(s.stack, stmt)           # already running: accept, only the mode moves
            self.sync(s)
            return ""
        out = s._cisco_config(line, words)   # sim-state commands act first
        if not out.startswith("%"):
            rc.feed(s.stack, stmt)           # mirrored into the running-config text
            self.sync(s)
            return out
        if shape is not None:
            rc.feed(s.stack, stmt)
            self.sync(s)
            return ""
        neg = rc.negations
        if neg and words[0] in neg and rc.negate(s.stack, stmt.split(None, 1)[1] if len(words) > 1 else ""):
            return ""
        return self.invalid(s, line)

    def sync(self, s: CliSession) -> None:
        """Mode follows the context stack (interface -> config-if, other block ->
        config-sub)."""
        if s.mode not in ("config", "config-if", "config-sub"):
            return
        if not s.stack:
            s.mode, s.current_iface = "config", None
        elif len(s.stack) == 1 and s.stack[0][1].split()[0] == "interface":
            s.mode = "config-if"
        else:
            s.mode, s.current_iface = "config-sub", None


class IosxeDialect(CiscoDialect):
    """Cisco IOS-XE (``nos == "ios"``): grammar, modes, config and show in :mod:`.iosxe`."""

    name = "iosxe"

    def prompt(self, s: CliSession) -> str:
        return iosxe.prompt(s)

    def sub_name(self, s: CliSession) -> str:
        return iosxe.sub_name(s)

    def run(self, s: CliSession, line: str) -> str:
        return iosxe.run(s, line)

    def start(self, s: CliSession) -> None:
        iosxe.start(s)


class EosDialect(CiscoDialect):
    """Arista EOS: grammar, modes, configure sessions, config and show in :mod:`.eos` (Slice 3.7)."""

    name = "eos"
    step = 3                            # block indent of the EOS running config (read by iosxe._put)
    keyf = staticmethod(eos._key)

    def prompt(self, s: CliSession) -> str:
        return eos.prompt(s)

    def sub_name(self, s: CliSession) -> str:
        return eos.sub_name(s)

    def run(self, s: CliSession, line: str) -> str:
        return eos.run(s, line)

    def start(self, s: CliSession) -> None:
        eos.start(s)


class NxosDialect(CiscoDialect):
    """Cisco NX-OS: ``feature`` gating, interface-level OSPF, neighbor blocks, checkpoint/rollback in :mod:`.nxos` (C9)."""

    name = "nxos"
    step = 2                            # block indent of the NX-OS running config (read by iosxe._put)
    keyf = staticmethod(nxos._key)

    def prompt(self, s: CliSession) -> str:
        return nxos.prompt(s)

    def run(self, s: CliSession, line: str) -> str:
        return nxos.run(s, line)

    def start(self, s: CliSession) -> None:
        nxos.start(s)


class IosxrDialect(CiscoDialect):
    """Cisco IOS-XR: two-stage ``commit`` / ``abort`` / ``rollback configuration``, eBGP route-policy requirement in :mod:`.iosxr` (C9)."""

    name = "iosxr"
    keyf = staticmethod(iosxr._key)

    def prompt(self, s: CliSession) -> str:
        return iosxr.prompt(s)

    def run(self, s: CliSession, line: str) -> str:
        return iosxr.run(s, line)

    def start(self, s: CliSession) -> None:
        iosxr.start(s)


class ZxrosDialect(CiscoDialect):
    """ZTE ZXROS (``nos == "zxr-os"``), fidelity: shape. Cisco-like user/privileged/config prompts and
    `no` negation are inherited as-is; ZXROS prompt strings and show formats are UNVERIFIED (no image,
    no public CLI reference; research/zte-nos-products-2026-10-18 §1.1). Own name only, so bundles can
    tell it from the plain Cisco fallback.
    shortcut: no ZTE-specific show/error wording, upgrade when ZTE command references are obtained."""

    name = "zxros"


# =============================== MikroTik =======================================
class MikrotikDialect(Dialect):
    """Menu paths, item commands and sim views live in :mod:`engine.netstack.cli.routeros`."""

    name = "mikrotik"

    def prompt(self, s: CliSession) -> str:
        menu = s.menu.replace(" ", "/") if s.menu else ""
        return f"[admin@{routeros.identity(s)}] {menu}> " if menu else f"[admin@{routeros.identity(s)}] > "

    def run(self, s: CliSession, line: str) -> str:
        return routeros.run(s, line)


# =============================== Junos ==========================================
class JunosDialect(Dialect):
    """Operational ``user@host>`` / configuration ``user@host#`` with a candidate and a commit; grammar,
    candidate/commit/rollback, show and pipes in :mod:`engine.netstack.cli.junos` (Slice 3.6)."""

    name = "junos"

    def prompt(self, s: CliSession) -> str:
        return junos.prompt(s)

    def run(self, s: CliSession, line: str) -> str:
        return junos.run(s, line)

    def start(self, s: CliSession) -> None:
        junos.start(s)

    @staticmethod
    def _compare(old: list[str], new: list[str]) -> str:
        """Line diff used by the SR OS ``compare`` (set-style lines); Junos itself compares trees."""
        diff = [
            f"{d[0]}{d[2:]}" if d[0] in "+-" else None
            for d in difflib.ndiff(old, new)
        ]
        rows = [d for d in diff if d]
        return "[edit]\n" + "\n".join(rows) + "\n" if rows else ""


# =============================== Huawei VRP =====================================
class VrpDialect(Dialect):
    """User view ``<name>``, system view ``[name]``, block views ``[name-view]``; grammar,
    views, config and display in :mod:`engine.netstack.cli.vrp` (Slice 3.5)."""

    name = "vrp"

    def prompt(self, s: CliSession) -> str:
        return vrp.prompt(s)

    def run(self, s: CliSession, line: str) -> str:
        return vrp.run(s, line)

    def start(self, s: CliSession) -> None:
        vrp.start(s)


# =============================== Nokia SR OS (MD-CLI) ============================
class SrosDialect(Dialect):
    """MD-CLI: ``edit-config private`` -> candidate, ``commit`` -> running, ``info``.

    ponytail: the real prompt carries a context line (``(pr)[/configure]``) above
    ``A:admin@name#``; here one line, ``pwc`` would print the context.
    """

    name = "sros"
    user = "admin"
    ops: ClassVar[dict[str, str]] = {
        "show router route-table": "show ip route",
        "show router interface": "show ip interface brief",
        "show router ospf neighbor": "show ip ospf neighbor",
        "show router isis adjacency": "show isis neighbors",
        "show router bgp summary": "show ip bgp summary",
        "show router arp": "show arp",
        "show version": "show version",
    }

    def prompt(self, s: CliSession) -> str:
        return f"A:{self.user}@{s.device.name}#"

    def _err(self, s: CliSession, what: str = "Unrecognized command") -> str:
        # UNVERIFIED wording and number; the "MINOR:" severity prefix is the SR OS style.
        return f"MINOR: CLI {what}.\n"

    def run(self, s: CliSession, line: str) -> str:
        words = line.split()
        low = " ".join(words)
        rc = s.runcfg
        if words[0] == "edit-config" and len(words) >= 2:
            if words[1] not in ("private", "exclusive", "global", "read-only"):
                return self._err(s, "Invalid element value")
            s.mode = "candidate"
            s.candidate = RunningConfig(rc.text(), rc.shapes, rc.comment) if rc else None
            return ""
        if words[0] == "quit-config" and s.mode == "candidate":   # UNVERIFIED command name
            s.mode, s.candidate = "oper", None
            return ""
        if low in ("info", "info flat", "admin show configuration", "admin show configuration flat") and rc is not None:
            return (s.candidate or rc).text() if s.mode == "candidate" else rc.text()
        if s.mode == "candidate" and s.candidate is not None:
            cand = s.candidate
            if words[0] == "commit":
                rc.lines = list(cand.lines)
                return ""
            if words[0] == "discard":
                s.candidate = RunningConfig(rc.text(), rc.shapes, rc.comment)
                return ""
            if words[0] == "compare":
                return JunosDialect._compare(rc.lines, cand.lines)
            if words[0] == "delete" and len(words) > 1 and cand.match(low) is None:
                return "" if cand.delete_path(" ".join(words[1:])) else self._err(s, "Invalid element value")
            if cand.is_comment(low):
                return ""
            if cand.feed(s.stack, low) is not None:
                return ""
        elif low.startswith("/configure"):
            return self._err(s, "Operation not allowed in this mode (use edit-config)")
        if words[0] == "ping" and len(words) >= 2:
            return s._do_ping(words[1], count=_opts(words, "count", 5))
        if words[0] == "traceroute" and len(words) >= 2:
            return s._do_traceroute(words[1])
        out = self._sim_exec(s, words, self.ops)
        return out if out is not None else self._err(s)


# =============================== Nokia SR Linux ==================================
class SrlDialect(Dialect):
    """SR Linux CLI, fidelity: prompt + candidate workflow (registry ``prompt``; show tables are 2 mappings).

    Commands (Nokia SR Linux documentation, https://documentation.nokia.com/srlinux/25-10/books/config-basics/
    configuration-management.html unless noted):
    - ``enter candidate [private|exclusive|shared] [name <n>]`` opens a candidate; ``enter running`` leaves it.
    - ``commit now`` applies and returns to running; ``commit stay`` applies and keeps a fresh candidate.
    - ``discard now`` drops uncommitted changes and returns to running; ``discard stay`` drops and stays.
    - ``diff`` compares the candidate with its baseline (System Management Guide, e.g.
      https://documentation.nokia.com/srlinux/25-3/books/pdf/System_Management_Guide_25.3.pdf).
    - ``info`` / ``info flat`` / ``info from running``: current datastore, set statements, running datastore.
    - ``show interface brief`` (Interfaces Guide, https://documentation.nokia.com/srlinux/23-7/books/pdf/Interfaces-Guide_23.7.pdf)
      and ``show network-instance default route-table`` (shape of the IPv4 route table; exact syntax is
      release-specific, see https://documentation.nokia.com/srlinux/26-7/books/advanced-solutions/acg2119-bgp-leak.html).
    - ``set / <path>`` / ``delete / <path>`` edit the candidate with absolute paths.

    shortcut: the real prompt has a ``--{ candidate shared default }--[  ]--`` status line above ``A:host#``
    and ``info`` prints a tree; here one prompt line and ``info`` == ``info flat``. Upgrade with a tree renderer.
    shortcut: error wording ("Parsing error: Unknown token") and ``quit``/``exit`` inside a candidate (drops it,
    back to running) are UNVERIFIED; no image or public CLI reference was read for them.
    """

    name = "srl"
    ops: ClassVar[dict[str, str]] = {
        "show interface brief": "show ip interface brief",
        "show network-instance default route-table": "show ip route",
    }

    def prompt(self, s: CliSession) -> str:
        return f"A:{s.device.name}#"

    def _err(self, tok: str) -> str:
        return f"Parsing error: Unknown token '{tok}'.\n"

    def run(self, s: CliSession, line: str) -> str:
        words = line.split()
        low = " ".join(words)
        rc = s.runcfg
        cand = s.candidate
        if low.startswith("enter candidate"):
            opts = words[2:]
            if opts and opts[0] in ("private", "exclusive", "shared"):
                opts = opts[1:]
            if opts and (opts[0] != "name" or len(opts) != 2):
                return self._err(opts[0])
            s.mode = "candidate"
            s.candidate = RunningConfig(rc.text(), rc.shapes, rc.comment) if rc else None
            return ""
        if low == "enter running" or (words[0] in ("quit", "exit") and s.mode == "candidate"):
            s.mode, s.candidate = "running", None
            return ""
        if words[0] in ("quit", "exit"):
            return ""
        if words[0] == "info" and rc is not None:
            args = words[1:]
            if args and args[0] == "flat":
                args = args[1:]
            if args not in ([], ["from", "running"]):
                return self._err(args[0])
            return cand.text() if cand is not None and args == [] else rc.text()
        if s.mode == "candidate" and cand is not None and rc is not None:
            if words[0] == "commit" and words[1:] in (["now"], ["stay"]):
                rc.lines = list(cand.lines)
                if words[1] == "now":
                    s.mode, s.candidate = "running", None
                return ""
            if words[0] == "discard" and words[1:] in (["now"], ["stay"]):
                s.candidate = None if words[1] == "now" else RunningConfig(rc.text(), rc.shapes, rc.comment)
                if words[1] == "now":
                    s.mode = "running"
                return ""
            if low == "diff":
                rows = [f"{d[0]} {d[2:]}" for d in difflib.ndiff(rc.lines, cand.lines) if d[0] in "+-"]
                return "\n".join(rows) + "\n" if rows else ""
            if words[0] == "delete" and len(words) > 1:
                return "" if cand.delete_path(" ".join(words[1:])) else self._err(words[1])
            if cand.is_comment(low) or cand.feed(s.stack, low) is not None:
                return ""
        out = self._sim_exec(s, words, self.ops)
        return out if out is not None else self._err(next(w for w in words + [words[0]] if w not in ("set", "/")))


# =============================== registry ========================================
CISCO = CiscoDialect()
MIKROTIK = MikrotikDialect()
_BY_NOS: dict[str, Dialect] = {
    "ios": IosxeDialect(),
    "routeros": MIKROTIK,
    "junos": JunosDialect(),
    "vrp": VrpDialect(),
    "eos": EosDialect(),
    "nxos": NxosDialect(),
    "iosxr": IosxrDialect(),
    "zxr-os": ZxrosDialect(),
    "sros": SrosDialect(),
    "srl": SrlDialect(),
}


def for_nos(nos: str) -> Dialect:
    return _BY_NOS.get(nos, CISCO)
