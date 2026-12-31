"""Cisco IOS-XE console depth (Slice 3.4): modes, abbreviation, config, show, pipes.

An emulated dialect over the sim tables; no Cisco image is used or bundled. It serves
``nos == "ios"`` (config-gen's ``cisco_iosxe.j2``); IOS-XR/NX-OS/FRR keep the generic
Cisco dialect in :mod:`engine.netstack.cli.dialects`. The running config is the text
config-gen rendered for the node (``configgen.running_config``): typed config commands
are mirrored into it (keyed single-value statements are replaced in place, so a paste of
the render is a no-op), and the target version printed by ``show version`` is read from
that render's ``! target:`` header (pinned in ``config-gen/targets.yaml``: 26.2.1).

Grammar: every command is a pattern (``show ip route vrf <name>``); a word matches a
keyword by unique prefix (an exact keyword wins), anything else matches an argument slot.
Config statements the grammar does not know are still accepted when config-gen can emit
them (the 3.2 shapes), so any render pastes back.

Facts read on 2026-10-17 from cisco.com (the "Using the Command-Line Interface" chapter
of the Catalyst 9300 IOS XE 17.3.x command reference; the "Understand the Extended Ping and
Extended Traceroute Commands" note; the IOS XE show ip route / show ip interface brief /
show vlan / show ip bgp summary examples of the Cisco VRF-leak, Cisco 4000 ISR interface
command reference, Catalyst 9600 17.7.x VLAN reference and BGP-troubleshooting pages):
- error lines ``% Ambiguous command: "show con"``, ``% Incomplete command.``,
  ``% Invalid input detected at '^' marker.`` (caret marks the first bad token);
- prompts ``Switch>`` user EXEC (``enable`` -> ``#``, ``disable`` back), ``(config)#`` via
  ``configure`` (``exit``/``end``/Ctrl-Z leave), ``(config-if)#``, ``(config-line)#``;
  commands abbreviate to the shortest unique prefix (``show conf``);
- ping: ``Type escape sequence to abort.``, ``Sending 5, 100-byte ICMP Echos to A, timeout
  is 2 seconds:``, ``!!!!!``, ``Success rate is 100 percent (5/5), round-trip
  min/avg/max = 36/97/132 ms``; ``!`` reply, ``.`` timeout; traceroute ``Tracing the route
  to A`` then `` 1 A 16 msec 16 msec 16 msec`` (a lost probe prints ``*``);
- ``show ip route`` 17.x legend (every ``Codes:`` line), ``Gateway of last resort is not
  set``, ``C   A/n is directly connected, If``, ``X.0.0.0/n is variably subnetted, k
  subnets, m masks`` / ``is subnetted, k subnets`` group headers;
- ``show ip interface brief`` columns ``Interface IP-Address OK? Method Status Protocol``
  (``unassigned``, ``administratively down``); ``show vlan`` header ``VLAN Name Status
  Ports`` with the ``1002 fddi-default act/unsup`` rows; ``show ip bgp summary`` lines
  ``BGP router identifier A, local AS number N``, ``BGP table version is N, IPv4 Unicast
  config peers N, capable peers N`` and the ``Neighbor V AS MsgRcvd MsgSent TblVer InQ
  OutQ Up/Down State/PfxRcd`` header.

UNVERIFIED (no primary page read; taken from field memory): the ``(config-router)#``,
``(config-router-af)#``, ``(config-vrf)#``, ``(config-vrf-af)#``, ``(config-vlan)#``,
``(config-std-nacl)#``, ``(config-ext-nacl)#``, ``(config-route-map)#`` prompts; the exact
spacing of ``% Ambiguous command:`` (a device may print two spaces); ``Enter configuration
commands, one per line.  End with CNTL/Z.``; ``Building configuration...`` / ``[OK]`` /
``Destination filename [startup-config]?`` / ``startup-config is not present``;
``BGP is already running; AS is N``; ``% Inconsistent address and mask``; ``% IP routing
table VRF X does not exist. Create first``; ``% Unrecognized host or address, or protocol
not running.``; ``% BGP not active``; ``% Invalid regular expression``; the whole of
``show version``, ``show interfaces``, ``show running-config interface`` (header lines),
``show ip arp``, ``show cdp neighbors`` (legend, Holdtme, Platform), ``show ip ospf
neighbor`` (header and columns), ``show access-lists``, the ``Routing Table: VRF`` line of
``show ip route vrf``, the 6-space indent of route group headers, the ``Method`` column
(``manual``/``unset``), ``VLANnnnn`` default names, the ``----`` rule under the ``show vlan``
header and the VLAN 1 port column width, the indentation / trailing space / blank lines
around the ``show ip route`` legend, ``Tracing the route`` without a blank or ``VRF info:``
line, the ``U`` ping glyph, the ``| include|exclude|begin|section`` semantics (regex,
case-sensitive, ``section`` printing the whole section that holds a match), and the
``include``-style abbreviations; the emulator's own ``% ... is not implemented`` line.

Deliberate simplifications (``ponytail:``):
- ``show`` output is a shape replica over the sim tables: dynamic routes carry no age,
  BGP counters/uptime and OSPF dead time are not exposed by the sim (printed as 0 / ``-``),
  ARP age is 0, CDP holdtime is the 180 s default;
- static-route administrative distance and interface ``mtu`` / OSPF / BGP / VRF / VLAN /
  IPv4 ACL / route-map statements change the running config only (the sim has no knob for them);
  ``ipv6 access-list`` + ``ipv6 traffic-filter`` are applied to the sim (:mod:`.acl6`);
  a second ``address-family`` block gets its own ``exit-address-family`` line, but a paste
  of two identical-looking blocks collapses them (runcfg dedupes by context + text);
- ``interface`` accepts a name the sim does not know when the running config declares it, it
  is a Loopback/Vlan/Port-channel/Tunnel, or the sim has no port of that type (so a render
  pastes onto a bare device), and configures the text only;
- ``ping``/``traceroute`` print one reply glyph per probe without ordering; ``ping`` with
  no destination is ``% Incomplete command.`` (no interactive extended-ping dialog);
- commands outside the grammar that real IOS has (``clear``, ``debug``, ``reload``, ...)
  answer ``% ... is not implemented in the NetGeo console`` rather than ``Invalid input``,
  so abbreviations stay as ambiguous as on a device.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from ipaddress import (
    IPv4Address,
    IPv4Interface,
    IPv4Network,
    IPv6Address,
    IPv6Network,
    ip_address,
)
from typing import TYPE_CHECKING

from engine.netstack.addr import parse_ip_interface6
from engine.netstack.cli import acl4, acl6, cfgsim
from engine.netstack.cli.runcfg import RunningConfig, Shape
from engine.netstack.iface import SubInterface
from engine.netstack.protocols.bgp import uptime_text
from engine.netstack.routing import Route, Router
from engine.netstack.switching import Switch

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


# =============================== errors =========================================
class Bad(Exception):
    """Invalid input at word ``i`` (index into the canonical words, ``no`` excluded)."""

    def __init__(self, i: int) -> None:
        self.i = i


class Incomplete(Exception):
    pass


class Err(Exception):
    def __init__(self, kind: str, idx: int = 0) -> None:
        self.kind, self.idx = kind, idx


class CliErr(Exception):
    def __init__(self, text: str) -> None:
        self.text = text


# =============================== grammar ========================================
@dataclass(frozen=True)
class Pat:
    toks: tuple[str, ...]
    h: str
    ctxs: frozenset[str]


def _pats(rows: list[tuple[str, str, str]]) -> list[Pat]:
    return [Pat(tuple(spec.split()), h, frozenset(ctx.split())) for spec, h, ctx in rows]


def _slot(p: Pat, i: int) -> str | None:
    if i < len(p.toks):
        return p.toks[i]
    return p.toks[-1] if p.toks and p.toks[-1].endswith("...>") else None


def _optional(t: str) -> bool:
    return t.endswith(("?>", "...>"))


def _words(text: str) -> list[str]:
    return text.split()


def _walk(pats: list[Pat], words: list[str]) -> tuple[list[Pat], list[str]]:
    cands, canon = pats, []
    for i, w in enumerate(words):
        low, slots = w.lower(), {}
        for p in cands:
            if (t := _slot(p, i)) is not None:
                slots.setdefault(t, []).append(p)
        kws = [t for t in slots if t[0] != "<"]
        hit = [k for k in kws if k == low] or [k for k in kws if k.startswith(low)]
        if len(hit) > 1:
            raise Err("ambiguous", i)
        if hit:
            cands = slots[hit[0]]
            canon.append(hit[0])
        elif any(t[0] == "<" for t in slots):
            cands = [p for t, ps in slots.items() if t[0] == "<" for p in ps]
            canon.append(w)
        else:
            raise Err("invalid", i)
    return cands, canon


def _resolve(pats: list[Pat], words: list[str]) -> tuple[Pat, list[str]]:
    cands, canon = _walk(pats, words)
    done = [p for p in cands if all(_optional(t) for t in p.toks[len(words):])]
    if not done:
        raise Err("incomplete")
    return done[0], canon


_RTR6_GEN = ("router-id", "passive-interface", "area", "default-information", "log-adjacency-changes", "auto-cost", "distance",
             "maximum-paths", "redistribute", "timers", "bfd", "graceful-restart", "address-family")
_PMAPC_GEN = ("priority", "bandwidth", "police", "set", "shape", "queue-limit", "random-detect", "service-policy", "description")

_GHOST_EXEC = _words(
    "clear clock connect crypto debug delete dir disconnect erase format mkdir more pwd reload resume "
    "send setup ssh telnet test undebug verify where"
)
_GHOST_SHOW = _words(
    "aaa archive boot cef clock configuration controllers crypto debugging environment flash history "
    "class-map hosts inventory line lldp logging memory ntp platform policy-map processes protocols route-map snmp "
    "users vrf"
)
_GHOST_SHOW_IP = _words("cef dhcp eigrp igmp protocols rip rsvp sla ssh traffic-export")
_PASS_SHOW = [   # existing sim tables, rendered by the generic Cisco table code
    "show ip nat translations", "show mpls forwarding-table", "show ip ospf database opaque-area",
    "show isis neighbors", "show clns neighbors", "show isis database",
    "show ip dhcp binding", "show tcp brief",
    "show spanning-tree", "show mac address-table", "show ipv6 route", "show ipv6 neighbors",
    "show ipv6 interface brief", "show bgp evpn", "show nve peers", "show segment-routing sid-database",
]

EXEC = _pats([
    ("enable", "enable", "user"), ("disable", "disable", "priv"),
    ("exit", "exit", "user"), ("logout", "exit", "user"),
    ("configure terminal", "conf", "priv"), ("configure", "conf", "priv"),
    ("show version", "version", "user"),
    ("show running-config", "run", "priv"), ("show running-config interface <if>", "run_if", "priv"),
    ("show startup-config", "startup", "priv"),
    ("show ip interface brief", "ipbrief", "user"),
    ("show interfaces", "interfaces", "user"), ("show interfaces <if>", "interfaces", "user"),
    ("show ip route", "route", "user"), ("show ip route vrf <name>", "route", "user"),
    ("show ip route <addr>", "route_q", "user"), ("show ip route <addr> <mask>", "route_q", "user"),
    ("show ip ospf neighbor", "ospf_nbr", "user"), ("show ip ospf", "ospf_sum", "user"),
    ("show ip ospf interface brief", "ospf_if", "user"), ("show ip ospf interface", "ospf_if_all", "user"),
    ("show ip ospf interface <if>", "ospf_if_all", "user"),
    ("show etherchannel summary", "etherchannel", "user"), ("show lacp neighbor", "lacp_nbr", "user"),
    ("show ip protocols", "ip_protocols", "user"), ("show ip route ospf", "route", "user"),
    ("show ip route connected", "route", "user"), ("show ip route static", "route", "user"),
    ("show ip bgp summary", "bgp_sum", "user"), ("show bgp ipv4 unicast summary", "bgp_sum", "user"),
    ("show vlan brief", "showvlan", "user"), ("show vlan", "showvlan", "user"),
    ("show ip arp", "arp", "user"), ("show arp", "arp", "user"),
    ("show cdp neighbors", "cdp", "user"),
    ("show access-lists <name?>", "acls", "user"), ("show ip access-lists <name?>", "acls", "user"),
    ("ping <dst> <rest...>", "ping", "user"), ("ping ip <dst> <rest...>", "ping", "user"),
    ("ping ipv6 <dst> <rest...>", "ping", "user"),
    ("traceroute <dst> <rest...>", "trace", "user"), ("traceroute ip <dst> <rest...>", "trace", "user"),
    ("write memory", "write", "priv"), ("write", "write", "priv"),
    ("copy running-config startup-config", "write", "priv"),
    ("terminal <rest...>", "noop", "user"),
    *[(spec, "pass", "user") for spec in _PASS_SHOW],
    *[(f"{g} <rest...>", "ghost", "priv") for g in _GHOST_EXEC],
    *[(f"show {g} <rest...>", "ghost", "user") for g in _GHOST_SHOW],
    *[(f"show ip {g} <rest...>", "ghost", "user") for g in _GHOST_SHOW_IP],
    ("show ipv6 ospf <rest...>", "ghost", "user"), ("show ospfv3 <rest...>", "ghost", "user"), ("show bgp ipv6 <rest...>", "ghost", "user"),
    ("show ip bgp <rest...>", "ghost", "user"), ("show ip ospf <rest...>", "ghost", "user"),
    ("show ip interface <rest...>", "showipif", "user"), ("show interfaces <if> <rest...>", "ghost", "user"),
    *[(f"show interfaces {k} <rest...>", "ghost", "user")
      for k in _words("status trunk description switchport counters")],
])

_NBR_OPTS = _words(
    "description update-source activate route-map send-community next-hop-self ebgp-multihop password "
    "route-reflector-client shutdown soft-reconfiguration prefix-list timers peer-group remove-private-as "
    "local-as maximum-prefix filter-list default-originate"
)
_IF_GEN = _words(
    "duplex speed negotiation bandwidth delay load-interval keepalive channel-group spanning-tree cdp "
    "lldp standby vrrp isis encapsulation tunnel service-policy storm-control"
)
_IF_IP = _words(
    "ospf access-group helper-address nat proxy-arp mtu router pim flow unnumbered redirects verify "
    "policy directed-broadcast"
)
_IF_IP6 = ["enable", "ospf", "nd", "mtu", "traffic-filter", "dhcp", "rip", "eigrp"]
_OSPF_GEN = _words(
    "default-information auto-cost area redistribute log-adjacency-changes maximum-paths distance timers "
    "bfd mpls capability summary-address nsf ispf max-lsa"
)
_BGP_GEN = _words(
    "redistribute maximum-paths synchronization auto-summary default-information aggregate-address "
    "distance timers"
)
_GLOBAL_GEN = _words(
    "enable username service banner logging ntp snmp-server spanning-tree cdp lldp clock boot aaa crypto "
    "archive"
)
_LINE_GEN = _words(
    "password login transport exec-timeout logging privilege access-class history session-timeout"
)
_AFS = ["ipv4", "ipv4 unicast", "ipv4 multicast", "ipv4 vrf <name>", "ipv6", "ipv6 unicast", "ipv6 multicast",
        "vpnv4", "vpnv4 unicast", "vpnv6", "vpnv6 unicast", "l2vpn evpn"]

CFG = _pats([
    ("exit", "exit", "*"), ("end", "end", "*"), ("do <rest...>", "do", "*"),
    ("hostname <name?>", "hostname", "g"),
    ("interface <ifraw> <n?>", "interface", "g"), ("interface range <rest...>", "interface", "g"),
    ("router ospf <pid?> <rest...>", "router", "g"), ("router bgp <asn?>", "router", "g"),
    ("router isis <rest...>", "router", "g"), ("router eigrp <rest...>", "router", "g"),
    ("router rip", "router", "g"),
    ("vrf definition <name?>", "vrf", "g"),
    ("vlan <id?>", "vlan", "g"),
    ("line console <n?>", "line", "g"), ("line vty <n?> <m?>", "line", "g"), ("line aux <n?>", "line", "g"),
    ("ip route vrf <name> <rest...>", "iproute", "g"), ("ip route <rest...>", "iproute", "g"),
    ("ipv6 route <rest...>", "ipv6route", "g"),
    ("ip access-list standard <name?>", "acl", "g"), ("ip access-list extended <name?>", "acl", "g"),
    ("access-list <n?> <rest...>", "numacl", "g"),
    ("ipv6 access-list <name?>", "acl", "g"),
    ("ipv6 router ospf <pid?>", "blk", "g"), ("router ospfv3 <pid?>", "blk", "g"),
    ("class-map <rest...>", "blk", "g"), ("policy-map <rest...>", "blk", "g"), ("class <name>", "blk", "pmap pmapc"),
    *[(f"{k} <rest...>", "cfg", "rtr6") for k in _RTR6_GEN], *[(f"{k} <rest...>", "cfg", "cmap") for k in ("match", "description")],
    *[(f"{k} <rest...>", "cfg", "pmap") for k in ("description",)],
    *[(f"{k} <rest...>", "cfg", "pmapc") for k in _PMAPC_GEN],
    ("route-map <name?>", "rmap", "g"), ("route-map <name> permit <seq?>", "rmap", "g"),
    ("route-map <name> deny <seq?>", "rmap", "g"),
    ("ip domain-lookup", "cfg", "g"), ("ip domain name <n?>", "cfg", "g"), ("ip domain-name <n?>", "cfg", "g"),
    ("ip cef", "cfg", "g"), ("ip routing", "cfg", "g"), ("ip classless", "cfg", "g"),
    ("ip nat inside", "cfg", "if"), ("ip nat outside", "cfg", "if"), ("ip nat <rest...>", "natsrc", "g"), ("ip dhcp pool <name?>", "dhcppool", "g"),
    ("ip dhcp excluded-address <rest...>", "cfg", "g"),
    ("network <rest...>", "cfg", "dhcp"), ("default-router <rest...>", "cfg", "dhcp"),
    ("dns-server <rest...>", "cfg", "dhcp"), ("lease <rest...>", "cfg", "dhcp"), ("domain-name <rest...>", "cfg", "dhcp"),
    ("ip name-server <rest...>", "cfg", "g"), ("ip ssh <rest...>", "cfg", "g"), ("ip http <rest...>", "cfg", "g"),
    ("ipv6 unicast-routing", "cfg", "g"), ("ipv6 cef", "cfg", "g"),
    *[(f"{k} <rest...>", "cfg", "g") for k in _GLOBAL_GEN],
    # interface
    ("ip address <rest...>", "ipaddr", "if"), ("ipv6 address <rest...>", "ipv6addr", "if"),
    ("shutdown", "shut", "if"), ("description <rest...>", "desc", "if vrf vrf-af rmap"), ("mtu <n?>", "mtu", "if"),
    ("switchport mode", "swmode", "if"), ("switchport mode access", "swmode", "if"),
    ("switchport mode trunk", "swmode", "if"),
    ("switchport mode dynamic <rest...>", "cfg", "if"),
    ("switchport access vlan <id?>", "swaccess", "if"), ("switchport trunk allowed vlan <rest...>", "swtrunk", "if"),
    ("switchport trunk native vlan <id?>", "swnative", "if"),
    ("switchport trunk encapsulation <rest...>", "cfg", "if"),
    ("switchport nonegotiate", "cfg", "if"), ("switchport port-security <rest...>", "cfg", "if"),
    ("switchport voice vlan <id?>", "cfg", "if"), ("switchport", "cfg", "if"),
    ("vrf forwarding <name?>", "cfg", "if"),
    *[(f"{k} <rest...>", "cfg", "if") for k in _IF_GEN],
    *[(f"ip {k} <rest...>", "cfg", "if") for k in _IF_IP],
    *[(f"ipv6 {k} <rest...>", "cfg", "if") for k in _IF_IP6],
    # router ospf / isis
    ("router-id <ip?>", "rid", "ospf"), ("network <a> <w> area <area>", "ospfnet", "ospf"),
    ("passive-interface default", "cfg", "ospf"), ("passive-interface <if>", "cfg", "ospf"),
    *[(f"{k} <rest...>", "cfg", "ospf") for k in _OSPF_GEN],
    ("net <rest...>", "cfg", "isis"), ("is-type <rest...>", "cfg", "isis"), ("metric-style <rest...>", "cfg", "isis"),
    # router bgp
    ("bgp router-id <ip?>", "rid", "bgp bgp-af"), ("bgp <rest...>", "cfg", "bgp bgp-af"),
    ("neighbor <peer> remote-as <asn?>", "bgpnbr", "bgp bgp-af"),
    *[(f"neighbor <peer> {k} <rest...>", "cfg", "bgp bgp-af") for k in _NBR_OPTS],
    ("neighbor <peer>", "cfg", "bgp bgp-af"),
    ("network <a> mask <m>", "bgpnet", "bgp bgp-af"), ("network <a>", "bgpnet", "bgp bgp-af"),
    *[(f"address-family {a}", "af", "bgp bgp-af") for a in _AFS],
    *[(f"{k} <rest...>", "cfg", "bgp bgp-af") for k in _BGP_GEN],
    ("exit-address-family", "exit_af", "bgp-af vrf-af"),
    # vrf definition
    ("rd <rd?>", "rd", "vrf vrf-af"), ("address-family ipv4", "af", "vrf vrf-af"),
    ("address-family ipv6", "af", "vrf vrf-af"),
    ("route-target import <rt?>", "rt", "vrf-af"), ("route-target export <rt?>", "rt", "vrf-af"),
    ("route-target both <rt?>", "rt", "vrf-af"),
    # vlan
    ("name <word?>", "vname", "vlan"), ("state <rest...>", "cfg", "vlan"), ("shutdown", "cfg", "vlan"),
    # line
    *[(f"{k} <rest...>", "cfg", "line") for k in _LINE_GEN],
    # acl
    ("permit <rest...>", "ace", "acl-std acl-ext acl6"), ("deny <rest...>", "ace", "acl-std acl-ext acl6"),
    ("remark <rest...>", "ace", "acl-std acl-ext acl6"),
    ("<seq> permit <rest...>", "ace", "acl-std acl-ext acl6"), ("<seq> deny <rest...>", "ace", "acl-std acl-ext acl6"),
    ("<seq> remark <rest...>", "ace", "acl-std acl-ext acl6"),
    ("<seq>", "aceno", "acl-std acl-ext"),
    ("sequence <seq> permit <rest...>", "ace", "acl6"), ("sequence <seq> deny <rest...>", "ace", "acl6"),
    # route-map
    ("match <rest...>", "cfg", "rmap"), ("set <rest...>", "cfg", "rmap"), ("continue <rest...>", "cfg", "rmap"),
])


# =============================== names / helpers ================================
_IFTYPES = ("GigabitEthernet", "TenGigabitEthernet", "FortyGigabitEthernet", "HundredGigE", "FastEthernet",
            "Ethernet", "Loopback", "Vlan", "Port-channel", "Tunnel", "Serial", "Management")
_VIRTUAL = ("Loopback", "Vlan", "Port-channel", "Tunnel")
_SHORT = (("GigabitEthernet", "Gi"), ("TenGigabitEthernet", "Te"), ("FortyGigabitEthernet", "Fo"),
          ("HundredGigE", "Hu"), ("FastEthernet", "Fa"), ("Ethernet", "Eth"), ("Loopback", "Lo"),
          ("Vlan", "Vl"), ("Port-channel", "Po"), ("Tunnel", "Tu"), ("Serial", "Se"))


def _short(name: str, sep: str = "") -> str:
    for long, short in _SHORT:
        if name.startswith(long):
            return short + sep + name[len(long):]
    return name


def _mac(m: object) -> str:
    h = re.sub(r"[^0-9a-f]", "", str(m).lower())
    return f"{h[0:4]}.{h[4:8]}.{h[8:12]}"


def hostname(s: CliSession) -> str:
    for ln in s.runcfg.lines if s.runcfg else ():
        if ln.startswith("hostname "):
            return ln.split(None, 1)[1].strip()
    return s.device.name


def prompt(s: CliSession) -> str:
    n = hostname(s)
    return {"exec": f"{n}>", "priv": f"{n}#", "config": f"{n}(config)#"}.get(s.mode) or f"{n}(config-{sub_name(s)})#"


def _kind(s: CliSession) -> str:
    """Context of the innermost open block: if, ospf, bgp, bgp-af, vrf, vrf-af, vlan, line, ..."""
    if not s.stack:
        return "g"
    h = s.stack[-1][1].split()
    if h[0] == "interface":
        return "if"
    if h[0] == "router":
        return "rtr6" if h[1:2] == ["ospfv3"] else h[1] if len(h) > 1 else "other"
    if h[:2] == ["ipv6", "router"]:
        return "rtr6"
    if h[0] == "class-map":
        return "cmap"
    if h[0] == "policy-map":
        return "pmap"
    if h[0] == "class":
        return "pmapc"
    if h[0] == "address-family":
        up = s.stack[-2][1].split() if len(s.stack) > 1 else []
        return "bgp-af" if up[:2] == ["router", "bgp"] else "vrf-af"
    if h[0] == "ip" and h[1:2] == ["access-list"]:
        return "acl-std" if h[2:3] == ["standard"] else "acl-ext"
    if h[:2] == ["ipv6", "access-list"]:
        return "acl6"
    if h[:3] == ["ip", "dhcp", "pool"]:
        return "dhcp"
    return {"vrf": "vrf", "vlan": "vlan", "line": "line", "route-map": "rmap"}.get(h[0], "other")


def sub_name(s: CliSession) -> str:
    k = _kind(s)
    if k == "if" and getattr(s, "if_range", None):
        return "if-range"
    if k in ("ospf", "bgp", "isis", "eigrp", "rip"):
        return "router"
    return {"rtr6": "rtr", "cmap": "cmap", "pmap": "pmap", "pmapc": "pmap-c", "if": "if", "bgp-af": "router-af", "vrf": "vrf", "vrf-af": "vrf-af", "vlan": "vlan", "line": "line",
            "dhcp": "dhcp", "acl-std": "std-nacl", "acl-ext": "ext-nacl", "acl6": "ipv6-acl", "rmap": "route-map"}.get(k) or s.stack[-1][1].split()[0]


def _canon_if(s: CliSession, tok: str) -> str | None:
    """Interface name from an abbreviation (``g1/0/1``, ``Lo0``) the sim or running config knows."""
    dev = s.device
    by_low = {n.lower(): n for n in dev.interfaces}
    if tok.lower() in by_low:
        return by_low[tok.lower()]
    if name := cfgsim.subif_name(s, tok, _canon_if):
        return name
    m = re.fullmatch(r"([A-Za-z][A-Za-z-]*)\s*(\d\S*)", tok)
    if not m:
        return None
    pre = m[1].lower()
    if len(pre) >= 2 and "twogigabitethernet".startswith(pre) and (tw := by_low.get(f"twopointfivegige{m[2]}".lower())):
        return tw   # the device's 2.5G name is TwoGigabitEthernet (Tw0/0/1); the catalog port keeps its legacy name (N-45)
    full = [t for t in _IFTYPES if t.lower().startswith(pre)]
    if len(full) != 1:
        return None
    name = full[0] + m[2]
    if name.lower() in by_low:
        return by_low[name.lower()]
    rc = s.runcfg
    for ln in rc.lines if rc else ():
        if ln.lower() == f"interface {name}".lower():
            return ln.split(None, 1)[1]
    # unknown name: fine for a virtual type, or when the sim has no port of that type to contradict it
    return name if full[0] in _VIRTUAL or not any(n.startswith(full[0].lower()) for n in by_low) else None


def _sim_if(s: CliSession):
    if getattr(s, "dry", False):   # EOS configure session: edit the candidate text, leave the sim alone
        return None
    return s.device.interfaces.get(s.current_iface or "")


def _vlist(text: str) -> set[int]:
    out: set[int] = set()
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        a, b = int(lo), int(hi or lo)
        if not 1 <= a <= b <= 4094:
            raise ValueError(part)
        out |= set(range(a, b + 1))
    return out


def _fmt_vlans(vs: set[int]) -> str:
    out, run = [], []
    for v in sorted(vs):
        if run and v == run[-1] + 1:
            run.append(v)
            continue
        if run:
            out.append(f"{run[0]}-{run[-1]}" if len(run) > 1 else str(run[0]))
        run = [v]
    if run:
        out.append(f"{run[0]}-{run[-1]}" if len(run) > 1 else str(run[0]))
    return ",".join(out)


def _ipv4(text: str) -> IPv4Address | None:
    try:
        return IPv4Address(text)
    except ValueError:
        return None


def _mask_ok(text: str) -> bool:
    try:
        IPv4Network(f"0.0.0.0/{text}")
        return True
    except ValueError:
        return False


def _wild_ok(text: str) -> bool:
    a = _ipv4(text)
    if a is None:
        return False
    v = int(a)   # a wildcard is a run of low one-bits
    return (v + 1) & v == 0


# =============================== running-config text ============================
_SINGLE = (
    "ip address", "ip domain-lookup", "ip domain name", "ip domain-name", "ip cef", "ip routing",
    "ip ospf cost", "ip mtu", "ipv6 unicast-routing", "ipv6 cef", "bgp router-id",
    "switchport mode", "switchport access", "switchport trunk allowed", "switchport trunk native",
    "vrf forwarding", "enable secret", "enable password", "auto-cost reference-bandwidth",
    "exec-timeout", "logging synchronous", "hostname", "description", "mtu", "router-id", "name",
    "rd", "shutdown", "duplex", "speed", "bandwidth", "password", "login",
)
_NBR_KEYED = ("remote-as", "description", "update-source", "password", "ebgp-multihop", "next-hop-self")


def _key(stmt: str) -> str | None:
    """Identity of a single-valued statement: the stored line it replaces in place."""
    st = stmt.removeprefix("no ")
    m = re.fullmatch(r"neighbor (\S+) (\S+)(?: .*)?", st)
    if m:
        return f"neighbor {m[1]} {m[2]}" if m[2] in _NBR_KEYED else None
    if st.endswith(" secondary"):
        return None
    if m := re.fullmatch(r"(ip access-group|ipv6 traffic-filter) \S+ (in|out)", st):
        return f"{m[1]} {m[2]}"  # a second `ip access-group X in` replaces the first (N-20)
    for k in _SINGLE:
        if st == k or st.startswith(k + " "):
            return k
    return None


def _ctx(s: CliSession, indent: int | None = None) -> tuple[str, ...]:
    return tuple(t for i, t in s.stack if indent is None or i < indent)


def _put(s: CliSession, stmt: str, header: bool = False, keyf=None) -> None:
    """Mirror one accepted statement into the running config at the current context.
    A single-valued statement (``keyf`` names its identity; IOS-XE's ``_key`` by default,
    the VRP dialect passes its own) replaces its stored form in place."""
    keyf = keyf or getattr(s.dialect, "keyf", None) or _key
    rc: RunningConfig = s.runcfg
    shape = rc.match(stmt, s.stack)
    step = getattr(s.dialect, "step", 1)   # EOS indents 3 spaces per level, and a template shape at another depth is shadowed
    want = s.stack[-1][0] + step if s.stack else 0
    fh = s.stack and s.stack[0][1] in ("router hsrp", "router vrrp")   # XR: a top-level shape of the same text is not this block
    if shape is None or shape.header != header or ((step > 1 or fh) and shape.indent != want):   # a shape that is no block there (IOS-XR ``interface`` in ``area``) gets one
        indent = want
        parent = re.escape(s.stack[-1][1]).replace(r"\ ", r"\s+") if s.stack else ""
        pat = re.escape(stmt).replace(r"\ ", r"\s+")
        shape = Shape(indent, pat, header, len(stmt.replace(" ", "")), parent)
        rc.shapes = (*rc.shapes, shape)
    key = keyf(stmt)
    if key and not shape.header:
        ctx = _ctx(s, shape.indent)
        hits = [i for i, c, st in rc._parse() if c == ctx and keyf(st) == key]
        if hits:
            raw = rc.lines[hits[0]]
            rc.lines[hits[0]] = raw[: len(raw) - len(raw.lstrip(" "))] + stmt
            for i in reversed(hits[1:]):
                del rc.lines[i]
            return
    stack = list(s.stack)
    rc.feed(stack, stmt)
    if shape.header:   # only a block opener moves the mode; a parent-level statement keeps it
        s.stack[:] = stack


def _del(s: CliSession, stmt: str, deep: bool = False, exact: bool = False) -> int:
    """Drop every statement ``stmt`` (exact or as a prefix, unless ``exact``) in the current context; a header
    takes its block with it. Returns how many statements went."""
    rc: RunningConfig = s.runcfg
    ctx, n = _ctx(s), 0
    for i, c, st in reversed(rc._parse()):
        if (c[: len(ctx)] != ctx if deep else c != ctx) or not (st == stmt or (not exact and st.startswith(stmt + " "))):
            continue
        ind = len(rc.lines[i]) - len(rc.lines[i].lstrip(" "))
        j = i + 1
        while j < len(rc.lines) and rc.lines[j].startswith(" " * (ind + 1)):
            j += 1
        del rc.lines[i:j]
        n += 1
    if n:  # no doubled separators where a block used to be
        keep = []
        for ln in rc.lines:
            if not (keep and ln.strip() == rc.comment and keep[-1].strip() == rc.comment):
                keep.append(ln)
        rc.lines = keep
    return n


def _negate(s: CliSession, stmt: str) -> str:
    if _del(s, stmt) == 0:
        if stmt in ("ip domain-lookup", "switchport") or s.runcfg.match("no " + stmt, s.stack):
            _put(s, "no " + stmt)
    elif stmt == "ip domain-lookup":
        _put(s, "no " + stmt)
    return ""


def _top_lines(rc: RunningConfig, head: str) -> list[int]:
    return [i for i, ln in enumerate(rc.lines) if ln == head]


def _block_end(rc: RunningConfig, i: int) -> int:
    """Index of the last line that belongs to the block opened at line ``i``."""
    ind = len(rc.lines[i]) - len(rc.lines[i].lstrip(" "))
    j = i
    while j + 1 < len(rc.lines) and rc.lines[j + 1].startswith(" " * (ind + 1)):
        j += 1
    return j


def _close_af(s: CliSession) -> None:
    """``exit-address-family`` for the open address-family block, once, at its end."""
    rc: RunningConfig = s.runcfg
    ind, head = s.stack[-1]
    ctx = _ctx(s)
    idx = [i for i, c, st in rc._parse() if st == head and c == ctx[:-1]]
    if not idx:
        return
    end = _block_end(rc, idx[-1])
    # the block ends where its children end; its own exit line sits at the header's indent
    if end + 1 < len(rc.lines) and rc.lines[end + 1].strip() == "exit-address-family":
        return
    rc.lines.insert(end + 1, " " * ind + "exit-address-family")


def _iface_block(rc: RunningConfig, name: str) -> list[str] | None:
    for i, ln in enumerate(rc.lines):
        if ln.lower() == f"interface {name}".lower():
            return rc.lines[i : _block_end(rc, i) + 1]
    return None


def _stmts(rc: RunningConfig, ctx: tuple[str, ...]) -> list[str]:
    return [st for _, c, st in rc._parse() if c == ctx]


def _target_version(rc: RunningConfig | None) -> str | None:
    m = re.match(r"\S+ target: .*?(\S+)$", rc.lines[0]) if rc and rc.lines else None
    return m[1] if m else None


# =============================== dispatch ========================================
@dataclass
class Cmd:
    w: list[str]
    neg: bool
    line: str
    offs: list[int]
    base: int
    shift: int
    pat: Pat


def _invalid(s: CliSession, offset: int) -> CliErr:
    return CliErr(" " * (len(prompt(s)) + offset) + "^\n% Invalid input detected at '^' marker.\n")


def _fail(s: CliSession, e: Err, line: str, offs: list[int], base: int, shift: int) -> CliErr:
    if e.kind == "ambiguous":
        return CliErr(f'% Ambiguous command: "{line}"\n')
    if e.kind == "incomplete":
        return CliErr("% Incomplete command.\n")
    return _invalid(s, base + offs[e.idx + shift])


def _pats_for(s: CliSession, priv: bool, listing: bool = False) -> list[Pat]:
    if s.mode in ("exec", "priv"):
        return [p for p in EXEC if priv or "user" in p.ctxs]
    k = _kind(s)
    # dispatch falls through to global commands from a sub-mode; `?`/Tab list only the sub-mode's own (R19-16)
    own = [p for p in CFG if p.ctxs & {k, "*"}]
    if listing and k != "g":
        return own
    # the sub-mode's own rows resolve first: `spanning-tree portfast` under an interface stays there (N-41)
    return own + [p for p in CFG if "g" in p.ctxs and not p.ctxs & {k, "*"}]


def _dispatch(s: CliSession, line: str, base: int, pats: list[Pat], cfg: bool) -> str:
    toks = [(m.group(), m.start()) for m in re.finditer(r"\S+", line)]
    if not toks:
        return ""
    words, offs = [t for t, _ in toks], [o for _, o in toks]
    shift = int(cfg and words[0].lower() == "no")
    if shift and len(words) == 1:
        raise CliErr("% Incomplete command.\n")
    try:
        pat, canon = _resolve(pats, words[shift:])
    except Err as e:
        if cfg and e.kind == "invalid" and (out := _shape_fallback(s, " ".join(words))) is not None:
            return out
        raise _fail(s, e, line, offs, base, shift) from None
    c = Cmd(canon, bool(shift), line, offs, base, shift, pat)
    try:
        for i, t in enumerate(pat.toks + (pat.toks[-1],) * max(0, len(canon) - len(pat.toks))):
            if t == "<if>" and i < len(canon):
                if (name := _canon_if(s, canon[i])) is None:
                    raise Bad(i)
                canon[i] = name
        return _run_handler(s, pat, c, cfg)
    except Bad as b:
        raise _invalid(s, base + offs[b.i + shift]) from None
    except Incomplete:
        raise CliErr("% Incomplete command.\n") from None


def _run_handler(s: CliSession, pat: Pat, c: Cmd, cfg: bool) -> str:
    jump = cfg and s.stack and not (pat.ctxs & {_kind(s), "*"})
    saved = (list(s.stack), s.mode, s.current_iface)
    if jump:
        s.stack.clear()
        s.dialect.sync(s)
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
    """A statement config-gen can emit that the grammar has no rule for."""
    rc = s.runcfg
    shape = rc.match(stmt, s.stack) if rc else None
    if shape is None:
        return None
    rc.feed(s.stack, stmt)
    s.dialect.sync(s)
    return ""


def _help(s: CliSession, text: str) -> str:
    priv = s.mode != "exec"
    pats = _pats_for(s, priv, listing=True)
    words = text.split()
    partial = "" if not text or text[-1].isspace() else words.pop()
    try:
        cands, _ = _walk(pats, words)
    except Err:
        raise _invalid(s, len(text.rstrip())) from None
    rows = set()
    for p in cands:
        t = _slot(p, len(words))
        if t is not None and (t[0] != "<" and t.startswith(partial.lower()) or (t[0] == "<" and not partial)):
            rows.add("LINE" if t.endswith("...>") else "WORD" if t[0] == "<" else t)
    if not partial and any(all(_optional(t) for t in p.toks[len(words):]) for p in cands):
        rows.add("<cr>")
    return "".join(f"  {r}\n" for r in sorted(rows))


def _range_run(s: CliSession, line: str) -> str:
    """``interface range``: the line runs on every member, as IOS does; a line that leaves the interface (exit, end,
    a global command) runs once and ends the range."""
    members, out = s.if_range, None
    for m in members:
        s.stack.clear()
        _put(s, f"interface {m}", header=True)
        s.current_iface = m if m in s.device.interfaces else None
        res = _dispatch(s, line, 0, _pats_for(s, True), cfg=True)
        out = res if out is None else out
        if not (s.stack and s.stack[-1][1] == f"interface {m}"):
            if s.if_range is members:  # a new `interface range` typed inside this one has set its own members
                s.if_range = None
            return out
        cfgsim.sync(s)
    s.stack.clear()
    _put(s, f"interface {members[0]}", header=True)  # the prompt stays on the range
    s.dialect.sync(s)
    s.current_iface = members[0]
    return out or ""


def run(s: CliSession, line: str) -> str:
    line = line.strip()
    if line in ("^Z", "\x1a"):
        line = "end" if s.mode.startswith("config") else ""
    if not line or line.startswith("!"):
        return ""
    try:
        if line.endswith("?"):
            return _help(s, line[:-1])
        if s.mode in ("exec", "priv"):
            return _exec(s, line, 0, s.mode == "priv")
        if getattr(s, "if_range", None) and s.stack and s.stack[-1][1] == f"interface {s.if_range[0]}":
            out = _range_run(s, line)
        else:
            out = _dispatch(s, line, 0, _pats_for(s, True), cfg=True)
        acl6.sync_cisco(s, "traffic-filter", nd_permit=True)
        return out
    except CliErr as e:
        return e.text


def _exec(s: CliSession, line: str, base: int, priv: bool) -> str:
    head, sep, tail = line.partition("|")
    out = _dispatch(s, head, base, _pats_for(s, priv) if s.mode in ("exec", "priv") else EXEC, cfg=False)
    return _pipe(s, out, tail, base + len(head) + 1) if sep else out


def _pipe(s: CliSession, out: str, tail: str, base: int) -> str:
    toks = [(m.group(), m.start()) for m in re.finditer(r"\S+", tail)]
    if not toks:
        raise _invalid(s, base)
    word, off = toks[0]
    hit = [k for k in ("include", "exclude", "begin", "section") if k.startswith(word.lower())]
    if len(hit) != 1:
        raise _invalid(s, base + off)
    rx = tail[off + len(word):].strip()
    if not rx:
        raise CliErr("% Incomplete command.\n")
    try:
        pat = re.compile(rx)
    except re.error:
        raise CliErr("% Invalid regular expression\n") from None
    lines = out.splitlines()
    kind = hit[0]
    if kind == "include":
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


# =============================== mode handlers ====================================
def h_enable(s, c):
    s.mode = "priv" if s.mode == "exec" else s.mode
    return ""


def h_disable(s, c):
    s.mode = "exec"
    return ""


def h_noop(s, c):
    return ""


def h_ghost(s, c):
    cmd = " ".join(w for w, t in zip(c.w, c.pat.toks) if t[0] != "<")
    return f"% {cmd} is not implemented in the NetGeo console\n"


def h_conf(s, c):
    s.mode, s.current_iface = "config", None
    s.stack.clear()
    return "Enter configuration commands, one per line.  End with CNTL/Z.\n"


def h_exit(s, c):
    if s.mode == "exec":
        return ""
    if s.mode == "priv":
        s.mode = "exec"
    elif s.stack:
        if s.stack[-1][1].startswith("address-family"):
            _close_af(s)
        s.stack.pop()
        s.dialect.sync(s)
    else:
        s.mode = "priv"
    return ""


def h_end(s, c):
    if s.stack and s.stack[-1][1].startswith("address-family"):
        _close_af(s)
    s.stack.clear()
    s.mode, s.current_iface = "priv", None
    return ""


def h_do(s, c):
    if len(c.w) < 2:
        raise Incomplete
    return _exec(s, c.line[c.offs[1]:], c.base + c.offs[1], True)


def h_exit_af(s, c):
    if not (s.stack and s.stack[-1][1].startswith("address-family")):
        raise Bad(0)
    return h_exit(s, c)


# =============================== config handlers ==================================
def h_blk(s, c):
    """Block openers the engine keeps in the config but does not simulate (OSPFv3, QoS class/policy maps)."""
    if c.neg:
        return _negate(s, " ".join(c.w))
    if len(c.w) < 2 or (c.w[0] in ("class-map", "policy-map") and len(c.w) < 2):
        raise Incomplete
    if c.w[0] == "class" and s.stack and s.stack[-1][1].split()[0] == "class":
        s.stack.pop()   # a new class replaces the one being edited, as on the device
    _put(s, " ".join(c.w), header=True)
    return ""


def h_cfg(s, c):
    stmt = " ".join(c.w)
    if c.neg:
        if re.fullmatch(r"neighbor \S+", stmt):   # removes the peer from every address family too
            _del(s, stmt, deep=True)
            return ""
        if re.fullmatch(r"passive-interface (?!default$)\S+", stmt) and any(
                ln.strip() == "passive-interface default" for ln in s.runcfg.lines):
            _del(s, stmt)
            _put(s, "no " + stmt)  # the exception to `passive-interface default`
            return ""
        return _negate(s, stmt)
    if stmt.startswith("passive-interface "):
        _del(s, "no " + stmt)
    if stmt in ("ip domain name", "ip domain-name", "vrf forwarding") or re.fullmatch(r"neighbor \S+", stmt):
        raise Incomplete
    if stmt == "ip domain-lookup":
        _del(s, "no ip domain-lookup")
        return ""
    if stmt == "switchport":  # back to the L2 default; `no switchport` (routed port, N16) is written via _negate
        _del(s, "no switchport")
        return ""
    _put(s, stmt)
    return ""


def h_hostname(s, c):
    if c.neg:
        return _negate(s, "hostname")
    if len(c.w) < 2:
        raise Incomplete
    _put(s, f"hostname {c.w[1]}")
    return ""


def h_desc(s, c):
    if c.neg:
        return _negate(s, "description")
    if len(c.w) < 2:
        raise Incomplete
    _put(s, " ".join(c.w))
    return ""


def _if_range(s: CliSession, text: str) -> list[str]:
    """``Gi1/0/5 - 8 , Gi1/0/11`` -> canonical member names (N-22)."""
    out = []
    for part in text.split(","):
        part = part.strip()
        m = re.fullmatch(r"(.*?)(\d+)\s*-\s*(\d+)", part)
        toks = [f"{m[1]}{n}" for n in range(int(m[2]), int(m[3]) + 1)] if m else [part]
        for t in toks:
            name = _canon_if(s, t.replace(" ", ""))
            if not t or name is None or name not in s.device.interfaces:
                raise Bad(2)
            out.append(name)
    return out


def h_interface(s, c):
    if len(c.w) < 2:
        raise Incomplete
    s.if_range = None
    if c.w[1].lower() == "range" and not c.neg:
        if len(c.w) < 3:
            raise Incomplete
        members = _if_range(s, " ".join(c.w[2:]))
        _put(s, f"interface {members[0]}", header=True)  # every following line is replayed on each member (run)
        s.dialect.sync(s)
        s.current_iface = members[0]
        s.if_range = members
        return ""
    tok = c.w[1] + (c.w[2] if len(c.w) > 2 else "")
    name = _canon_if(s, tok)
    if name is None:
        raise Bad(1)
    if c.neg:
        return _negate(s, f"interface {name}")
    s.current_iface = name if name in s.device.interfaces else None
    _put(s, f"interface {name}", header=True)
    s.dialect.sync(s)
    cfgsim.sync(s)  # an `interface VlanN` block creates the SVI now
    s.current_iface = name if name in s.device.interfaces else None
    return ""


def h_router(s, c):
    proto = c.w[1]
    rest = c.w[2:]
    if c.neg:
        return _negate(s, " ".join(c.w[:3]) if proto in ("ospf", "bgp") else " ".join(c.w))
    if proto == "ospf":
        if not rest:
            raise Incomplete
        if not (rest[0].isdigit() and 1 <= int(rest[0]) <= 65535):
            raise Bad(2)
    if proto == "bgp":
        if not rest:
            raise Incomplete
        if not re.fullmatch(r"\d+(\.\d+)?", rest[0]) or int(rest[0].split(".")[0]) > 4294967295:
            raise Bad(2)
        have = [ln.split()[2] for ln in s.runcfg.lines if ln.startswith("router bgp ")]
        if have and have[0] != rest[0]:
            return f"BGP is already running; AS is {have[0]}\n"
    _put(s, " ".join(c.w), header=True)
    s.dialect.sync(s)
    return ""


def h_vrf(s, c):
    if c.neg:
        return _negate(s, "vrf definition " + c.w[2] if len(c.w) > 2 else "vrf definition")
    if len(c.w) < 3:
        raise Incomplete
    _put(s, " ".join(c.w), header=True)
    s.dialect.sync(s)
    return ""


def h_vlan(s, c):
    if len(c.w) < 2:
        raise Incomplete
    if not (c.w[1].isdigit() and 1 <= int(c.w[1]) <= 4094):
        raise Bad(1)
    if c.neg:
        _negate(s, f"vlan {c.w[1]}")
        cfgsim.drop_vlan(s, int(c.w[1]))
        return ""
    _put(s, f"vlan {c.w[1]}", header=True)
    s.dialect.sync(s)
    return ""


def h_dhcppool(s, c):
    if len(c.w) < 4:
        raise Incomplete
    if c.neg:
        return _negate(s, f"ip dhcp pool {c.w[3]}")
    _put(s, f"ip dhcp pool {c.w[3]}", header=True)
    s.dialect.sync(s)
    return ""


def h_natsrc(s, c):
    """`ip nat inside source list ACL interface IF overload` names its outside port; other forms are kept as written."""
    w = list(c.w)
    if w[2:4] == ["inside", "source"] and "interface" in w[4:]:
        at = w.index("interface", 4) + 1
        if at >= len(w):
            raise Incomplete
        name = _canon_if(s, w[at])
        if name is None:
            raise Bad(at)
        w[at] = name
    if c.neg:
        return _negate(s, " ".join(w))
    _put(s, " ".join(w))
    return ""


def h_vname(s, c):
    if c.neg:
        return _negate(s, "name")
    if len(c.w) < 2:
        raise Incomplete
    if len(c.w[1]) > 32:
        raise Bad(1)
    _put(s, f"name {c.w[1]}")
    return ""


def h_line(s, c):
    if c.neg:
        return _negate(s, " ".join(c.w))
    if len(c.w) < 3:
        raise Incomplete
    if not all(x.isdigit() for x in c.w[2:]):
        raise Bad(next(i for i, x in enumerate(c.w) if i > 1 and not x.isdigit()))
    _put(s, " ".join(c.w), header=True)
    s.dialect.sync(s)
    return ""


def h_ipaddr(s, c):
    args = c.w[2:]
    iface = _sim_if(s)
    dev = s.device
    if c.neg:
        if not args:
            if iface:
                iface.ips = []
            for st in _stmts(s.runcfg, _ctx(s)):
                if st.startswith("ip address ") and st.endswith(" secondary"):
                    _del(s, st)
            _put(s, "no ip address")
        else:
            try:
                ip = IPv4Interface(f"{args[0]}/{args[1]}")
            except (ValueError, IndexError):
                raise Bad(2) from None
            if iface:
                iface.ips = [i for i in iface.ips if i != ip]
            _del(s, " ".join(["ip address", *args]))
            kept = _stmts(s.runcfg, _ctx(s))
            if not any(re.fullmatch(r"ip address \S+ \S+", st) or st == "no ip address" for st in kept):
                _put(s, "no ip address")
        if isinstance(dev, Router):
            dev.sync_connected_routes()
        return ""
    if not args:
        raise Incomplete
    if args[0].lower() in ("dhcp", "negotiated"):
        _put(s, "ip address " + args[0].lower())
        return ""
    if _ipv4(args[0]) is None:
        raise Bad(2)
    if len(args) < 2:
        raise Incomplete
    if not _mask_ok(args[1]):
        raise Bad(3)
    second = len(args) > 2 and args[2].lower() == "secondary"
    if len(args) > 2 and not second:
        raise Bad(4)
    ip = IPv4Interface(f"{args[0]}/{args[1]}")
    if isinstance(iface, SubInterface) and iface.vlan is None:
        return ("\n% Configuring IP routing on a LAN subinterface is only allowed if that\nsubinterface is already configured as part of an IEEE 802.10,\n"
                "IEEE 802.1Q, or ISL vLAN.\n\n")
    if iface:
        if second:
            if ip not in iface.ips:
                iface.ips = [*iface.ips, ip]
        else:
            iface.ips = [ip, *iface.ips[1:]]
        if isinstance(dev, Router):
            dev.sync_connected_routes()
    _put(s, f"ip address {args[0]} {args[1]}" + (" secondary" if second else ""))
    return ""


def h_ipv6addr(s, c):
    args = c.w[2:]
    iface = _sim_if(s)
    if not args:
        if c.neg:
            _del(s, "ipv6 address")
            return ""
        raise Incomplete
    try:
        ip6 = parse_ip_interface6(args[0])
    except ValueError:
        raise Bad(2) from None
    sim = iface is not None and not (len(args) > 1 and args[1].lower() in ("link-local", "eui-64"))
    if c.neg:
        if sim:
            iface.ips6 = [i for i in iface.ips6 if i != ip6]
        _del(s, " ".join(["ipv6 address", *args]))
    else:
        if sim and ip6 not in iface.ips6:
            iface.ips6 = [*iface.ips6, ip6]
        _put(s, " ".join(["ipv6 address", *args]))
    if isinstance(s.device, Router):
        s.device.sync_connected_routes()
    return ""


def h_shut(s, c):
    iface = _sim_if(s)
    if iface:
        iface.enabled = c.neg
    _put(s, "no shutdown" if c.neg else "shutdown")
    return ""


def h_mtu(s, c):
    if c.neg:
        return _negate(s, "mtu")
    if len(c.w) < 2:
        raise Incomplete
    if not (c.w[1].isdigit() and 64 <= int(c.w[1]) <= 9216):
        raise Bad(1)
    _put(s, f"mtu {c.w[1]}")
    return ""


def h_swmode(s, c):
    iface = _sim_if(s)
    if c.neg:
        if iface:
            iface.vlan_mode = "access"
        return _negate(s, "switchport mode")
    if len(c.w) < 3:
        raise Incomplete
    if iface:
        iface.vlan_mode = c.w[2]
    _put(s, f"switchport mode {c.w[2]}")
    return ""


def _vid(c, i: int) -> int:
    if len(c.w) <= i:
        raise Incomplete
    if not (c.w[i].isdigit() and 1 <= int(c.w[i]) <= 4094):
        raise Bad(i)
    return int(c.w[i])


def h_swaccess(s, c):
    iface = _sim_if(s)
    if c.neg:
        if iface:
            iface.access_vlan = 1
        return _negate(s, "switchport access vlan")
    v = _vid(c, 3)
    if iface:
        iface.access_vlan = v
    _put(s, f"switchport access vlan {v}")
    return ""


def h_swnative(s, c):
    iface = _sim_if(s)
    if c.neg:
        if iface:
            iface.native_vlan = 1
        return _negate(s, "switchport trunk native vlan")
    v = _vid(c, 4)
    if iface:
        iface.native_vlan = v
    _put(s, f"switchport trunk native vlan {v}")
    return ""


_ALL_VLANS = set(range(1, 4095))


def h_swtrunk(s, c):
    iface = _sim_if(s)
    args = c.w[4:]
    if c.neg or args[:1] == ["all"]:
        if iface:
            iface.trunk_vlans = None
        _del(s, "switchport trunk allowed vlan")
        return ""
    if not args:
        raise Incomplete
    if iface:
        cur = iface.trunk_vlans
    else:
        old = [st for st in _stmts(s.runcfg, _ctx(s)) if st.startswith("switchport trunk allowed vlan ")]
        cur = None if not old else (set() if old[0].endswith(" none") else _vlist(old[0].rsplit(" ", 1)[1]))
    op = args[0].lower()
    try:
        if op == "none":
            new: set[int] | None = set()
        elif op in ("add", "remove", "except"):
            if len(args) < 2:
                raise Incomplete
            vs = _vlist(args[1])
            base = _ALL_VLANS if cur is None else cur
            new = (base | vs) if op == "add" else (base - vs) if op == "remove" else (_ALL_VLANS - vs)
            if op == "add" and cur is None:
                new = None
        else:
            new = _vlist(args[0])
    except ValueError:
        raise Bad(5 if op in ("add", "remove", "except") else 4) from None
    if iface:
        iface.trunk_vlans = new
    if new is None:
        _del(s, "switchport trunk allowed vlan")
    else:
        _put(s, "switchport trunk allowed vlan " + (_fmt_vlans(new) or "none"))
    return ""


def h_rid(s, c):
    pre = c.w[0] if c.w[0] == "bgp" else ""
    stem = (pre + " router-id").strip()
    if c.neg:
        return _negate(s, stem)
    i = 2 if pre else 1
    if len(c.w) <= i:
        raise Incomplete
    if _ipv4(c.w[i]) is None:
        raise Bad(i)
    _put(s, f"{stem} {c.w[i]}")
    return ""


def h_ospfnet(s, c):
    a, w, area = c.w[1], c.w[2], c.w[4]
    if _ipv4(a) is None:
        raise Bad(1)
    if not _wild_ok(w):
        raise Bad(2)
    if not (area.isdigit() or _ipv4(area)):
        raise Bad(4)
    stmt = f"network {a} {w} area {area}"
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_bgpnbr(s, c):
    peer = c.w[1]
    try:
        ip_address(peer)
    except ValueError:
        raise Bad(1) from None
    if c.neg:
        return _negate(s, f"neighbor {peer}") if len(c.w) < 4 else _negate(s, f"neighbor {peer} remote-as {c.w[3]}")
    if len(c.w) < 4:
        raise Incomplete
    if not (c.w[3].isdigit() and 1 <= int(c.w[3]) <= 4294967295):
        raise Bad(3)
    _put(s, f"neighbor {peer} remote-as {c.w[3]}")
    return ""


def h_bgpnet(s, c):
    a = c.w[1]
    if _ipv4(a) is None:
        raise Bad(1)
    if len(c.w) > 2 and not _mask_ok(c.w[3] if len(c.w) > 3 else ""):
        raise Bad(3)
    stmt = " ".join(c.w)
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_af(s, c):
    if c.neg:
        return _negate(s, " ".join(c.w))
    if s.stack and s.stack[-1][1].startswith("address-family"):   # a sibling block replaces the open one
        _close_af(s)
        s.stack.pop()
    _put(s, " ".join(c.w), header=True)
    s.dialect.sync(s)
    return ""


_RD = re.compile(r"(\d+|\d+\.\d+\.\d+\.\d+):\d+")


def h_rd(s, c):
    if c.neg:
        return _negate(s, "rd")
    if len(c.w) < 2:
        raise Incomplete
    if not _RD.fullmatch(c.w[1]):
        raise Bad(1)
    _put(s, f"rd {c.w[1]}")
    return ""


def h_rt(s, c):
    if len(c.w) < 3:
        raise Incomplete
    if not _RD.fullmatch(c.w[2]):
        raise Bad(2)
    for d in ("import", "export") if c.w[1] == "both" else (c.w[1],):
        stmt = f"route-target {d} {c.w[2]}"
        _negate(s, stmt) if c.neg else _put(s, stmt)
    return ""


_PROTOS = _words(
    "ip tcp udp icmp ospf eigrp gre esp ahp pim igmp ipinip sctp nos pcp ahp ipv6 icmpv6"
)


def h_aceno(s, c):
    """``no 10`` in a list removes entry 10; the number alone is no command."""
    if not c.neg:
        raise Incomplete
    rc, head = s.runcfg, s.stack[-1][1]
    at = rc.lines.index(head) if head in rc.lines else len(rc.lines)
    for i in range(at + 1, len(rc.lines)):
        if not rc.lines[i].startswith(" "):
            break
        if rc.lines[i].split()[0] == c.w[0]:
            del rc.lines[i]
            s.dialect.sync(s)
            break
    return ""


def h_ace(s, c):
    if c.w[0] == "sequence":   # IOS-XE IPv6 ACE form ``sequence 10 permit ...`` == ``10 permit ...``
        c.w = c.w[1:]
    w = c.w[1:] if c.w[0].isdigit() else c.w[:]
    off = 1 if c.w[0].isdigit() else 0
    if not c.w[0].isdigit() and c.w[0] not in ("permit", "deny", "remark"):
        raise Bad(0)
    if c.w[0].isdigit() and not 1 <= int(c.w[0]) <= 2147483647:
        raise Bad(0)
    verb = w[0]
    if len(w) < 2:
        raise Incomplete
    if verb != "remark":
        first = w[1].lower()
        if _kind(s) == "acl-std":
            if first not in ("any", "host") and _ipv4(first) is None:
                raise Bad(off + 1)
        elif first not in _PROTOS and not first.isdigit():
            raise Bad(off + 1)
    stmt = " ".join(c.w)
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_acl(s, c):
    if len(c.w) < (3 if c.w[0] == "ipv6" else 4):
        raise Incomplete
    if c.neg:
        return _negate(s, " ".join(c.w))
    _put(s, " ".join(c.w), header=True)
    s.dialect.sync(s)
    return ""


def h_numacl(s, c):
    if len(c.w) < (2 if c.neg else 3):
        raise Incomplete
    n = c.w[1]
    if not (n.isdigit() and (1 <= int(n) <= 199 or 1300 <= int(n) <= 2699)):
        raise Bad(1)
    if len(c.w) == 2:
        return _negate(s, f"access-list {n}")
    verb = next((v for v in ("permit", "deny", "remark") if v.startswith(c.w[2].lower())), None)
    if verb is None:
        raise Bad(2)
    stmt = " ".join([c.w[0], n, verb, *c.w[3:]])
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_rmap(s, c):
    if len(c.w) < 2:
        raise Incomplete
    name = c.w[1]
    action = c.w[2] if len(c.w) > 2 else "permit"
    seq = c.w[3] if len(c.w) > 3 else "10"
    if not (seq.isdigit() and 1 <= int(seq) <= 65535):
        raise Bad(3)
    stmt = f"route-map {name} {action} {seq}"
    if c.neg:
        return _negate(s, f"route-map {name}" if len(c.w) == 2 else stmt)
    _put(s, stmt, header=True)
    s.dialect.sync(s)
    return ""


# ----- static routes ------------------------------------------------------------
def _vrf_known(s: CliSession, name: str) -> bool:
    return name in getattr(s.device, "vrfs", {}) or f"vrf definition {name}" in s.runcfg.lines


def h_iproute(s, c):
    dev = s.device
    vrf = c.w[3] if c.w[2:3] == ["vrf"] else None
    i = 4 if vrf else 2
    args = c.w[i:]
    if len(args) < (2 if c.neg else 3):
        raise Incomplete
    if _ipv4(args[0]) is None:
        raise Bad(i)
    if not _mask_ok(args[1]):
        raise Bad(i + 1)
    try:
        net = IPv4Network(f"{args[0]}/{args[1]}")
    except ValueError:
        return "% Inconsistent address and mask\n"
    opts: list[str] = []   # trailing [tag N] [name WORD] [permanent] [track N] (RC24 N-28)
    for k in range(2, len(args)):
        if args[k] in ("name", "tag", "permanent", "track"):
            args, opts = args[:k], args[k:]
            break
    if opts and opts[-1] in ("name", "tag", "track"):
        raise Incomplete
    nh = ifname = None
    if len(args) > 2:
        nh = _ipv4(args[2])
        if nh is None and args[2].lower() == "null0":
            ifname = "Null0"
        elif nh is None and (ifname := _canon_if(s, args[2])) is None:
            raise Bad(i + 2)
    if len(args) > 3 and not (args[3].isdigit() and 1 <= int(args[3]) <= 255):
        raise Bad(i + 3)
    if vrf and not _vrf_known(s, vrf):
        return f"% IP routing table VRF {vrf} does not exist. Create first\n"
    table = dev.vrfs.get(vrf) if vrf and isinstance(dev, Router) else dev if isinstance(dev, Router) else None
    if table is not None and ifname != "Null0":   # shortcut: a Null0 discard route is kept in the config only
        same = [r for r in table.routes if r.source == "static" and r.prefix == net]
        if c.neg:
            gone = [r for r in same if (nh is None and ifname is None) or (nh and r.next_hop == nh)
                    or (ifname and r.iface_name == ifname)]
            table.routes = [r for r in table.routes if r not in gone]
        elif not any(r.next_hop == nh and r.iface_name == ifname for r in same):
            r = Route(net, nh, ifname, "static")   # ponytail: AD operand kept in the text, not honoured by the sim
            if vrf:
                table.install(r)
            else:
                table.routes.append(r)
    stmt = " ".join(["ip route", *([f"vrf {vrf}"] if vrf else []), args[0], args[1],
                     *([ifname or args[2]] if len(args) > 2 else []), *args[3:], *opts])
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_ipv6route(s, c):
    dev = s.device
    args = c.w[2:]
    if len(args) < (1 if c.neg else 2):
        raise Incomplete
    try:
        net6 = IPv6Network(args[0])
    except ValueError:
        raise Bad(2) from None
    nh6 = None
    if len(args) > 1:
        try:
            nh6 = IPv6Address(args[1])
        except ValueError:
            raise Bad(3) from None
    if isinstance(dev, Router):
        if c.neg:
            dev.routes6 = [r for r in dev.routes6 if not (r.source == "static" and r.prefix == net6)]
        elif not any(r.source == "static" and r.prefix == net6 and r.next_hop == nh6 for r in dev.routes6):
            dev.add_static_route6(net6, nh6, iface_name=args[2] if len(args) > 2 else None)
    stmt = " ".join(["ipv6 route", *args])
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


# =============================== show / exec handlers =============================
_LEGEND = (
    "Codes: L - local, C - connected, S - static, R - RIP, M - mobile, B - BGP\n"
    "       D - EIGRP, EX - EIGRP external, O - OSPF, IA - OSPF inter area \n"
    "       N1 - OSPF NSSA external type 1, N2 - OSPF NSSA external type 2\n"
    "       E1 - OSPF external type 1, E2 - OSPF external type 2, m - OMP\n"
    "       n - NAT, Ni - NAT inside, No - NAT outside, Nd - NAT DIA\n"
    "       i - IS-IS, su - IS-IS summary, L1 - IS-IS level-1, L2 - IS-IS level-2\n"
    "       ia - IS-IS inter area, * - candidate default, U - per-user static route\n"
    "       H - NHRP, G - NHRP registered, g - NHRP registration summary\n"
    "       o - ODR, P - periodic downloaded static route, l - LISP\n"
    "       a - application route\n"
    "       + - replicated route, % - next hop override, p - overrides from PfR\n"
)
_CODE = {"connected": "C", "static": "S", "ospf": "O", "isis": "i L2", "ebgp": "B", "ibgp": "B", "rip": "R",
         "vpnv4": "B"}


def h_version(s, c):
    v = _target_version(s.runcfg)
    d = s.device
    up = int(s.net.now)
    parts = [f"{n} {u}{'' if n == 1 else 's'}" for n, u in
             ((up // 86400, "day"), (up % 86400 // 3600, "hour"), (up % 3600 // 60, "minute")) if n]
    return (
        f"Cisco IOS XE Software, Version {v or 'unknown'}\n"
        "NetGeo emulated console: no Cisco image runs on this device.\n"
        f"{hostname(s)} uptime is {', '.join(parts) or '0 minutes'} (simulated clock)\n"
        'System image file is "emulated"\n'
        f"{len(d.interfaces)} interface(s) in the simulation\n"
        "Configuration register is 0x2102\n"
    )


def h_run(s, c):
    return s.runcfg.text()


def h_run_if(s, c):
    blk = _iface_block(s.runcfg, c.w[3])
    if blk is None:
        raise Bad(3)
    body = "\n".join(["!", *blk, "end"])
    return f"Building configuration...\n\nCurrent configuration : {len(body)} bytes\n{body}\n"


def h_startup(s, c):
    return getattr(s.device, "startup_config", None) or "startup-config is not present\n"


def h_write(s, c):
    s.device.startup_config = s.runcfg.text()
    dest = "Destination filename [startup-config]?\n" if c.w[0] == "copy" else ""
    return f"{dest}Building configuration...\n[OK]\n"


def _view(s: CliSession) -> list[dict]:
    """Interfaces for brief views: the sim's, then ones only the running config declares."""
    rows = []
    ifs = s.device.interfaces
    for i in ifs.values():
        # an unused combo-port ``-sfp`` twin is the same IOS interface as its copper base (R19-13)
        if i.name.endswith("-sfp") and i.name[:-4] in ifs and i.attachment is None:
            continue
        loop = i.name.lower().startswith("loopback")
        up = i.enabled if loop else i.is_up
        rows.append({"name": i.name, "ip": str(i.ips[0].ip) if i.ips else None,
                     "status": "up" if up else ("administratively down" if not i.enabled else "down"),
                     "proto": "up" if up else "down"})
    seen = {r["name"].lower() for r in rows}
    rc = s.runcfg
    for ln in rc.lines if rc else ():
        if ln.startswith("interface ") and ln.split(None, 1)[1].lower() not in seen:
            name = ln.split(None, 1)[1]
            blk = _iface_block(rc, name) or []
            ip = next((b.split()[2] for b in blk if re.fullmatch(r" ip address \S+ \S+", b)), None)
            off = any(b.strip() == "shutdown" for b in blk)
            loop = name.lower().startswith("loopback")
            rows.append({"name": name, "ip": ip,
                         "status": "administratively down" if off else ("up" if loop else "down"),
                         "proto": "up" if loop and not off else "down"})
    return rows


