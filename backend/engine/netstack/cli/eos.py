"""Arista EOS console depth (Slice 3.7): modes, configure sessions, abbreviation, config, show, pipes, json.

An emulated dialect over the sim tables; no Arista image is used or bundled (cEOS stays deferred, C6). It serves
``nos == "eos"`` (config-gen's ``arista_eos.j2``, pinned to EOS 4.36.2F in ``config-gen/targets.yaml``). The running
config is the text config-gen rendered for the node (``configgen.running_config``); typed config commands are mirrored
into it as in :mod:`engine.netstack.cli.iosxe` (the grammar machinery, keyed single-value statements and most simple
handlers are shared), with the EOS differences kept here: 3-space block indent (``EosDialect.step``), no
``exit-address-family``, ``address-family`` / ``vrf`` blocks inside ``router bgp``, ``vrf instance``, CIDR addresses
and prefixes (``ip address 10.0.0.1/24``, ``network 10.0.0.0/24 area 0``), ``show`` usable from config modes, the
``% Invalid input (at token N: 'x')`` error shape and configure sessions.

Configure-session model (EOS, decision 2026-10-18): plain ``configure`` applies every command at once. ``configure
session [NAME]`` (no name = ``sess-1``, ``sess-2`` ...) opens a named, device-wide pending session; its commands edit
a CANDIDATE copy of the running config only (the sim is untouched, ``show running-config`` is unchanged) and are
logged. ``show session-config`` prints the candidate, ``show session-config diffs`` the unified diff against the
running config, ``abort`` deletes the session, ``exit`` / ``end`` leave it pending (``configure session NAME`` resumes
it), ``commit`` replays the log on the device (addresses, interface state, switchport, static routes reach the sim),
then makes the candidate text the running config - the documented EOS rule that a commit replaces the running config
with the session config, so running-config edits made after the session started are overwritten - and returns to
privileged EXEC. ``commit timer HH:MM:SS`` is ACCEPTED and commits like ``commit``; there is NO automatic rollback
when the timer ends (the sim runs on virtual time, not the wall clock) and the second confirming ``commit`` is
not needed; the console prints a ``! NetGeo:`` note saying so.

Verified 2026-10-18 on arista.com (EOS User Manual 4.36.2F, "Command-Line Interface" and "Configuration Sessions"
chapters; the search snippets of "Session Management Commands" and "Configure Session"):
- prompts ``switch>``, ``switch#``, ``switch(config)#``, ``switch(config-if-Et24)#``, ``switch(config-router-bgp)#``;
- ``% Ambiguous command`` when an abbreviation matches two commands (``con`` = ``configure`` or ``connect``);
  the strings ``% Invalid input`` / ``% Incomplete command`` / ``% Ambiguous command`` (Exscript's EOS driver);
- sessions: ``configure session`` with no name creates ``sess-1`` and the prompt is ``switch(config-s-sess-1)#``, the
  prompt carries only the first six characters of the session name, ``commit`` / ``abort`` (= delete the session),
  ``exit`` and ``configure session NAME`` again resume it, a commit replaces the running configuration with the
  session configuration, ``commit timer hh:mm:ss`` (``switch(config-s-MySession)# commit timer 01:00:00`` returns to
  ``switch#``), pending sessions expire after 24 h, ``show configuration sessions`` opens with ``Maximum number of
  completed sessions: 10`` / ``Maximum number of pending sessions: 5``.

UNVERIFIED (no primary page read; taken from field memory): the ``(at token N: 'x')`` suffix and its 0-based
index (a ``|`` counts as a token); ``% Invalid input (privileged mode required)`` (not used for ``show running-config``
and ``show startup-config``, which answer unprivileged because the 3.2 console contract reads the config before
``enable``); ``% This is an unconverted command`` for ``| json`` on a command without JSON; ``configure`` printing
nothing; every sub-mode prompt except ``config-if-*`` and ``config-router-bgp`` (``config-router-bgp-af``,
``config-router-bgp-vrf-NAME``, ``config-router-ospf``, ``config-vlan-N``, ``config-vrf-NAME``, ``config-acl-NAME``,
``config-std-acl-NAME``, ``config-route-map-NAME``, ``config-mgmt-api-http-cmds``, ``config-mgmt-ssh``, ``config-mlag``,
``config-s-NAME-if-Et1`` inside a session); the session ``exit`` / ``commit`` landing in privileged EXEC; the
``show session-config diffs`` unified-diff headers (``system:/running-config`` / ``session:/NAME-session-config``);
the ``Name State User Terminal`` table of ``show configuration sessions``; ``% Not in a configuration session``;
``show`` accepted inside config modes (EOS accepts at least ``show active`` and ``show session-config diffs`` there);
the ranges (``mtu`` 68..9214, VLAN name 32 chars); ``% BGP is already running with AS number N``; ``% VRF X does not
exist``; the ``rd`` / ``route-target`` statements inside ``vrf instance`` (EOS keeps them under ``router bgp`` /
``vrf``, both are accepted); the whole of ``show version`` (text keys, and the JSON key set modelName,
version, architecture, internalVersion, internalBuildId, systemMacAddress, hwMacAddress, serialNumber, bootupTimestamp,
uptime, memTotal, memFree, mfgName, hardwareRevision, imageFormatVersion, isIntlVersion), ``show ip interface brief``
(columns ``Interface IP Address Status Protocol MTU Owner``, ``admin down`` and its JSON shape ``interfaces.NAME.
interfaceAddress.ipAddr.{address,maskLen}`` / ``interfaceStatus`` / ``lineProtocolStatus`` / ``mtu``), ``show interfaces
status`` (columns and JSON ``interfaceStatuses``), ``show interfaces`` detail, ``show ip route`` (``VRF: default``, the
``Codes:`` legend, ``Gateway of last resort`` forms, the one-space + nine-column code field, ``! IP routing not
enabled``), ``show ip ospf neighbor`` (columns, ``FULL/-``), ``show ip bgp summary`` (columns, ``BGP inactive``),
``show vlan`` (and its JSON), ``show arp``, ``show lldp neighbors`` (counters block, Et1 port names), ``show
startup-config`` with no file (``! No startup-config``), ``Copy completed successfully.`` after ``write memory``;
ping / traceroute text (a Linux iputils / traceroute shape: ``PING x (x) 72(100) bytes of data.``, ``80 bytes from x:
icmp_seq=1 ttl=64 time=0.5 ms``, ``traceroute to x (x), 30 hops max, 60 byte packets``, ``connect: Network is
unreachable``, ``ping: unknown host x``); the ``| json`` indentation (4 spaces); ``| include|exclude|begin|section``
semantics (regex, case-sensitive, ``section`` printing the whole block holding a match); the emulator's own ``% ... is
not implemented in the NetGeo console`` line.

Deliberate simplifications (``ponytail:``):
- show output is a shape replica over the sim tables: no OSPF dead timer or DR role, BGP counters / uptime, ARP age or
  interface speed type are exposed by the sim (printed as ``-`` / 0), and ``ping`` prints every reply first;
- interface / OSPF / BGP / VRF / VLAN / IPv4 ACL / route-map / management statements change the running config only; sim
  effects are ``ipv6 access-list`` + ``ipv6 access-group`` (:mod:`.acl6`), addresses (IPv4 + IPv6, connected routes), ``shutdown``, ``switchport mode|access vlan|trunk``, ``ip route``
  and ``ipv6 route`` (global + per VRF) - the static-route distance operand is kept in the text;
- ``interface Ethernet1-3`` ranges, ``mac access-list``, ``vrf`` sub-blocks of ``management api``,
  multi-agent routing model, ``rollback`` / ``configure replace`` / ``configure checkpoint``, ``?`` descriptions,
  ``| grep`` / ``| count`` and chained pipes are not modelled (``show running-config`` itself answers unprivileged);
- a new statement is appended at the end of its block (EOS would print ``ip address`` before ``no shutdown``, ``neighbor``
  before ``address-family``), and a block opened empty (``management ssh``) gets no ``!`` separator;
- ``vlan 10,20`` creates both VLANs but does not open a multi-VLAN mode; ``ping vrf X`` runs in the global table;
- commands real EOS has outside this grammar (``reload``, ``bash``, ``show aaa`` ...) answer ``% ... is not implemented``
  instead of ``Invalid input``, so abbreviations stay as ambiguous as on a device.
"""
from __future__ import annotations

import difflib
import json
import re
import statistics
from dataclasses import dataclass, field
from ipaddress import IPv4Interface, IPv4Network, IPv6Address, IPv6Network
from typing import TYPE_CHECKING

from engine.netstack.cli import acl6, cfgsim, iosxe
from engine.netstack.cli.iosxe import (
    _PROTOS,
    _RD,
    Bad,
    CliErr,
    Cmd,
    Err,
    Incomplete,
    Pat,
    _block_end,
    _del,
    _dst,
    _iface_block,
    _ipv4,
    _mac,
    _mask_ok,
    _negate,
    _optional,
    _pats,
    _put,
    _resolve,
    _slot,
    _target_version,
    _vlist,
    _walk,
    _words,
    hostname,
)
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.routing import Route, Router
from engine.netstack.switching import Switch

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession

# =============================== grammar ========================================
_GHOST_EXEC = _words(
    "agent bash bfd cli clear clock connect debug delete diff dir format install mkdir more mount pwd python-shell "
    "reload rename rmdir routing-context send ssh tcpdump telnet test undebug verify watch zerotouch"
)
_GHOST_SHOW = _words(
    "aaa agent bfd boot clock cvx environment event-monitor extensions hardware history hosts inventory ipv6 isis lacp "
    "logging mac mlag monitor mpls ntp platform port-channel processes qos radius sflow snmp spanning-tree switch "
    "tacacs tech-support terminal user-account users vrf vxlan"
)
_GHOST_SHOW_IP = _words(
    "access-lists as-path community-list dhcp extcommunity-list hardware helper igmp load-sharing mroute msdp "
    "multicast nat pim prefix-list rip sla virtual-router"
)
_GHOST_IFK = _words("description counters flowcontrol negotiation phy switchport transceiver trunk")

