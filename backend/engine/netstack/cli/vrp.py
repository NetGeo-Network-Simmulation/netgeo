"""Huawei VRP console depth (Slice 3.5): views, abbreviation, config, display, pipes, save.

An emulated dialect over the sim tables; no Huawei image is used or bundled. It serves
``nos == "vrp"`` (config-gen's ``huawei_vrp.j2``). The running config is the text config-gen
rendered for the node (``configgen.running_config``); typed config commands are mirrored
into it exactly as in :mod:`engine.netstack.cli.iosxe` (keyed single-value statements are
replaced in place, so a paste of the render is a no-op). The version printed by ``display
version`` is read from that render's ``# target:`` header (``config-gen/targets.yaml``:
V800R025C10SPC500, marked PROVISIONAL there).

Grammar: every command is a pattern (``display ip routing-table vpn-instance <name>``); a
word matches a keyword by unique prefix (an exact keyword wins), anything else matches an
argument slot. ``undo`` negates a config command. ``display``, ``ping``, ``tracert``, ``save``
and ``quit`` work in every view; config commands only in the view that owns them. A multi-line
paste (``CliSession.pasting``) may jump from a sub-view to a system-view command, which is how
a config-gen render (``#``-separated blocks, no ``quit``) pastes back; a typed command in the
wrong view is ``Unrecognized`` as on a device.

Commit model (decision, 2026-10-18): IMMEDIATE-APPLY. Evidence for: the template emits no
``commit`` and ends in ``return``; the VRP banner this dialect already printed ("return user
view with return command") and the view prompts the 3.1 tests pin (``[PE1]``) are the
S/AR-style one-stage console; the pinned target is PROVISIONAL, so it cannot establish an NE
two-stage release. Evidence against (not decisive): V800R025C10SPC500 is a NetEngine 8000
guide, and VRP8 NE/CE releases are described in the field as commit-based with ``[~name]``
(committed) / ``[*name]`` (pending) prompts. Not modeled: those prompts, a candidate
configuration, ``abort``, the "uncommitted configuration" warning on ``return``. ``commit`` is
accepted in a config view as a silent no-op so a VRP8 habit does not break a lab.

Facts read on 2026-10-18 (public third-party console transcripts, not Huawei pages; the
support.huawei.com pages are JavaScript-rendered and came back empty):
- error lines ``Error: Unrecognized command found at '^' position.`` with the caret under the
  first bad token (a Huawei AR console log, net-inspect docs) and ``Error:Incomplete command
  found at '^' position.`` (a switch lab log; that log omits the space after ``Error:``, this
  dialect prints it with the space), caret one column past the typed line;
- prompts ``<HUAWEI>`` user view, ``system-view`` -> ``[HUAWEI]``, ``[HUAWEI-GigabitEthernet0/0/3]``
  interface view (same log); ``dis ospf peer`` / ``int g`` style abbreviations are used on real
  consoles;
- ``display ip routing-table`` layout: ``Route Flags: R - relay, D - download to fib``, a rule
  of dashes, ``Routing Tables: Public``, ``Destinations : N        Routes : N``, the column row
  ``Destination/Mask Proto Pre Cost Flags NextHop Interface`` and rows such as ``127.0.0.1/32
  Direct 0 0 D 127.0.0.1 InLoopBack0`` / ``RD`` on an IBGP route (a routing-fundamentals
  presentation by PACNOG showing Huawei output);
- the config-gen syntax (``ip route-static`` with mask, ``ospf N router-id`` / ``area`` /
  ``network`` wildcard, RD and VPN target under ``ipv4-family`` of ``ip vpn-instance``,
  ``peer .. as-number``) is cross-checked in the template header.

UNVERIFIED (no primary page read; taken from field memory): the whole of ``Error: Ambiguous
command found at '^' position.`` and ``Error: Wrong parameter found at '^' position.`` (used
for a bad argument value); the caret column of an Incomplete / Ambiguous error; every sub-view
prompt except ``interface`` (``-ospf-1``, ``-ospf-1-area-0.0.0.0``, ``-isis-1``, ``-bgp``,
``-bgp-af-ipv4``, ``-bgp-af-vpnv4``, ``-bgp-<vpn>``, ``-vpn-instance-X``, ``-vpn-instance-X-af-ipv4``,
``-vlan10``, ``-acl-basic-2000``, ``-acl-adv-3000``, ``-route-policy``, ``-ui-vty0-4``); the
``Enter system view, return user view with return command.`` banner; the Ctrl-Z = ``return``
mapping; ``| include|exclude|begin|section|no-more`` semantics (regex, case-sensitive, ``section``
prints the whole block holding a match) and ``Error: Invalid regular expression``; the whole of
``display version``, ``display interface``, ``display ip interface brief`` (legend, counts,
columns), ``display ospf peer`` / ``peer brief``, ``display bgp peer``, ``display vlan``,
``display arp``, ``display lldp neighbor brief``, ``display ip vpn-instance``, ``display acl``,
``display saved-configuration``; the dotted ``0.0.0.0`` area view name; the protocol numbers
(Pre column) used per route type (VRP defaults: direct 0, ospf 10, isis 15, static 60, rip 100,
bgp 255) and the ``D`` / ``RD`` flag split (static and BGP = ``RD``); the ping / tracert text
(``PING x: 56  data bytes, press CTRL_C to break``, ``Reply from x: bytes=56 Sequence=1
ttl=255 time=1 ms``, ``--- x ping statistics ---``, ``N packet(s) transmitted``, ``Request time
out``, ``traceroute to  x(x), max hops: 30 ,packet length: 40``); the ``save`` confirmation
(``The current configuration will be written to the device.`` / ``Are you sure to
continue?[Y/N]`` / ``Info: Save the configuration successfully.``); ``Info: ... is not
implemented in the NetGeo console.`` (the emulator's own line); the default trunk allowing only
VLAN 1; ``Error: The VPN instance does not exist.`` and ``Error: BGP is already running, local
AS number is N.`` (own wording); the hybrid / dot1q-tunnel link types (config text only).

Deliberate simplifications (``ponytail:``):
- display output is a shape replica over the sim tables: the sim exposes no BGP counters or
  uptime, OSPF dead time / DR / BDR, so those print as 0 / absent; ping prints every reply
  line first and the timeouts after (the sim reports no ordering); ``ttl=255`` is fixed;
- the static-route ``preference``, interface ``mtu``, OSPF / BGP / VPN / VLAN / ACL / route
  policy statements and ``ospf cost`` change the running config only (the sim has no knob);
  addresses, ``shutdown``, ``port link-type`` / ``default vlan`` / ``trunk pvid`` / ``trunk
  allow-pass vlan`` and ``ip route-static`` also change the sim;
- ``ping -vpn-instance`` runs in the global table; area ``0`` is stored and shown as typed
  (the render writes ``area 0``; a device would show ``0.0.0.0``);
- commands outside the grammar that real VRP has (``reboot``, ``debugging``, ``display cpu-usage``,
  ...) answer ``Info: ... is not implemented`` rather than ``Unrecognized``, so abbreviations
  stay as ambiguous as on a device; ``?`` lists keywords only, without descriptions.
"""
from __future__ import annotations

import re
from ipaddress import IPv4Address, IPv4Interface, IPv4Network, ip_address
from typing import TYPE_CHECKING

from engine.netstack.addr import parse_ip_interface6
from engine.netstack.cli.iosxe import (
    Bad,
    CliErr,
    Cmd,
    Err,
    Incomplete,
    Pat,
    _block_end,
    _del,
    _ipv4,
    _mac,
    _optional,
    _pats,
    _resolve,
    _slot,
    _stmts,
    _target_version,
    _walk,
    _wild_ok,
    _words,
)
from engine.netstack.cli.iosxe import (
    _put as _iput,
)
from engine.netstack.cli.runcfg import RunningConfig, Shape
from engine.netstack.routing import Route, Router
from engine.netstack.switching import Switch

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


# =============================== grammar ========================================
_V = "g if ospf area isis bgp bgp-af vpn vpn-af vlan acl rpol ui"   # every config view
_ANY = "* "

_GHOST_USER = _words(
    "reboot reset debugging terminal startup patch delete dir copy cd pwd more mkdir rmdir rename format "
    "check ssh telnet tftp ftp lock schedule undo clock test-aaa stelnet"
)
_GHOST_DISPLAY = _words(
    "clock cpu-usage memory-usage device elabel fan power temperature logbuffer trapbuffer history-command "
    "users startup patch stp mac-address mpls ipv6 ssh telnet ntp-service snmp-agent vrrp traffic-policy "
    "transceiver alarm health diagnostic-information license esn"
)
_GHOST_DISPLAY_IP = _words("fib pool ip-prefix community-filter as-path-filter statistics interface")
_GHOST_DISPLAY_OSPF = _words("lsdb interface routing error cumulative statistics abr-asbr request-queue retrans-queue")
_GHOST_DISPLAY_BGP = _words("routing-table vpnv4 group error paths network")
_GLOBAL_GEN = _words(
    "info-center stp lldp ntp-service snmp-agent aaa local-user clock header telnet stelnet ssh dhcp mpls qos "
    "traffic-filter diffserv domain firewall nqa"
)
_IF_GEN = _words(
    "duplex speed negotiation traffic-filter stp lldp qos mpls vlan-type trust arp dhcp bandwidth statistic "
    "loopback-detect storm-control flow-control"
)
_OSPF_GEN = _words(
    "default-route-advertise import-route bandwidth-reference maximum opaque-capability graceful-restart "
    "stub-router filter-policy preference lsa-originate-interval spf-schedule-interval flooding-control"
)
_AREA_GEN = _words("authentication-mode stub nssa abr-summary default-cost vlink-peer filter")
_ISIS_GEN = _words("cost-style import-route timer preference level-1 level-2 silent-interface flash-flood")
_BGP_GEN = _words(
    "import-route default-route maximum preference timer graceful-restart bestroute group reflector cluster-id "
    "synchronization nexthop"
)
_PEER_OPTS = _words(
    "description ebgp-max-hop password next-hop-local reflect-client route-policy timer group substitute-as "
    "allow-as-loop bfd advertise-community advertise-ext-community keep-all-routes default-route-advertise "
    "ip-prefix filter-policy as-path-filter route-update-interval ignore"
)
_VPNAF_GEN = _words("apply-label tnl-policy import export prefix-limit routing-table")
_UI_GEN = _words("authentication-mode set protocol idle-timeout screen-length user acl shell")

