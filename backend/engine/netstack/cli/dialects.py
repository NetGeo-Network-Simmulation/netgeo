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
- SR OS MD-CLI / SR Linux: documentation.nokia.com (MD-CLI user guide and command reference; SR Linux "Configuration
  management", config-basics book 26-7); grammar, schema, sources and the UNVERIFIED lists in :mod:`engine.netstack.cli.sros`,
  :mod:`engine.netstack.cli.srl` and the shared :mod:`engine.netstack.cli.pathcfg` (founder plan C9).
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
import re
from typing import TYPE_CHECKING

from engine.netstack.cli import (
    eos,
    fwcli,
    iosxe,
    iosxr,
    junos,
    linuxhost,
    nxos,
    routeros,
    srl,
    sros,
    vrp,
    winhost,
)
from engine.netstack.cli.runcfg import RunningConfig

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


def _caret(prompt: str, offset: int = 0) -> str:
    """The ``^`` line vendors print under the offending token."""
    return " " * (len(prompt) + offset) + "^\n"


def _opts(words: list[str], key: str, default: int) -> int:
    """``count 5`` / ``-c 5`` style numeric option."""
    return int(words[words.index(key) + 1]) if key in words[:-1] else default


_LOGICAL_IFACES = (
    "lo", "loopback", "vlan", "port-channel", "tunnel", "irb", "ae", "gr", "lt", "st",
    "management", "mgmt",
)


def _logical_iface(name: str) -> bool:
    low = name.lower()
    return any(low.startswith(prefix) for prefix in _LOGICAL_IFACES)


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
        name = iosxe.hostname(s)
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
        if stmt.startswith("interface "):
            name = stmt.split(None, 1)[1]
            has_ports = any(not getattr(i, "virtual", False) for i in s.device.interfaces.values())
            if has_ports and name not in s.device.interfaces and not _logical_iface(name):
                return self.invalid(s, line)
        shape = rc.match(stmt, s.stack)
        if (shape is None and s.device.nos == "frr" and s.stack and s.stack[-1][1].startswith("router bgp ")
                and rc.match(stmt, [*s.stack, (1, "address-family ipv4 unicast")])):
            af = [*s.stack]  # FRR: ipv4 unicast is implicit directly under router bgp; the mode stays (R05)
            rc.feed(af, "address-family ipv4 unicast")
            rc.feed(af, stmt)
            return ""
        ctx = tuple(t for i, t in s.stack if shape and i < shape.indent)
        if shape is not None and (ctx, stmt) in rc.statements():
            rc.feed(s.stack, stmt)           # already running: accept, only the mode moves
            self.sync(s)
            return ""
        neg = rc.negations
        if shape is None and neg and words[0] in neg:
            rest = stmt.split(None, 1)[1] if len(words) > 1 else ""
            gone = rc.negate(s.stack, rest)
            if rest == "ip address" and s.device.nos != "frr":  # FRR wants the address
                gone = rc.drop(s.stack, rest)
            out = s._cisco_config(line, words)   # the sim follows the text
            return "" if gone or not out.startswith("%") else self.invalid(s, line)
        out = s._cisco_config(line, words)   # sim-state commands act first
        if not out.startswith("%"):
            if words[:2] == ["ip", "address"] and s.device.nos != "frr":
                rc.drop(s.stack, "ip address")
            rc.feed(s.stack, stmt)           # mirrored into the running-config text
            self.sync(s)
            return out
        if shape is not None:
            if words[0] == "hostname":
                rc.drop([], "hostname")
            rc.feed(s.stack, stmt)
            self.sync(s)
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
            name = s.stack[0][1].split()[1]   # an interface the config already had is entered too
            s.current_iface = name if name in s.device.interfaces else None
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
    """MD-CLI: ``edit-config`` / ``configure`` modes, the configure tree with path validation, candidate / commit / confirmed /
    rollback and the show tables live in :mod:`engine.netstack.cli.sros` (founder plan C9)."""

    name = "sros"

    def prompt(self, s: CliSession) -> str:
        return sros.prompt(s)

    def run(self, s: CliSession, line: str) -> str:
        return sros.run(s, line)

    def start(self, s: CliSession) -> None:
        sros.start(s)


# =============================== Nokia SR Linux ==================================
class SrlDialect(Dialect):
    """SR Linux CLI: candidate datastore, path-based ``set`` / ``delete`` / ``info``, ``commit``, ``diff``, checkpoints and the
    show tables live in :mod:`engine.netstack.cli.srl` (founder plan C9)."""

    name = "srl"

    def prompt(self, s: CliSession) -> str:
        return srl.prompt(s)

    def run(self, s: CliSession, line: str) -> str:
        return srl.run(s, line)

    def start(self, s: CliSession) -> None:
        srl.start(s)


# =============================== simulated host OS ================================
class LinuxHostDialect(CiscoDialect):
    """Host node with ``os == "linux"``: Ubuntu-style bash over the sim (:mod:`.linuxhost`). Subclasses the Cisco-like
    dialect only so ``enable`` / ``configure terminal`` (the generic console older projects and tests use on hosts) keep working."""

    name = "linux-host"

    def prompt(self, s: CliSession) -> str:
        return CiscoDialect.prompt(self, s) if s.mode.startswith("config") else linuxhost.prompt(s)

    def run(self, s: CliSession, line: str) -> str:
        return s._cisco(line) if s.mode.startswith("config") or linuxhost.legacy_mode_line(line) else linuxhost.run(s, line)

    def start(self, s: CliSession) -> None:
        linuxhost.start(s)


class WindowsHostDialect(Dialect):
    """Host node with ``os == "windows"``: cmd.exe over the sim (:mod:`.winhost`)."""

    name = "windows-host"

    def prompt(self, s: CliSession) -> str:
        return winhost.prompt(s)

    def run(self, s: CliSession, line: str) -> str:
        return winhost.run(s, line)

    def start(self, s: CliSession) -> None:
        winhost.start(s)


class _FwDialect(Dialect):
    """FortiOS / PAN-OS / VyOS first-lab CLI (:mod:`.fwcli`, RC24 N-05)."""

    def __init__(self, name: str, key: str) -> None:
        self.name, self._k = name, key

    def prompt(self, s: CliSession) -> str:
        return getattr(fwcli, f"{self._k}_prompt")(s)

    def run(self, s: CliSession, line: str) -> str:
        line = line.strip()
        head, *pipes = (seg.strip() for seg in re.split(r"\s\|\s*", line)) if " |" in line and line.split()[0] in ("show", "get", "diagnose") else (line,)
        if head.endswith("?"):  # the help key: lists the next words, never executes
            return fwcli.fw_help(getattr(fwcli, {"fg": "_FG_HELP", "pa": "_PA_HELP", "vy": "_VY_HELP"}[self._k]), head[:-1])
        out = getattr(fwcli, f"{self._k}_run")(s, head) if head and not head.startswith("#") else ""
        if pipes:
            out = fwcli.fw_pipe(out, pipes, self._k)
        s.runcfg = RunningConfig(getattr(fwcli, f"{self._k}_text")(s), (), "#")  # cliwriteback stores it (N-54)
        return out

    def start(self, s: CliSession) -> None:
        getattr(fwcli, f"{self._k}_start")(s)
        s.runcfg = RunningConfig(getattr(fwcli, f"{self._k}_text")(s), (), "#")


_HOST_OS: dict[str, Dialect] = {"linux": LinuxHostDialect(), "windows": WindowsHostDialect()}


def for_device(dev) -> Dialect:
    """A host with an operating system gets its shell; everything else follows the NOS."""
    return _HOST_OS.get(getattr(dev, "os", None) or "") or for_nos(getattr(dev, "cli_nos", None) or dev.nos)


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
    "fortios": _FwDialect("fortios", "fg"),
    "panos": _FwDialect("panos", "pa"),
    "vyos": _FwDialect("vyos", "vy"),
}

