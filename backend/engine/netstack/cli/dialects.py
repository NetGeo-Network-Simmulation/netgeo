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
  ``system-view`` -> ``[HUAWEI]``, ``return`` goes straight to user view.
- SR OS MD-CLI: documentation.nokia.com MD-CLI command reference: ``edit-config
  private`` opens a private candidate, ``compare``, ``discard``, ``commit``;
  ``(pr)`` marks private mode in the context line.
- RouterOS: help.mikrotik.com CLI pages: ``[admin@name] /menu/path>``, ``/export``.

Every error string below is the best documented/remembered vendor shape; the ones
not confirmed against a primary page carry ``UNVERIFIED``. Show output formats
are "shape replicas" over the sim tables, never a claim of device-exact output.
"""
from __future__ import annotations

import difflib
import re
from typing import TYPE_CHECKING, ClassVar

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

    def _config_text(self, s: CliSession) -> str:
        return s.runcfg.text() if s.runcfg is not None else ""


# =============================== Cisco-like =====================================
class CiscoDialect(Dialect):
    """IOS / IOS-XR / NX-OS / FRR vtysh / anything without a dedicated dialect.

    ponytail: IOS-XR (``RP/0/RP0/CPU0:`` prompt, ``commit``) and NX-OS keep the IOS
    prompt style until they get their own dialect.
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


class EosDialect(CiscoDialect):
    """Arista EOS: Cisco-like modes, EOS interface naming in prompts."""

    name = "eos"
    _ABBR: ClassVar[tuple[tuple[str, str], ...]] = (("Ethernet", "Et"), ("Loopback", "Lo"), ("Vlan", "Vl"), ("Vxlan", "Vx"),
             ("Management", "Ma"), ("Port-Channel", "Po"))

    def sub_name(self, s: CliSession) -> str:
        # UNVERIFIED beyond the documented interface form `config-if-Et24`; the
        # router/vlan/vrf submode names follow the same pattern from EOS sessions.
        if not s.stack:
            return "if"
        words = [t for _, t in s.stack]
        kind, *rest = words[0].split(None, 1)
        arg = rest[0] if rest else ""
        if kind == "interface":
            for long, short in self._ABBR:
                if arg.startswith(long):
                    arg = short + arg[len(long):]
                    break
            return f"if-{arg}"
        if kind == "router":
            base = "router-" + arg.split()[0]
            return base + "-af" if len(words) > 1 and words[-1].startswith("address-family") else base
        if kind in ("vlan", "vrf"):
            return f"{kind}-{arg}" if kind == "vlan" else kind
        return kind

    def invalid(self, s: CliSession, line: str) -> str:
        return "% Invalid input\n"   # UNVERIFIED: newer EOS appends "(at token N: 'x')"


# =============================== MikroTik =======================================
class MikrotikDialect(Dialect):
    name = "mikrotik"

    def prompt(self, s: CliSession) -> str:
        menu = s.menu.replace(" ", "/") if s.menu else ""
        return f"[admin@{s.device.name}] {menu}> " if menu else f"[admin@{s.device.name}] > "

    def run(self, s: CliSession, line: str) -> str:
        rc = s.runcfg
        low = " ".join(line.lower().split())
        if rc is None:
            return s._mikrotik(line)
        if rc.is_comment(low):
            return ""
        if low in ("/export", "export") or low.startswith(("/export ", "export ")):
            return rc.text()
        # menu navigation: "/ip address" enters, ".." goes up, "/" goes home
        if low == "/":
            s.menu = ""
            return ""
        if low == "..":
            s.menu = s.menu.rsplit(" ", 1)[0] if " " in s.menu else ""
            return ""
        full = " ".join(line.split())
        if not full.startswith("/") and s.menu:
            full = f"{s.menu} {full}"
        if rc.match(full) is not None:
            rc.feed(s.stack, full)
            return ""
        if full in self._menus(rc):
            s.menu = full
            return ""
        out = s._mikrotik(full)
        if out.startswith("bad command name"):
            return f"bad command name {line.split()[0]} (line 1 column 1)\n"
        return out

    @staticmethod
    def _menus(rc: RunningConfig) -> set[str]:
        """Every menu path the stored statements live in (``/ip address``, ``/ip``)."""
        out = set()
        for _, _, stmt in rc._parse():
            m = re.match(r"(/[\w\- ]+?)\s+(?:add|set)\b", stmt)
            if m:
                parts = m.group(1).split()
                out.update(" ".join(parts[:n]) for n in range(1, len(parts) + 1))
        return out