CMDS = _pats([
    ("system-view", "sysview", "u"), ("quit", "quit", _ANY), ("return", "ret", _V), ("commit", "noop", _V),
    ("save <rest...>", "save", _ANY), ("screen-length <rest...>", "noop", _ANY),
    ("display current-configuration", "dcc", _ANY), ("display current-configuration interface <if>", "dcc_if", _ANY),
    ("display this", "this", _V), ("display saved-configuration", "saved", _ANY),
    ("display ip interface brief", "ipbrief", _ANY), ("display interface", "interface", _ANY),
    ("display interface <if>", "interface", _ANY),
    ("display ip routing-table", "route", _ANY), ("display ip routing-table vpn-instance <name>", "route", _ANY),
    ("display ip routing-table protocol <name>", "route", _ANY),
    ("display ip vpn-instance", "vpninst", _ANY),
    ("display ospf peer", "ospf_nbr", _ANY), ("display ospf peer brief", "ospf_brief", _ANY),
    ("display bgp peer", "bgp_peer", _ANY),
    ("display vlan", "dvlan", _ANY), ("display version", "version", _ANY), ("display arp", "arp", _ANY),
    ("display lldp neighbor brief", "lldp", _ANY), ("display acl <n>", "dacl", _ANY),
    *[(f"display {g} <rest...>", "ghost", _ANY) for g in _GHOST_DISPLAY],
    *[(f"display ip {g} <rest...>", "ghost", _ANY) for g in _GHOST_DISPLAY_IP],
    *[(f"display ospf {g} <rest...>", "ghost", _ANY) for g in _GHOST_DISPLAY_OSPF],
    *[(f"display bgp {g} <rest...>", "ghost", _ANY) for g in _GHOST_DISPLAY_BGP],
    ("ping <rest...>", "ping", _ANY), ("tracert <rest...>", "trace", _ANY),
    *[(f"{g} <rest...>", "ghost", "u") for g in _GHOST_USER],
    # ---- system view
    ("sysname <name?>", "sysname", "g"),
    ("interface <ifraw> <n?>", "interface_view", "g"),
    ("ospf <rest...>", "ospf", "g"), ("isis <pid?>", "isis", "g"), ("bgp <asn>", "bgp", "g"),
    ("ip vpn-instance <name>", "vpn", "g"),
    ("vlan batch <rest...>", "vlan_batch", "g"), ("vlan <id>", "vlan", "g"),
    ("acl <rest...>", "acl", "g"), ("route-policy <name> <rest...>", "rpol", "g"),
    ("user-interface <rest...>", "ui", "g"),
    ("ip route-static <rest...>", "route_static", "g"), ("ipv6 route-static <rest...>", "cfg", "g"),
    ("ip ip-prefix <rest...>", "cfg", "g"), ("ip community-filter <rest...>", "cfg", "g"),
    ("ip as-path-filter <rest...>", "cfg", "g"), ("ip pool <rest...>", "cfg", "g"),
    ("ipv6", "cfg", "g"),
    *[(f"{k} <rest...>", "cfg", "g") for k in _GLOBAL_GEN],
    # ---- interface view
    ("ip address <rest...>", "ipaddr", "if"), ("ipv6 address <rest...>", "ipv6addr", "if"),
    ("ipv6 enable", "cfg", "if"), ("nat outbound <rest...>", "cfg", "if"), ("shutdown", "shut", "if"), ("portswitch", "portsw", "if"), ("mtu <n>", "mtu", "if"),
    ("description <rest...>", "desc", "if vpn vlan area acl rpol ospf bgp isis"),
    ("port link-type", "linktype", "if"), ("port link-type access", "linktype", "if"), ("port link-type trunk", "linktype", "if"),
    ("port link-type hybrid", "linktype", "if"), ("port link-type dot1q-tunnel", "linktype", "if"),
    ("port default vlan <id?>", "pvlan", "if"), ("port trunk pvid vlan <id?>", "pvid", "if"),
    ("port trunk allow-pass vlan <rest...>", "ptrunk", "if"),
    ("ip binding vpn-instance <name>", "bind", "if"),
    ("isis enable <pid?>", "cfg", "if"), *[(f"isis {k} <rest...>", "cfg", "if") for k in
                                           _words("cost circuit-type silent authentication-mode")],
    ("ospf cost <n>", "cfg", "if"), ("ospf timer <rest...>", "cfg", "if"), ("ospf dr-priority <n>", "cfg", "if"),
    ("ospf network-type <t>", "cfg", "if"), ("ospf authentication-mode <rest...>", "cfg", "if"),
    ("ospf enable <rest...>", "cfg", "if"), ("dot1q termination vid <n>", "cfg", "if"),
    *[(f"{k} <rest...>", "cfg", "if") for k in _IF_GEN],
    # ---- ospf / area / isis
    ("area <area>", "area", "ospf"), ("silent-interface all", "cfg", "ospf"), ("silent-interface <if>", "silent", "ospf"),
    *[(f"{k} <rest...>", "cfg", "ospf") for k in _OSPF_GEN],
    ("network <a> <w>", "ospfnet", "area"), *[(f"{k} <rest...>", "cfg", "area") for k in _AREA_GEN],
    ("network-entity <net>", "cfg", "isis"), ("is-level <l>", "cfg", "isis"),
    *[(f"{k} <rest...>", "cfg", "isis") for k in _ISIS_GEN],
    # ---- bgp
    ("router-id <ip>", "rid", "bgp"),
    ("peer <peer> as-number <asn>", "peeras", "bgp"), ("peer <peer> connect-interface <if>", "peerif", "bgp"),
    ("peer <peer> enable", "peer", "bgp bgp-af"),
    *[(f"peer <peer> {k} <rest...>", "peer", "bgp bgp-af") for k in _PEER_OPTS], ("peer <peer>", "peer", "bgp bgp-af"),
    ("ipv4-family unicast", "af", "bgp bgp-af"), ("ipv4-family vpnv4", "af", "bgp bgp-af"),
    ("ipv4-family vpn-instance <name>", "af", "bgp bgp-af"), ("ipv4-family multicast", "af", "bgp bgp-af"),
    ("ipv6-family unicast", "af", "bgp bgp-af"), ("ipv6-family vpnv6", "af", "bgp bgp-af"),
    ("ipv6-family vpn-instance <name>", "af", "bgp bgp-af"),
    ("network <a> <m>", "bgpnet", "bgp bgp-af"),
    *[(f"{k} <rest...>", "cfg", "bgp bgp-af") for k in _BGP_GEN],
    # ---- vpn-instance
    ("ipv4-family", "af", "vpn vpn-af"), ("ipv6-family", "af", "vpn vpn-af"),
    ("route-distinguisher <rd>", "rd", "vpn-af"), ("vpn-target <rt> <dir?>", "rt", "vpn-af"),
    *[(f"{k} <rest...>", "cfg", "vpn-af") for k in _VPNAF_GEN],
    # ---- vlan / acl / route-policy / user-interface
    ("name <word>", "vname", "vlan"),
    ("rule <rest...>", "rule", "acl"),
    ("if-match <rest...>", "cfg", "rpol"), ("apply <rest...>", "cfg", "rpol"),
    *[(f"{k} <rest...>", "cfg", "ui") for k in _UI_GEN],
])


# =============================== names / helpers ================================
_IFTYPES = ("GigabitEthernet", "XGigabitEthernet", "10GE", "25GE", "40GE", "100GE", "Ethernet", "Eth-Trunk",
            "LoopBack", "Vlanif", "NULL", "Tunnel", "MEth", "Serial")
_VIRTUAL = ("LoopBack", "Vlanif", "Eth-Trunk", "NULL", "Tunnel")
_SHORT = (("XGigabitEthernet", "XGE"), ("GigabitEthernet", "GE"), ("Ethernet", "Eth"))


def _short(name: str) -> str:
    for long, short in _SHORT:
        if name.startswith(long):
            return short + name[len(long):]
    return name


def hostname(s: CliSession) -> str:
    for ln in s.runcfg.lines if s.runcfg else ():
        if ln.startswith("sysname "):
            return ln.split(None, 1)[1].strip()
    return s.device.name


def _canon_if(s: CliSession, tok: str) -> str | None:
    """Interface name from an abbreviation (``g0/0/1``, ``lo0``, ``10ge0/0/3``) the sim or
    running config knows; a virtual type (or a type the sim has no port of) is taken as typed."""
    by_low = {n.lower(): n for n in s.device.interfaces}
    if tok.lower() in by_low:
        return by_low[tok.lower()]
    if name := cfgsim.subif_name(s, tok, _canon_if):
        return name
    m = re.fullmatch(r"(\d*[A-Za-z][A-Za-z-]*)\s*(\d\S*)", tok)
    if not m:
        return None
    pre = m[1].lower()
    full = [t for t in _IFTYPES if t.lower() == pre] or [t for t in _IFTYPES if t.lower().startswith(pre)]
    if len(full) != 1:
        return None
    name = full[0] + m[2]
    if name.lower() in by_low:
        return by_low[name.lower()]
    for ln in s.runcfg.lines if s.runcfg else ():
        if ln.lower() == f"interface {name}".lower():
            return ln.split(None, 1)[1]
    return name if full[0] in _VIRTUAL or not any(n.startswith(full[0].lower()) for n in by_low) else None


def _sim_if(s: CliSession):
    return s.device.interfaces.get(s.current_iface or "")


def _plen(tok: str) -> int | None:
    """Prefix length of ``24`` or a contiguous dotted mask, else None."""
    if tok.isdigit():
        return int(tok) if int(tok) <= 32 else None
    a = _ipv4(tok)
    if a is None:
        return None
    inv = ~int(a) & 0xFFFFFFFF
    return None if inv & (inv + 1) else 32 - inv.bit_length()


def _dotted(plen: int) -> str:
    return str(IPv4Network(f"0.0.0.0/{plen}").netmask)


def _vl(args: list[str]) -> set[int]:
    """VRP VLAN list: ``10 20 to 30``."""
    out, toks = set(), list(args)
    while toks:
        a = int(toks.pop(0))
        b = a
        if toks and toks[0].lower() == "to":
            toks.pop(0)
            b = int(toks.pop(0))
        if not 1 <= a <= b <= 4094:
            raise ValueError
        out |= set(range(a, b + 1))
    return out


def _fmt_vl(vs: set[int]) -> str:
    out, run = [], []
    for v in [*sorted(vs), None]:
        if run and v == run[-1] + 1:
            run.append(v)
            continue
        if run:
            out += [str(run[0]), "to", str(run[-1])] if len(run) > 2 else [str(x) for x in run]
        run = [v] if v is not None else []
    return " ".join(out)


def _area_num(a: str) -> int | None:
    if a.isdigit():
        return int(a)
    v = _ipv4(a)
    return int(v) if v is not None else None


_SINGLE = (
    "sysname", "description", "router-id", "ip address", "undo shutdown", "shutdown", "port link-type",
    "port default vlan", "port trunk pvid vlan", "port trunk allow-pass vlan", "route-distinguisher",
    "ip binding vpn-instance", "name", "network-entity", "is-level", "mtu", "ospf cost", "isis enable", "portswitch",
)
_PEER_KEYED = ("as-number", "connect-interface", "description", "ebgp-max-hop", "password")


def _vkey(stmt: str) -> str | None:
    """Identity of a single-valued statement: the stored line it replaces in place."""
    st = stmt.removeprefix("undo ")
    if m := re.fullmatch(r"peer (\S+) (\S+)(?: .*)?", st):
        return f"peer {m[1]} {m[2]}" if m[2] in _PEER_KEYED else None
    if st == "shutdown":
        return "shutdown"
    if st.endswith(" sub"):
        return None
    for k in _SINGLE:
        if st == k or st.startswith(k + " "):
            return "shutdown" if k in ("shutdown", "undo shutdown") else k
    return None


def _put(s: CliSession, stmt: str, header: bool = False) -> None:
    """Mirror one statement. A config-gen shape that reads the text as another kind of line
    (``vlan batch 10`` as a ``vlan N`` block, ``isis cost`` as an ``isis N`` block) or at another
    depth is shadowed by an exact shape, so the statement lands where the view says."""
    rc, st = s.runcfg, s.stack
    sh = rc.match(stmt, st)
    if sh is not None and not (sh.header == header and (sh.indent > st[-1][0] if st else sh.indent == 0)):
        sp = lambda x: re.escape(x).replace(r"\ ", r"\s+")
        rc.shapes = (*rc.shapes, Shape(st[-1][0] + 1 if st else 0, sp(stmt), header,
                                       len(stmt.replace(" ", "")), sp(st[-1][1]) if st else ""))
    _iput(s, stmt, header, keyf=_vkey)
    L = rc.lines   # the last block keeps its closing `#` above the trailer
    if rc.trailer and len(L) > 1 and L[-1].strip() == rc.trailer and L[-2].startswith(" "):
        L.insert(len(L) - 1, rc.comment)


def _undo(s: CliSession, stmt: str, deep: bool = False) -> str:
    _del(s, stmt, deep)
    return ""