def h_ipbrief(s, c):
    out = ["Interface              IP-Address      OK? Method Status                Protocol"]
    for r in _view(s):
        out.append(f"{r['name']:<22} {r['ip'] or 'unassigned':<15} YES {'manual' if r['ip'] else 'unset':<6} "
                   f"{r['status']:<21} {r['proto']}")
    return "\n".join(out) + "\n"


def h_interfaces(s, c):
    want = c.w[2] if len(c.w) > 2 else None
    ifs = [i for i in s.device.interfaces.values() if want is None or i.name == want]
    if want and not ifs:
        raise Bad(2)
    out = []
    for i in ifs:
        k = i.counters
        loop = i.name.lower().startswith("loopback")
        up = i.enabled if loop else i.is_up
        state = "up" if up else ("administratively down" if not i.enabled else "down")
        blk = _iface_block(s.runcfg, i.name) or []
        desc = next((b.strip().split(None, 1)[1] for b in blk if b.startswith(" description ")), None)
        out += [
            f"{i.name} is {state}, line protocol is {'up' if up else 'down'} ",
            f"  Hardware is NetGeo Ethernet, address is {_mac(i.mac)} (bia {_mac(i.mac)})",
            *([f"  Description: {desc}"] if desc else []),
            *([f"  Internet address is {i.ips[0]}"] if i.ips else []),
            f"  MTU {i.cable.mtu if i.cable else 1500} bytes",
            *([f"  Encapsulation 802.1Q Virtual LAN, Vlan ID  {i.vlan}."] if isinstance(i, SubInterface) and i.vlan else []),
            f"     {k.rx_frames} packets input, {k.rx_bytes} bytes",
            f"     {k.tx_frames} packets output, {k.tx_bytes} bytes",
            (f"     {k.drops_queue} output drops (queue), {k.drops_loss} lost on the link, "
             f"{k.drops_mtu} over MTU, {k.drops_down} while down"),
        ]
    return "\n".join(out) + "\n" if out else ""