# =============================== Junos ==========================================
class JunosDialect(Dialect):
    """Operational ``user@host>`` / configuration ``user@host#`` with a candidate.

    ``set``/``delete`` edit the candidate, ``commit`` makes it the running config,
    ``rollback``/``rollback 0`` drops it. ``show configuration`` prints the running
    config in the set form config-gen renders (the device would print the braces
    form unless ``| display set``).
    """

    name = "junos"
    user = "user"
    ops: ClassVar[dict[str, str]] = {   # vendor command -> sim table renderer (shape replica)
        "show route": "show ip route",
        "show interfaces terse": "show ip interface brief",
        "show ospf neighbor": "show ip ospf neighbor",
        "show isis adjacency": "show isis neighbors",
        "show bgp summary": "show ip bgp summary",
        "show arp": "show arp",
        "show version": "show version",
    }

    def prompt(self, s: CliSession) -> str:
        return f"{self.user}@{s.device.name}{'#' if s.mode == 'config' else '>'}"

    def _syntax(self, s: CliSession, config: bool) -> str:
        # UNVERIFIED wording: "syntax error." in configuration mode, "unknown command."
        # in operational mode, caret under the token.
        return _caret(self.prompt(s), 1) + ("syntax error.\n" if config else "unknown command.\n")

    def run(self, s: CliSession, line: str) -> str:
        words = line.split()
        low = " ".join(words)
        rc = s.runcfg
        if s.mode == "config":
            return self._config(s, line, words, low)
        if words[0] == "configure":
            s.mode = "config"
            s.candidate = RunningConfig(rc.text(), rc.shapes, rc.comment) if rc else None
            return "Entering configuration mode\n"
        if words[0] in ("exit", "quit"):
            return ""
        if low.startswith("show configuration") and rc is not None:
            return rc.text()
        if words[0] == "ping" and len(words) >= 2:
            return s._do_ping(words[1], count=_opts(words, "count", 5))
        if words[0] == "traceroute" and len(words) >= 2:
            return s._do_traceroute(words[-1])
        out = self._sim_exec(s, words, self.ops)
        return out if out is not None else self._syntax(s, config=False)

    def _config(self, s: CliSession, line: str, words: list[str], low: str) -> str:
        cand = s.candidate
        if words[0] == "exit" or low == "exit configuration-mode":
            s.mode, s.candidate = "oper", None
            return "Exiting configuration mode\n"
        if cand is None:
            return self._syntax(s, config=True)
        if words[0] == "commit":
            if low.endswith("check"):
                return "configuration check succeeds\n"
            s.runcfg.lines = list(cand.lines)
            return "commit complete\n"
        if words[0] == "rollback":
            s.candidate = RunningConfig(s.runcfg.text(), s.runcfg.shapes, s.runcfg.comment)
            return "load complete\n"
        if low.startswith("show"):
            if "compare" in low:
                return self._compare(s.runcfg.lines, cand.lines)
            return cand.text()
        if words[0] == "delete" and cand.match(low) is None:
            if cand.delete_path(" ".join(words[1:])):
                return ""
            return "warning: statement not found\n"
        if cand.is_comment(low):
            return ""
        if cand.feed(s.stack, low) is None:
            return self._syntax(s, config=True)
        return ""

    @staticmethod
    def _compare(old: list[str], new: list[str]) -> str:
        diff = [
            f"{d[0]}{d[2:]}" if d[0] in "+-" else None
            for d in difflib.ndiff(old, new)
        ]
        rows = [d for d in diff if d]
        return "[edit]\n" + "\n".join(rows) + "\n" if rows else ""