def _top(rc: RunningConfig, rx: str) -> list[int]:
    return [i for i, ln in enumerate(rc.lines) if re.fullmatch(rx, ln)]


def _kind(s: CliSession) -> str:
    return _kind_of(s.stack)


def _kind_of(stack: list[tuple[int, str]]) -> str:
    """Context of the innermost open view: if, ospf, area, bgp, bgp-af, vpn, vpn-af, vlan, ..."""
    if not stack:
        return "g"
    h = stack[-1][1].split()
    if h[0] == "interface":
        return "if"
    if h[0] in ("ipv4-family", "ipv6-family", "l2vpn-family"):
        return "vpn-af" if len(stack) > 1 and stack[-2][1].startswith("ip vpn-instance") else "bgp-af"
    if h[:2] == ["ip", "vpn-instance"]:
        return "vpn"
    return {"ospf": "ospf", "area": "area", "isis": "isis", "bgp": "bgp", "vlan": "vlan", "acl": "acl",
            "route-policy": "rpol", "user-interface": "ui"}.get(h[0], "other")


def view(s: CliSession) -> str:
    """View suffix of the prompt (see the UNVERIFIED list for everything but ``interface``)."""
    out = ""
    for _, t in s.stack:
        w = t.split()
        if w[0] == "interface":
            out += f"-{w[1]}"
        elif w[0] in ("ospf", "isis"):
            out += f"-{w[0]}-{w[1]}"
        elif w[0] == "area":
            n = _area_num(w[1])
            out += f"-area-{IPv4Address(n) if n is not None and n < 2**32 else w[1]}"
        elif w[0] == "bgp":
            out += "-bgp"
        elif w[0] in ("ipv4-family", "ipv6-family"):
            if "vpn-instance" in w and out.startswith("-bgp"):
                out += f"-{w[-1]}"
            elif w[1:2] in (["vpnv4"], ["vpnv6"]):
                out += f"-af-{w[1]}"
            else:
                out += f"-af-{w[0][:4]}"
        elif w[:2] == ["ip", "vpn-instance"]:
            out += f"-vpn-instance-{w[2]}"
        elif w[0] == "vlan":
            out += f"-vlan{w[1]}"
        elif w[0] == "acl":
            n = w[2] if w[1] == "number" else w[1]
            kind = "adv" if n.isdigit() and 3000 <= int(n) < 4000 else "basic"
            out += f"-acl-{kind}-{n}"
        elif w[0] == "route-policy":
            out += "-route-policy"
        elif w[0] == "user-interface":
            out += f"-ui-{w[1]}{'-'.join(w[2:])}"
        else:
            out += "-" + "".join(w)
    return out


def prompt(s: CliSession) -> str:
    n = hostname(s)
    return f"<{n}>" if s.mode == "user" else f"[{n}{view(s)}]"


# =============================== errors / dispatch ===============================
def _caret(s: CliSession, offset: int, msg: str) -> CliErr:
    return CliErr(" " * (len(prompt(s)) + offset) + f"^\nError: {msg} found at '^' position.\n")


def _wrong(s: CliSession, offset: int) -> CliErr:
    return _caret(s, offset, "Wrong parameter")


def _fail(s: CliSession, e: Err, words: list[str], offs: list[int], line: str, base: int, shift: int) -> CliErr:
    if e.kind == "incomplete":
        return _caret(s, base + len(line.rstrip()) + 1, "Incomplete command")
    msg = "Ambiguous command" if e.kind == "ambiguous" else "Unrecognized command"
    if e.kind == "invalid" and e.idx > 0:
        try:   # the words before it already form a whole command: this one is surplus
            _resolve(_pats_for(s), words[shift : shift + e.idx])
            msg = "Too many parameters"
        except Err:
            pass
    return _caret(s, base + offs[e.idx + shift], msg)


def _pats_for(s: CliSession) -> list[Pat]:
    if s.mode == "user":
        return [p for p in CMDS if p.ctxs & {"u", "*"}]
    # a paste may climb to any open ancestor view (or system view): the render has no `quit`
    ks = {_kind_of(s.stack[:n]) for n in range(len(s.stack) + 1)} if getattr(s, "pasting", False) else {_kind(s)}
    return [p for p in CMDS if p.ctxs & (ks | {"*"})]


def _dispatch(s: CliSession, line: str, base: int) -> str:
    toks = [(m.group(), m.start()) for m in re.finditer(r"\S+", line)]
    if not toks:
        return ""
    words, offs = [t for t, _ in toks], [o for _, o in toks]
    cfg = s.mode != "user"
    shift = int(cfg and words[0].lower() == "undo")
    if shift and len(words) == 1:
        raise _caret(s, base + len(line.rstrip()) + 1, "Incomplete command")
    try:
        pat, canon = _resolve(_pats_for(s), words[shift:])
    except Err as e:
        if cfg and e.kind == "invalid" and (out := _shape_fallback(s, " ".join(words))) is not None:
            return out
        raise _fail(s, e, words, offs, line, base, shift) from None
    c = Cmd(canon, bool(shift), line, offs, base, shift, pat)
    try:
        for i, t in enumerate(pat.toks):
            if t == "<if>" and i < len(canon):
                if (name := _canon_if(s, canon[i])) is None:
                    raise Bad(i)
                canon[i] = name
        return _run_handler(s, pat, c, cfg)
    except Bad as b:
        raise _wrong(s, base + offs[b.i + shift]) from None
    except Incomplete:
        raise _caret(s, base + len(line.rstrip()) + 1, "Incomplete command") from None


def _run_handler(s: CliSession, pat: Pat, c: Cmd, cfg: bool) -> str:
    jump = cfg and s.stack and not (pat.ctxs & {_kind(s), "*"})
    saved = (list(s.stack), s.mode, s.current_iface)
    if jump:
        n = len(s.stack)
        while n and not (pat.ctxs & {_kind_of(s.stack[:n]), "*"}):
            n -= 1
        del s.stack[n:]
        if not n:
            s.current_iface = None
    try:
        out = HANDLERS[pat.h](s, c)
    except BaseException:
        if jump:
            s.stack[:], s.mode, s.current_iface = saved
        raise
    if jump and out:
        s.stack[:], s.mode, s.current_iface = saved
    return out


def _shape_fallback(s: CliSession, stmt: str) -> str | None:
    """A statement config-gen can emit that the grammar has no rule for (paste only: a typed
    line in the wrong view stays Unrecognized)."""
    rc = s.runcfg
    if rc is None or not getattr(s, "pasting", False) or rc.match(stmt, s.stack) is None:
        return None
    rc.feed(s.stack, stmt)
    return ""


def _help(s: CliSession, text: str) -> str:
    pats = _pats_for(s)
    words = text.split()
    partial = "" if not text or text[-1].isspace() else words.pop()
    try:
        cands, _ = _walk(pats, words)
    except Err:
        raise _caret(s, len(text.rstrip()), "Unrecognized command") from None
    rows = set()
    for p in cands:
        t = _slot(p, len(words))
        if t is not None and (t[0] != "<" and t.startswith(partial.lower()) or (t[0] == "<" and not partial)):
            rows.add("STRING" if t[0] == "<" else t)
    if not partial and any(all(_optional(t) for t in p.toks[len(words):]) for p in cands):
        rows.add("<cr>")
    return "".join(f"  {r}\n" for r in sorted(rows))


def run(s: CliSession, line: str) -> str:
    line = line.strip()
    pending = getattr(s, "confirm", None)
    if pending is not None:
        s.confirm = None
        return pending(line.lower() in ("y", "yes"))
    if line in ("^Z", "\x1a"):
        line = "return" if s.mode != "user" else ""
    if not line or (line.startswith("#") and s.mode != "user"):
        return ""
    try:
        if line.endswith("?"):
            return _help(s, line[:-1])
        head, sep, tail = line.partition("|")
        out = _dispatch(s, head, 0)
        return _pipe(s, out, tail, len(head) + 1) if sep else out
    except CliErr as e:
        return e.text


def _pipe(s: CliSession, out: str, tail: str, base: int) -> str:
    toks = [(m.group(), m.start()) for m in re.finditer(r"\S+", tail)]
    if not toks:
        raise _caret(s, base + len(tail.rstrip()) + 1, "Incomplete command")
    word, off = toks[0]
    hit = [k for k in ("include", "exclude", "begin", "section", "no-more") if k.startswith(word.lower())]
    if len(hit) != 1:
        raise _caret(s, base + off, "Unrecognized command")
    if hit[0] == "no-more":
        return out
    rx = tail[off + len(word):].strip()
    if not rx:
        raise _caret(s, base + len(tail.rstrip()) + 1, "Incomplete command")
    try:
        pat = re.compile(rx)
    except re.error:
        raise CliErr("Error: Invalid regular expression\n") from None
    lines, kind = out.splitlines(), hit[0]
    if kind == "include":
        keep = [ln for ln in lines if pat.search(ln)]
    elif kind == "exclude":
        keep = [ln for ln in lines if not pat.search(ln)]
    elif kind == "begin":
        i = next((n for n, ln in enumerate(lines) if pat.search(ln)), len(lines))
        keep = lines[i:]
    else:  # section: a block opener (no indent, not "#") plus the indented lines under it
        secs: list[list[str]] = []
        for ln in lines:
            if secs and (ln.startswith(" ") or ln.strip() == "#"):
                secs[-1].append(ln)
            else:
                secs.append([ln])
        keep = [ln for sec in secs if any(pat.search(x) for x in sec) for ln in sec]
    return "".join(ln + "\n" for ln in keep)


# =============================== mode handlers ====================================
def h_sysview(s, c):
    s.mode = "system"
    return "Enter system view, return user view with return command.\n"


def h_quit(s, c):
    if s.stack:
        s.stack.pop()
        top = s.stack[-1][1].split() if s.stack else []
        s.current_iface = top[1] if top[:1] == ["interface"] and top[1] in s.device.interfaces else None
    elif s.mode == "system":
        s.mode = "user"
    return ""


def h_ret(s, c):
    s.mode, s.current_iface = "user", None
    s.stack.clear()
    return ""


def h_noop(s, c):
    return ""


def h_ghost(s, c):
    cmd = " ".join(w for w, t in zip(c.w, c.pat.toks) if t[0] != "<")
    return f"Info: {cmd} is not implemented in the NetGeo console.\n"


def h_save(s, c):
    def go(yes: bool) -> str:
        if not yes:
            return ""
        s.device.startup_config = s.runcfg.text()
        return "Now saving the current configuration to the device.\nInfo: Save the configuration successfully.\n"

    if [w.lower() for w in c.w[1:]][:1] == ["force"]:
        return go(True)
    s.confirm = go
    return "The current configuration will be written to the device.\nAre you sure to continue?[Y/N]"