EXEC = _pats([
    ("enable", "enable", "user"), ("disable", "disable", "priv"),
    ("exit", "exit", "user"), ("logout", "exit", "user"), ("quit", "exit", "user"),
    ("configure", "conf", "priv"), ("configure terminal", "conf", "priv"), ("configure session <name?>", "confsess", "priv"),
    ("show version", "version", "user"),
    ("show running-config", "run", "user"), ("show running-config interfaces", "run_if", "user"),
    ("show running-config interfaces <if>", "run_if", "user"),
    ("show startup-config", "startup", "user"),
    ("show ip interface brief", "ipbrief", "user"),
    ("show interfaces", "interfaces", "user"), ("show interfaces status", "ifstatus", "user"),
    ("show interfaces <if>", "interfaces", "user"),
    ("show ip route", "route", "user"), ("show ip route vrf <name>", "route", "user"),
    ("show ip route <name>", "route", "user"),
    ("show ip ospf neighbor", "ospf_nbr", "user"), ("show ip ospf neighbor detail", "ospf_nbr_detail", "user"),
    ("show ip ospf interface", "ospf_if", "user"),
    ("show ip ospf interface brief", "ospf_if", "user"),
    ("show ip bgp summary", "bgp_sum", "user"), ("show bgp summary", "bgp_sum", "user"),
    ("show bgp ipv4 unicast summary", "bgp_sum", "user"),
    ("show vlan", "showvlan", "user"), ("show vlan brief", "showvlan", "user"),
    ("show arp", "arp", "user"), ("show ip arp", "arp", "user"),
    ("show lldp neighbors", "lldp", "user"),
    ("show session-config", "sessconf", "priv"), ("show session-config diffs", "sessdiff", "priv"),
    ("show session-config named <name>", "sessconf", "priv"),
    ("show session-config named <name> diffs", "sessdiff", "priv"),
    ("show configuration sessions", "sesslist", "priv"),
    ("show active", "active", "cfg"),
    ("ping <dst> <rest...>", "ping", "user"), ("ping ip <dst> <rest...>", "ping", "user"),
    ("ping ipv6 <dst> <rest...>", "ping", "user"), ("ping vrf <name> <dst> <rest...>", "ping", "user"),
    ("traceroute <dst> <rest...>", "trace", "user"), ("traceroute vrf <name> <dst> <rest...>", "trace", "user"),
    ("write memory", "write", "priv"), ("write", "write", "priv"),
    ("copy running-config startup-config", "write", "priv"), ("copy <rest...>", "ghost", "priv"),
    ("terminal <rest...>", "noop", "user"),
    *[(f"{g} <rest...>", "ghost", "priv") for g in _GHOST_EXEC],
    *[(f"show {g} <rest...>", "ghost", "user") for g in _GHOST_SHOW],
    *[(f"show ip {g} <rest...>", "ghost", "user") for g in _GHOST_SHOW_IP],
    ("show bgp <rest...>", "ghost", "user"), ("show ip bgp <rest...>", "ghost", "user"),
    ("show ip ospf <rest...>", "ghost", "user"), ("show ip interface <rest...>", "ghost", "user"),
    ("show ip route <rest...>", "ghost", "user"), ("show interfaces <if> <rest...>", "ghost", "user"),
    *[(f"show interfaces {k} <rest...>", "ghost", "user") for k in _GHOST_IFK],
])

_GLOBAL_GEN = _words(
    "aaa alias banner boot clock daemon dns enable errdisable event-handler hardware logging mac monitor ntp platform "
    "queue-monitor radius-server service sflow snmp-server tacacs-server terminal transceiver username"
)
_IP_GEN = _words(
    "as-path community-list dhcp domain domain-name extcommunity-list hardware http icmp igmp load-sharing name-server "
    "pim prefix-list radius tacacs"
)
_IF_GEN = _words(
    "bandwidth bfd channel-group dot1x duplex errdisable flowcontrol isis lacp l2-protocol link-debounce "
    "load-interval logging mac-address mlag negotiation priority-flow-control ptp qos service-policy sflow snmp "
    "spanning-tree speed storm-control traffic-policy tx-queue vrrp vxlan lldp"
)
_IF_IP = _words("access-group directed-broadcast helper-address igmp nat ospf pim proxy-arp unnumbered verify virtual-router")
_IF_IP6 = _words("access-group dhcp enable mtu nd ospf traffic-filter")
_OSPF_GEN = _words(
    "area auto-cost bfd default-information distance fast-reroute graceful-restart log-adjacency-changes max-lsa "
    "maximum-paths mpls redistribute summary-address timers"
)
_BGP_GEN = _words(
    "aggregate-address bgp default-information distance graceful-restart maximum-paths redistribute timers update"
)
_NBR_OPTS = _words(
    "activate additional-paths allowas-in description default-originate ebgp-multihop encapsulation fall-over "
    "graceful-restart local-as maximum-routes next-hop-self next-hop-unchanged password peer peer-group remove-private-as "
    "rib-in route-map route-reflector-client send-community shutdown timers ttl update-source weight"
)
_MGMT_GEN = _words("idle-timeout protocol provider qos server session-timeout trace cors port")
_MLAG_GEN = _words("dual-primary domain-id heartbeat-interval local-interface peer-address peer-link reload-delay")
_AFS = ["ipv4", "ipv4 multicast", "ipv4 labeled-unicast", "ipv6", "ipv6 multicast", "ipv6 labeled-unicast", "evpn",
        "vpn-ipv4", "vpn-ipv6", "rt-membership", "flow-spec ipv4", "flow-spec ipv6"]

CFG = _pats([
    ("exit", "exit", "*"), ("end", "end", "*"), ("do <rest...>", "do", "*"),
    ("abort", "abort", "sess"), ("commit", "commit", "sess"), ("commit timer <t>", "commit", "sess"),
    # ---- interface (listed before the globals: a word both levels know stays in the open block)
    ("encapsulation dot1q vlan <n>", "cfg", "if"), ("ip address <rest...>", "ipaddr", "if"), ("ipv6 address <rest...>", "ipv6addr", "if"),
    ("shutdown", "shut", "if ospf bgp bgp-vrf mgmt mlag"), ("description <rest...>", "desc", "if vrf rmap"),
    ("mtu <n?>", "mtu", "if"), ("switchport", "switchport", "if"),
    ("switchport mode", "swmode", "if"), ("switchport mode access", "swmode", "if"),
    ("switchport mode trunk", "swmode", "if"), ("switchport mode dot1q-tunnel", "cfg", "if"),
    ("switchport mode tap", "cfg", "if"), ("switchport mode tool", "cfg", "if"),
    ("switchport access vlan <id?>", "swaccess", "if"), ("switchport trunk allowed vlan <rest...>", "swtrunk", "if"),
    ("switchport trunk native vlan <id?>", "swnative", "if"), ("switchport trunk group <rest...>", "cfg", "if"),
    ("switchport port-security <rest...>", "cfg", "if"), ("switchport source-interface <rest...>", "cfg", "if"),
    *[(f"{k} <rest...>", "cfg", "if") for k in _IF_GEN],
    *[(f"ip {k} <rest...>", "cfg", "if") for k in _IF_IP],
    *[(f"ipv6 {k} <rest...>", "cfg", "if") for k in _IF_IP6],
    # ---- router ospf
    ("router-id <ip?>", "rid", "ospf bgp bgp-vrf"), ("network <pfx> area <area>", "ospfnet", "ospf"),
    ("passive-interface default", "cfg", "ospf"), ("passive-interface <if>", "cfg", "ospf"),
    *[(f"{k} <rest...>", "cfg", "ospf") for k in _OSPF_GEN],
    # ---- router isis
    ("net <rest...>", "cfg", "isis"), ("is-type <rest...>", "cfg", "isis"), ("metric-style <rest...>", "cfg", "isis"),
    # ---- router bgp (+ vrf, address-family)
    ("neighbor <peer> remote-as <asn?>", "bgpnbr", "bgp bgp-vrf"),
    *[(f"neighbor <peer> {k} <rest...>", "cfg", "bgp bgp-vrf bgp-af") for k in _NBR_OPTS],
    ("neighbor <peer>", "cfg", "bgp bgp-vrf bgp-af"),
    ("network <pfx>", "bgpnet", "bgp bgp-vrf bgp-af"), ("network <pfx> route-map <name>", "bgpnet", "bgp bgp-vrf bgp-af"),
    *[(f"address-family {a}", "af", "bgp bgp-vrf bgp-af isis") for a in (*_AFS, "ipv4 unicast", "ipv6 unicast")],
    ("rd <rd?>", "rd", "bgp-vrf vrf"),
    ("route-target import <rest...>", "rt", "bgp-vrf bgp-af vrf"), ("route-target export <rest...>", "rt", "bgp-vrf bgp-af vrf"),
    ("route-target both <rest...>", "rt", "bgp-vrf bgp-af vrf"),
    *[(f"{k} <rest...>", "cfg", "bgp bgp-vrf bgp-af") for k in _BGP_GEN],
    # ---- vlan / acl / route-map / management / mlag
    ("name <word?>", "vname", "vlan"), ("state <rest...>", "cfg", "vlan"), ("trunk <rest...>", "cfg", "vlan"),
    ("<seq>", "aceno", "acl acl-std"),
    ("permit <rest...>", "ace", "acl acl-std"), ("deny <rest...>", "ace", "acl acl-std"),
    ("remark <rest...>", "ace", "acl acl-std"),
    ("<seq> permit <rest...>", "ace", "acl acl-std"), ("<seq> deny <rest...>", "ace", "acl acl-std"),
    ("<seq> remark <rest...>", "ace", "acl acl-std"),
    ("match <rest...>", "cfg", "rmap"), ("set <rest...>", "cfg", "rmap"), ("continue <rest...>", "cfg", "rmap"),
    *[(f"{k} <rest...>", "cfg", "mgmt") for k in _MGMT_GEN],
    *[(f"{k} <rest...>", "cfg", "mlag") for k in _MLAG_GEN],
    # ---- global (also reachable from any block: the open block closes)
    ("hostname <name?>", "hostname", "g"),
    ("interface <ifraw> <n?>", "interface", "g"),
    ("router ospf <pid?>", "router", "g"), ("router ospf <pid> vrf <name?>", "router", "g"),
    ("router bgp <asn?>", "router", "g"), ("router isis <name?>", "router", "g"),
    ("vrf instance <name?>", "vrfinst", "g"), ("vrf <name?>", "vrf", "if bgp bgp-vrf bgp-af mgmt"),
    ("vlan <id?>", "vlan", "g"),
    ("mlag configuration", "mlag", "g"), ("management <rest...>", "mgmt", "g"),
    ("ip routing", "iprouting", "g"), ("ip routing vrf <name?>", "iprouting", "g"),
    ("ip route vrf <name> <rest...>", "iproute", "g"), ("ip route <rest...>", "iproute", "g"),
    ("ipv6 route <rest...>", "ipv6route", "g"), ("ipv6 unicast-routing", "cfg", "g"),
    ("ip access-list <name?>", "acl", "g"), ("ip access-list standard <name?>", "acl", "g"),
    ("ipv6 access-list <name?>", "acl", "g"),
    ("route-map <name?>", "rmap", "g"), ("route-map <name> permit <seq?>", "rmap", "g"),
    ("route-map <name> deny <seq?>", "rmap", "g"),
    *[(f"ip {k} <rest...>", "cfg", "g") for k in _IP_GEN],
    *[(f"{k} <rest...>", "cfg", "g") for k in _GLOBAL_GEN],
])
_CFGSET = frozenset(CFG)
_NOSWAP = {"exit", "end", "do", "abort", "commit"}   # act on the device, not on the session candidate
_NOLOG = {"end", "do", "abort", "commit"}            # not replayed at commit