# =============================== Huawei VRP =====================================
class VrpDialect(Dialect):
    """User view ``<name>``, system view ``[name]``, block views ``[name-view]``."""

    name = "vrp"
    ops: ClassVar[dict[str, str]] = {
        "display ip routing-table": "show ip route",
        "display ip interface brief": "show ip interface brief",
        "display ospf peer": "show ip ospf neighbor",
        "display isis peer": "show isis neighbors",
        "display bgp peer": "show ip bgp summary",
        "display arp": "show arp",
        "display version": "show version",
    }

    def prompt(self, s: CliSession) -> str:
        n = s.device.name
        return f"<{n}>" if s.mode == "user" else f"[{n}{self.view(s)}]"

    @staticmethod
    def view(s: CliSession) -> str:
        """View suffix. ``interface X`` -> ``-X`` is documented; the protocol views
        (``-ospf-1``, ``-bgp``, ``-bgp-af-ipv4``, ...) are UNVERIFIED."""
        out = ""
        for _, t in s.stack:
            w = t.split()
            if w[0] == "interface":
                out += f"-{w[1]}"
            elif w[0] in ("ospf", "isis"):
                out += f"-{w[0]}-{w[1]}"
            elif w[0] == "area":
                out += f"-area-{w[1]}"
            elif w[0] == "bgp":
                out += "-bgp"
            elif w[0] == "ipv4-family":
                out += "-af-ipv4"
            elif w[:2] == ["ip", "vpn-instance"]:
                out += f"-vpn-instance-{w[2]}"
            else:
                out += "-" + "".join(w)
        return out

    def _unrecognized(self, s: CliSession) -> str:
        # UNVERIFIED wording (no primary page read); caret under the first token.
        return _caret(self.prompt(s)) + "Error: Unrecognized command found at '^' position.\n"

    def run(self, s: CliSession, line: str) -> str:
        words = line.split()
        low = " ".join(words)
        rc = s.runcfg
        if words[0] == "return":
            s.mode, s.stack = "user", []
            return ""
        if words[0] == "quit":
            if s.stack:
                s.stack.pop()
            elif s.mode == "system":
                s.mode = "user"
            return ""
        if words[0] in ("system-view", "sys") and s.mode == "user":
            s.mode = "system"
            return "Enter system view, return user view with return command.\n"
        if words[0] == "display":
            if low in ("display current-configuration", "display current") and rc is not None:
                return rc.text()
            if words[1:2] == ["this"] and s.mode != "user" and rc is not None:
                return rc.text()   # ponytail: whole config, not just the current view
            out = self._sim_exec(s, words, self.ops)
            return out if out is not None else self._unrecognized(s)
        if words[0] == "ping" and len(words) >= 2:
            return s._do_ping(words[-1], count=_opts(words, "-c", 5))
        if words[0] == "tracert" and len(words) >= 2:
            return s._do_traceroute(words[-1])
        if s.mode == "user" or rc is None:
            return self._unrecognized(s)
        if words[0] == "commit":
            return ""   # UNVERIFIED: whether this release stages config until commit
        if rc.is_comment(low):
            return ""
        if rc.feed(s.stack, low) is not None:
            return ""
        if words[0] == "undo" and len(words) > 1 and rc.negate(s.stack, " ".join(words[1:])):
            return ""
        return self._unrecognized(s)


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


# =============================== registry ========================================
CISCO = CiscoDialect()
MIKROTIK = MikrotikDialect()
_BY_NOS: dict[str, Dialect] = {
    "routeros": MIKROTIK,
    "junos": JunosDialect(),
    "vrp": VrpDialect(),
    "eos": EosDialect(),
    "sros": SrosDialect(),
}


def for_nos(nos: str) -> Dialect:
    return _BY_NOS.get(nos, CISCO)