# =============================== config handlers ==================================
def h_cfg(s, c):
    stmt = " ".join(c.w)
    return _undo(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_ethtrunk(s, c):
    if not c.neg and len(c.w) < 2:
        raise Incomplete
    if not c.neg and not (c.w[1].isdigit() and int(c.w[1]) <= 511):
        raise Bad(1)
    return _undo(s, "eth-trunk") if c.neg else (_put(s, f"eth-trunk {c.w[1]}") or "")


def h_vrrp(s, c):
    """``vrrp vrid N virtual-ip A | priority P | preempt-mode disable|timer delay D | timer advertise T``."""
    n, rest = c.w[2], [x.lower() for x in c.w[3:]]
    if not (n.isdigit() and 1 <= int(n) <= 255):
        raise Bad(2)
    if c.neg:
        head = " ".join(["vrrp vrid", n, *rest[:1]])
        while _del(s, head, False):  # `undo vrrp vrid N` takes every line of the group
            pass
        return ""
    if len(rest) < 2:
        raise Incomplete
    if rest[0] not in ("virtual-ip", "priority", "preempt-mode", "timer", "authentication-mode"):
        raise Bad(3)
    if (rest[0] == "virtual-ip" and _ipv4(rest[1]) is None) or (rest[0] == "priority" and not (rest[1].isdigit() and 1 <= int(rest[1]) <= 254)):
        raise Bad(4)
    if rest[0] != "virtual-ip" and not any(ln.strip().startswith(f"vrrp vrid {n} virtual-ip") for ln in s.runcfg.lines):
        return "Error: The VRRP group does not exist.\n"
    if rest[0] in ("priority", "preempt-mode"):
        _undo(s, f"vrrp vrid {n} {rest[0]}")
    _put(s, " ".join(["vrrp vrid", n, *rest]))
    return ""


def h_sysname(s, c):
    if c.neg or len(c.w) < 2:
        if not c.neg:
            raise Incomplete
        return _undo(s, "sysname")
    _put(s, f"sysname {c.w[1]}")
    return ""


def h_desc(s, c):
    if c.neg:
        return _undo(s, "description")
    if len(c.w) < 2:
        raise Incomplete
    _put(s, " ".join(c.w))
    return ""


def h_interface_view(s, c):
    tok = c.w[1] + (c.w[2] if len(c.w) > 2 else "")
    name = _canon_if(s, tok)
    if name is None:
        raise Bad(1)
    if c.neg:
        return _undo(s, f"interface {name}")
    s.current_iface = name if name in s.device.interfaces else None
    _put(s, f"interface {name}", header=True)
    return ""


def h_mtu(s, c):
    if c.neg:
        return _undo(s, "mtu")
    if not (c.w[1].isdigit() and 128 <= int(c.w[1]) <= 9600):
        raise Bad(1)
    _put(s, f"mtu {c.w[1]}")
    return ""


def h_ipaddr(s, c):
    args = c.w[2:]
    iface, dev = _sim_if(s), s.device
    sub = bool(args) and args[-1].lower() == "sub"
    args = args[:-1] if sub else args
    tail = " sub" if sub else ""
    if c.neg:
        if not args:
            if iface:
                iface.ips = []
            for st in _stmts(s.runcfg, tuple(t for _, t in s.stack)):
                if st.startswith("ip address "):
                    _del(s, st)
        else:
            ip = _addr_mask(args, 2)
            if iface:
                iface.ips = [i for i in iface.ips if i != ip]
            _del(s, f"ip address {ip.ip} {_dotted(ip.network.prefixlen)}{tail}")
        if isinstance(dev, Router):
            dev.sync_connected_routes()
        return ""
    if not args:
        raise Incomplete
    if args[0].lower() in ("dhcp-alloc", "unnumbered"):
        _put(s, "ip address " + " ".join(args).lower())
        return ""
    ip = _addr_mask(args, 2)
    if iface:
        if not sub:
            iface.ips = [ip, *iface.ips[1:]]
        elif ip not in iface.ips:
            iface.ips = [*iface.ips, ip]
        if isinstance(dev, Router):
            dev.sync_connected_routes()
    _put(s, f"ip address {ip.ip} {_dotted(ip.network.prefixlen)}{tail}")
    return ""


def _addr_mask(args: list[str], at: int) -> IPv4Interface:
    """``<ip> <mask|len>`` at word ``at`` (Incomplete / Bad as a device would)."""
    if _ipv4(args[0]) is None:
        raise Bad(at)
    if len(args) < 2:
        raise Incomplete
    if (n := _plen(args[1])) is None:
        raise Bad(at + 1)
    if len(args) > 2:
        raise Bad(at + 2)
    return IPv4Interface(f"{args[0]}/{n}")


def h_ipv6addr(s, c):
    args = c.w[2:]
    iface = _sim_if(s)
    if not args:
        if c.neg:
            return _undo(s, "ipv6 address")
        raise Incomplete
    spec = args[0] if "/" in args[0] or len(args) < 2 or args[1].lower() in ("link-local", "eui-64") else f"{args[0]}/{args[1]}"
    try:
        ip6 = parse_ip_interface6(spec)
    except ValueError:
        raise Bad(2) from None
    sim = iface is not None and not (len(args) > 1 and args[-1].lower() in ("link-local", "eui-64"))
    stmt = " ".join(["ipv6 address", spec, *([args[-1].lower()] if len(args) > 1 and args[-1].lower() in
                                             ("link-local", "eui-64") else [])])
    if c.neg:
        if sim:
            iface.ips6 = [i for i in iface.ips6 if i != ip6]
        _del(s, stmt)
    else:
        if sim and ip6 not in iface.ips6:
            iface.ips6 = [*iface.ips6, ip6]
        _put(s, stmt)
    if isinstance(s.device, Router):
        s.device.sync_connected_routes()
    return ""


def h_shut(s, c):
    iface = _sim_if(s)
    if iface:
        iface.enabled = c.neg
    _put(s, "undo shutdown" if c.neg else "shutdown")
    return ""


def h_portsw(s, c):
    """``undo portswitch`` makes a switch port a routed one; here a port routes as soon as it has an address."""
    _put(s, "undo portswitch" if c.neg else "portswitch")
    return ""


def h_linktype(s, c):
    iface = _sim_if(s)
    if c.neg:
        if iface:
            iface.vlan_mode = "access"
        return _undo(s, "port link-type")
    if len(c.w) < 3:
        raise Incomplete
    t = c.w[2]
    if iface and t in ("access", "trunk"):
        if t == "trunk" and iface.vlan_mode != "trunk":
            iface.trunk_vlans = {1}   # VRP: a fresh trunk allows VLAN 1 only
        iface.vlan_mode = t
    _put(s, f"port link-type {t}")
    return ""


def h_pvlan(s, c):
    iface = _sim_if(s)
    if c.neg:
        if iface:
            iface.access_vlan = 1
        return _undo(s, "port default vlan")
    v = _vid(c, 3)
    if iface:
        iface.access_vlan = v
    _put(s, f"port default vlan {v}")
    return ""


def h_pvid(s, c):
    iface = _sim_if(s)
    if c.neg:
        if iface:
            iface.native_vlan = 1
        return _undo(s, "port trunk pvid vlan")
    v = _vid(c, 4)
    if iface:
        iface.native_vlan = v
    _put(s, f"port trunk pvid vlan {v}")
    return ""


def _vid(c, i: int) -> int:
    if len(c.w) <= i:
        raise Incomplete
    if not (c.w[i].isdigit() and 1 <= int(c.w[i]) <= 4094):
        raise Bad(i)
    return int(c.w[i])


_ALL = set(range(1, 4095))


def h_ptrunk(s, c):
    iface, args = _sim_if(s), c.w[4:]
    stem = "port trunk allow-pass vlan"
    old = [st.split()[4:] for st in _stmts(s.runcfg, tuple(t for _, t in s.stack)) if st.startswith(stem + " ")]
    cur: set[int] | None = set() if not old else None if old[0] == ["all"] else _vl(old[0])   # None = all
    if not args and not c.neg:
        raise Incomplete
    try:
        vs = _ALL if args[:1] == ["all"] else _vl(args) if args else _ALL
    except (ValueError, IndexError):
        raise Bad(4) from None
    if c.neg:
        new = set() if not args or args[:1] == ["all"] else (_ALL if cur is None else cur) - vs
    else:
        new = None if args[:1] == ["all"] or cur is None else cur | vs
    if iface:
        iface.trunk_vlans = None if new is None else new | {1}
    if new is None:
        _put(s, f"{stem} all")
    elif new:
        _put(s, f"{stem} {_fmt_vl(new)}")
    else:
        _del(s, stem)
    return ""


def h_bind(s, c):
    if c.neg:
        return _undo(s, "ip binding vpn-instance")
    if not _vrf_known(s, c.w[3]):
        return "Error: The VPN instance does not exist.\n"
    _put(s, f"ip binding vpn-instance {c.w[3]}")
    return ""


# ----- protocol views ------------------------------------------------------------
def h_ospf(s, c):
    rest, pid, i, kv = c.w[1:], "1", 0, {}
    if rest and rest[0].isdigit():
        if not 1 <= int(rest[0]) <= 65535:
            raise Bad(1)
        pid, i = rest[0], 1
    while i < len(rest):
        kw = rest[i].lower()
        if kw not in ("router-id", "vpn-instance"):
            raise Bad(1 + i)
        if i + 1 >= len(rest):
            raise Incomplete
        if kw == "router-id" and _ipv4(rest[i + 1]) is None:
            raise Bad(2 + i)
        kv[kw] = rest[i + 1]
        i += 2
    if c.neg:
        return _undo(s, f"ospf {pid}")
    rc = s.runcfg
    have = _top(rc, rf"ospf {pid}(?: .*)?")
    if have:
        w = rc.lines[have[0]].split()
        kv = {**{w[j]: w[j + 1] for j in range(2, len(w) - 1, 2)}, **kv}
    head = " ".join(["ospf", pid, *[x for k in ("router-id", "vpn-instance") if k in kv for x in (k, kv[k])]])
    if have:
        rc.lines[have[0]] = head
    _put(s, head, header=True)
    return ""


def h_area(s, c):
    n = _area_num(c.w[1])
    if n is None or n >= 2**32:
        raise Bad(1)
    if c.neg:
        return _undo(s, f"area {c.w[1]}")
    parent = tuple(t for _, t in s.stack)
    same = [st for st in _stmts(s.runcfg, parent) if st.startswith("area ") and _area_num(st.split()[1]) == n]
    _put(s, same[0] if same else f"area {c.w[1]}", header=True)
    return ""


def h_ospfnet(s, c):
    a, w = c.w[1], c.w[2]
    if _ipv4(a) is None:
        raise Bad(1)
    if not _wild_ok(w):
        raise Bad(2)
    stmt = f"network {a} {w}"
    return _undo(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_silent(s, c):
    stmt = f"silent-interface {c.w[1]}"
    return _undo(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_isis(s, c):
    pid = c.w[1] if len(c.w) > 1 else "1"
    if not (pid.isdigit() and 1 <= int(pid) <= 65535):
        raise Bad(1)
    if c.neg:
        return _undo(s, f"isis {pid}")
    _put(s, f"isis {pid}", header=True)
    return ""


def h_bgp(s, c):
    asn = c.w[1]
    if not re.fullmatch(r"\d+(\.\d+)?", asn) or int(asn.split(".")[0]) > 4294967295:
        raise Bad(1)
    if c.neg:
        return _undo(s, f"bgp {asn}")
    have = [ln.split()[1] for ln in s.runcfg.lines if re.fullmatch(r"bgp \S+", ln)]
    if have and have[0] != asn:
        return f"Error: BGP is already running, local AS number is {have[0]}.\n"
    _put(s, f"bgp {asn}", header=True)
    return ""


def h_rid(s, c):
    if c.neg:
        return _undo(s, "router-id")
    if _ipv4(c.w[1]) is None:
        raise Bad(1)
    _put(s, f"router-id {c.w[1]}")
    return ""


def _peer_ok(tok: str) -> bool:
    if re.fullmatch(r"[\d.]+", tok) or ":" in tok:
        try:
            ip_address(tok)
        except ValueError:
            return False
        return True
    return bool(re.fullmatch(r"[A-Za-z][\w-]*", tok))


def h_peeras(s, c):
    peer = c.w[1]
    if not _peer_ok(peer):
        raise Bad(1)
    if c.neg:
        return _undo(s, f"peer {peer}", deep=True)
    if not (c.w[3].isdigit() and 1 <= int(c.w[3]) <= 4294967295):
        raise Bad(3)
    _put(s, f"peer {peer} as-number {c.w[3]}")
    return ""


def h_peerif(s, c):
    if not _peer_ok(c.w[1]):
        raise Bad(1)
    stmt = f"peer {c.w[1]} connect-interface {c.w[3]}"
    return _undo(s, f"peer {c.w[1]} connect-interface") if c.neg else (_put(s, stmt) or "")


def h_peer(s, c):
    peer = c.w[1]
    if not _peer_ok(peer):
        raise Bad(1)
    if c.neg:
        return _undo(s, " ".join(c.w), deep=len(c.w) == 2)
    if len(c.w) < 3:
        raise Incomplete
    _put(s, " ".join(c.w))
    return ""


def h_af(s, c):
    if c.neg:
        return _undo(s, " ".join(c.w))
    if s.stack and s.stack[-1][1].split()[0] in ("ipv4-family", "ipv6-family", "l2vpn-family"):
        s.stack.pop()   # a sibling family replaces the open one
    _put(s, " ".join(c.w), header=True)
    return ""


def h_bgpnet(s, c):
    a = c.w[1]
    if _ipv4(a) is None:
        raise Bad(1)
    if (n := _plen(c.w[2])) is None:
        raise Bad(2)
    try:
        IPv4Network(f"{a}/{n}")
    except ValueError:
        raise Bad(1) from None
    stmt = f"network {a} {_dotted(n)}"
    return _undo(s, stmt) if c.neg else (_put(s, stmt) or "")


# ----- vpn-instance --------------------------------------------------------------
_RD = re.compile(r"(\d+|\d+\.\d+|\d+\.\d+\.\d+\.\d+):\d+")


def h_vpn(s, c):
    if c.neg:
        return _undo(s, f"ip vpn-instance {c.w[2]}")
    _put(s, f"ip vpn-instance {c.w[2]}", header=True)
    return ""


def h_rd(s, c):
    if c.neg:
        return _undo(s, "route-distinguisher")
    if not _RD.fullmatch(c.w[1]):
        raise Bad(1)
    _put(s, f"route-distinguisher {c.w[1]}")
    return ""


def h_rt(s, c):
    if not _RD.fullmatch(c.w[1]):
        raise Bad(1)
    d = c.w[2].lower() if len(c.w) > 2 else "both"
    hit = [k for k in ("import-extcommunity", "export-extcommunity", "both") if k.startswith(d)]
    if len(hit) != 1:
        raise Bad(2)
    for k in ("import-extcommunity", "export-extcommunity") if hit[0] == "both" else hit:
        stmt = f"vpn-target {c.w[1]} {k}"
        _undo(s, stmt) if c.neg else _put(s, stmt)
    return ""


def _vrf_known(s: CliSession, name: str) -> bool:
    return name in getattr(s.device, "vrfs", {}) or f"ip vpn-instance {name}" in s.runcfg.lines


# ----- vlan / acl / route-policy / user-interface --------------------------------
def h_vlan(s, c):
    v = _vid(c, 1)
    if c.neg:
        if f"interface Vlanif{v}" in s.runcfg.lines:
            return "Error: The VLAN has a VLANIF interface. Please delete it first.\n"
        _undo(s, f"vlan {v}")
        s.runcfg.lines[:] = [ln for ln in s.runcfg.lines if ln.split() != ["port", "default", "vlan", str(v)]]  # its access ports fall back to VLAN 1
        return _batch(s, {v}, add=False)
    _put(s, f"vlan {v}", header=True)
    return ""


def h_vlan_batch(s, c):
    try:
        vs = _vl(c.w[2:])
    except (ValueError, IndexError):
        raise Bad(2) from None
    if not vs:
        raise Incomplete
    return _batch(s, vs, add=not c.neg)


def _batch(s: CliSession, vs: set[int], add: bool) -> str:
    rc = s.runcfg
    have = [i for i, ln in enumerate(rc.lines) if ln.startswith("vlan batch ")]
    cur = set().union(*[_vl(rc.lines[i].split()[2:]) for i in have]) if have else set()
    new = cur | vs if add else cur - vs
    if new == cur and (have or not new):
        return ""
    for i in reversed(have):
        del rc.lines[i]
    if new:
        # a bare top-level statement lands before `return`; stack-free so it never opens a block
        saved = s.stack[:]
        s.stack.clear()
        _put(s, f"vlan batch {_fmt_vl(new)}")
        s.stack[:] = saved
    return ""


def h_vname(s, c):
    if c.neg:
        return _undo(s, "name")
    if len(c.w[1]) > 31:
        raise Bad(1)
    _put(s, f"name {c.w[1]}")
    return ""


def h_acl(s, c):
    a = c.w[1:]
    if a[:1] and a[0].lower() == "number":
        a = a[1:]
        word = "number"
    elif a[:1] and a[0].lower() == "name":
        word = "name"
    else:
        word = "number"
    if not a:
        raise Incomplete
    if word == "number":
        if not (a[0].isdigit() and 2000 <= int(a[0]) <= 4999):
            raise Bad(len(c.w) - len(a))
        head = f"acl number {a[0]}"
        if c.neg:
            return _undo(s, head)
        if a[1:2] and a[1].lower() == "match-order" and a[2:3] and a[2].lower() in ("auto", "config"):
            head += f" match-order {a[2].lower()}"
    else:
        if len(a) < 2:
            raise Incomplete
        head = " ".join(["acl", "name", a[1], *(["basic"] if len(a) < 3 else [a[2].lower()])])
        if c.neg:
            return _undo(s, f"acl name {a[1]}")
    existing = _top(s.runcfg, re.escape(head.split(" match-order")[0]) + r"(?: .*)?")
    if existing:
        head = s.runcfg.lines[existing[0]]
    _put(s, head, header=True)
    return ""


def h_rule(s, c):
    a = c.w[1:]
    ctx = tuple(t for _, t in s.stack)
    ids = [int(st.split()[1]) for st in _stmts(s.runcfg, ctx) if st.startswith("rule ")]
    if c.neg:
        if not a:
            raise Incomplete
        if a[0].isdigit():
            return _undo(s, " ".join(["rule", *a]))
        raise Bad(1)
    if a[:1] and a[0].isdigit():
        rid, a = int(a[0]), a[1:]
    else:
        rid = (max(ids) // 5 + 1) * 5 if ids else 5
    if not a:
        raise Incomplete
    if a[0].lower() not in ("permit", "deny"):
        raise Bad(len(c.w) - len(a))
    stmt = " ".join(["rule", str(rid), a[0].lower(), *a[1:]])
    if stmt not in _stmts(s.runcfg, ctx):
        for st in _stmts(s.runcfg, ctx):   # a rule id is single-valued
            if st.startswith(f"rule {rid} "):
                _del(s, st)
        _put(s, stmt)
    return ""


def h_rpol(s, c):
    name, rest = c.w[1], c.w[2:]
    if c.neg and not rest:
        return _undo(s, f"route-policy {name}")
    if len(rest) < 3:
        raise Incomplete
    if rest[0].lower() not in ("permit", "deny"):
        raise Bad(2)
    if rest[1].lower() != "node":
        raise Bad(3)
    if not (rest[2].isdigit() and 0 <= int(rest[2]) <= 65535):
        raise Bad(4)
    head = f"route-policy {name} {rest[0].lower()} node {rest[2]}"
    if c.neg:
        return _undo(s, head)
    _put(s, head, header=True)
    return ""


def h_ui(s, c):
    a = c.w[1:]
    if not a:
        raise Incomplete
    kind = a[0].lower()
    if kind == "maximum-vty":
        return _undo(s, "user-interface maximum-vty") if c.neg else (_put(s, " ".join(["user-interface", kind, *a[1:]])) or "")
    need = {"vty": 2, "console": 1}.get(kind)
    if need is None:
        raise Bad(1)
    if len(a) < 1 + need:
        raise Incomplete
    if not all(x.isdigit() for x in a[1:1 + need]) or len(a) > 1 + need:
        raise Bad(2)
    head = " ".join(["user-interface", kind, *a[1:]])
    if c.neg:
        return _undo(s, head)
    _put(s, head, header=True)
    return ""


# ----- static routes ---------------------------------------------------------------
def h_route_static(s, c):
    dev, a, k, vrf = s.device, c.w[2:], 2, None
    if a[:1] and a[0].lower() == "vpn-instance":
        if len(a) < 2:
            raise Incomplete
        vrf, a, k = a[1], a[2:], k + 2
    if len(a) < 2:
        raise Incomplete
    if _ipv4(a[0]) is None:
        raise Bad(k)
    if (plen := _plen(a[1])) is None:
        raise Bad(k + 1)
    try:
        net = IPv4Network(f"{a[0]}/{plen}")
    except ValueError:
        raise Bad(k) from None
    rest, nh, ifname, i = a[2:], None, None, 0
    if rest:
        if (nh := _ipv4(rest[0])) is not None:
            i = 1
        elif (ifname := _canon_if(s, rest[0])) is not None:
            i = 1
            if rest[1:2] and (nh := _ipv4(rest[1])) is not None:
                i = 2
        else:
            raise Bad(k + 2)
    elif not c.neg:
        raise Incomplete
    extra: list[str] = []
    while i < len(rest):
        kw = rest[i].lower()
        if kw in ("preference", "tag") and i + 1 < len(rest) and rest[i + 1].isdigit() and 1 <= int(rest[i + 1]) <= 4294967295:
            extra += [kw, rest[i + 1]]
            i += 2
        elif kw == "description":
            extra += ["description", *rest[i + 1:]]
            break
        else:
            raise Bad(k + 2 + i)
    if vrf and not _vrf_known(s, vrf):
        return "Error: The VPN instance does not exist.\n"
    table = dev.vrfs.get(vrf) if vrf and isinstance(dev, Router) else dev if isinstance(dev, Router) else None
    if table is not None:
        same = [r for r in table.routes if r.source == "static" and r.prefix == net]
        if c.neg:
            gone = [r for r in same if (nh is None and ifname is None) or (nh and r.next_hop == nh)
                    or (ifname and r.iface_name == ifname)]
            table.routes = [r for r in table.routes if r not in gone]
        elif not any(r.next_hop == nh and r.iface_name == ifname for r in same):
            r = Route(net, nh, ifname, "static")   # ponytail: `preference` stays in the text, not honoured by the sim
            table.install(r) if vrf else table.routes.append(r)
    base = " ".join(["ip route-static", *(["vpn-instance", vrf] if vrf else []), str(net.network_address),
                     _dotted(plen), *([ifname] if ifname else []), *([str(nh)] if nh else [])])
    if c.neg:
        return _undo(s, base)
    stmt = " ".join([base, *extra])
    if stmt in _stmts(s.runcfg, ()):
        return ""
    _del(s, base)
    _put(s, stmt)
    return ""


# =============================== display handlers =================================
def h_version(s, c):
    v = _target_version(s.runcfg)
    up = int(s.net.now)
    parts = [f"{n} {u}{'' if n == 1 else 's'}" for n, u in
             ((up // 86400, "day"), (up % 86400 // 3600, "hour"), (up % 3600 // 60, "minute")) if n]
    return (
        "Huawei Versatile Routing Platform Software\n"
        f"VRP (R) software, Version {v or 'unknown'}\n"
        "NetGeo emulated console: no Huawei image runs on this device.\n"
        f"{hostname(s)} uptime is {', '.join(parts) or '0 minutes'} (simulated clock)\n"
        f"{len(s.device.interfaces)} interface(s) in the simulation\n"
    )


def h_dcc(s, c):
    return s.runcfg.text()


def _block(rc: RunningConfig, i: int) -> list[str]:
    return rc.lines[i : _block_end(rc, i) + 1]


def h_dcc_if(s, c):
    i = next((n for n, ln in enumerate(s.runcfg.lines) if ln.lower() == f"interface {c.w[3]}".lower()), None)
    if i is None:
        if c.w[3] not in s.device.interfaces:
            raise Bad(3)
        return ""
    return "\n".join(["#", *_block(s.runcfg, i), "#", "return"]) + "\n"


def h_this(s, c):
    if not s.stack:
        return s.runcfg.text()
    rc = s.runcfg
    # the top-level block that holds the open view (ponytail: a nested view prints its whole block)
    i = next((n for n, ln in enumerate(rc.lines) if ln == s.stack[0][1]), None)
    return "\n".join(["#", *(_block(rc, i) if i is not None else []), "#", "return"]) + "\n"


def h_saved(s, c):
    return getattr(s.device, "startup_config", None) or "Error: The configuration file does not exist.\n"


def _rows(s: CliSession) -> list[tuple[str, str | None, str, str]]:
    """(name, ip/len, physical, protocol): the sim's interfaces, then ones only the config declares."""
    out = []
    for i in s.device.interfaces.values():
        virt = i.name.lower().startswith(("loopback", "null"))
        up = i.enabled if virt else i.is_up
        out.append((i.name, f"{i.ips[0].ip}/{i.ips[0].network.prefixlen}" if i.ips else None,
                    "up" if up else "*down" if not i.enabled else "down", "up(s)" if up and virt else "up" if up else "down"))
    seen, rc = {r[0].lower() for r in out}, s.runcfg
    for n, ln in enumerate(rc.lines):
        if ln.startswith("interface ") and (name := ln.split(None, 1)[1]).lower() not in seen:
            blk = _block(rc, n)
            ip = next((f"{b.split()[2]}/{_plen(b.split()[3])}" for b in blk if re.fullmatch(r" ip address \S+ \S+", b)), None)
            off = any(b.strip() == "shutdown" for b in blk)
            virt = name.lower().startswith(("loopback", "null"))
            out.append((name, ip, "*down" if off else "up" if virt else "down", "up(s)" if virt and not off else "down"))
    return out


def h_ipbrief(s, c):
    rows = _rows(s)
    return "\n".join([
        "*down: administratively down", "^down: standby", "(l): loopback", "(s): spoofing", "(b): BFD down",
        "(e): ETHOAM down", "(d): Dampening Suppressed", "(p): port Down", "(ho): hardware offload",
        f"The number of interface that is UP in Physical is {sum(r[2] == 'up' for r in rows)}",
        f"The number of interface that is DOWN in Physical is {sum(r[2] != 'up' for r in rows)}",
        f"The number of interface that is UP in Protocol is {sum(r[3].startswith('up') for r in rows)}",
        f"The number of interface that is DOWN in Protocol is {sum(not r[3].startswith('up') for r in rows)}", "",
        f"{'Interface':<34}{'IP Address/Mask':<21}{'Physical':<11}Protocol",
        *[f"{n:<34}{ip or 'unassigned':<21}{ph:<11}{pr}" for n, ip, ph, pr in rows],
    ]) + "\n"


def _hw(m: object) -> str:
    h = _mac(m).replace(".", "")
    return f"{h[0:4]}-{h[4:8]}-{h[8:12]}"


def h_interface(s, c):
    want = c.w[2] if len(c.w) > 2 else None
    ifs = [i for i in s.device.interfaces.values() if want is None or i.name == want]
    if want and not ifs:
        raise Bad(2)
    out = []
    for i in ifs:
        k = i.counters
        virt = i.name.lower().startswith(("loopback", "null"))
        up = i.enabled if virt else i.is_up
        blk = next((_block(s.runcfg, n) for n, ln in enumerate(s.runcfg.lines) if ln.lower() == f"interface {i.name}".lower()), [])
        desc = next((b.strip().split(None, 1)[1] for b in blk if b.startswith(" description ")), None)
        out += [
            f"{i.name} current state : {'UP' if up else 'DOWN' if i.enabled else 'Administratively DOWN'}",
            f"Line protocol current state : {'UP' if up else 'DOWN'}",
            *([f"Description: {desc}"] if desc else []),
            (f"Switch Port, PVID : {i.access_vlan if i.vlan_mode == 'access' else i.native_vlan}, "
             "TPID : 8100(Hex), The Maximum Frame Length is 9216") if isinstance(s.device, Switch) else
            f"Route Port,The Maximum Transmit Unit is {i.cable.mtu if i.cable else 1500}",
            *([f"Internet Address is {i.ips[0].ip}/{i.ips[0].network.prefixlen}"] if i.ips else []),
            f"IP Sending Frames' Format is PKTFMT_ETHNT_2, Hardware address is {_hw(i.mac)}",
            f"    Input:  {k.rx_frames} packets, {k.rx_bytes} bytes",
            f"    Output: {k.tx_frames} packets, {k.tx_bytes} bytes",
            (f"    Output drops: {k.drops_queue} queue, {k.drops_loss} lost on the link, "
             f"{k.drops_mtu} over MTU, {k.drops_down} while down"),
            "",
        ]
    return "\n".join(out) + "\n" if out else ""


_VRP_PROTO = {"connected": ("Direct", 0), "local": ("Direct", 0), "static": ("Static", 60), "ospf": ("OSPF", 10),
              "isis": ("ISIS", 15), "ebgp": ("EBGP", 255), "ibgp": ("IBGP", 255), "vpnv4": ("IBGP", 255),
              "rip": ("RIP", 100)}


def h_route(s, c):
    dev = s.device
    if not isinstance(dev, Router):
        return "Info: This device does not route.\n"
    vrf = c.w[4] if len(c.w) > 4 and c.w[3] != "protocol" else None
    want = {"ospf": ("ospf",), "static": ("static",), "direct": ("connected", "local"), "bgp": ("ebgp", "ibgp", "vpnv4"),
            "isis": ("isis",), "rip": ("rip",)}.get(c.w[4]) if len(c.w) > 4 and c.w[3] == "protocol" else None
    if len(c.w) > 4 and c.w[3] == "protocol" and want is None:
        return "Error: Wrong parameter found at '^' position.\n"
    if vrf:
        if not _vrf_known(s, vrf):
            return "Error: The VPN instance does not exist.\n"
        rows = [dict(r) for r in dev.vrf_route_rows(vrf)]
    else:
        rows = [dict(r) for r in dev.route_table_rows() if r["active"]]
        for i in dev.interfaces.values():
            rows += [{"prefix": f"{ip.ip}/32", "next_hop": None, "iface": i.name, "source": "local", "metric": 0}
                     for ip in i.ips if i.l3_up and ip.network.prefixlen != 32]
        rows += [{"prefix": "127.0.0.0/8", "next_hop": None, "iface": "InLoopBack0", "source": "local", "metric": 0},
                 {"prefix": "127.0.0.1/32", "next_hop": None, "iface": "InLoopBack0", "source": "local", "metric": 0}]
    if want:
        rows = [r for r in rows if r["source"] in want]
    own = {ip.ip: i.name for i in dev.interfaces.values() for ip in i.ips}
    conn = [(IPv4Network(r["prefix"]), r["iface"]) for r in rows if r["source"] == "connected"]
    ents = []
    for r in rows:
        net = IPv4Network(r["prefix"])
        proto, pre = _VRP_PROTO.get(r["source"], ("Unknown", 255))
        if r["source"] in ("connected", "local"):
            ip = next((a for a, n in own.items() if n == r["iface"] and a in net), None)
            nh = "127.0.0.1" if net.prefixlen == 32 or r["source"] == "local" else str(ip or "0.0.0.0")
            ents.append((net, proto, pre, r["metric"], "D", nh, r["iface"]))
            continue
        ifn = r["iface"] or next((n for cn, n in sorted(conn, key=lambda x: -x[0].prefixlen)
                                  if r["next_hop"] and IPv4Address(r["next_hop"]) in cn), "-")
        pre = r.get("ad", pre) if proto in ("Static", "OSPF") and not vrf else pre
        flag = "RD" if r["source"] in ("static", "ebgp", "ibgp", "vpnv4") and r["next_hop"] else "D"
        ents.append((net, proto, pre, r["metric"], flag, r["next_hop"] or "0.0.0.0", ifn))
    ents.sort(key=lambda e: (int(e[0].network_address), e[0].prefixlen))
    ents = list({(e[0], e[1], e[5]): e for e in ents}.values())
    return "\n".join([
        "Route Flags: R - relay, D - download to fib", "-" * 78, f"Routing Tables: {vrf or 'Public'}",
        f"        Destinations : {len({e[0] for e in ents}):<9}Routes : {len(ents)}", "",
        f"{'Destination/Mask':<21}{'Proto':<8}{'Pre':<5}{'Cost':<12}{'Flags':<6}{'NextHop':<16}Interface", "",
        *[f"{e[0]!s:>19}  {e[1]:<8}{e[2]:<5}{e[3]:<12}{e[4]:<6}{e[5]:<16}{e[6]}" for e in ents],
    ]) + "\n"


def h_vpninst(s, c):
    rc = s.runcfg
    rows = []
    for n, ln in enumerate(rc.lines):
        if m := re.fullmatch(r"ip vpn-instance (\S+)", ln):
            rd = next((b.split()[1] for b in _block(rc, n) if b.strip().startswith("route-distinguisher ")), "")
            rows.append(f"  {m[1]:<34}{rd:<22}IPv4")
    return "\n".join([f"  Total VPN-Instances configured : {len(rows)}", "",
                      f"  {'VPN-Instance Name':<34}{'RD':<22}Address-family", *rows]) + "\n"


_OSPF_STATE = {"full": "Full", "2-way": "2-Way", "two-way": "2-Way", "init": "Init", "down": "Down",
               "exstart": "ExStart", "exchange": "Exchange", "loading": "Loading"}


def _ospf_hdr(s: CliSession, proc) -> str:
    pid = next((ln.split()[1] for ln in s.runcfg.lines if ln.startswith("ospf ")), "1")
    return f"\t OSPF Process {pid} with Router ID {proc.router_id}\n"


def _dotted_area(a) -> str:
    return str(IPv4Address(int(a))) if str(a).isdigit() else str(a)


def h_ospf_brief(s, c):
    proc = s._proc("ospf")
    if proc is None:
        return ""
    bar = " " + "-" * 76
    rows = [f" {_dotted_area(n['area']):<16} {n['iface']:<32} {n['router_id']:<16} "
            f"{_OSPF_STATE.get(str(n['state']).lower(), str(n['state']).capitalize())}" for n in proc.neighbor_rows()]
    return _ospf_hdr(s, proc) + "\t\t  Peer Statistic Information\n" + "\n".join([
        bar, f" {'Area Id':<16} {'Interface':<32} {'Neighbor id':<16} State", *rows, bar]) + "\n"


def h_ospf_nbr(s, c):
    proc = s._proc("ospf")
    if proc is None:
        return ""
    out = [_ospf_hdr(s, proc) + "\t\t Neighbors \n"]
    for n in proc.neighbor_rows():
        i = s.device.interfaces.get(n["iface"])
        local = i.ips[0].ip if i and i.ips else "-"
        out += [f" Area {_dotted_area(n['area'])} interface {local}({n['iface']})'s neighbors",
                f" Router ID: {n['router_id']:<16} Address: {n['ip']}",
                (f"   State: {_OSPF_STATE.get(str(n['state']).lower(), str(n['state']).capitalize())}  "
                 f"Priority: {n['priority']}"), ""]
    return "\n".join(out) + "\n"


_BGP_STATE = {"open-sent": "OpenSent", "open-confirm": "OpenConfirm"}


def h_bgp_peer(s, c):
    proc, rc = s._proc("bgp"), s.runcfg
    cfg_as = next((ln.split()[1] for ln in rc.lines if re.fullmatch(r"bgp \S+", ln)), None)
    if proc is None and cfg_as is None:
        return "Error: BGP is not configured.\n"
    if proc is not None:
        rid, asn = proc.router_id, proc.asn
        peers = [(p["neighbor"], p["remote_as"], p["state"], p["prefixes_received"]) for p in proc.summary_rows()]
    else:
        blk = _stmts(rc, (f"bgp {cfg_as}",))
        rid = next((st.split()[1] for st in blk if st.startswith("router-id ")), s.device.name)
        asn = cfg_as
        peers = [(m[1], m[2], "Idle", 0) for st in blk if (m := re.fullmatch(r"peer (\S+) as-number (\d+)", st))]
    up = sum(str(p[2]).lower() == "established" for p in peers)
    return "\n".join([
        "", f" BGP local router ID : {rid}", f" Local AS number : {asn}",
        f" Total number of peers : {len(peers):<19}Peers in established state : {up}", "",
        f"  {'Peer':<16}{'V':<2}{'AS':>10}  MsgRcvd  MsgSent  OutQ  Up/Down       State PrefRcv", "",
        *[f"  {nb:<16}{4:<2}{ras:>10}  {0:>7}  {0:>7}  {0:>4} {'00:00:00':>8} "
          f"{(_BGP_STATE.get(str(st), str(st).capitalize())):>11} {pfx:>7}" for nb, ras, st, pfx in peers],
    ]) + "\n"


def h_dvlan(s, c):
    rc, dev = s.runcfg, s.device
    names: dict[int, str | None] = {1: None}
    for _, ctx, st in rc._parse():
        if not ctx and st.startswith("vlan batch "):
            names.update({v: names.get(v) for v in _vl(st.split()[2:])})
        elif not ctx and (m := re.fullmatch(r"vlan (\d+)", st)):
            names.setdefault(int(m[1]), None)
        elif len(ctx) == 1 and st.startswith("name ") and (m := re.fullmatch(r"vlan (\d+)", ctx[0])):
            names[int(m[1])] = st.split(None, 1)[1]
    ut: dict[int, list[str]] = {}
    tg: dict[int, list[str]] = {}
    if isinstance(dev, Switch):
        for i in dev.interfaces.values():
            tag = f"{_short(i.name)}({'U' if i.is_up else 'D'})"
            if i.vlan_mode == "access":
                ut.setdefault(i.access_vlan, []).append(tag)
            else:
                ut.setdefault(i.native_vlan, []).append(tag)
                for v in sorted(i.trunk_vlans if i.trunk_vlans is not None else set(names)):
                    if v != i.native_vlan:
                        tg.setdefault(v, []).append(tag)
    for v in (*ut, *tg):
        names.setdefault(v, None)
    bar = "-" * 80
    out = [f"The total number of vlans is : {len(names)}", bar,
           "U: Up;         D: Down;         TG: Tagged;         UT: Untagged;",
           "MP: Vlan-mapping;               ST: Vlan-stacking;",
           "#: ProtocolTransparent-vlan;    *: Management-vlan;", bar, "",
           f"{'VID':<5}{'Type':<8}Ports", bar]
    for v in sorted(names):
        ports = [f"UT:{p}" for p in ut.get(v, [])] + [f"TG:{p}" for p in tg.get(v, [])]
        out.append(f"{v:<5}{'common':<8}{' '.join(ports)}".rstrip())
    out += ["", f"{'VID':<5}{'Status':<8}{'Property':<14}{'MAC-LRN':<8}{'Statistics':<11}Description", bar]
    for v in sorted(names):
        out.append(f"{v:<5}{'enable':<8}{'default':<14}{'enable':<8}{'disable':<11}{names[v] or f'VLAN {v:04d}'}")
    return "\n".join(out) + "\n"


def h_arp(s, c):
    dev = s.device
    bar = "-" * 78
    out = [f"{'IP ADDRESS':<16}{'MAC ADDRESS':<16}{'EXPIRE(M)':<11}{'TYPE':<12}{'INTERFACE':<15}VPN-INSTANCE",
           f"{'':<43}VLAN/CEVLAN PVC", bar]
    n_dyn = n_if = 0
    if hasattr(dev, "arp_table"):
        for i in dev.interfaces.values():
            for ip in i.ips:
                out.append(f"{ip.ip!s:<16}{_hw(i.mac):<16}{'':<11}{'I -':<12}{_short(i.name)}")
                n_if += 1
        for ip, (mac, ifname) in sorted(dev.arp_table.items()):
            out.append(f"{ip!s:<16}{_hw(mac):<16}{20:<11}{'D-0':<12}{_short(ifname)}")
            n_dyn += 1
    return "\n".join([*out, bar, f"Total:{n_dyn + n_if:<10}Dynamic:{n_dyn:<8}Static:0         Interface:{n_if}"]) + "\n"


def h_lldp(s, c):
    out = [f"{'Local Intf':<17}{'Neighbor Dev':<25}{'Neighbor Intf':<26}Exptime(s)"]
    for i in s.device.interfaces.values():
        p = i.peer()
        if p is None or not isinstance(p.device, (Router, Switch)):
            continue
        out.append(f"{_short(i.name):<17}{p.device.name:<25}{_short(p.name):<26}120")
    return "\n".join(out) + "\n"


def h_dacl(s, c):
    rc = s.runcfg
    want = None if c.w[2].lower() == "all" else c.w[2]
    if want is not None and not want.isdigit():
        raise Bad(2)
    out = []
    for n, ln in enumerate(rc.lines):
        m = re.fullmatch(r"acl number (\d+)(?: .*)?", ln)
        if not m or (want and want != m[1]):
            continue
        rules = [b.strip() for b in _block(rc, n)[1:] if b.strip().startswith("rule ")]
        kind = "Advanced" if 3000 <= int(m[1]) < 4000 else "Basic"
        out += [f"{kind} ACL {m[1]}, {len(rules)} rule{'' if len(rules) == 1 else 's'}", "Acl's step is 5",
                *[f" {r}" for r in rules]]
    return "\n".join(out) + "\n" if out else ""


# ----- ping / tracert ---------------------------------------------------------------
_PING_FLAGS = {"-c": 1, "-s": 1, "-t": 1, "-m": 1, "-a": 1, "-h": 1, "-i": 1, "-p": 1, "-tos": 1, "-vpn-instance": 1,
               "-f": 0, "-n": 0, "-q": 0, "-d": 0, "-r": 0, "-v": 0}
_TRACE_FLAGS = {"-a": 1, "-f": 1, "-m": 1, "-q": 1, "-w": 1, "-p": 1, "-tos": 1, "-vpn-instance": 1, "-v": 0}


def _opts(w: list[str], flags: dict[str, int]) -> tuple[dict[str, tuple[str, int]], str]:
    """``flag -> (value, word index)`` and the destination word; Bad(i) at the first bad word."""
    opts, i = {}, 1
    while i < len(w) and w[i].startswith("-"):
        arity = flags.get(w[i])
        if arity is None:
            raise Bad(i)
        if arity and i + 1 >= len(w):
            raise Incomplete
        opts[w[i]] = (w[i + 1], i + 1) if arity else ("", i)
        i += 1 + arity
    if i >= len(w):
        raise Incomplete
    if i + 1 < len(w):
        raise Bad(i + 1)
    return opts, w[i]


def _dst(s: CliSession, tok: str):
    try:
        return ip_address(tok)
    except ValueError:
        return getattr(s.device, "dns_cache", {}).get(tok)


def _num(opts: dict[str, tuple[str, int]], key: str, default: int, hi: int) -> int:
    if key not in opts:
        return default
    v, at = opts[key]
    if not (v.isdigit() and 1 <= int(v) <= hi):
        raise Bad(at)
    return int(v)


def h_ping(s, c):
    opts, dst_tok = _opts(c.w, _PING_FLAGS)
    count = _num(opts, "-c", 5, 4294967295)
    size = _num(opts, "-s", 56, 65507)
    if "-vpn-instance" in opts and not _vrf_known(s, opts["-vpn-instance"][0]):
        return "Error: The VPN instance does not exist.\n"
    dst = _dst(s, dst_tok)
    if dst is None:
        raise Bad(len(c.w) - 1)
    try:
        d = s.net.ping(s.device.name, dst, count=count).as_dict()
    except ValueError:
        return "Error: No route to the destination in the NetGeo simulation.\n"
    out = [f"  PING {dst}: {size}  data bytes, press CTRL_C to break"]
    out += [f"    Reply from {dst}: bytes={size} Sequence={n} ttl=255 time={max(1, round(ms))} ms"
            for n, ms in enumerate(d["rtts_ms"], 1)]
    out += ["    Request time out"] * max(0, d["sent"] - d["received"])
    out += ["", f"  --- {dst} ping statistics ---", f"    {d['sent']} packet(s) transmitted",
            f"    {d['received']} packet(s) received", f"    {d['loss_pct']:.2f}% packet loss"]
    if d["min_ms"] is not None:
        ms = [max(1, round(d[k])) for k in ("min_ms", "avg_ms", "max_ms")]
        out.append(f"    round-trip min/avg/max = {ms[0]}/{ms[1]}/{ms[2]} ms")
    return "\n".join(out) + "\n\n"


def h_trace(s, c):
    opts, dst_tok = _opts(c.w, _TRACE_FLAGS)
    if "-vpn-instance" in opts and not _vrf_known(s, opts["-vpn-instance"][0]):
        return "Error: The VPN instance does not exist.\n"
    dst = _dst(s, dst_tok)
    if dst is None:
        raise Bad(len(c.w) - 1)
    try:
        tr = s.net.traceroute(s.device.name, dst).as_dict()
    except ValueError:
        return "Error: No route to the destination in the NetGeo simulation.\n"
    out = [f" traceroute to  {dst}({dst}), max hops: 30 ,packet length: 40,press CTRL_C to break "]
    for h in tr["hops"]:
        if h["address"] is None:
            out.append(f" {h['hop']}  *  *  *")
        else:
            ms = max(1, round(h["rtt_ms"]))
            out.append(f" {h['hop']} {h['address']} {ms} ms  {ms} ms  {ms} ms ")
    return "\n".join(out) + "\n"


def start(s: CliSession) -> None:
    """A device without a config-gen render still gets a config to edit and show."""
    s.confirm = None
    if s.runcfg is None:
        s.runcfg = RunningConfig(f"#\nsysname {s.device.name}\n#\nreturn\n", (), "#", "return", ("undo",))


HANDLERS = {k[2:]: v for k, v in globals().items() if k.startswith("h_") and callable(v)}


# =============================== RC24 N-17: common display commands over vshow =====================
from engine.netstack.cli import cfgsim
from engine.netstack.cli import vshow as _vs

CMDS[:0] = _pats([
    ("display bgp routing-table", "x_bgp", _ANY), ("display bgp routing-table peer <peer> advertised-routes", "x_bgpadj", _ANY),
    ("display bgp routing-table peer <peer> received-routes", "x_bgpadj", _ANY),
    ("display mac-address", "x_mac", _ANY), ("display mac-address dynamic", "x_mac", _ANY),
    ("display stp", "x_stp", _ANY), ("display stp brief", "x_stpb", _ANY), ("display eth-trunk", "x_trunk", _ANY),
    ("display eth-trunk <n>", "x_trunk", _ANY), ("display ospf lsdb", "x_lsdb", _ANY), ("display ospf brief", "x_ospfb", _ANY),
    ("display vrrp", "x_vrrp", _ANY), ("display vrrp brief", "x_vrrp", _ANY),
    ("display clock", "x_clock", _ANY), ("display interface brief", "x_ifbrief", _ANY),
    ("display interface description", "x_ifdesc", _ANY), ("display port vlan", "x_portvlan", _ANY),
    ("display ip pool", "x_pool", _ANY), ("display cpu-usage", "x_cpu", _ANY), ("display memory-usage", "x_mem", _ANY),
    ("display users", "x_users", _ANY), ("display device", "x_device", _ANY), ("display esn", "x_esn", _ANY),
    ("display logbuffer", "x_log", _ANY), ("display startup", "x_startup", _ANY),
    ("display ntp status", "x_ntp", _ANY), ("display snmp-agent sys-info", "x_snmp", _ANY),
    ("eth-trunk <n?>", "ethtrunk", "if"), ("vrrp vrid <n> <rest...>", "vrrp", "if"),
    ("mode lacp-static", "cfg", "if"), ("mode lacp", "cfg", "if"), ("mode manual load-balance", "cfg", "if"),
    ("stp <rest...>", "cfg", "g if"),
])


def _vrp_if(name: str) -> str:
    return name.replace("GigabitEthernet", "GE").replace("XGigabitEthernet", "XGE")


def h_x_bgp(s, c):
    p, rows = _vs.bgp_paths(s)
    if p is None:
        return ""
    return _vrp_bgp(p, rows)


def _vrp_bgp(p, rows) -> str:
    out = ["", f" BGP Local router ID is {p.router_id}",
           " Status codes: * - valid, > - best, d - damped, x - best external, a - add path,",
           "               h - history,  i - internal, s - suppressed, S - Stale",
           "               Origin : i - IGP, e - EGP, ? - incomplete", "", "",
           f" Total Number of Routes: {len(rows)}",
           "        Network            NextHop        MED        LocPrf    PrefVal Path/Ogn", ""]
    for r in rows:
        flags = "*" + (">" if r["best"] else " ") + ("i" if r["ibgp"] else " ")
        path = " ".join(str(a) for a in r["path"])
        out.append(f" {flags:<6} {r['prefix']!s:<18} {r['nh']:<14} {r['med']:<10} {r['lp'] if r['lp'] is not None else '':<9} "
                   f"{r['weight'] if not r['local'] else 0:<7} {path + ' ' if path else ''}{_vs.origin_code(r['origin'])}")
    return "\n".join(out) + "\n"


def h_x_bgpadj(s, c):
    p = _vs.proc(s, "bgp")
    rows = _vs.bgp_adj(s, c.w[4], out=c.w[-1] == "advertised-routes") if p else None
    if rows is None:
        return "Error: The peer does not exist.\n" if p else ""
    return _vrp_bgp(p, rows)


def h_x_mac(s, c):
    rows = _vs.mac_rows(s)
    if rows is None:
        return "Error: The device does not support the MAC address table.\n"
    out = ["-------------------------------------------------------------------------------",
           "MAC Address    VLAN/VSI/BD                       Learned-From        Type", 
           "-------------------------------------------------------------------------------"]
    for r in rows:
        h = re.sub(r"[^0-9a-f]", "", str(r["mac"]).lower())
        out.append(f"{h[0:4]}-{h[4:8]}-{h[8:12]} {str(r['vlan']) + '/-/-':<33} {_vrp_if(r['port']):<19} dynamic")
    out += ["-------------------------------------------------------------------------------", f"Total items displayed = {len(rows)}"]
    return "\n".join(out) + "\n"


def h_x_stp(s, c):
    st = _vs.stp(s)
    if st is None:
        return "Info: STP is not supported on this device.\n"
    if not st["enabled"]:
        return "Protocol Status   :Disabled\n"
    return "\n".join([
        "-------[CIST Global Info][Mode MSTP]-------",
        f"CIST Bridge         :{st['prio']}.{st['mac'].replace(':', '')[:4]}-{st['mac'].replace(':', '')[4:8]}-{st['mac'].replace(':', '')[8:]}",
        "Config Times        :Hello 2s MaxAge 20s FwDly 15s MaxHop 20",
        f"CIST Root/ERPC      :{st['root_prio']}.{st['root_mac'].replace(':', '')} / {st['cost']}",
        f"CIST RegRoot/IRPC   :{st['prio']}.{st['mac'].replace(':', '')} / 0",
        f"CIST RootPortId     :{('128.' + str(next(r['num'] for r in st['ports'] if r['role'] == 'root'))) if st['root_port'] else '0.0'}",
    ]) + "\n"


def h_x_stpb(s, c):
    st = _vs.stp(s)
    if st is None:
        return "Info: STP is not supported on this device.\n"
    role = {"root": "ROOT", "designated": "DESI", "alternate": "ALTE", "backup": "BACK", "blocked": "ALTE"}
    state = {"forwarding": "FORWARDING", "blocking": "DISCARDING", "learning": "LEARNING", "listening": "DISCARDING"}
    out = [" MSTID  Port                        Role  STP State     Protection"]
    out += [f"    0   {r['name']:<27} {role.get(r['role'], 'DESI'):<5} {state.get(r['state'], 'FORWARDING'):<13} NONE" for r in st["ports"]]
    return "\n".join(out) + "\n"


def h_x_trunk(s, c):
    ls = _vs.lags(s)
    out = []
    for lag in ls:
        r = lag.status_row(s.net.now)
        out += [f"{lag.name}'s state information is:",
                (f"{'Local: ' if lag.mode != 'static' else ''}WorkingMode: {'LACP' if lag.mode != 'static' else 'NORMAL'}"
                "      Hash arithmetic: According to SIP-XOR-DIP"),
                "Least Active-linknumber: 1  Max Bandwidth-affected-linknumber: 8",
                f"Operate status: {'up' if lag.is_up else 'down'}        Number Of Up Port In Trunk: {sum(1 for m in r['members'] if m['bundled'])}",
                "--------------------------------------------------------------------------------",
                "PortName                      Status      Weight",
                *[f"{m['name']:<29} {'Up' if m['bundled'] else 'Down':<11} 1" for m in r["members"]], ""]
    return "\n".join(out) + "\n" if out else ""


def h_x_lsdb(s, c):
    db = _vs.lsdb(s)
    if db is None:
        return ""
    p = _vs.proc(s, "ospf")
    names = {1: "Router", 2: "Network", 3: "Sum-Net", 4: "Sum-Asbr", 5: "External"}
    out = ["", f"\t OSPF Process 1 with Router ID {p.router_id}", "\t\t Link State Database ", ""]
    for area, rows in db.items():
        out += [f"\t\t         Area: {_vs.IPv4Address(area)}",
                " Type      LinkState ID    AdvRouter          Age  Len   Sequence   Metric"]
        out += [f" {names[r['type']]:<9} {r['lsid']:<15} {r['adv']:<15} {1:>6}  {36:<4}  {_vs.seqhex(r['seq'])[2:]:<10} {r.get('metric', 0)}"
                for r in rows if r["type"] != 5]
    return "\n".join(out) + "\n"


def h_x_ospfb(s, c):
    p = _vs.proc(s, "ospf")
    return "" if p is None else f"\n\t OSPF Process 1 with Router ID {p.router_id}\n\t\t OSPF Protocol Information\n\n RouterID: {p.router_id}         Border Router: {'AREA' if p.is_abr else ''}\n"


def h_x_vrrp(s, c):
    rows = _vs.vrrp_rows(s)
    if not rows:
        return "Info: The VRRP does not exist.\n"
    out = ["VRID  State        Interface                Type     Virtual IP", "----------------------------------------------------------------"]
    out += [f"{r['vrid']:<5} {r['state'].capitalize():<12} {r['iface']:<24} Normal   {r['vip']}" for r in rows]
    return "\n".join(out) + "\n"


def h_x_clock(s, c):
    return _vs.clock_text(s, "vrp") + "\n"


def h_x_ifbrief(s, c):
    out = ["PHY: Physical", "*down: administratively down", "(l): loopback", "(s): spoofing", "(b): BFD down",
           "InUti/OutUti: input utility rate/output utility rate",
           "Interface                     PHY      Protocol  InUti OutUti   inErrors  outErrors"]
    for i in s.device.interfaces.values():
        phy = "up" if i.is_up else ("*down" if not i.enabled else "down")
        out.append(f"{i.name:<29} {phy:<8} {'up' if i.is_up else 'down':<9} 0%    0%            0          0")
    return "\n".join(out) + "\n"


def h_x_ifdesc(s, c):
    out = ["PHY: Physical", "*down: administratively down", "Interface                     PHY     Protocol Description"]
    out += [f"{i.name:<29} {'up' if i.is_up else 'down':<7} {'up' if i.is_up else 'down':<8} {_vs.iface_desc(s, i.name)}" for i in s.device.interfaces.values()]
    return "\n".join(out) + "\n"


def h_x_portvlan(s, c):
    out = ["Port                    Link Type    PVID  Trunk VLAN List", "-------------------------------------------------------------------------------"]
    for i in _vs.ports(s):
        lt = "trunk" if i.vlan_mode == "trunk" else "access"
        out.append(f"{i.name:<23} {lt:<12} {i.native_vlan if lt == 'trunk' else i.access_vlan:<5} "
                   f"{('-' if lt == 'access' else _vs._vlist(i.trunk_vlans).replace(',', ' '))}")
    return "\n".join(out) + "\n"


def h_x_pool(s, c):
    pools = _vs.dhcp_pools(s)
    if not pools:
        return ""
    out = ["-----------------------------------------------------------------------------",
           "  Pool-name      : (simulated)", "  Pool-No        : 0", " -----------------------------------------------------------------------------",
           "  Pool-name                     Total  Used  Idle(Expired)  Conflict  Disabled"]
    for n, p in enumerate(pools):
        total = p.range_end - p.range_start + 1
        out.append(f"  pool{n:<25} {total:>6} {len(p.leases):>5} {total - len(p.leases):>8}(0)  {0:>8}  {0:>8}")
    return "\n".join(out) + "\n"


def h_x_cpu(s, c):
    return f"CPU Usage Stat. Cycle: 60 (Second)\nCPU Usage            : 1% Max: 5%\nCPU Usage Stat. Time : {_vs.clock_text(s, 'junos')}\n"


def h_x_mem(s, c):
    return "Memory utilization statistics at (simulated)\nSystem Total Memory Is: 1073741824 bytes\nTotal Memory Used Is: 268435456 bytes\nMemory Using Percentage Is: 25%\n"


def h_x_users(s, c):
    return "  User-Intf    Delay    Type   Network Address     AuthenStatus    AuthorcmdFlag\n+ 0   CON 0   00:00:00                                pass\n"


def h_x_device(s, c):
    return (f"{_vs.model_name(s)}'s Device status:\n-------------------------------------------------------------------------------\n"
            "Slot  Sub  Type                   Online    Power    Register     Status   Role\n"
            "-------------------------------------------------------------------------------\n"
            "0     -    NetGeo simulated       Present   PowerOn  Registered   Normal   Master\n")


def h_x_esn(s, c):
    return f"ESN of master: NG{__import__('zlib').crc32(s.device.name.encode()):010d}\n"


def h_x_log(s, c):
    return "Logging buffer configuration and contents : enabled\nAllowed max buffer size : 1024\nActual buffer size : 512\nChannel number : 4 , Channel name : logbuffer\n"


def h_x_startup(s, c):
    return ("MainBoard:\n  Configured startup system software:        flash:/simulated.cc\n"
            "  Startup saved-configuration file:           " + ("flash:/vrpcfg.zip\n" if getattr(s.device, "startup_config", None) else "NULL\n"))


def h_x_ntp(s, c):
    return " clock status: unsynchronized\n clock stratum: 16\n reference clock ID: none\n"


def h_x_snmp(s, c):
    return "Info: The SNMP agent is disabled.\n"


HANDLERS.update({k[2:]: v for k, v in globals().items() if k.startswith("h_x_") and callable(v)})