# =============================== names / helpers ================================
_IFTYPES = ("Ethernet", "Loopback", "Vlan", "Vxlan", "Management", "Port-Channel")
_VIRTUAL = ("Loopback", "Vlan", "Vxlan", "Port-Channel")
_ABBR = (("Ethernet", "Et"), ("Loopback", "Lo"), ("Vlan", "Vl"), ("Vxlan", "Vx"), ("Management", "Ma"),
         ("Port-Channel", "Po"))


def _short(name: str) -> str:
    for long, short in _ABBR:
        if name.startswith(long):
            return short + name[len(long):]
    return name


def _canon_if(s: CliSession, tok: str) -> str | None:
    """Interface name from an abbreviation (``et1``, ``Lo0``, ``vl10``) the sim or running config knows."""
    by_low = {n.lower(): n for n in s.device.interfaces}
    if tok.lower() in by_low:
        return by_low[tok.lower()]
    if name := cfgsim.subif_name(s, tok, _canon_if):
        return name
    m = re.fullmatch(r"([A-Za-z][A-Za-z-]*)\s*(\d\S*)", tok)
    if not m:
        return None
    full = [t for t in _IFTYPES if t.lower().startswith(m[1].lower())]
    if len(full) != 1:
        return None
    name = full[0] + m[2]
    if name.lower() in by_low:
        return by_low[name.lower()]
    for ln in s.runcfg.lines if s.runcfg else ():
        if ln.lower() == f"interface {name}".lower():
            return ln.split(None, 1)[1]
    # unknown name: fine for a virtual type, or when the sim has no port of that type to contradict it
    return name if full[0] in _VIRTUAL or not any(n.startswith(full[0]) for n in s.device.interfaces) else None


_SINGLE = (
    "hostname", "ip address", "ip routing", "mtu", "switchport mode", "switchport access vlan",
    "switchport trunk native vlan", "switchport trunk allowed vlan", "description", "router-id", "name", "rd",
    "shutdown", "speed", "duplex", "bandwidth", "vxlan source-interface", "vxlan udp-port", "bfd interval",
)
_NBR_KEYED = ("remote-as", "description", "update-source", "password", "ebgp-multihop", "next-hop-self", "local-as")


def _key(stmt: str) -> str | None:
    """Identity of a single-valued statement: the stored line it replaces in place."""
    st = stmt.removeprefix("no ")
    if m := re.fullmatch(r"neighbor (\S+) (\S+)(?: .*)?", st):
        return f"neighbor {m[1]} {m[2]}" if m[2] in _NBR_KEYED else None
    if st.endswith(" secondary") or st.startswith("ip routing vrf"):
        return None
    if m := re.fullmatch(r"(ip|ipv6) access-group \S+ (in|out)", st):
        return f"{m[1]} access-group {m[2]}"  # one list per direction (N-20)
    if st == "switchport":
        return "switchport"
    if re.fullmatch(r"vrf \S+", st):
        return "vrf"
    if m := re.fullmatch(r"vxlan vlan (\d+) vni .*", st):
        return f"vxlan vlan {m[1]} vni"
    for k in _SINGLE:
        if st == k or st.startswith(k + " "):
            return k
    return None


def _kind(s: CliSession) -> str:
    """Context of the innermost open block: if, ospf, isis, bgp, bgp-vrf, bgp-af, vrf, vlan, acl, acl-std, rmap, mgmt, mlag."""
    if not s.stack:
        return "g"
    h = s.stack[-1][1].split()
    if h[0] == "interface":
        return "if"
    if h[0] == "router":
        return h[1] if h[1] in ("ospf", "bgp", "isis") else "other"
    if h[0] == "address-family":
        return "bgp-af"
    if h[0] == "vrf":
        return "vrf" if h[1] == "instance" else "bgp-vrf"
    if h[:2] == ["ip", "access-list"]:
        return "acl-std" if h[2:3] == ["standard"] else "acl"
    if h[:2] == ["ipv6", "access-list"]:
        return "acl"
    return {"vlan": "vlan", "route-map": "rmap", "management": "mgmt", "mlag": "mlag"}.get(h[0], "other")


def sub_name(s: CliSession) -> str:
    out = []
    for _, t in s.stack:
        w = t.split()
        if w[0] == "interface":
            out.append("if-" + _short(w[1]))
        elif w[0] == "router":
            out.append(f"router-{w[1]}" + (f"-vrf-{w[w.index('vrf') + 1]}" if "vrf" in w else ""))
        elif w[0] == "address-family":
            out.append("af")
        elif w[0] == "vrf":
            out.append("vrf-" + w[-1])
        elif w[0] == "vlan":
            out.append("vlan-" + w[1])
        elif w[:2] == ["ip", "access-list"]:
            out.append(("std-acl-" if w[2:3] == ["standard"] else "acl-") + w[-1])
        elif w[:2] == ["ipv6", "access-list"]:
            out.append("ipv6-acl-" + w[-1])
        elif w[0] == "route-map":
            out.append("route-map-" + w[1])
        elif w[0] == "management":
            out.append("mgmt-api-http-cmds" if w[1:3] == ["api", "http-commands"] else "mgmt-" + "-".join(w[1:]))
        else:
            out.append(w[0])
    return "-".join(out)


def prompt(s: CliSession) -> str:
    n = hostname(s)
    if s.mode in ("exec", "priv"):
        return f"{n}{'>' if s.mode == 'exec' else '#'}"
    head = "config" + (f"-s-{s.eos_session[:6]}" if s.eos_session else "")
    return f"{n}({head}{'-' + sub_name(s) if s.stack else ''})#"


# =============================== sessions ========================================
@dataclass
class Sess:
    name: str
    cand: RunningConfig
    log: list[str] = field(default_factory=list)


def _sessions(s: CliSession) -> dict[str, Sess]:
    dev = s.device
    if getattr(dev, "eos_sessions", None) is None:
        dev.eos_sessions, dev.eos_done = {}, []
    return dev.eos_sessions


def _cand_of(s: CliSession) -> Sess | None:
    return _sessions(s).get(s.eos_session or "")


def _named(s: CliSession, c: Cmd) -> Sess:
    name = c.w[3] if len(c.w) > 3 and c.w[2] == "named" else s.eos_session
    if name is None:
        raise CliErr("% Not in a configuration session\n")
    sess = _sessions(s).get(name)
    if sess is None:
        raise CliErr(f"% Session {name} not found\n")
    return sess


def h_confsess(s, c):
    name = c.w[2] if len(c.w) > 2 else next(f"sess-{n}" for n in range(1, 10_000) if f"sess-{n}" not in _sessions(s))
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        raise Bad(2)
    if name not in _sessions(s):
        rc = s.runcfg
        _sessions(s)[name] = Sess(name, RunningConfig(rc.text(), rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete))
    s.eos_session, s.mode, s.current_iface = name, "config", None
    s.stack.clear()
    return ""


def h_commit(s, c):
    if len(c.w) > 1 and not re.fullmatch(r"\d+:\d\d:\d\d", c.w[2]):
        raise Bad(2)
    sess = _sessions(s).pop(s.eos_session)
    real = s.runcfg
    s.eos_session, s.mode, s.current_iface = None, "config", None
    s.stack.clear()
    errs = []
    for ln in sess.log:   # the sim effects: the logged commands again, live
        try:
            out = _dispatch(s, ln, 0, _pats_for(s, True), cfg=True)
        except CliErr as e:
            out = e.text
        if out.startswith("%"):
            errs.append(out)
    real.lines, real.shapes = list(sess.cand.lines), sess.cand.shapes   # a commit replaces the running config
    s.mode, s.current_iface = "priv", None
    s.stack.clear()
    s.device.eos_done = [*s.device.eos_done, sess.name][-10:]
    note = ("! NetGeo: commit timer accepted; the simulator never rolls back on its own, "
            "the session is already committed\n" if len(c.w) > 1 else "")
    return note + "".join(errs)


def h_abort(s, c):
    _sessions(s).pop(s.eos_session, None)
    s.eos_session, s.mode, s.current_iface = None, "priv", None
    s.stack.clear()
    return ""


def h_sessconf(s, c):
    return _named(s, c).cand.text()


def h_sessdiff(s, c):
    sess = _named(s, c)
    d = difflib.unified_diff(s.runcfg.lines, sess.cand.lines, "system:/running-config",
                             f"session:/{sess.name}-session-config", lineterm="", n=3)
    return "".join(ln + "\n" for ln in d)