def h_route(s, c):
    dev = s.device
    if not isinstance(dev, Router) or _l3_off(s):
        return _no_l3(s) if isinstance(dev, Switch) else "% This device does not route\n"
    only = c.w[3] if c.pat.h == "route" and len(c.w) == 4 else None  # show ip route ospf|connected|static
    vrf = c.w[4] if c.pat.h == "route" and len(c.w) > 4 else None
    if vrf:
        if not _vrf_known(s, vrf):
            return f"% IP routing table VRF {vrf} does not exist\n"
        rows = [dict(r) for r in dev.vrf_route_rows(vrf)]
        head = f"Routing Table: VRF {vrf}\n"
    else:
        rows = [dict(r) for r in dev.route_table_rows() if r["active"]]
        head = ""
        for i in dev.interfaces.values():
            rows += [{"prefix": f"{ip.ip}/32", "next_hop": None, "iface": i.name, "source": "local", "ad": 0,
                      "metric": 0} for ip in i.ips if i.l3_up]
    if c.pat.h == "route_q":
        try:
            query = c.w[3:]
            if len(query) == 2:
                wanted = IPv4Network(f"{query[0]}/{query[1]}", strict=False)
                rows = [r for r in rows if IPv4Network(r["prefix"]).overlaps(wanted)
                        and IPv4Network(r["prefix"]).prefixlen == wanted.prefixlen]
            else:
                wanted_ip = IPv4Address(query[0])
                matched = [r for r in rows if wanted_ip in IPv4Network(r["prefix"])]
                longest = max((IPv4Network(r["prefix"]).prefixlen for r in matched), default=None)
                rows = [r for r in matched if IPv4Network(r["prefix"]).prefixlen == longest]
        except ValueError:
            raise Bad(3) from None
    ents, gw = [], None
    for r in rows:
        if only and r["source"] not in {"bgp": ("ebgp", "ibgp"), "connected": ("connected", "local")}.get(only, (only,)):
            continue
        net = IPv4Network(r["prefix"])
        code = "L" if r["source"] == "local" else _CODE.get(r["source"], "?")
        if code == "S" and net.prefixlen == 0:
            code = "S*"
            gw = r["next_hop"] or gw
        elif code == "O" and net.prefixlen == 0:  # an OSPF default is an external (Type-5) one here
            code, gw = "O*E2", r["next_hop"] or gw
        ents.append((code, net, r))
    ents.sort(key=lambda e: (int(e[1].network_address), e[1].prefixlen))
    out = [head + _LEGEND, f"Gateway of last resort is {gw} to network 0.0.0.0" if gw else
           "Gateway of last resort is not set", ""]

    def line(code: str, net: IPv4Network, r: dict) -> str:
        pre = f"{code:<9}{net}"
        if r["source"] in ("connected", "local") or (r["next_hop"] is None and r["iface"]):
            return f"{pre} is directly connected, {r['iface']}"
        via = f" via {r['next_hop']}" if r["next_hop"] else ""
        iface = f", {r['iface']}" if r["iface"] and r["source"] != "static" else ""
        return f"{pre} [{r['ad']}/{r['metric']}]{via}{iface}"

    groups: dict[IPv4Network, list] = {}
    for e in ents:
        if e[1].prefixlen == 0:
            out.append(line(*e))
            continue
        groups.setdefault(_major(e[1]), []).append(e)
    for major, es in groups.items():
        masks = {e[1].prefixlen for e in es}
        n = len(es)
        if len(masks) == 1:
            out.append(f"      {major.network_address}/{masks.pop()} is subnetted, {n} subnets")
        else:
            out.append(f"      {major} is variably subnetted, {n} subnets, {len(masks)} masks")
        out += [line(*e) for e in es]
    return "\n".join(out) + "\n"