_VENDOR_ALIASES = {
    "arista-eos": "eos",
    "cisco-ios": "ios",
    "cisco-ios-xe": "ios",
    "ios-xe": "ios",
    "iosxe": "ios",
    "cisco-ios-xr": "iosxr",
    "ios-xr": "iosxr",
    "cisco-nx-os": "nxos",
    "cisco-nxos": "nxos",
    "juniper-junos": "junos",
    "huawei-vrp": "vrp",
    "nokia-sr-os": "sros",
    "nokia-sros": "sros",
    "sr-os": "sros",
    "nokia-sr-linux": "srl",
    "mikrotik-routeros": "routeros",
    "arubaos-switch": "ios",
    "fastiron": "ios",
    "rgos": "ios",
    "ios-ap": "ios",
    "cumulus": "frr",
    "sonic": "frr",
}
_DIALECT_LABELS = {
    "iosxe": "Cisco IOS-XE",
    "iosxr": "Cisco IOS-XR",
    "nxos": "Cisco NX-OS",
    "eos": "Arista EOS",
    "junos": "Juniper JunOS",
    "vrp": "Huawei VRP",
    "sros": "Nokia SR OS",
    "srl": "Nokia SR Linux",
    "routeros": "MikroTik RouterOS",
    "mikrotik": "MikroTik RouterOS",
    "zxros": "ZTE ZXROS",
    "fortios": "Fortinet FortiOS",
    "panos": "Palo Alto PAN-OS",
    "vyos": "VyOS",
    "cisco": "Cisco-like",
}


def for_nos(nos: str) -> Dialect:
    return _BY_NOS.get(canonical_nos(nos), CISCO)


def canonical_nos(nos: str) -> str:
    key = nos.strip().lower().replace("_", "-")
    return _VENDOR_ALIASES.get(key, key)


def dialect_banner(nos: str) -> str:
    """Human-readable console banner; unsupported vendor CLIs never masquerade as native."""
    key = nos.strip().lower().replace("_", "-")
    target = canonical_nos(nos)
    if target in _BY_NOS:
        return f"{_DIALECT_LABELS[_BY_NOS[target].name]} dialect"
    if key in ("frr", "cumulus", "sonic"):
        return "FRRouting command format"
    if key in ("forgeos", "netgeo", ""):
        return "NetGeo OS dialect"  # the default OS: nothing is unavailable
    return f"generic NetGeo OS dialect (native {nos} CLI unavailable)"