def h_sesslist(s, c):
    out = ["Maximum number of completed sessions: 10", "Maximum number of pending sessions: 5", "",
           "Name       State     User  Terminal", "---------- --------- ----- ---------"]
    out += [f"{n:<10} {'pending':<9} admin {'vty1' if n == s.eos_session else '-'}" for n in _sessions(s)]
    out += [f"{n:<10} {'completed':<9} admin -" for n in s.device.eos_done]
    return "\n".join(out) + "\n"


# =============================== errors / dispatch ===============================
def _tok(words: list[str], idx: int, base: int = 0) -> CliErr:
    """``idx`` indexes ``words``; ``base`` is how many tokens of the full line precede them (``do``, ``|``)."""
    return CliErr(f"% Invalid input (at token {base + idx}: '{words[idx] if idx < len(words) else ''}')\n")


def _fail(e: Err, words: list[str], base: int, shift: int) -> CliErr:
    if e.kind == "ambiguous":
        return CliErr("% Ambiguous command\n")
    if e.kind == "incomplete":
        return CliErr("% Incomplete command\n")
    return _tok(words, e.idx + shift, base)


def _pats_for(s: CliSession, priv: bool) -> list[Pat]:
    if s.mode in ("exec", "priv"):
        return [p for p in EXEC if (priv or "user" in p.ctxs) and "cfg" not in p.ctxs]
    k = _kind(s)
    cfg = [p for p in CFG if p.ctxs & {k, "*"} or "g" in p.ctxs or ("sess" in p.ctxs and s.eos_session)]
    return cfg + [p for p in EXEC if p.toks[0] == "show"]


def _dispatch(s: CliSession, line: str, base: int, pats: list[Pat], cfg: bool, priv: bool = True) -> str:
    words = line.split()
    if not words:
        return ""
    shift = int(cfg and words[0].lower() == "no")
    if shift and len(words) == 1:
        raise CliErr("% Incomplete command\n")
    try:
        pat, canon = _resolve(pats, words[shift:])
    except Err as e:
        if cfg and e.kind == "invalid" and (out := _shape_fallback(s, " ".join(words))) is not None:
            return out
        if not cfg and not priv and e.kind == "invalid":
            try:
                _resolve([p for p in EXEC if "cfg" not in p.ctxs], words)
                raise CliErr("% Invalid input (privileged mode required)\n") from None
            except Err:
                pass
        raise _fail(e, words, base, shift) from None
    c = Cmd(canon, bool(shift), line, [], base, shift, pat)
    s.last_h = pat.h
    try:
        for i, t in enumerate(pat.toks + (pat.toks[-1],) * max(0, len(canon) - len(pat.toks))):
            if t == "<if>" and i < len(canon):
                if (name := _canon_if(s, canon[i])) is None:
                    raise Bad(i)
                canon[i] = name
        return _run_handler(s, pat, c, cfg)
    except Bad as b:
        raise _tok(words, b.i + shift, base) from None
    except Incomplete:
        raise CliErr("% Incomplete command\n") from None


def _run_handler(s: CliSession, pat: Pat, c: Cmd, cfg: bool) -> str:
    jump = cfg and s.stack and pat in _CFGSET and not (pat.ctxs & {_kind(s), "*"})
    saved = (list(s.stack), s.mode, s.current_iface)
    if jump:
        s.stack.clear()
        s.dialect.sync(s)
    in_sess = cfg and s.eos_session is not None and pat in _CFGSET
    sess = _cand_of(s) if in_sess and pat.h not in _NOSWAP else None
    real = s.runcfg
    if sess is not None:   # a session edits its candidate text, never the sim
        s.runcfg, s.dry = sess.cand, True
    try:
        out = HANDLERS[pat.h](s, c)
    except BaseException:
        if jump:
            s.stack[:], s.mode, s.current_iface = saved
        raise
    finally:
        if sess is not None:
            s.runcfg, s.dry = real, False
    if jump and out:
        s.stack[:], s.mode, s.current_iface = saved
    if in_sess and pat.h not in _NOLOG and not out.startswith("%") and (pat.h != "exit" or saved[0]):
        _sessions(s)[(s.eos_session or "")].log.append(c.line)
    return out


def _shape_fallback(s: CliSession, stmt: str) -> str | None:
    """A statement config-gen can emit that the grammar has no rule for."""
    rc = s.runcfg
    shape = rc.match(stmt, s.stack) if rc else None
    if shape is None or s.eos_session:
        return None
    rc.feed(s.stack, stmt)
    s.dialect.sync(s)
    return ""


def _help(s: CliSession, text: str) -> str:
    pats = _pats_for(s, s.mode != "exec")
    words = text.split()
    partial = "" if not text or text[-1].isspace() else words.pop()
    try:
        cands, _ = _walk(pats, words)
    except Err as e:
        raise _tok(words, e.idx) from None
    rows = set()
    for p in cands:
        t = _slot(p, len(words))
        if t is not None and (t[0] != "<" and t.startswith(partial.lower()) or (t[0] == "<" and not partial)):
            rows.add("LINE" if t.endswith("...>") else "WORD" if t[0] == "<" else t)
    if not partial and any(all(_optional(t) for t in p.toks[len(words):]) for p in cands):
        rows.add("<cr>")
    return "".join(f"  {r}\n" for r in sorted(rows))


def run(s: CliSession, line: str) -> str:
    line = line.strip()
    if line in ("^Z", "\x1a"):
        line = "end" if s.mode.startswith("config") else ""
    if not line or line.startswith("!"):
        return ""
    try:
        if line.endswith("?"):
            return _help(s, line[:-1])
        head, sep, tail = line.partition("|")
        if sep and s.mode.startswith("config") and not re.match(r"(do|sh\w*)\b", head.strip()):
            head, sep = line, ""     # a `|` inside a config statement is part of it
        out = _exec(s, head, 0, s.mode != "exec") if s.mode in ("exec", "priv") else \
            _dispatch(s, head, 0, _pats_for(s, True), cfg=True)
        acl6.sync_cisco(s, "access-group", nd_permit=False)
        return _pipe(s, out, tail, len(head.split()) + 1) if sep else out
    except CliErr as e:
        return e.text


def _exec(s: CliSession, line: str, base: int, priv: bool) -> str:
    pats = [p for p in EXEC if (priv or "user" in p.ctxs) and "cfg" not in p.ctxs]
    return _dispatch(s, line, base, pats, cfg=False, priv=priv)


_PIPES = ("include", "exclude", "begin", "section", "json", "no-more")


def _pipe(s: CliSession, out: str, tail: str, base: int) -> str:
    words = tail.split()
    if not words:
        raise CliErr("% Incomplete command\n")
    hit = [k for k in _PIPES if k.startswith(words[0].lower())]
    if len(hit) != 1:
        raise CliErr(f"% Invalid input (at token {base}: '{words[0]}')\n")
    kind = hit[0]
    if kind == "no-more":
        return out
    if kind == "json":
        fn = JSON.get(getattr(s, "last_h", ""))
        if fn is None:
            raise CliErr("% This is an unconverted command\n")
        return json.dumps(fn(s), indent=4) + "\n"
    rx = tail.split(None, 1)[1] if len(words) > 1 else ""
    if not rx.strip():
        raise CliErr("% Incomplete command\n")
    try:
        pat = re.compile(rx.strip())
    except re.error:
        raise CliErr("% Invalid regular expression\n") from None
    lines = out.splitlines()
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


def h_conf(s, c):
    s.mode, s.current_iface, s.eos_session = "config", None, None
    s.stack.clear()
    return ""


def h_exit(s, c):
    if s.mode == "exec":
        return ""
    if s.mode == "priv":
        s.mode = "exec"
    elif s.stack:
        s.stack.pop()
        s.dialect.sync(s)
    else:   # a session stays pending
        s.mode, s.eos_session = "priv", None
    return ""


def h_end(s, c):
    s.stack.clear()
    s.mode, s.current_iface, s.eos_session = "priv", None, None
    return ""


def h_do(s, c):
    if len(c.w) < 2:
        raise Incomplete
    return _exec(s, c.line.split(None, 1 + c.shift)[1 + c.shift], c.base + 1 + c.shift, True)


def h_active(s, c):
    sess = _cand_of(s)
    rc = sess.cand if sess is not None and s.mode != "exec" else s.runcfg
    if not s.stack:
        return rc.text()
    ctx = tuple(t for _, t in s.stack)
    for i, cx, st in rc._parse():
        if cx == ctx[:-1] and st == ctx[-1]:
            return "".join(ln + "\n" for ln in rc.lines[i : _block_end(rc, i) + 1])
    return ""


# =============================== config handlers ==================================
def h_interface(s, c):
    if len(c.w) < 2:
        raise Incomplete
    name = _canon_if(s, c.w[1] + (c.w[2] if len(c.w) > 2 else ""))
    if name is None:
        raise Bad(1)
    if c.neg:
        return _negate(s, f"interface {name}")
    s.current_iface = name if name in s.device.interfaces else None
    _put(s, f"interface {name}", header=True)
    s.dialect.sync(s)
    return ""


def h_router(s, c):
    proto, rest = c.w[1], c.w[2:]
    if c.neg:
        return _negate(s, " ".join(c.w[:3]) if proto in ("ospf", "bgp", "isis") else " ".join(c.w))
    if proto == "ospf":
        if not rest:
            raise Incomplete
        if not (rest[0].isdigit() and 1 <= int(rest[0]) <= 65535):
            raise Bad(2)
        if len(rest) > 1 and len(rest) < 3:
            raise Incomplete
    if proto == "bgp":
        if not rest:
            raise Incomplete
        if not re.fullmatch(r"\d+(\.\d+)?", rest[0]) or int(rest[0].split(".")[0]) > 4294967295:
            raise Bad(2)
        have = [ln.split()[2] for ln in s.runcfg.lines if ln.startswith("router bgp ")]
        if have and have[0] != rest[0]:
            return f"% BGP is already running with AS number {have[0]}\n"
    if proto == "isis" and not rest:
        raise Incomplete
    _put(s, " ".join(c.w), header=True)
    s.dialect.sync(s)
    return ""