def _route_detail(s, rows: list[dict], wanted: IPv4Network) -> str:
    """IOS ``show ip route <prefix>`` single-entry detail, not the full legend."""
    matches = [
        row for row in rows
        if IPv4Network(row["prefix"]) == wanted
    ]
    if not matches:
        return f"% {wanted} not in table\n"
    bgp = s._proc("bgp")
    bgp_name = f"bgp {bgp.asn}" if bgp is not None else "bgp"
    names = {
        "connected": "connected",
        "local": "local",
        "static": "static",
        "ospf": f"ospf {getattr(s._proc('ospf'), 'pid', '1')}",
        "ebgp": bgp_name,
        "ibgp": bgp_name,
        "isis": "isis",
        "rip": "rip",
    }
    out = [f"Routing entry for {wanted}"]
    for row in matches:
        name = names.get(row["source"], row["source"])
        suffix = " (connected, via interface)" if row["source"] in ("connected", "local") else ""
        out.append(
            f'  Known via "{name}", distance {row["ad"]}, metric {row["metric"]}{suffix}'
        )
        out.append("  Routing Descriptor Blocks:")
        if row["source"] in ("connected", "local") or (
            row["next_hop"] is None and row["iface"]
        ):
            out.append(f"  * directly connected, via {row['iface']}")
        else:
            via = row["next_hop"] or row["iface"] or ""
            out.append(f"  * {via}")
        out.append("      Route metric is "
                   f"{row['metric']}, traffic share count is 1")
    return "\n".join(out) + "\n"