def h_vrfinst(s, c):
    if len(c.w) < 3:
        raise Incomplete
    if c.neg:
        return _negate(s, " ".join(c.w))
    _put(s, " ".join(c.w), header=True)
    s.dialect.sync(s)
    return ""


def h_vrf(s, c):
    """``vrf NAME``: a block inside ``router bgp``, a one-line statement on an interface (or ``management``)."""
    if s.stack and s.stack[0][1].startswith("router bgp"):
        if len(c.w) < 2:
            raise Incomplete
        del s.stack[1:]
        if c.neg:
            return _negate(s, f"vrf {c.w[1]}")
        _put(s, f"vrf {c.w[1]}", header=True)
        s.dialect.sync(s)
        return ""
    if c.neg:
        return _negate(s, "vrf")
    if len(c.w) < 2:
        raise Incomplete
    _put(s, f"vrf {c.w[1]}")
    return ""


def h_vlan(s, c):
    if len(c.w) < 2:
        raise Incomplete
    try:
        vs = sorted(_vlist(c.w[1]))
    except ValueError:
        raise Bad(1) from None
    if c.neg:
        for v in vs:
            _negate(s, f"vlan {v}")
            cfgsim.drop_vlan(s, v)
        return ""
    if len(vs) > 1 or not c.w[1].isdigit():
        for v in vs:   # ponytail: no multi-VLAN mode, each VLAN is created and the mode stays
            saved = list(s.stack)
            _put(s, f"vlan {v}", header=True)
            s.stack[:] = saved
        return ""
    _put(s, f"vlan {vs[0]}", header=True)
    s.dialect.sync(s)
    return ""


def h_mgmt(s, c):
    if len(c.w) < 2 or (c.w[1] == "api" and len(c.w) < 3):
        raise Incomplete
    if c.w[1] not in ("api", "ssh", "telnet", "console", "security", "defaults", "cli"):
        raise Bad(1)
    if c.neg:
        return _negate(s, " ".join(c.w))
    _put(s, " ".join(c.w), header=True)
    s.dialect.sync(s)
    return ""


def h_mlag(s, c):
    if c.neg:
        return _negate(s, "mlag configuration")
    _put(s, "mlag configuration", header=True)
    s.dialect.sync(s)
    return ""


def h_ace(s, c):
    off = 1 if c.w[0].isdigit() else 0
    if off and not 1 <= int(c.w[0]) <= 4294967295:
        raise Bad(0)
    w = c.w[off:]
    if len(w) < 2:
        raise Incomplete
    if w[0] != "remark":
        first = w[1].lower()
        if _kind(s) == "acl-std":
            try:
                IPv4Network(first, strict=False)
            except ValueError:
                if first not in ("any", "host") and _ipv4(first) is None:
                    raise Bad(off + 1) from None
        elif first not in _PROTOS and not first.isdigit():
            raise Bad(off + 1)
    stmt = " ".join(c.w)
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_acl(s, c):
    if len(c.w) < (4 if c.w[2:3] == ["standard"] else 3):
        raise Incomplete
    if c.neg:
        return _negate(s, " ".join(c.w))
    _put(s, " ".join(c.w), header=True)
    s.dialect.sync(s)
    return ""


def _addr(args: list[str], at: int) -> tuple[IPv4Interface, int]:
    """``A.B.C.D/nn`` or ``A.B.C.D M.M.M.M`` -> (interface, words used)."""
    try:
        if "/" in args[0]:
            return IPv4Interface(args[0]), 1
        if len(args) < 2:
            raise Incomplete
        if _ipv4(args[0]) is None:
            raise Bad(at)
        if not _mask_ok(args[1]):
            raise Bad(at + 1)
        return IPv4Interface(f"{args[0]}/{args[1]}"), 2
    except ValueError:
        raise Bad(at) from None


def h_ipaddr(s, c):
    args = c.w[2:]
    iface = _sim_if(s)
    dev = s.device

    def sync() -> None:
        if isinstance(dev, Router):
            dev.sync_connected_routes()

    if c.neg:
        if not args:
            if iface:
                iface.ips = []
            _del(s, "ip address")
        else:
            ip, used = _addr(args, 2)
            if iface:
                iface.ips = [i for i in iface.ips if i != ip]
            _del(s, " ".join(["ip address", str(ip), *args[used:]]), exact=True)
        sync()
        return ""
    if not args:
        raise Incomplete
    if args[0].lower() in ("dhcp", "virtual"):
        _put(s, " ".join(["ip address", *args]))
        return ""
    ip, used = _addr(args, 2)
    second = len(args) > used and args[used].lower() == "secondary"
    if len(args) > used and not second:
        raise Bad(2 + used)
    if iface:
        iface.ips = [*iface.ips, ip] if second and ip not in iface.ips else iface.ips if second else [ip, *iface.ips[1:]]
        sync()
    _put(s, f"ip address {ip}" + (" secondary" if second else ""))
    return ""


def _sim_if(s: CliSession):
    return None if getattr(s, "dry", False) else s.device.interfaces.get(s.current_iface or "")


def h_mtu(s, c):
    if c.neg:
        return _negate(s, "mtu")
    if len(c.w) < 2:
        raise Incomplete
    if not (c.w[1].isdigit() and 68 <= int(c.w[1]) <= 9214):
        raise Bad(1)
    _put(s, f"mtu {c.w[1]}")
    return ""


def h_switchport(s, c):
    """``no switchport`` makes the port routed (stored); plain ``switchport`` is the default and stores nothing."""
    if c.neg:
        _put(s, "no switchport")
    else:
        _del(s, "no switchport", exact=True)
    return ""


def h_iprouting(s, c):
    stmt = " ".join(c.w)
    if len(c.w) == 3:
        raise Incomplete
    if c.neg:
        _del(s, stmt, exact=True)
    else:
        _put(s, stmt)
    return ""


def h_ospfnet(s, c):
    try:
        IPv4Network(c.w[1], strict=False)
        if "/" not in c.w[1]:
            raise ValueError
    except ValueError:
        raise Bad(1) from None
    if not (c.w[3].isdigit() or _ipv4(c.w[3])):
        raise Bad(3)
    stmt = " ".join(c.w)
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_bgpnbr(s, c):
    peer = c.w[1]
    if not (_ipv4(peer) or re.fullmatch(r"[0-9a-fA-F:]*:[0-9a-fA-F:.]*", peer) or re.fullmatch(r"[A-Za-z][\w.-]*", peer)):
        raise Bad(1)
    if c.neg:
        return _negate(s, f"neighbor {peer}" if len(c.w) < 4 else f"neighbor {peer} remote-as {c.w[3]}")
    if len(c.w) < 4:
        raise Incomplete
    if not re.fullmatch(r"\d+(\.\d+)?", c.w[3]) or not 1 <= int(c.w[3].split(".")[0]) <= 4294967295:
        raise Bad(3)
    _put(s, f"neighbor {peer} remote-as {c.w[3]}")
    return ""


def h_bgpnet(s, c):
    try:
        (IPv6Network if ":" in c.w[1] else IPv4Network)(c.w[1], strict=False)
    except ValueError:
        raise Bad(1) from None
    stmt = " ".join(c.w)
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_af(s, c):
    if c.neg:
        return _negate(s, " ".join(c.w))
    if s.stack and s.stack[-1][1].startswith("address-family"):   # a sibling block replaces the open one
        s.stack.pop()
    _put(s, " ".join(c.w), header=True)
    s.dialect.sync(s)
    return ""


_RT_AF = ("evpn", "vpn-ipv4", "vpn-ipv6", "ipv4", "ipv6", "vpn")


def h_rt(s, c):
    rest = c.w[2:]
    af = [rest[0]] if rest and rest[0] in _RT_AF else []
    rt = rest[len(af):]
    if not rt:
        raise Incomplete
    if not _RD.fullmatch(rt[0]) or len(rt) > 1:
        raise Bad(2 + len(af) + (0 if not _RD.fullmatch(rt[0]) else 1))
    for d in ("import", "export") if c.w[1] == "both" else (c.w[1],):
        stmt = " ".join(["route-target", d, *af, rt[0]])
        _negate(s, stmt) if c.neg else _put(s, stmt)
    return ""


# ----- static routes ------------------------------------------------------------
def _vrf_known(s: CliSession, name: str) -> bool:
    return name in getattr(s.device, "vrfs", {}) or f"vrf instance {name}" in s.runcfg.lines


def h_iproute(s, c):
    dev = s.device
    vrf = c.w[3] if c.w[2:3] == ["vrf"] else None
    i = 4 if vrf else 2
    args = c.w[i:]
    if not args:
        raise Incomplete
    try:
        if "/" in args[0]:
            net, used = IPv4Network(args[0]), 1
        else:
            if len(args) < 2:
                raise Incomplete
            if _ipv4(args[0]) is None:
                raise Bad(i)
            if not _mask_ok(args[1]):
                raise Bad(i + 1)
            net, used = IPv4Network(f"{args[0]}/{args[1]}"), 2
    except ValueError:
        raise Bad(i) from None
    rest = args[used:]
    if not rest and not c.neg:
        raise Incomplete
    nh = ifname = None
    if rest:
        nh = _ipv4(rest[0])
        if nh is None and (ifname := "Null0" if rest[0].lower() == "null0" else _canon_if(s, rest[0])) is None:
            raise Bad(i + used)
    if len(rest) > 1 and not (rest[1].isdigit() and 1 <= int(rest[1]) <= 255):
        raise Bad(i + used + 1)
    if vrf and not _vrf_known(s, vrf):
        return f"% VRF {vrf} does not exist\n"
    table = None if getattr(s, "dry", False) else (dev.vrfs.get(vrf) if vrf and isinstance(dev, Router) else dev if isinstance(dev, Router) else None)
    if table is not None:
        same = [r for r in table.routes if r.source == "static" and r.prefix == net]
        if c.neg:
            gone = [r for r in same if (nh is None and ifname is None) or (nh and r.next_hop == nh)
                    or (ifname and r.iface_name == ifname)]
            table.routes = [r for r in table.routes if r not in gone]
        elif not any(r.next_hop == nh and r.iface_name == ifname for r in same):
            r = Route(net, nh, ifname, "static")   # ponytail: distance operand kept in the text, not honoured by the sim
            if vrf:
                table.install(r)
            else:
                table.routes.append(r)
    stmt = " ".join(["ip route", *([f"vrf {vrf}"] if vrf else []), str(net), *([ifname or rest[0]] if rest else []), *rest[1:]])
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
    if isinstance(dev, Router) and not getattr(s, "dry", False):
        if c.neg:
            dev.routes6 = [r for r in dev.routes6 if not (r.source == "static" and r.prefix == net6)]
        elif not any(r.source == "static" and r.prefix == net6 and r.next_hop == nh6 for r in dev.routes6):
            dev.add_static_route6(net6, nh6, iface_name=args[2] if len(args) > 2 else None)
    stmt = " ".join(["ipv6 route", *args])
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


# =============================== show / exec handlers =============================
def _up_name(secs: int) -> str:
    parts = [f"{n} {u}{'' if n == 1 else 's'}" for n, u in
             ((secs // 86400, "day"), (secs % 86400 // 3600, "hour"), (secs % 3600 // 60, "minute")) if n]
    return (", ".join(parts[:-1]) + " and " + parts[-1]) if len(parts) > 1 else (parts[0] if parts else "0 minutes")


def _sysmac(s: CliSession) -> str:
    return next((_mac(i.mac) for i in s.device.interfaces.values()), "0000.0000.0000")


def _version(s: CliSession) -> dict:
    up = int(s.net.now)
    return {"mfgName": "Arista", "modelName": "NetGeo-EOS (emulated)", "hardwareRevision": "", "serialNumber": "",
            "systemMacAddress": _sysmac(s), "hwMacAddress": _sysmac(s), "version": _target_version(s.runcfg) or "unknown",
            "architecture": "x86_64", "internalVersion": "emulated", "internalBuildId": "emulated",
            "imageFormatVersion": "1.0", "isIntlVersion": False, "bootupTimestamp": 0.0, "uptime": float(up),
            "memTotal": 2_000_000, "memFree": 1_500_000}


def h_version(s, c):
    v = _version(s)
    return (
        f"Arista {v['modelName']}\n"
        "NetGeo emulated console: no Arista image runs on this device.\n"
        f"Hardware version: {v['hardwareRevision']}\nSerial number: {v['serialNumber']}\n"
        f"Hardware MAC address: {v['hwMacAddress']}\nSystem MAC address: {v['systemMacAddress']}\n\n"
        f"Software image version: {v['version']}\nArchitecture: {v['architecture']}\n"
        f"Internal build version: {v['internalVersion']}\nInternal build ID: {v['internalBuildId']}\n"
        f"Image format version: {v['imageFormatVersion']}\n\n"
        f"Uptime: {_up_name(int(v['uptime']))}\nTotal memory: {v['memTotal']} kB\nFree memory: {v['memFree']} kB\n"
    )


def h_run(s, c):
    return s.runcfg.text()


def h_run_if(s, c):
    rc = s.runcfg
    if len(c.w) > 3:
        blk = _iface_block(rc, c.w[3])
        if blk is None:
            raise Bad(3)
        return "".join(ln + "\n" for ln in blk)
    out = []
    for i, ln in enumerate(rc.lines):
        if ln.startswith("interface "):
            out += [*rc.lines[i : _block_end(rc, i) + 1], "!"]
    return "".join(ln + "\n" for ln in out)


def h_startup(s, c):
    return getattr(s.device, "startup_config", None) or "! No startup-config\n"


def h_write(s, c):
    s.device.startup_config = s.runcfg.text()
    return "Copy completed successfully.\n"


def _view(s: CliSession) -> list[dict]:
    """Interfaces for the show tables: the sim's, then ones only the running config declares."""
    rc, dev = s.runcfg, s.device
    rows, seen = [], set()
    names = [(i.name, i) for i in dev.interfaces.values()]
    names += [(ln.split(None, 1)[1], None) for ln in rc.lines if ln.startswith("interface ")]
    for name, i in names:
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        blk = _iface_block(rc, name) or []
        virt = name.startswith(_VIRTUAL)
        ip = i.ips[0] if i is not None and i.ips else next(
            (IPv4Interface(b.split()[2]) for b in blk if re.fullmatch(r" +ip address \d\S+/\d+", b)), None)
        enabled = i.enabled if i is not None else not any(b.strip() == "shutdown" for b in blk)
        link = (enabled if virt else i.is_up) if i is not None else (enabled and virt)
        mtu = next((int(b.split()[1]) for b in blk if re.fullmatch(r" +mtu \d+", b)), None) or (
            65535 if name.startswith("Loopback") else i.cable.mtu if i is not None and i.cable else 1500)
        rows.append({
            "name": name, "sim": i, "ip": ip, "enabled": enabled, "up": bool(link), "mtu": mtu, "virtual": virt,
            "desc": next((b.strip().split(None, 1)[1] for b in blk if b.strip().startswith("description ")), ""),
            "routed": isinstance(dev, Router) or ip is not None or any(b.strip() == "no switchport" for b in blk),
            "status": "connected" if link else "disabled" if not enabled else "notconnect",
        })
    return rows


def _brief(s: CliSession) -> list[dict]:
    return [r for r in _view(s) if r["routed"] and not r["name"].startswith("Vxlan") and (r["sim"] is not None or r["ip"])]


def h_ipbrief(s, c):
    out = ["Interface         IP Address         Status       Protocol           MTU    Owner",
           "----------------- ------------------ ------------ -------------- ---------- -------"]
    for r in _brief(s):
        st = "up" if r["up"] else "admin down" if not r["enabled"] else "down"
        out.append(f"{r['name']:<17} {str(r['ip']) if r['ip'] else 'unassigned':<18} {st:<12} "
                   f"{'up' if r['up'] else 'down':<14} {r['mtu']:>10}")
    return "\n".join(out) + "\n"


def j_ipbrief(s) -> dict:
    return {"interfaces": {r["name"]: {
        "interfaceAddress": {"ipAddr": {"address": str(r["ip"].ip) if r["ip"] else "0.0.0.0",
                                        "maskLen": r["ip"].network.prefixlen if r["ip"] else 0}},
        "interfaceStatus": r["status"], "lineProtocolStatus": "up" if r["up"] else "down", "mtu": r["mtu"],
        "name": r["name"]} for r in _brief(s)}}


def _speed(i) -> str:
    bps = i.cable.bandwidth_bps if i is not None and i.cable else 0
    return {1e8: "100M", 1e9: "1G", 2.5e9: "2.5G", 1e10: "10G", 2.5e10: "25G", 4e10: "40G", 1e11: "100G"}.get(
        bps, f"{bps / 1e6:g}M" if bps else "auto")


def _phys(s: CliSession) -> list[dict]:
    return [r for r in _view(s) if r["name"].startswith(("Ethernet", "Management", "Port-Channel"))]


def _vlan_col(r: dict) -> str:
    i = r["sim"]
    if r["routed"] or i is None:
        return "routed" if r["routed"] else "1"
    return "trunk" if i.vlan_mode == "trunk" else str(i.access_vlan)


def h_ifstatus(s, c):
    out = ["Port       Name   Status       Vlan     Duplex Speed  Type            Flags Encapsulation"]
    for r in _phys(s):
        out.append(f"{_short(r['name']):<10} {r['desc'][:18]:<6} {r['status']:<12} {_vlan_col(r):<8} {'full':<6} "
                   f"{_speed(r['sim']):<6} {'':<15} {'':<5}")
    return "\n".join(x.rstrip() for x in out) + "\n"


def j_ifstatus(s) -> dict:
    return {"interfaceStatuses": {r["name"]: {
        "description": r["desc"], "interfaceStatus": r["status"], "linkStatus": r["status"],
        "duplex": "duplexFull", "bandwidth": int(r["sim"].cable.bandwidth_bps) if r["sim"] is not None and r["sim"].cable else 0,
        "vlanInformation": {"interfaceMode": "routed" if _vlan_col(r) == "routed" else "bridged",
                            "vlanId": int(_vlan_col(r)) if _vlan_col(r).isdigit() else 0}} for r in _phys(s)}}


def h_interfaces(s, c):
    want = c.w[2] if len(c.w) > 2 else None
    rows = [r for r in _view(s) if want is None or r["name"] == want]
    if want and not rows:
        raise Bad(2)
    out = []
    for r in rows:
        i = r["sim"]
        state = "up" if r["up"] else "administratively down" if not r["enabled"] else "down"
        mac = _mac(i.mac) if i is not None else "0000.0000.0000"
        out += [
            f"{r['name']} is {state}, line protocol is {'up' if r['up'] else 'down'} ({r['status']})",
            f"  Hardware is {'Loopback' if r['name'].startswith('Loopback') else 'Ethernet'}, address is {mac} (bia {mac})",
            *([f"  Description: {r['desc']}"] if r["desc"] else []),
            *([f"  Internet address is {r['ip']}", "  Broadcast address is 255.255.255.255"] if r["ip"] else []),
            f"  IP MTU {r['mtu']} bytes , BW {int(i.cable.bandwidth_bps / 1000) if i is not None and i.cable else 0} kbit",
        ]
        if i is not None:
            k = i.counters
            out += [f"     {k.rx_frames} packets input, {k.rx_bytes} bytes",
                    f"     {k.tx_frames} packets output, {k.tx_bytes} bytes",
                    (f"     {k.drops_queue} output drops (queue), {k.drops_loss} lost on the link, "
                     f"{k.drops_mtu} over MTU, {k.drops_down} while down")]
    return "\n".join(out) + "\n" if out else ""


_LEGEND = (
    "Codes: C - connected, S - static, K - kernel, \n"
    "       O - OSPF, IA - OSPF inter area, E1 - OSPF external type 1,\n"
    "       E2 - OSPF external type 2, N1 - OSPF NSSA external type 1,\n"
    "       N2 - OSPF NSSA external type2, B - Other BGP Routes,\n"
    "       B I - iBGP, B E - eBGP, R - RIP, I L1 - IS-IS level 1,\n"
    "       I L2 - IS-IS level 2, O3 - OSPFv3, A B - BGP Aggregate,\n"
    "       A O - OSPF Summary, NG - Nexthop Group Static Route,\n"
    "       V - VM, M - Martian,\n"
    "       DH - DHCP client installed default route,\n"
    "       DP - Dynamic Policy Route, L - VRF Leaked,\n"
    "       G  - gRIBI, RC - Route Cache Route\n"
)
_CODE = {"connected": "C", "static": "S", "ospf": "O", "isis": "I L2", "ebgp": "B E", "ibgp": "B I", "rip": "R",
         "vpnv4": "B I"}


def h_route(s, c):
    dev = s.device
    if not isinstance(dev, Router) or (isinstance(dev, Switch) and "ip routing" not in s.runcfg.lines):
        return "! IP routing not enabled\n"  # EOS ships `no ip routing` (N-02)
    vrf = c.w[4] if len(c.w) > 4 else None
    sel = c.w[3] if len(c.w) == 4 else None  # `show ip route <prefix|address|protocol>` (N-36)
    if vrf:
        if not _vrf_known(s, vrf):
            return f"% VRF {vrf} does not exist\n"
        rows = [dict(r) for r in dev.vrf_route_rows(vrf)]
    else:
        rows = [dict(r) for r in dev.route_table_rows() if r["active"]]
    ents = sorted(((_CODE.get(r["source"], "?"), IPv4Network(r["prefix"]), r) for r in rows),
                  key=lambda e: (int(e[1].network_address), e[1].prefixlen))

    def line(code: str, net: IPv4Network, r: dict) -> str:
        pre = f" {code:<9}{net}"
        if r["source"] == "connected" or (r["next_hop"] is None and r["iface"]):
            return f"{pre} is directly connected, {r['iface']}"
        via = f" via {r['next_hop']}" if r["next_hop"] else ""
        return f"{pre} [{r['ad']}/{r['metric']}]{via}" + (f", {r['iface']}" if r["iface"] else "")

    if sel in ("connected", "static", "ospf", "isis", "rip", "bgp"):
        ents = [e for e in ents if e[2]["source"].endswith(sel)]
    elif sel:
        try:
            want = IPv4Network(sel, strict=False)
        except ValueError:
            raise Bad(3) from None
        if "/" in sel:
            ents = [e for e in ents if e[1] == want]
        else:  # an address: the longest match, like the forwarding lookup
            ents = sorted((e for e in ents if want.network_address in e[1]), key=lambda e: e[1].prefixlen)[-1:]
    dflt = [e for e in ents if e[1].prefixlen == 0]
    out = [f"VRF: {vrf or 'default'}", _LEGEND.rstrip("\n"), ""]
    out.append("Gateway of last resort:" if dflt else "Gateway of last resort is not set")
    out += [line(*e) for e in dflt]
    out.append("")
    out += [line(*e) for e in ents if e[1].prefixlen]
    return "\n".join(out) + "\n"


def h_ospf_nbr(s, c):
    proc = s._proc("ospf")
    if proc is None:
        return ""
    out = ["Neighbor ID     Instance VRF      Pri State                  Dead Time   Address         Interface"]
    for n in proc.neighbor_rows():
        out.append(f"{n['router_id']:<15} {getattr(proc, 'pid', 1):<8} {'default':<8} {n['priority']:>3} "
                   f"{_vs.ospf_state(n):<22} {_vs.ospf_dead(s, proc, n):<11} {n['ip']:<15} {n['iface']}")
    return "\n".join(out) + "\n"


def h_ospf_nbr_detail(s, c):
    proc = s._proc("ospf")
    if proc is None:
        return ""
    out = []
    for n in proc.neighbor_rows():
        out += [f"Neighbor {n['router_id']}, instance {getattr(proc, 'pid', 1)}, VRF default, interface address {n['ip']}",
                f"  In area {n['area']} interface {n['iface']}",
                f"  Neighbor priority is {n['priority']}, State is {str(n['state']).upper()}",
                "  Options is E", f"  Dead timer is due in {proc.dead_for(n['iface']):g} seconds"]
    return "\n".join(out) + "\n"


def h_ospf_if(s, c):
    proc = s._proc("ospf")
    return iosxe.cfgsim.ospf_interfaces(proc, c.w[-1] == "brief") if proc else ""


_BGP_STATE = {"open-sent": "OpenSent", "open-confirm": "OpenConf", "established": "Estab"}


def h_bgp_sum(s, c):
    proc = s._proc("bgp")
    rc = s.runcfg
    cfg_as = next((ln.split()[2] for ln in rc.lines if ln.startswith("router bgp ")), None)
    if proc is None and cfg_as is None:
        return "BGP inactive\n"
    if proc is not None:
        rid, asn = proc.router_id, proc.asn
        peers = [(p["neighbor"], p["remote_as"], p["state"], p["prefixes_received"]) for p in proc.summary_rows()]
    else:
        i = rc.lines.index(f"router bgp {cfg_as}")
        blk = rc.lines[i : _block_end(rc, i) + 1]
        rid = next((ln.split()[1] for ln in blk if ln.startswith("   router-id ")), s.device.name)
        asn = cfg_as
        peers = [(m[1], m[2], "Idle", 0) for ln in blk if (m := re.fullmatch(r"   neighbor (\S+) remote-as (\d+)", ln))]
    out = ["BGP summary information for VRF default", f"Router identifier {rid}, local AS number {asn}",
           "Neighbor Status Codes: m - Under maintenance",
           "  Neighbor         V AS           MsgRcvd   MsgSent  InQ OutQ  Up/Down State   PfxRcd PfxAcc"]
    for nb, ras, st, pfx in peers:
        est = str(st).lower() == "established"
        row = f"  {nb:<16} 4 {ras:<11} {0:>8} {0:>9} {0:>4} {0:>4} {'00:00:00' if est else 'never':<8} "
        out.append(row + (f"Estab   {pfx:>6} {pfx:>6}" if est else _BGP_STATE.get(str(st), str(st).capitalize())))
    return "\n".join(out) + "\n"


def _vlan_table(s: CliSession) -> dict[int, tuple[str, list[str]]]:
    rc, dev = s.runcfg, s.device
    names: dict[int, str | None] = {1: "default"}
    for _, ctx, st in rc._parse():
        if not ctx and (m := re.fullmatch(r"vlan (\d+)", st)):
            names.setdefault(int(m[1]), None)
        elif len(ctx) == 1 and st.startswith("name ") and (m := re.fullmatch(r"vlan (\d+)", ctx[0])):
            names[int(m[1])] = st.split(None, 1)[1]
    ports: dict[int, list[str]] = {}
    if isinstance(dev, Switch):
        routed = getattr(dev, "is_routed", lambda _i: False)
        for i in dev.interfaces.values():  # switchports only: not routed ports, SVIs, loopbacks or LAG members (N-02)
            if i.vlan_mode == "access" and not (i.virtual or i.broadcast or i.lag_parent is not None or routed(i)):
                ports.setdefault(i.access_vlan, []).append(i.name)
    for v in ports:
        names.setdefault(v, None)
    return {v: (names[v] or f"VLAN{v:04d}", ports.get(v, [])) for v in sorted(names)}


def h_showvlan(s, c):
    out = ["VLAN  Name                             Status    Ports",
           "----- -------------------------------- --------- -------------------------------"]
    for v, (nm, ports) in _vlan_table(s).items():
        row, lines = "", []
        for p in (_short(p) for p in ports):   # EOS wraps the Ports column at its 31-character width, continuation lines stay in that column
            if row and len(row) + len(p) + 2 > 31:
                lines.append(row + ",")
                row = ""
            row = f"{row}, {p}" if row else p
        lines.append(row)
        out.append(f"{v:<5} {nm:<32} {'active' if v not in getattr(s.device, 'suspended_vlans', ()) else 'suspended':<9} {lines[0]}".rstrip())
        out += [f"{'':<49}{ln}" for ln in lines[1:]]
    return "\n".join(out) + "\n"


def j_vlan(s) -> dict:
    return {"vlans": {str(v): {"name": nm, "dynamic": False, "status": "active",
                               "interfaces": {p: {"privatePromoted": False, "blocked": None} for p in ports}}
                      for v, (nm, ports) in _vlan_table(s).items()}, "sourceDetail": ""}


def h_arp(s, c):
    dev = s.device
    out = ["Address         Age (sec)  Hardware Addr   Interface"]
    for ip, (mac, ifname) in sorted(getattr(dev, "arp_table", {}).items(), key=lambda kv: str(kv[0])):
        out.append(f"{ip!s:<15} {'0:00:00':>9}  {_mac(mac):<14}  {ifname}")
    return "\n".join(out) + "\n"


def h_lldp(s, c):
    rows = [(i, i.peer()) for i in s.device.interfaces.values() if i.peer() is not None]
    t = int(s.net.now)
    out = [f"Last table change time   : {t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d} ago",
           f"Number of table inserts  : {len(rows)}", "Number of table deletions: 0", "Number of table drops    : 0",
           "Number of table age-outs : 0", "", "Port       Neighbor Device ID               Neighbor Port ID           TTL"]
    out += [f"{_short(i.name):<10} {p.device.name:<32} {p.name:<26} {120}" for i, p in rows]
    return "\n".join(out) + "\n"


JSON = {"version": _version, "ipbrief": j_ipbrief, "ifstatus": j_ifstatus, "showvlan": j_vlan}


def _after(c: Cmd) -> list[str]:
    """Words after ``ping|traceroute [vrf X] [ip|ipv6]``."""
    i = 1
    if c.w[i] == "vrf":
        i += 2
    if c.w[i:i + 1] in (["ip"], ["ipv6"]):
        i += 1
    return c.w[i:]


def h_ping(s, c):
    dst_tok, *rest = _after(c)
    dst = _dst(s, dst_tok)
    if dst is None:
        return f"ping: unknown host {dst_tok}\n"
    opt = [w.lower() for w in rest]

    def num(key: str, default: int) -> int:
        return int(opt[opt.index(key) + 1]) if key in opt[:-1] and opt[opt.index(key) + 1].isdigit() else default

    count, size = num("repeat", 5), num("size", 72)
    try:
        d = s.net.ping(s.device.name, dst, count=count).as_dict()
    except ValueError:
        return "connect: Network is unreachable\n"
    out = [f"PING {dst} ({dst}) {size}({size + 28}) bytes of data."]
    out += [f"{size + 8} bytes from {dst}: icmp_seq={n} ttl=64 time={ms:.3f} ms" for n, ms in enumerate(d["rtts_ms"], 1)]
    bad = sum("unreach" in e for e in d["errors"])
    out += [f"From {next((i.ips[0].ip for i in s.device.interfaces.values() if i.ips), dst)} icmp_seq={n} Destination Host Unreachable"
            for n in range(d["received"] + 1, d["received"] + bad + 1)]
    out += ["", f"--- {dst} ping statistics ---",
            (f"{d['sent']} packets transmitted, {d['received']} received, {f'+{bad} errors, ' if bad else ''}"
             f"{d['loss_pct']:g}% packet loss, time {max(0, d['sent'] - 1) * 1000}ms")]
    if d["rtts_ms"]:
        sd = statistics.pstdev(d["rtts_ms"])
        out.append(f"rtt min/avg/max/mdev = {d['min_ms']:.3f}/{d['avg_ms']:.3f}/{d['max_ms']:.3f}/{sd:.3f} ms")
    return "\n".join(out) + "\n"


def h_trace(s, c):
    dst = _dst(s, _after(c)[0])
    if dst is None:
        return f"traceroute: unknown host {_after(c)[0]}\n"
    try:
        tr = s.net.traceroute(s.device.name, dst).as_dict()
    except ValueError:
        return "connect: Network is unreachable\n"
    out = [f"traceroute to {dst} ({dst}), 30 hops max, 60 byte packets"]
    for h in tr["hops"]:
        if h["address"] is None:
            out.append(f"{h['hop']:>2}  * * *")
        else:
            ms = f"{h['rtt_ms']:.3f} ms"
            out.append(f"{h['hop']:>2}  {h['address']} ({h['address']})  {ms}  {ms}  {ms}")
    return "\n".join(out) + "\n"


def start(s: CliSession) -> None:
    """A device without a config-gen render still gets a config to edit and show."""
    s.eos_session, s.dry, s.last_h = None, False, ""
    if s.runcfg is None:
        s.runcfg = RunningConfig(f"!\nhostname {s.device.name}\n!\nend\n", (), "!", "end", ("no",))


# handlers whose grammar and text are the same as IOS-XE's are shared; the EOS-specific ones above win
_SHARED = ("noop", "ghost", "cfg", "hostname", "desc", "shut", "vname", "rid", "rd", "rmap", "swmode", "swaccess",
           "swnative", "swtrunk", "ipv6addr")
HANDLERS = {"aceno": iosxe.h_aceno, **{n: getattr(iosxe, "h_" + n) for n in _SHARED},
            **{k[2:]: v for k, v in globals().items() if k.startswith("h_") and callable(v)}}


# =============================== RC24 N-17: common show commands over vshow ==========================
from engine.netstack.cli import vshow as _vs

EXEC[:0] = _pats([
    ("show ip bgp", "x_ebgp", "user"), ("show bgp ipv4 unicast", "x_ebgp", "user"), ("show ip bgp <addr>", "x_bgp_pfx", "user"),
    ("show ip bgp neighbors", "x_bgp_nbr", "user"), ("show ip bgp neighbors <peer>", "x_bgp_nbr", "user"),
    ("show ip bgp neighbors <peer> advertised-routes", "x_ebgp_adj", "user"),
    ("show ip bgp neighbors <peer> received-routes", "x_ebgp_adj", "user"), ("show ip bgp neighbors <peer> routes", "x_ebgp_adj", "user"),
    ("show mac address-table", "x_emac", "user"), ("show mac address-table dynamic", "x_emac", "user"),
    ("show mac address-table count", "x_mac", "user"),
    ("show spanning-tree", "x_estp", "user"), ("show spanning-tree summary", "x_stp_sum", "user"),
    ("show interfaces trunk", "x_iftrunk", "user"), ("show interfaces switchport", "x_ifsw", "user"),
    ("show interfaces <if> switchport", "x_ifsw", "user"), ("show interfaces description", "x_ifdesc", "user"),
    ("show interfaces counters", "x_ifcnt", "user"),
    ("show ip interface", "x_ipif", "user"), ("show ip interface <if>", "x_ipif", "user"),
    ("show port-channel summary", "x_epo", "user"), ("show port-channel", "x_epo", "user"), ("show lacp neighbor", "x_elacp", "user"),
    ("show ip ospf database", "x_ospfdb", "user"), ("show ip ospf", "x_eospf", "user"),
    ("show vrrp", "x_vrrp", "user"), ("show vrrp brief", "x_vrrp", "user"),
    ("show mlag", "x_mlag", "user"), ("show vxlan vtep", "pass_vtep", "user"),
    ("show clock", "x_clock", "user"), ("show logging", "x_logging", "user"), ("show inventory", "x_inventory", "user"),
    ("show environment <rest...>", "x_env", "user"), ("show processes <rest...>", "x_proc", "user"), ("show users", "x_users", "user"),
    ("show ntp status", "x_ntp", "user"), ("show ntp associations", "x_ntp", "user"), ("show snmp", "x_snmp", "user"),
    ("show ip route summary", "x_rsum", "user"), ("show ip access-lists", "acls", "user"), ("show ip access-lists <name>", "acls", "user"),
    ("show ip prefix-list", "x_plist", "user"), ("show ip prefix-list <name>", "x_plist", "user"),
    ("show route-map", "x_rmap", "user"), ("show route-map <name>", "x_rmap", "user"),
    ("show hostname", "x_host", "user"), ("show uptime", "x_uptime", "user"), ("show boot-config", "x_boot", "user"),
    ("show ipv6 route", "pass", "user"), ("show ipv6 interface brief", "pass", "user"),
    ("clear counters", "x_clrcnt", "priv"), ("clear counters <if>", "x_clrcnt", "priv"),
    ("clear ip bgp <peer>", "x_clrbgp", "priv"), ("clear ip bgp <peer> soft <rest...>", "x_clrbgp", "priv"),
    ("clear arp-cache", "x_clrarp", "priv"), ("clear mac address-table dynamic", "x_clrmac", "priv"),
])
CFG[:0] = _pats([("spanning-tree <rest...>", "cfg", "g"), ("ip prefix-list <name> <rest...>", "x_plistcfg", "g")])


def h_x_ebgp(s, c):
    return _vs.eos_bgp_table(s)


def h_x_ebgp_adj(s, c):
    if _vs.proc(s, "bgp") is None:
        return "% BGP inactive\n"
    rows = _vs.bgp_adj(s, c.w[-2], out=c.w[-1] == "advertised-routes")
    return "% No such neighbor\n" if rows is None else _vs.eos_bgp_table(s, rows)


def h_x_emac(s, c):
    return _vs.ios_mac_table(s, eos=True)


def h_x_estp(s, c):
    return _vs.ios_stp(s, None, next((ln.split()[2] for ln in s.runcfg.lines if re.fullmatch(r"spanning-tree mode \S+", ln)), "mstp"), eos=True)


def h_x_epo(s, c):
    return _vs.eos_portchannel(s, s.net.now)


def h_x_elacp(s, c):
    return iosxe.cfgsim.ios_lacp_neighbor(s.device, s.net.now, s.net)


def h_x_eospf(s, c):
    return iosxe.h_ospf_sum(s, c) or ""


def h_x_mlag(s, c):
    on = any(ln.startswith("mlag configuration") for ln in s.runcfg.lines)
    return ("MLAG Configuration:\ndomain-id           :                   \nlocal-interface     :                   \n"
            "peer-address        :           0.0.0.0\npeer-link           :                   \n\nMLAG Status:\n"
            f"state               :          {'Inactive' if on else 'Disabled'}\nnegotiation status  :                   \n"
            "peer-link status    :                   \nlocal-int status    :                   \nsystem-id           : 00:00:00:00:00:00\n")


def h_pass_vtep(s, c):
    return s._cisco_show("show vxlan vtep")


def h_x_rsum(s, c):
    dev = s.device
    rows = dev.route_table_rows() if hasattr(dev, "route_table_rows") else []
    n = {k: sum(1 for r in rows if r["source"] in ks) for k, ks in
         (("connected", ("connected",)), ("static", ("static",)), ("ospf", ("ospf",)), ("bgp", ("ebgp", "ibgp")), ("isis", ("isis",)))}
    return ("VRF: default\n   Route Source                                Number Of Routes\n"
            "------------------------------------- -------------------------\n"
            + "".join(f"   {k:<38}{v}\n" for k, v in n.items()) + f"\n   Total Routes                          {len(rows)}\n")


def h_x_host(s, c):
    return f"Hostname: {hostname(s)}\nFQDN:     {hostname(s)}\n"


def h_x_uptime(s, c):
    return f" {_vs.clock_text(s, 'junos')[11:19]} up {_vs.duration(_vs.uptime(s))},  1 user,  load average: 0.10, 0.10, 0.10\n"


def h_x_boot(s, c):
    return "Software image: flash:/EOS.swi\nConsole speed: (not set)\nAboot password (encrypted): (not set)\nMemory test iterations: (not set)\n"


HANDLERS.update({k[2:]: v for k, v in globals().items() if k.startswith(("h_x_", "h_pass_")) and callable(v)})
HANDLERS.update({k: v for k, v in iosxe.HANDLERS.items() if k.startswith("x_") and k not in HANDLERS})
HANDLERS.setdefault("acls", iosxe.h_acls)
HANDLERS.setdefault("pass", iosxe.h_pass)