def h_route_q(s, c):
    dev = s.device
    if not isinstance(dev, Router) or _l3_off(s):
        return _no_l3(s) if isinstance(dev, Switch) else "% This device does not route\n"
    rows = [dict(r) for r in dev.route_table_rows() if r["active"]]
    for iface in dev.interfaces.values():
        rows += [
            {
                "prefix": f"{address.ip}/32",
                "next_hop": None,
                "iface": iface.name,
                "source": "local",
                "ad": 0,
                "metric": 0,
            }
            for address in iface.ips if iface.l3_up
        ]
    query = c.w[3:]
    try:
        if len(query) == 2:
            wanted = IPv4Network(f"{query[0]}/{query[1]}", strict=False)
        elif len(query) == 1 and "/" in query[0]:
            wanted = IPv4Network(query[0], strict=False)
        else:
            address = IPv4Address(query[0])
            matched = [
                row for row in rows
                if address in IPv4Network(row["prefix"])
            ]
            longest = max(
                (IPv4Network(row["prefix"]).prefixlen for row in matched),
                default=None,
            )
            row = next(
                (
                    row for row in matched
                    if IPv4Network(row["prefix"]).prefixlen == longest
                ),
                None,
            )
            if row is None:
                return f"% {address} not in table\n"
            wanted = IPv4Network(row["prefix"])
    except (IndexError, ValueError):
        raise Bad(3) from None
    return _route_detail(s, rows, wanted)


def _major(net: IPv4Network) -> IPv4Network:
    """The classful network IOS groups a route under."""
    first = int(net.network_address) >> 24
    plen = 8 if first < 128 else 16 if first < 192 else 24
    return IPv4Network((int(net.network_address) >> (32 - plen) << (32 - plen), plen))


def h_ospf_nbr(s, c):
    proc = s._proc("ospf")
    if proc is None:
        return ""
    out = ["Neighbor ID     Pri   State           Dead Time   Address         Interface"]
    for n in proc.neighbor_rows():
        out.append(f"{n['router_id']:<15} {n['priority']:>3}   {_vs.ospf_state(n, '  '):<15} {_vs.ospf_dead(s, proc, n):<11} "
                   f"{n['ip']:<15} {n['iface']}")
    return "\n".join(out) + "\n"


def h_ospf_sum(s, c):
    proc = s._proc("ospf")
    return cfgsim.ospf_summary(proc, True) if proc else ""


def h_ospf_if(s, c):
    proc = s._proc("ospf")
    return cfgsim.ospf_interfaces(proc, True) if proc else ""


def h_ospf_if_all(s, c):
    proc = s._proc("ospf")
    one = c.w[4] if len(c.w) > 4 else None
    out = cfgsim.ospf_interfaces(proc, False, one) if proc else ""
    return out if out or one is None else f"%OSPF: OSPF not enabled on {one}\n"


def h_etherchannel(s, c):
    return cfgsim.ios_etherchannel(s.device, s.net.now)


def h_lacp_nbr(s, c):
    return cfgsim.ios_lacp_neighbor(s.device, s.net.now, s.net)


def h_ip_protocols(s, c):
    proc = s._proc("ospf")
    if proc is None:
        return "*** IP Routing is NSF aware ***\n"
    nets = [f"    {i.ips[0].network} area {proc.iface_area(i.name)}" for i in proc._enabled_ifaces() if i.ips]
    return "\n".join([f'Routing Protocol is "ospf {getattr(proc, "pid", "1")}"', f"  Router ID {proc.router_id}", "  Routing for Networks:", *nets,
                      "  Routing Information Sources:", "    Gateway         Distance      Last Update",
                      *[f"    {n['router_id']:<15} 110" for n in proc.neighbor_rows()]]) + "\n"


_BGP_STATE = {"open-sent": "OpenSent", "open-confirm": "OpenConfirm"}


def h_bgp_sum(s, c):
    proc = s._proc("bgp")
    rc = s.runcfg
    cfg_as = next((ln.split()[2] for ln in rc.lines if ln.startswith("router bgp ")), None)
    if proc is None and cfg_as is None:
        return "% BGP not active\n"
    if proc is not None:
        rid, asn = proc.router_id, proc.asn
        peers = [(p["neighbor"], p["remote_as"], p["state"], p["prefixes_received"], p["msgs_in"], p["msgs_out"],
                  uptime_text(p["up_since"], s.display_now)) for p in proc.summary_rows()]
    else:
        blk = rc.lines[_top_lines(rc, f"router bgp {cfg_as}")[0]:]
        rid = next((ln.split()[2] for ln in blk if ln.startswith(" bgp router-id ")), s.device.name)
        asn = cfg_as
        peers = [(m[1], m[2], "Idle", 0, 0, 0, "never") for ln in blk
                 if (m := re.fullmatch(r" neighbor (\S+) remote-as (\d+)", ln))]
    up = sum(1 for p in peers if str(p[2]).lower() == "established")
    out = [f"BGP router identifier {rid}, local AS number {asn}",
           f"BGP table version is 1, IPv4 Unicast config peers {len(peers)}, capable peers {up}", "",
           "Neighbor        V           AS MsgRcvd MsgSent   TblVer  InQ OutQ Up/Down  State/PfxRcd"]
    for nb, ras, st, pfx, rcvd, sent, upt in peers:
        est = str(st).lower() == "established"
        out.append(f"{nb:<15} 4 {ras:>11} {rcvd:>7} {sent:>7} {0:>8} {0:>4} {0:>4} {upt:<8}  "
                   f"{pfx if est else _BGP_STATE.get(str(st), str(st).capitalize())}")
    return "\n".join(out) + "\n"


def h_showvlan(s, c):
    rc, dev = s.runcfg, s.device
    names: dict[int, str | None] = {1: "default"}
    for _, ctx, st in rc._parse():
        if not ctx and (m := re.fullmatch(r"vlan (\d+)", st)):
            names.setdefault(int(m[1]), None)
        elif len(ctx) == 1 and st.startswith("name ") and (m := re.fullmatch(r"vlan (\d+)", ctx[0])):
            names[int(m[1])] = st.split(None, 1)[1]
    ports: dict[int, list[str]] = {}
    if isinstance(dev, Switch):
        for i in dev.interfaces.values():
            if i.vlan_mode == "access" and not i.name.lower().startswith("vlan") and not (isinstance(dev, Router) and i.ips):
                ports.setdefault(i.access_vlan, []).append(_short(i.name))
    for v in ports:
        names.setdefault(v, None)
    out = ["VLAN Name                             Status    Ports",
           "---- -------------------------------- --------- -------------------------------"]
    for v in sorted(names):
        nm = names[v] or f"VLAN{v:04d}"
        first, *more = _wrap(", ".join(ports.get(v, [])), 31)
        out.append(f"{v:<4} {nm:<32} {'active':<9} {first}".rstrip())
        out += [f"{'':<48}{m}" for m in more]
    for v, nm in ((1002, "fddi-default"), (1003, "token-ring-default"), (1004, "fddinet-default"),
                  (1005, "trnet-default")):
        out.append(f"{v:<4} {nm:<32} {'act/unsup':<9} ")
    return "\n".join(out) + "\n"


def _wrap(text: str, width: int) -> list[str]:
    lines, cur = [], ""
    for part in text.split(", ") if text else []:
        if cur and len(cur) + len(part) + 2 > width:
            lines.append(cur + ",")
            cur = part
        else:
            cur = f"{cur}, {part}" if cur else part
    return [*lines, cur]


def h_arp(s, c):
    dev = s.device
    out = ["Protocol  Address          Age (min)  Hardware Addr   Type   Interface"]
    if hasattr(dev, "arp_table"):
        for i in dev.interfaces.values():
            for ip in i.ips:
                out.append(f"{'Internet':<10}{ip.ip!s:<17}{'-':>9}  {_mac(i.mac):<16}ARPA   {i.name}")
        for ip, (mac, ifname) in sorted(dev.arp_table.items()):
            out.append(f"{'Internet':<10}{ip!s:<17}{0:>9}  {_mac(mac):<16}ARPA   {ifname}")
    return "\n".join(out) + "\n"


def h_cdp(s, c):
    out = ["Capability Codes: R - Router, T - Trans Bridge, B - Source Route Bridge",
           "                  S - Switch, H - Host, I - IGMP, r - Repeater, P - Phone, ",
           "                  D - Remote, C - CVTA, M - Two-port Mac Relay ", "",
           "Device ID        Local Intrfce     Holdtme    Capability  Platform  Port ID"]
    for i in s.device.interfaces.values():
        p = i.peer()
        if p is None or getattr(p.device, "nos", "") not in ("ios", "iosxr", "nxos"):
            continue
        cap = "S" if isinstance(p.device, Switch) else "R"
        out.append(f"{p.device.name:<17}{_short(i.name, ' '):<18}{180:<11}{cap:<12}{'NetGeo':<10}"
                   f"{_short(p.name, ' ')}")
    return "\n".join(out) + "\n"


def h_showipif(s, c):
    """``show ip interface [IF]``: state, address, MTU and the applied ACLs (N-20); other IOS lines not simulated."""
    want = c.w[3:]
    name = _canon_if(s, "".join(want)) if want else None
    if want and (name is None or name not in s.device.interfaces):
        raise Bad(3)
    out = []
    for i in [s.device.interfaces[name]] if name else s.device.interfaces.values():
        up = i.is_up or (i.virtual and i.enabled)
        state = "up" if up else "administratively down" if not i.enabled else "down"
        acl_in, acl_out = acl4.bound(s.device, i.name)
        out += [f"{i.name} is {state}, line protocol is {'up' if up else 'down'}",
                f"  Internet address is {i.ips[0]}" if i.ips else "  Internet protocol processing disabled"]
        if i.ips:
            out += [f"  MTU is {i.cable.mtu if i.cable else 1500} bytes",
                    f"  Outgoing access list is {acl_out or 'not set'}", f"  Inbound  access list is {acl_in or 'not set'}"]
    return "\n".join(out) + "\n"


def h_acls(s, c):
    rc = s.runcfg
    blocks: list[tuple[str, str, list[str]]] = []   # (kind, name, entries)
    num: dict[str, list[str]] = {}
    for i, ln in enumerate(rc.lines):
        if m := re.fullmatch(r"ip access-list (standard|extended) (\S+)", ln):
            ents = [rc.lines[j].strip() for j in range(i + 1, _block_end(rc, i) + 1)]
            blocks.append((m[1].capitalize(), m[2], ents))
        elif m := re.fullmatch(r"access-list (\d+) (.*)", ln):
            num.setdefault(m[1], []).append(m[2])
        elif m := re.fullmatch(r"ipv6 access-list (\S+)", ln):
            ents = [rc.lines[j].strip() for j in range(i + 1, _block_end(rc, i) + 1)]
            blocks.append(("IPv6", m[1], ents))
    for n, ents in num.items():
        blocks.append(("Standard" if int(n) < 100 or 1300 <= int(n) < 2000 else "Extended", n, ents))
    base = 2 if c.w[1] == "access-lists" else 3
    want = c.w[base] if len(c.w) > base else None
    out = []
    for kind, name, ents in blocks:
        if want and want != name:
            continue
        out.append(f"IPv6 access list {name}" if kind == "IPv6" else f"{kind} IP access list {name}")
        seq = 0
        for e in ents:
            first = e.split()[0]
            seq = int(first) if first.isdigit() else seq + 10
            if kind == "IPv6":   # IOS prints the IPv6 sequence number last
                out.append(f"    {' '.join(e.split()[1:]) if first.isdigit() else e} sequence {seq}")
            else:
                hits = acl4.matches(s.device, name, e)
                out.append(f"    {e if first.isdigit() else f'{seq} {e}'}" + (f" ({hits} matches)" if hits else ""))
    return "\n".join(out) + "\n" if out else ""


_NOHOST = "% Unrecognized host or address, or protocol not running.\n"


def _dst(s: CliSession, tok: str):
    try:
        return ip_address(tok)
    except ValueError:
        return getattr(s.device, "dns_cache", {}).get(tok)


def _l3_off(s: CliSession) -> bool:
    """True on a switch without a routing engine, or a multilayer switch before `ip routing`."""
    dev = s.device
    return isinstance(dev, Switch) and (not isinstance(dev, Router) or not any(ln.strip() == "ip routing" for ln in s.runcfg.lines))


def _no_l3(s: CliSession) -> str:
    """A switch model has no L3 engine: say which IOS-XE prerequisite is missing, or that forwarding is not simulated."""
    if any(ln.strip() == "ip routing" for ln in s.runcfg.lines):
        return ("% Layer-3 forwarding is not simulated on this switch model (routed ports and SVIs are kept in the "
                "config only); use a multilayer switch or a router for routed paths\n")
    return "% IP routing is not enabled; enter 'ip routing' in global configuration mode first\n"


def h_ping(s, c):
    if _l3_off(s):
        return _no_l3(s)
    i = 2 if c.w[1] in ("ip", "ipv6") else 1
    dst = _dst(s, c.w[i])
    if dst is None:
        return _NOHOST
    rest = [w.lower() for w in c.w[i + 1:]]
    count = 5
    source = None
    if "repeat" in rest[:-1] and rest[rest.index("repeat") + 1].isdigit():
        count = int(rest[rest.index("repeat") + 1])
    if "source" in rest[:-1]:
        raw = rest[rest.index("source") + 1]
        try:
            source = ip_address(raw)
        except ValueError:
            iface = next(
                (x for name, x in s.device.interfaces.items() if name.lower() == raw),
                None,
            )
            source = iface.ips[0].ip if iface is not None and iface.ips else None
            if source is None:
                return _NOHOST
    size = 100
    if "size" in rest[:-1]:  # IOS: whole datagram, 36..18024 bytes (RC23 N-29)
        if not rest[rest.index("size") + 1].isdigit() or not 36 <= int(rest[rest.index("size") + 1]) <= 18024:
            return "% Invalid input detected at '^' marker.\n"
        size = int(rest[rest.index("size") + 1])
    df = "df-bit" in rest
    try:
        d = s.net.ping(s.device.name, dst, count=count, source=source, size=size - 28, df=df).as_dict()
    except ValueError:
        return _NOHOST
    frag = "M" * sum("code=4" in e for e in d["errors"])  # IOS: M = could not fragment (DF set)
    bad = frag + "U" * sum("unreach" in e and "code=4" not in e for e in d["errors"])
    glyphs = "!" * d["received"] + bad + "." * max(0, d["sent"] - d["received"] - len(bad))
    out = ["Type escape sequence to abort.",
           f"Sending {count}, {size}-byte ICMP Echos to {dst}, timeout is 2 seconds:",
           *(["Packet sent with the DF bit set"] if df else []), glyphs,
           (f"Success rate is {round(100 * d['received'] / d['sent']) if d['sent'] else 0} percent "
            f"({d['received']}/{d['sent']})")]
    if d["min_ms"] is not None:
        ms = [max(1, round(d[k])) for k in ("min_ms", "avg_ms", "max_ms")]
        out[-1] += f", round-trip min/avg/max = {ms[0]}/{ms[1]}/{ms[2]} ms"
    return "\n".join(out) + "\n"


def h_trace(s, c):
    if _l3_off(s):
        return _no_l3(s)
    dst = _dst(s, c.w[2 if c.w[1] == "ip" else 1])
    if dst is None:
        return _NOHOST
    try:
        tr = s.net.traceroute(s.device.name, dst).as_dict()
    except ValueError:
        return _NOHOST
    out = ["Type escape sequence to abort.", f"Tracing the route to {dst}"]
    for h in tr["hops"]:
        if h["address"] is None:
            out.append(f"  {h['hop']}  *  *  *")
        else:
            ms = max(1, round(h["rtt_ms"]))
            out.append(f"  {h['hop']} {h['address']} {ms} msec {ms} msec {ms} msec")
    return "\n".join(out) + "\n"


def h_pass(s, c):
    return s._cisco_show(" ".join(c.w))


def start(s: CliSession) -> None:
    """A device without a config-gen render still gets a config to edit and show."""
    if s.runcfg is None:
        s.runcfg = RunningConfig(f"!\nhostname {s.device.name}\n!\nend\n", (), "!", "end", ("no",))


HANDLERS = {k[2:]: v for k, v in globals().items() if k.startswith("h_") and callable(v)}


# =============================== RC24 N-17/N-09/N-14: common show / clear ==========================
# Rows go in front of EXEC so they win over the older ``<rest...>`` ghost rows (``_resolve`` takes the first done row).
from engine.netstack.cli import vshow as _vs

_EXT = [
    ("show ip bgp", "x_bgp", "user"), ("show ip bgp <addr>", "x_bgp_pfx", "user"),
    ("show bgp ipv4 unicast", "x_bgp", "user"), ("show bgp ipv4 unicast <addr>", "x_bgp_pfx", "user"),
    ("show ip bgp neighbors", "x_bgp_nbr", "user"), ("show ip bgp neighbors <peer>", "x_bgp_nbr", "user"),
    ("show ip bgp neighbors <peer> advertised-routes", "x_bgp_adj", "user"),
    ("show ip bgp neighbors <peer> received-routes", "x_bgp_adj", "user"),
    ("show ip bgp neighbors <peer> routes", "x_bgp_adj", "user"),
    ("show bgp ipv4 unicast neighbors <peer> advertised-routes", "x_bgp_adj", "user"),
    ("show ip route bgp", "route", "user"), ("show ip route isis", "route", "user"), ("show ip route rip", "route", "user"),
    ("show mac address-table", "x_mac", "user"), ("show mac address-table dynamic", "x_mac", "user"),
    ("show mac address-table count", "x_mac", "user"), ("show mac address-table vlan <id>", "x_mac", "user"),
    ("show mac address-table interface <if>", "x_mac", "user"), ("show mac address-table dynamic vlan <id>", "x_mac", "user"),
    ("show spanning-tree", "x_stp", "user"), ("show spanning-tree vlan <id>", "x_stp", "user"),
    ("show spanning-tree summary", "x_stp_sum", "user"), ("show spanning-tree detail", "x_stp", "user"),
    ("show interfaces status", "x_ifstatus", "user"), ("show interfaces trunk", "x_iftrunk", "user"),
    ("show interfaces switchport", "x_ifsw", "user"), ("show interfaces <if> switchport", "x_ifsw", "user"),
    ("show interfaces description", "x_ifdesc", "user"), ("show interfaces counters", "x_ifcnt", "user"),
    ("show ip ospf database", "x_ospfdb", "user"),
    ("show vrrp", "x_vrrp", "user"), ("show vrrp brief", "x_vrrp", "user"),
    ("show standby", "x_standby", "user"), ("show standby brief", "x_standby", "user"),
    ("show lldp neighbors", "x_lldp", "user"), ("show lldp neighbors detail", "x_lldp", "user"),
    ("show clock", "x_clock", "user"), ("show logging", "x_logging", "user"), ("show inventory", "x_inventory", "user"),
    ("show environment <rest...>", "x_env", "user"), ("show processes <rest...>", "x_proc", "user"),
    ("show users", "x_users", "user"), ("show ntp status", "x_ntp", "user"), ("show ntp associations", "x_ntp", "user"),
    ("show snmp", "x_snmp", "user"), ("show ip dhcp pool", "x_dhcppool", "user"), ("show ip dhcp pool <name>", "x_dhcppool", "user"),
    ("show power inline", "x_poe", "user"), ("show vtp status", "x_vtp", "user"), ("show port-security", "x_portsec", "user"),
    ("show ip nat statistics", "x_natstat", "user"), ("show debugging", "noop", "user"), ("show bfd neighbors", "noop", "user"),
    ("show ip prefix-list", "x_plist", "user"), ("show ip prefix-list <name>", "x_plist", "user"),
    ("show route-map", "x_rmap", "user"), ("show route-map <name>", "x_rmap", "user"),
    ("clear ip bgp <peer>", "x_clrbgp", "priv"), ("clear ip bgp <peer> soft <rest...>", "x_clrbgp", "priv"),
    ("clear counters", "x_clrcnt", "priv"), ("clear counters <if>", "x_clrcnt", "priv"),
    ("clear arp-cache", "x_clrarp", "priv"), ("clear mac address-table dynamic", "x_clrmac", "priv"),
    ("clear ip ospf process", "x_clrospf", "priv"),
]
EXEC[:0] = _pats(_EXT)
CFG[:0] = _pats([
    ("spanning-tree mode pvst", "x_stpcfg", "g"), ("spanning-tree mode rapid-pvst", "x_stpcfg", "g"),
    ("spanning-tree mode mst", "x_stpcfg", "g"), ("spanning-tree vlan <vlan-list>", "x_stpcfg", "g"),
    ("spanning-tree vlan <vlan-list> priority <0-61440>", "x_stpcfg", "g"),
    ("spanning-tree vlan <vlan-list> root primary", "x_stpcfg", "g"), ("spanning-tree vlan <vlan-list> root secondary", "x_stpcfg", "g"),
    ("ip prefix-list <name> <rest...>", "x_plistcfg", "g"),
    ("ip dhcp snooping <rest...>", "cfg", "g"), ("ip dhcp snooping", "cfg", "g"), ("ip arp inspection <rest...>", "cfg", "g"),
    ("vtp <rest...>", "cfg", "g"), ("errdisable <rest...>", "cfg", "g"), ("mls <rest...>", "cfg", "g"),
    ("version <n>", "cfg", "rip"), ("network <rest...>", "cfg", "rip"), ("passive-interface <rest...>", "cfg", "rip"),
    ("no auto-summary", "cfg", "rip"), ("auto-summary", "cfg", "rip"), ("redistribute <rest...>", "cfg", "rip"),
    ("default-information <rest...>", "cfg", "rip"),
])


def _arg(c, i: int) -> str | None:
    return c.w[i] if len(c.w) > i else None


def h_x_bgp(s, c):
    return _vs.ios_bgp_table(s)


def h_x_bgp_pfx(s, c):
    return _vs.ios_bgp_prefix(s, c.w[-1])


def h_x_bgp_nbr(s, c):
    i = 4 if c.w[1] == "ip" else 5
    return _vs.ios_bgp_neighbors(s, _arg(c, i))


def h_x_bgp_adj(s, c):
    kind, peer = c.w[-1], c.w[-2]
    if _vs.proc(s, "bgp") is None:
        return "% BGP not active\n"
    # received-routes needs soft-reconfiguration inbound on the device
    if kind == "received-routes" and not any(
            ln.strip() == f"neighbor {peer} soft-reconfiguration inbound" for ln in s.runcfg.lines):
            return f"% Inbound soft reconfiguration not enabled on {peer}\n"
    rows = _vs.bgp_adj(s, peer, out=kind == "advertised-routes")
    if rows is None:
        return "% No such neighbor or address family\n"
    if not rows:
        return ""
    return _vs.ios_bgp_table(s, rows) + f"\nTotal number of prefixes {len(rows)} \n"


def h_x_mac(s, c):
    if "count" in c.w:
        return _vs.ios_mac_table(s, count=True)
    out = _vs.ios_mac_table(s)
    if "vlan" in c.w or "interface" in c.w:
        want = c.w[-1]
        keep = [ln for ln in out.splitlines() if not re.match(r"\s*\d+\s", ln)
                or (ln.split()[0] == want if "vlan" in c.w else ln.split()[-1] == _vs._short(want))]
        return "\n".join(keep) + "\n"
    return out


def _stp_mode(s) -> str:
    m = next((ln.split()[2] for ln in s.runcfg.lines if re.fullmatch(r"spanning-tree mode \S+", ln)), "rapid-pvst")
    return {"rapid-pvst": "rstp", "pvst": "ieee", "mst": "mstp"}.get(m, m), m


def h_x_stpcfg(s, c):
    """``spanning-tree mode`` / ``[no] spanning-tree vlan L [priority N | root primary|secondary]`` (RC23 N-19)."""
    w = c.w
    if w[1] == "mode":
        _del(s, "spanning-tree mode")
        if not c.neg:
            _put(s, " ".join(w))
        return ""
    vl = w[2]
    if not re.fullmatch(r"\d+(-\d+)?(,\d+(-\d+)?)*", vl):
        raise Bad(2)
    if w[3:4] == ["priority"]:
        if not w[4].isdigit() or int(w[4]) > 61440:
            raise Bad(4)
        if int(w[4]) % 4096:
            return ("% Bridge Priority must be in increments of 4096.\n% Allowed values are:\n  "
                    + "\n  ".join("".join(f"{v:<6}" for v in range(r, min(r + 8 * 4096, 61441), 4096)).rstrip()
                                   for r in range(0, 61441, 8 * 4096)) + "\n")
    note = "" if cfgsim._vlans_in(vl, 1) else (
        "% NetGeo: one spanning tree runs for all VLANs, driven by VLAN 1; this per-VLAN setting is kept in the "
        "config but not simulated\n")
    if c.neg:
        if len(w) == 3:  # STP off for these VLANs: IOS keeps the negation in the config
            _del(s, f"spanning-tree vlan {vl}")
            _put(s, f"no spanning-tree vlan {vl}")
        else:
            _del(s, " ".join(w[:4]))
        return note
    if len(w) == 3:
        _del(s, f"no spanning-tree vlan {vl}", exact=True)
        return note
    _del(s, f"spanning-tree vlan {vl} priority")
    _del(s, f"spanning-tree vlan {vl} root")
    _put(s, " ".join(w))
    return note


def h_x_stp(s, c):
    vlan = int(c.w[3]) if c.w[2:3] == ["vlan"] and c.w[3].isdigit() else None
    return _vs.ios_stp(s, vlan, _stp_mode(s)[0])


def h_x_stp_sum(s, c):
    return _vs.ios_stp_summary(s, _stp_mode(s)[1])


def h_x_ifstatus(s, c):
    return _vs.ios_if_status(s)


def h_x_iftrunk(s, c):
    return _vs.ios_if_trunk(s)


def h_x_ifsw(s, c):
    return _vs.ios_if_switchport(s, c.w[2] if c.w[2] != "switchport" else None)


def h_x_ifdesc(s, c):
    return _vs.ios_if_desc(s)


def h_x_ifcnt(s, c):
    return _vs.ios_if_counters(s)


def h_x_ipif(s, c):
    out = _vs.ios_ip_interface(s, _arg(c, 3))
    if out is None:
        raise Bad(3)
    return out


def h_x_ospfdb(s, c):
    return _vs.ios_ospf_database(s)


def h_x_vrrp(s, c):
    return _vs.ios_vrrp(s, brief=c.w[-1] == "brief")


def h_x_standby(s, c):
    return _vs.ios_standby(s, brief=c.w[-1] == "brief")


def h_x_lldp(s, c):
    if not _vs.lldp_enabled(s, default=False):
        return "% LLDP is not enabled\n"
    return _vs.ios_lldp(s)


def h_x_clock(s, c):
    return _vs.ios_clock(s)


def h_x_logging(s, c):
    return _vs.ios_logging(s)


def h_x_inventory(s, c):
    return _vs.ios_inventory(s)


def h_x_env(s, c):
    return _vs.ios_environment(s)


def h_x_proc(s, c):
    return _vs.ios_processes(s)


def h_x_users(s, c):
    return _vs.ios_users(s)


def h_x_ntp(s, c):
    return _vs.ios_ntp_status(s)


def h_x_snmp(s, c):
    return _vs.ios_snmp(s)


def h_x_dhcppool(s, c):
    return _vs.ios_dhcp_pool(s)


def h_x_poe(s, c):
    return _vs.ios_power_inline(s)


def h_x_vtp(s, c):
    return _vs.ios_vtp(s)


def h_x_portsec(s, c):
    return _vs.ios_port_security(s)


def h_x_natstat(s, c):
    return _vs.ios_nat_stats(s)


def h_x_plist(s, c):
    want = _arg(c, 3)
    out, seen = [], set()
    for ln in s.runcfg.lines:
        m = re.fullmatch(r"ip prefix-list (\S+) (seq \d+ .*)", ln)
        if m and want in (None, m[1]):
            if m[1] not in seen:
                seen.add(m[1])
                n = sum(1 for x in s.runcfg.lines if x.startswith(f"ip prefix-list {m[1]} "))
                out.append(f"ip prefix-list {m[1]}: {n} entries")
            out.append(f"   {m[2]}")
    return "\n".join(out) + "\n" if out else ""


def h_x_rmap(s, c):
    want = _arg(c, 2)
    out = []
    rc = s.runcfg
    for i, ln in enumerate(rc.lines):
        m = re.fullmatch(r"route-map (\S+) (permit|deny) (\d+)", ln)
        if not m or want not in (None, m[1]):
            continue
        body = [rc.lines[j].strip() for j in range(i + 1, _block_end(rc, i) + 1)]
        out += [f"route-map {m[1]}, {m[2]}, sequence {m[3]}", "  Match clauses:",
                *[f"    {b.split(None, 1)[1]}" for b in body if b.startswith("match ")], "  Set clauses:",
                *[f"    {b.split(None, 1)[1]}" for b in body if b.startswith("set ")], "  Policy routing matches: 0 packets, 0 bytes"]
    return "\n".join(out) + "\n" if out else ""


def h_x_plistcfg(s, c):
    """``ip prefix-list NAME [seq N] permit|deny P [ge X] [le Y]``; IOS numbers a missing seq in steps of 5."""
    name, rest = c.w[2], c.w[3:]
    if c.neg:
        if not rest:
            _del(s, f"ip prefix-list {name}")
            return ""
        return _negate(s, " ".join(c.w))
    if rest[:1] == ["description"]:
        _put(s, " ".join(c.w))
        return ""
    if rest[:1] != ["seq"]:
        have = [int(m[1]) for ln in s.runcfg.lines if (m := re.fullmatch(rf"ip prefix-list {re.escape(name)} seq (\d+) .*", ln))]
        rest = ["seq", str(max(have, default=0) + 5), *rest]
    if len(rest) < 4:
        raise Incomplete
    if not rest[1].isdigit():
        raise Bad(4)
    if rest[2] not in ("permit", "deny"):
        raise Bad(5 if c.w[3] == "seq" else 3)
    try:
        net = IPv4Network(rest[3])
    except ValueError:
        return "% Invalid prefix range for " + rest[3] + ", make sure: len < ge-value <= le-value\n"
    opts = rest[4:]
    vals = dict(zip(opts[::2], opts[1::2]))
    if set(vals) - {"ge", "le"} or len(opts) % 2 or not all(v.isdigit() and 0 < int(v) <= 32 for v in vals.values()):
        raise Bad(len(c.w) - 1)
    ge, le = int(vals.get("ge", 0)), int(vals.get("le", 0))
    if (ge and ge <= net.prefixlen) or (le and le < max(ge, net.prefixlen)):
        return f"% Invalid prefix range for {net}, make sure: len < ge-value <= le-value\n"
    stmt = f"ip prefix-list {name} seq {rest[1]} {rest[2]} {net}" + "".join(f" {k} {vals[k]}" for k in ("ge", "le") if k in vals)
    _del(s, f"ip prefix-list {name} seq {rest[1]}")
    _put(s, stmt)
    return ""


def h_x_clrbgp(s, c):
    return _vs.clear_bgp(s, soft="soft" in c.w)


def h_x_clrcnt(s, c):
    _vs.clear_counters(s)
    return ""


def h_x_clrarp(s, c):
    getattr(s.device, "arp_table", {}).clear()
    return ""


def h_x_clrmac(s, c):
    getattr(s.device, "mac_table", {}).clear()
    return ""


def h_x_clrospf(s, c):
    return "Reset ALL OSPF processes? [no]: \n% OSPF process reset is not simulated; adjacencies are kept\n"


HANDLERS.update({k[2:]: v for k, v in globals().items() if k.startswith("h_x_") and callable(v)})
