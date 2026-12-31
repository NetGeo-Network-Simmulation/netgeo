"""Cisco NX-OS console depth (founder plan C9): prompts, ``feature`` gating, interface-level OSPF, BGP neighbor blocks,
checkpoint / rollback, show tables.

An emulated dialect over the sim tables; no NX-OS image runs (the registry keeps ``byoi_kind`` null, oracle ``batfish``).
It serves ``nos == "nxos"`` (config-gen's ``cisco_nxos.j2``, pinned to NX-OS 10.6(4)M in ``config-gen/targets.yaml``). The
running config is the text config-gen rendered for the node; typed commands are mirrored into it by the IOS-XE helpers
(:mod:`engine.netstack.cli.iosxe`, 2-space block indent here, ``NxosDialect.step``) and the command loop is the shared
:mod:`engine.netstack.cli.ciscofam`. Sim effects (interface addresses, ``shutdown``, global static routes) come from one
place, ``ciscofam.apply_diff``, after every accepted config command and after a rollback.

Commands, with the Cisco source for each family (facts only, read 2026-10-31; the 10.6(x) CLI guide pages were not
reachable by URL, so the nearest published pages are cited and the release is the one of the registry):
- ``configure terminal``, ``end``, ``exit``, prompts ``switch#`` / ``switch(config)#`` / ``(config-if)#`` / ``(config-router)#`` /
  ``(config-router-af)#`` / ``(config-router-neighbor)#``: Cisco Nexus 9000 Fundamentals Configuration Guide, "Using the
  Command-Line Interface" (https://www.cisco.com/c/en/us/td/docs/dcn/nx-os/nexus9000/102x/configuration/fundamentals/
  cisco-nexus-9000-nx-os-fundamentals-configuration-guide-102x/m-using-the-command-line-interface.html), NOT fetched.
- ``feature ospf|bgp|isis|hsrp|interface-vlan|lacp``, ``no feature``: a command of a disabled feature is absent from the parse tree
  (https://www.cisco.com/c/en/us/td/docs/switches/datacenter/nexus9000/sw/9-x/unicast/configuration/guide/l3_cli_nxos/l3_ospf.html:
  "feature ospf" enables OSPFv2; read 2026-10-31).
- ``router ospf <tag>`` + interface ``ip router ospf <tag> area <area>`` (areas print in dotted decimal): same OSPFv2 chapter, and the
  10.2 chapter https://www.cisco.com/c/en/us/td/docs/dcn/nx-os/nexus3600/102x/configuration/unicast/
  b-cisco-nexus-3600-nx-os-unicast-routing-configuration-guide-102x/m-configuring-ospfv2.html (read 2026-10-31).
- ``router bgp <asn>`` / ``neighbor <ip>`` (+ ``remote-as`` enters the neighbor mode) / ``address-family ipv4 unicast``: Cisco Nexus
  9000 Series NX-OS Unicast Routing Configuration Guide, "Configuring Basic BGP" (same 9-x/10-x guide family, chapter not fetched).
- ``show running-config [ospf|bgp|interface X|vlan|vrf]``, ``show ip route``, ``show ip interface brief``, ``show interface brief``,
  ``show ip ospf neighbors``, ``show bgp ipv4 unicast summary``, ``show feature``: Nexus 9000 command references per chapter
  (examples in the OSPFv2 / BGP chapters above); shapes are replicas over the sim tables.
- ``copy running-config startup-config``, ``checkpoint NAME``, ``rollback running-config checkpoint NAME``, ``show checkpoint``: Nexus
  9000 System Management Configuration Guide, "Working with Configuration Files" / "Rollback" (not fetched).
- release: https://www.cisco.com/c/en/us/td/docs/dcn/nx-os/nexus9000/106x/release-notes/cisco-nexus-9000-nxos-release-notes-1064M.html

UNVERIFIED (field memory, no primary page read): every error wording (``% Invalid command at '^' marker.``, ``% Incomplete command
at '^' marker.``, ``% Ambiguous command at '^' marker.``); ``interface Vlan10`` without ``feature interface-vlan`` answering plain
invalid; ``neighbor X remote-as N`` on one line entering the neighbor mode; every sub-mode prompt except the ones the task lists;
``Enter configuration commands...`` after ``configure terminal``; the exact column layout of ``show ip route`` / ``show ip
interface brief`` / ``show interface brief`` / ``show ip ospf neighbors`` / ``show bgp ipv4 unicast summary`` / ``show feature`` /
``show checkpoint summary``; the ping / traceroute text; the rollback progress lines and its error for an unknown checkpoint; the
duplicate-checkpoint error; ``No startup-config`` text; ``no feature`` purging exactly the statements listed in ``_PURGE``.

Deliberate simplifications (``ponytail:``):
- show output is a shape replica over the sim tables: no OSPF dead timer or DR role, BGP counters / uptime (printed 0 / never);
- OSPF / BGP / VRF / VLAN / HSRP statements change the running config only; sim effects are interface addresses, ``shutdown`` and
  global ``ip route`` (a ``vrf context`` route stays in the text); ``vrf member`` does not wipe the interface address as a device does;
- no ``interface Ethernet1/1-4`` ranges, ``vrf`` blocks inside ``router bgp``, ``configure session`` / ``configure replace``, ``?`` descriptions
  beyond the keyword list, ``| json`` / ``| xml``; a new statement is appended at the end of its block;
- a checkpoint is a copy of the running-config text; rollback replaces the text and pushes the address / shutdown / static-route
  difference into the sim (it is "atomic" only in that there is no partial failure to model).
"""
from __future__ import annotations

import re
from ipaddress import IPv4Address, IPv4Network, ip_address
from typing import TYPE_CHECKING

from engine.netstack.cli import cfgsim, ciscofam, eos, iosxe
from engine.netstack.cli.ciscofam import (
    Family,
    apply_diff,
    route_rows,
    uptime,
    view,
)
from engine.netstack.cli.iosxe import (
    _RD,
    Bad,
    Incomplete,
    _block_end,
    _del,
    _dst,
    _iface_block,
    _ipv4,
    _mac,
    _negate,
    _pats,
    _put,
    _words,
    hostname,
)
from engine.netstack.cli.runcfg import RunningConfig

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession

FEATURES = ("bfd", "bgp", "eigrp", "hsrp", "interface-vlan", "isis", "lacp", "nat", "ospf", "pim", "udld", "vpc", "vrrp")
# feature -> (regex of top-level statements that go with their block, regex of nested statements that go)
_PURGE = {
    "ospf": (r"router ospf .*", r"ip router ospf .*|ip ospf .*"),
    "bgp": (r"router bgp .*", None),
    "isis": (r"router isis .*", r"ip router isis .*|isis .*|medium p2p"),
    "interface-vlan": (r"interface [Vv]lan\d+", None),
    "lacp": (None, r"channel-group .*"),
    "hsrp": (None, r"hsrp \d+"),
}
# handler -> the feature its commands need (a disabled feature leaves them out of the parse tree)
NEEDS = {
    "router_ospf": "ospf", "ifospf": "ospf", "ifospfgen": "ospf", "show_ospf": "ospf", "run_ospf": "ospf",
    "router_bgp": "bgp", "show_bgp": "bgp", "run_bgp": "bgp", "ghost_ospf": "ospf", "ghost_bgp": "bgp",
    "router_isis": "isis", "ifisis": "isis", "hsrpblk": "hsrp", "chgrp": "lacp",
}

_GHOST_EXEC = _words(
    "attach bash cd clear cli clock copy-from debug delete dir echo find format install load "
    "mkdir mount move pwd reload run-script send ssh telnet test tracepath tail terminal where zip"
)
_GHOST_SHOW = _words(
    "accounting aclmgr banner boot cdp clock cores environment hardware inventory lldp logging mac module ntp "
    "platform policy-map port-channel processes queuing snmp spanning-tree system tech-support users vpc vrf"
)
_GHOST_SHOW_IP = _words("access-lists adjacency dhcp eigrp igmp interface mroute pim prefix-list rip traffic")

EXEC = _pats([
    ("exit", "exit", "u"), ("logout", "exit", "u"),
    ("configure", "conf", "u"), ("configure terminal", "conf", "u"),
    ("show version", "version", "u"), ("show hostname", "show_hostname", "u"), ("show feature", "show_feature", "u"),
    ("show running-config", "run", "u"), ("show running-config all", "run", "u"),
    ("show running-config ospf", "run_ospf", "u"), ("show running-config bgp", "run_bgp", "u"),
    ("show running-config interface", "run_sec", "u"), ("show running-config interface <if>", "run_if", "u"),
    ("show running-config vlan", "run_sec", "u"), ("show running-config vrf", "run_sec", "u"),
    ("show startup-config", "startup", "u"),
    ("show ip route", "route", "u"), ("show ip route vrf <name>", "route", "u"),
    ("show ip route <name>", "route", "u"),
    ("show ip interface brief", "ipbrief", "u"),
    ("show interface brief", "ifbrief", "u"), ("show interface <if>", "interface_", "u"),
    ("show ip ospf neighbors", "show_ospf", "u"),
    ("show bgp ipv4 unicast summary", "show_bgp", "u"), ("show ip bgp summary", "show_bgp", "u"),
    ("show vlan", "showvlan", "u"), ("show vlan brief", "showvlan", "u"),
    ("show ip arp", "arp", "u"),
    ("show checkpoint summary", "cp_summary", "u"), ("show checkpoint <name>", "cp_show", "u"),
    ("ping <dst> <rest...>", "ping", "u"), ("traceroute <dst> <rest...>", "trace", "u"),
    ("copy running-config startup-config", "write", "u"), ("copy <rest...>", "ghost", "u"), ("write memory", "write", "u"),
    ("checkpoint <name> <rest...>", "checkpoint", "u"),
    ("rollback running-config checkpoint <name> <rest...>", "rollback", "u"),
    ("terminal <rest...>", "noop", "u"),
    *[(f"{g} <rest...>", "ghost", "u") for g in _GHOST_EXEC],
    *[(f"show {g} <rest...>", "ghost", "u") for g in _GHOST_SHOW],
    *[(f"show ip {g} <rest...>", "ghost", "u") for g in _GHOST_SHOW_IP],
    ("show bgp <rest...>", "ghost_bgp", "u"), ("show ip bgp <rest...>", "ghost_bgp", "u"), ("show ip ospf <rest...>", "ghost_ospf", "u"),
])

_GLOBAL_GEN = _words(
    "aaa banner boot cdp class-map clock cli copp errdisable hardware line logging lldp mac monitor mpls ntp policy-map "
    "radius-server role snmp-server spanning-tree system tacacs-server telnet username ssh vtp"
)
_IP_GEN = _words(
    "access-list as-path community-list dhcp domain-list domain-name extcommunity-list host icmp igmp name-server pim "
    "prefix-list radius sla ssh tacacs"
)
_IF_GEN = _words(
    "bandwidth beacon cdp delay duplex encapsulation flowcontrol link load-interval lldp logging negotiate service-policy snmp speed "
    "spanning-tree storm-control udld vpc"
)
_IF_IP = _words("access-group arp directed-broadcast dhcp forward helper-address igmp pim port-unreachable proxy-arp redirects unreachables verify")
_OSPF_GEN = _words(
    "area auto-cost bfd default-information distance graceful-restart log-adjacency-changes max-lsa max-metric "
    "maximum-paths name-lookup passive-interface redistribute summary-address timers"
)
_BGP_GEN = _words("bestpath client-to-client confederation enforce-first-as graceful-restart log-neighbor-changes maxas-limit reconnect-interval timers")
_BGP_AF_GEN = _words("additional-paths aggregate-address client-to-client dampening maximum-paths nexthop redistribute")
_NBR_GEN = _words("bfd capability ebgp-multihop local-as password peer-type remove-private-as timers transport")
_NBR_AF_GEN = _words("allowas-in default-originate maximum-prefix prefix-list route-reflector-client send-community soft-reconfiguration next-hop-self")
_AFI = ("ipv4", "ipv6", "l2vpn", "vpnv4", "vpnv6")
_SAFI = ("unicast", "multicast", "evpn", "mdt")

CFG = _pats([
    ("exit", "exit", "*"), ("end", "end", "*"), ("do <rest...>", "do", "*"),
    # ---- interface (listed before the globals: a word both levels know stays in the open block)
    ("ip address <rest...>", "ipaddr", "if"), ("ipv6 address <rest...>", "cfg", "if"),
    ("ip nat inside", "cfg", "if"), ("ip nat outside", "cfg", "if"), ("ip nat <rest...>", "cfg", "g"),
    ("shutdown", "shut", "if nbr"), ("description <rest...>", "desc", "if vrf nbr"),
    ("mtu <n?>", "mtu", "if"), ("switchport", "switchport", "if"),
    ("switchport mode", "swmode", "if"), ("switchport mode access", "swmode", "if"), ("switchport mode trunk", "swmode", "if"),
    ("switchport access vlan <id?>", "swaccess", "if"), ("switchport trunk allowed vlan <rest...>", "swtrunk", "if"),
    ("switchport trunk native vlan <id?>", "swnative", "if"),
    ("vrf member <name?>", "vrfmember", "if"),
    ("ip router ospf <tag> area <area>", "ifospf", "if"), ("ip router isis <tag>", "ifisis", "if"),
    ("ip ospf <rest...>", "ifospfgen", "if"),
    ("channel-group <n> <rest...>", "chgrp", "if"),
    ("hsrp <grp>", "hsrpblk", "if"), ("ip <vip>", "cfg", "hsrp"), ("priority <n>", "cfg", "hsrp"), ("preempt", "cfg", "hsrp"),
    ("authentication <rest...>", "cfg", "hsrp"),
    *[(f"{k} <rest...>", "cfg", "if") for k in _IF_GEN],
    *[(f"ip {k} <rest...>", "cfg", "if") for k in _IF_IP],
    # ---- router ospf / isis
    ("router-id <ip?>", "rid", "ospf bgp"),
    *[(f"{k} <rest...>", "cfg", "ospf") for k in _OSPF_GEN],
    ("net <rest...>", "cfg", "isis"), ("is-type <rest...>", "cfg", "isis"), ("metric-style <rest...>", "cfg", "isis"),
    # ---- router bgp (+ neighbor, address-family) and vrf context
    ("neighbor <peer>", "nbr", "bgp bgp-af nbr nbr-af"), ("neighbor <peer> remote-as <asn?>", "nbr", "bgp bgp-af nbr nbr-af"),
    ("remote-as <asn?>", "remoteas", "nbr"), ("update-source <if>", "cfg", "nbr"),
    *[(f"{k} <rest...>", "cfg", "nbr") for k in _NBR_GEN],
    ("route-map <name> in", "cfg", "nbr-af"), ("route-map <name> out", "cfg", "nbr-af"),
    *[(f"{k} <rest...>", "cfg", "nbr-af") for k in _NBR_AF_GEN],
    ("address-family <afi> <safi>", "af", "bgp nbr bgp-af nbr-af vrf vrf-af"),
    ("network <pfx>", "bgpnet", "bgp-af"), ("network <pfx> route-map <name>", "bgpnet", "bgp-af"),
    *[(f"{k} <rest...>", "cfg", "bgp-af") for k in _BGP_AF_GEN],
    *[(f"{k} <rest...>", "cfg", "bgp") for k in _BGP_GEN],
    ("rd <rd?>", "rd", "vrf"),
    ("route-target import <rt>", "rt", "vrf-af"), ("route-target export <rt>", "rt", "vrf-af"), ("route-target both <rt>", "rt", "vrf-af"),
    ("ip route <rest...>", "iproute", "g vrf"),
    # ---- vlan / route-map
    ("name <word?>", "vname", "vlan"), ("state <rest...>", "cfg", "vlan"),
    ("match <rest...>", "cfg", "rmap"), ("set <rest...>", "cfg", "rmap"),
    # ---- global (also reachable from any block: the open block closes)
    ("feature <feat?>", "feature", "g"), ("hostname <name?>", "hostname", "g"),
    ("interface <ifraw> <n?>", "interface", "g"),
    ("router ospf <tag?>", "router_ospf", "g"), ("router bgp <asn?>", "router_bgp", "g"), ("router isis <tag?>", "router_isis", "g"),
    ("vrf context <name?>", "vrfctx", "g"), ("vlan <id?>", "vlan", "g"),
    ("route-map <name> <action> <seq?>", "rmapblk", "g"),
    ("ip access-list <name?>", "acl", "g"),
    ("<seq>", "aceno", "acl"),
    *[(f"{seq}{a} <rest...>", "ace", "acl") for seq in ("", "<seq> ") for a in ("permit", "deny", "remark")],
    ("ip domain-lookup", "cfg", "g"),
    *[(f"ip {k} <rest...>", "cfg", "g") for k in _IP_GEN],
    *[(f"{k} <rest...>", "cfg", "g") for k in _GLOBAL_GEN],
])


# =============================== names ===========================================
_TYPES = {"ethernet": "Ethernet", "eth": "Ethernet", "loopback": "loopback", "lo": "loopback", "vlan": "Vlan",
          "port-channel": "port-channel", "po": "port-channel", "mgmt": "mgmt"}
_VIRTUAL = ("loopback", "Vlan", "port-channel", "mgmt")
_SHORT = (("Ethernet", "Eth"), ("loopback", "Lo"), ("port-channel", "Po"))


def short(name: str) -> str:
    for long, sh in _SHORT:
        if name.startswith(long):
            return sh + name[len(long):]
    return name


def canon_if(s: CliSession, tok: str) -> str | None:
    """Interface name from an abbreviation (``eth1/1``, ``lo0``, ``po1``) the sim or running config knows."""
    by_low = {n.lower(): n for n in s.device.interfaces}
    if tok.lower() in by_low:
        return by_low[tok.lower()]
    if name := cfgsim.subif_name(s, tok, canon_if):
        return name
    m = re.fullmatch(r"([A-Za-z][A-Za-z-]*?)\s*(\d\S*)", tok)
    if not m:
        return None
    typ = _TYPES.get(m[1].lower()) or next((v for k, v in _TYPES.items() if k.startswith(m[1].lower()) and len(m[1]) > 2), None)
    if typ is None:
        return None
    name = typ + m[2]
    if name.lower() in by_low:
        return by_low[name.lower()]
    for ln in s.runcfg.lines if s.runcfg else ():
        if ln.lower() == f"interface {name}".lower():
            return ln.split(None, 1)[1]
    # unknown name: fine for a virtual type, or when the sim has no port of that type to contradict it
    return name if typ in _VIRTUAL or not any(n.lower().startswith(typ.lower()) for n in by_low) else None


_SINGLE = (
    "hostname", "ip address", "ip router ospf", "ip router isis", "mtu", "switchport mode", "switchport access vlan",
    "switchport trunk native vlan", "switchport trunk allowed vlan", "description", "router-id", "name", "rd",
    "shutdown", "remote-as", "update-source", "vrf member", "speed", "duplex", "bandwidth", "state", "priority",
)


def _key(stmt: str) -> str | None:
    """Identity of a single-valued statement: the stored line it replaces in place."""
    st = stmt.removeprefix("no ")
    if st.endswith(" secondary") or st.startswith("ip route "):
        return None
    if m := re.fullmatch(r"(ip|ipv6) access-group \S+ (in|out)", st):
        return f"{m[1]} access-group {m[2]}"  # one list per direction (N-20)
    if st == "switchport":
        return "switchport"
    for k in _SINGLE:
        if st == k or st.startswith(k + " "):
            return k
    return None


def _kind(s: CliSession) -> str:
    """Innermost open block: if, ospf, bgp, isis, nbr, bgp-af, nbr-af, vrf, vrf-af, vlan, hsrp, rmap, other."""
    if not s.stack:
        return "g"
    h = s.stack[-1][1].split()
    up = s.stack[-2][1].split() if len(s.stack) > 1 else []
    if h[0] == "interface":
        return "if"
    if h[0] == "router":
        return h[1] if len(h) > 1 and h[1] in ("ospf", "bgp", "isis") else "other"
    if h[0] == "neighbor":
        return "nbr"
    if h[0] == "address-family":
        return "nbr-af" if up[:1] == ["neighbor"] else "vrf-af" if up[:2] == ["vrf", "context"] else "bgp-af"
    if h[:2] == ["vrf", "context"]:
        return "vrf"
    if h[:2] == ["ip", "access-list"]:
        return "acl"
    return {"vlan": "vlan", "hsrp": "hsrp", "route-map": "rmap"}.get(h[0], "other")


_SUB = {"if": "if", "ospf": "router", "bgp": "router", "isis": "router", "bgp-af": "router-af", "nbr": "router-neighbor",
        "nbr-af": "router-neighbor-af", "vrf": "vrf", "vrf-af": "vrf-af-ipv4", "vlan": "vlan", "hsrp": "if-hsrp",
        "rmap": "route-map", "acl": "acl"}


def prompt(s: CliSession) -> str:
    n = hostname(s)
    if s.mode == "priv":
        return f"{n}#"
    k = _kind(s)
    return f"{n}(config{'-' + (_SUB.get(k) or s.stack[-1][1].split()[0]) if s.stack else ''})#"


def enabled(s: CliSession, feat: str) -> bool:
    return any(ln.strip() == f"feature {feat}" for ln in s.runcfg.lines)


def _on(s: CliSession, p) -> bool:
    f = NEEDS.get(p.h)
    return f is None or enabled(s, f)


FAM = Family(
    name="nxos", exec_=EXEC, cfg=CFG, handlers={}, kind=_kind, prompt=prompt, canon_if=canon_if,
    invalid="% Invalid command at '^' marker.",
    incomplete=lambda s, line: "% Incomplete command at '^' marker.\n",
    ambiguous=lambda s, line, off: ciscofam.caret(FAM, s, off) + "% Ambiguous command at '^' marker.\n",
    pipes=("include", "exclude", "begin", "section", "grep", "count", "no-more"), on=_on,
)


def run(s: CliSession, line: str) -> str:
    return ciscofam.run(FAM, s, line)


# =============================== mode handlers ====================================
def h_exit(s, c):
    if s.mode == "priv":
        return ""
    if s.stack:
        s.stack.pop()
        s.dialect.sync(s)
    else:
        s.mode = "priv"
    return ""


def h_end(s, c):
    s.stack.clear()
    s.mode, s.current_iface = "priv", None
    return ""


def h_conf(s, c):
    s.mode, s.current_iface = "config", None
    s.stack.clear()
    return "Enter configuration commands, one per line.  End with CNTL/Z.\n"


def h_do(s, c):
    if len(c.w) < 2:
        raise Incomplete
    return ciscofam.exec_(FAM, s, c.line[c.offs[1]:], c.base + c.offs[1])


# =============================== config handlers ==================================
def _ascend(s: CliSession, depth: int) -> None:
    """Close the blocks below ``depth`` (a parent-level statement typed from a child mode)."""
    del s.stack[depth:]
    s.dialect.sync(s)


def _open(s: CliSession, stmt: str) -> str:
    _put(s, stmt, header=True)
    s.dialect.sync(s)
    return ""


def h_interface(s, c):
    if len(c.w) < 2:
        raise Incomplete
    name = canon_if(s, c.w[1] + (c.w[2] if len(c.w) > 2 else ""))
    if name is None or (name.startswith("Vlan") and not enabled(s, "interface-vlan")):
        raise Bad(1)
    if c.neg:
        return _negate(s, f"interface {name}")
    s.current_iface = name if name in s.device.interfaces else None
    return _open(s, f"interface {name}")


def _purge(s: CliSession, feat: str) -> None:
    top, child = _PURGE.get(feat, (None, None))
    rc = s.runcfg
    for i in range(len(rc.lines) - 1, -1, -1):
        if i >= len(rc.lines):
            continue
        ln, st = rc.lines[i], rc.lines[i].strip()
        if (ln[0] != " " and top and re.fullmatch(top, st)) or (ln[0] == " " and child and re.fullmatch(child, st)):
            del rc.lines[i : _block_end(rc, i) + 1]
    keep: list[str] = []
    for ln in rc.lines:
        if not (keep and ln.strip() == rc.comment and keep[-1].strip() == rc.comment):
            keep.append(ln)
    rc.lines = keep


def h_feature(s, c):
    if len(c.w) < 2:
        raise Incomplete
    feat = c.w[1].lower()
    if feat not in FEATURES:
        raise Bad(1)
    line = f"feature {feat}"
    rc = s.runcfg
    if c.neg:
        if enabled(s, feat):
            _del(s, line, exact=True)
            _purge(s, feat)
        return ""
    if not enabled(s, feat):   # features lead the config, after the leading comment header
        feats = [i for i, ln in enumerate(rc.lines) if ln.startswith("feature ")]
        pos = feats[-1] + 1 if feats else next((i for i, ln in enumerate(rc.lines) if not ln.startswith(rc.comment)), len(rc.lines))
        rc.lines.insert(pos, line)
        if not feats and pos < len(rc.lines) - 1:
            rc.lines.insert(pos + 1, rc.comment)
    return ""


def h_router_ospf(s, c):
    if len(c.w) < 3:
        raise Incomplete
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", c.w[2]):
        raise Bad(2)
    if c.neg:
        return _negate(s, " ".join(c.w[:3]))
    return _open(s, f"router ospf {c.w[2]}")


def h_router_isis(s, c):
    if len(c.w) < 3:
        raise Incomplete
    if c.neg:
        return _negate(s, " ".join(c.w[:3]))
    return _open(s, f"router isis {c.w[2]}")


def _asn_ok(tok: str) -> bool:
    return bool(re.fullmatch(r"\d+(\.\d+)?", tok)) and 1 <= int(tok.split(".")[0]) <= 4294967295


def h_router_bgp(s, c):
    if len(c.w) < 3:
        raise Incomplete
    if not _asn_ok(c.w[2]):
        raise Bad(2)
    if c.neg:
        return _negate(s, " ".join(c.w[:3]))
    have = [ln.split()[2] for ln in s.runcfg.lines if ln.startswith("router bgp ")]
    if have and have[0] != c.w[2]:
        return f"% BGP is already running with AS number {have[0]}\n"
    return _open(s, f"router bgp {c.w[2]}")


def h_ifospf(s, c):
    tag, area = c.w[3], _area(c.w[5])
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", tag):
        raise Bad(3)
    if area is None:
        raise Bad(5)
    stmt = f"ip router ospf {tag} area {area}"
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def _area(tok: str) -> str | None:
    """OSPF area as NX-OS prints it: dotted decimal."""
    if tok.isdigit() and int(tok) < 2**32:
        n = int(tok)
        return str(IPv4Address(n))
    return str(IPv4Address(tok)) if _ipv4(tok) is not None else None


def h_ifisis(s, c):
    if c.neg:
        return _negate(s, f"ip router isis {c.w[3]}")
    _put(s, f"ip router isis {c.w[3]}")
    return ""


def h_ifospfgen(s, c):
    return iosxe.h_cfg(s, c)


def h_chgrp(s, c):
    if not (c.w[1].isdigit() and 1 <= int(c.w[1]) <= 4096):
        raise Bad(1)
    if c.neg:
        return _negate(s, f"channel-group {c.w[1]}")
    _put(s, " ".join(c.w))
    return ""


def h_hsrpblk(s, c):
    if not (c.w[1].isdigit() and 0 <= int(c.w[1]) <= 4095):
        raise Bad(1)
    if c.neg:
        return _negate(s, f"hsrp {c.w[1]}")
    return _open(s, f"hsrp {c.w[1]}")


def h_vrfctx(s, c):
    if len(c.w) < 3:
        raise Incomplete
    if c.neg:
        return _negate(s, f"vrf context {c.w[2]}")
    return _open(s, f"vrf context {c.w[2]}")


def h_acl(s, c):
    if len(c.w) < 3:
        raise Incomplete
    return _negate(s, f"ip access-list {c.w[2]}") if c.neg else _open(s, f"ip access-list {c.w[2]}")


def h_ace(s, c):
    stmt = " ".join(c.w)
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_vrfmember(s, c):
    if c.neg:
        return _negate(s, "vrf member")
    if len(c.w) < 3:
        raise Incomplete
    _put(s, f"vrf member {c.w[2]}")
    return ""


def h_rmapblk(s, c):
    if c.w[2] not in ("permit", "deny"):
        raise Bad(2)
    if len(c.w) < 4:
        s_ = f"route-map {c.w[1]} {c.w[2]} 10"
    else:
        if not c.w[3].isdigit():
            raise Bad(3)
        s_ = " ".join(c.w[:4])
    if c.neg:
        return _negate(s, s_)
    return _open(s, s_)


def h_nbr(s, c):
    peer = c.w[1]
    try:
        ip_address(peer.split("/")[0])
    except ValueError:
        raise Bad(1) from None
    if len(c.w) > 2 and not _asn_ok(c.w[3] if len(c.w) > 3 else ""):
        if len(c.w) < 4:
            raise Incomplete
        raise Bad(3)
    if c.neg:
        _ascend(s, 1)
        return _negate(s, f"neighbor {peer}")
    _ascend(s, 1)
    _open(s, f"neighbor {peer}")
    if len(c.w) > 2:
        _put(s, f"remote-as {c.w[3]}")
    return ""


def h_remoteas(s, c):
    if c.neg:
        return _negate(s, "remote-as")
    if len(c.w) < 2:
        raise Incomplete
    if not _asn_ok(c.w[1]):
        raise Bad(1)
    _put(s, f"remote-as {c.w[1]}")
    return ""


def h_af(s, c):
    afi, safi = c.w[1], c.w[2]
    if afi not in _AFI:
        raise Bad(1)
    if safi not in _SAFI:
        raise Bad(2)
    stmt = f"address-family {afi} {safi}"
    if s.stack and s.stack[-1][1].startswith("address-family"):   # a sibling block replaces the open one
        s.stack.pop()
    if c.neg:
        return _negate(s, stmt)
    return _open(s, stmt)


def h_bgpnet(s, c):
    try:
        n = IPv4Network(c.w[1])
    except ValueError:
        raise Bad(1) from None
    if "/" not in c.w[1]:
        raise Bad(1)
    stmt = " ".join([c.w[0], str(n), *c.w[2:]])
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_rt(s, c):
    if not _RD.fullmatch(c.w[2]):
        raise Bad(2)
    for d in ("import", "export") if c.w[1] == "both" else (c.w[1],):
        stmt = f"route-target {d} {c.w[2]}"
        _negate(s, stmt) if c.neg else _put(s, stmt)
    return ""


def h_iproute(s, c):
    args = c.w[2:]
    if not args:
        raise Incomplete
    try:
        net = IPv4Network(args[0], strict=False)
    except ValueError:
        raise Bad(2) from None
    if "/" not in args[0]:
        raise Bad(2)
    rest = args[1:]
    if not rest and not c.neg:
        raise Incomplete
    nh = _ipv4(rest[0]) if rest else None
    ifn = None
    if rest and nh is None:
        ifn = "Null0" if rest[0].lower() == "null0" else canon_if(s, rest[0])
        if ifn is None:
            raise Bad(3)
    if len(rest) > 1 and not (rest[1].isdigit() and 1 <= int(rest[1]) <= 255):
        raise Bad(4)
    stmt = " ".join(["ip route", str(net), *([str(nh) if nh else ifn] if rest else []), *rest[1:]])
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


# =============================== exec handlers ====================================
def h_checkpoint(s, c):
    name = c.w[1]
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", name):
        raise Bad(1)
    cps = _cps(s)
    if name in cps:
        return f"ERROR: Checkpoint {name} already exists\n"
    cps[name] = {"lines": list(s.runcfg.lines), "at": uptime(s)}
    return "..Done\n"


def _cps(s: CliSession) -> dict:
    if getattr(s.device, "nxos_checkpoints", None) is None:
        s.device.nxos_checkpoints = {}
    return s.device.nxos_checkpoints


def h_rollback(s, c):
    name = c.w[3]
    if c.w[4:] and c.w[4].lower() not in ("atomic", "best-effort", "stop-at-first-failure", "verbose"):
        raise Bad(4)
    cp = _cps(s).get(name)
    if cp is None:
        return f"ERROR: Checkpoint {name} does not exist\n"
    old = list(s.runcfg.lines)
    s.runcfg.lines = list(cp["lines"])
    apply_diff(s, old, s.runcfg.lines)
    return ("Note: Applying config parallelly may fail Rollback verification\nCollecting Running-Config\n"
            "Generating Rollback Patch\nExecuting Rollback Patch\nGenerating Running-config for verification\n"
            "Generating Patch for verification\nRollback completed successfully.\n")


def h_cp_summary(s, c):
    out = ["User Checkpoint Summary", "-" * 80]
    for n, (name, cp) in enumerate(_cps(s).items(), 1):
        size = sum(len(x) + 1 for x in cp["lines"])
        out += [f"{n}) {name}:", "Created by admin", f"Created at uptime {cp['at']}", f"Size is {size} bytes", "Description: None", ""]
    return "\n".join(out) + "\n"


def h_cp_show(s, c):
    cp = _cps(s).get(c.w[2])
    if cp is None:
        return f"ERROR: Checkpoint {c.w[2]} does not exist\n"
    return "".join(ln + "\n" for ln in cp["lines"])


def h_write(s, c):
    s.device.startup_config = s.runcfg.text()
    return "[########################################] 100%\nCopy complete, now saving to disk (please wait)...\nCopy complete.\n"


def h_startup(s, c):
    return getattr(s.device, "startup_config", None) or "No startup-config\n"


def h_run(s, c):
    return s.runcfg.text()


def h_run_if(s, c):
    blk = _iface_block(s.runcfg, c.w[3])
    if blk is None:
        raise Bad(3)
    return f"!Command: show running-config interface {c.w[3]}\n\n" + "".join(ln + "\n" for ln in blk)


def _section(s: CliSession, head: str, child: str | None = None) -> list[str]:
    """Top-level blocks whose header matches ``head``; with ``child``, interface blocks cut to the nested lines that match."""
    rc, out = s.runcfg, []
    for i, ln in enumerate(rc.lines):
        if ln[0] == " " or not re.fullmatch(head, ln):
            continue
        out += rc.lines[i : _block_end(rc, i) + 1] + [rc.comment]
    if child:
        for i, ln in enumerate(rc.lines):
            if ln.startswith("interface "):
                blk = rc.lines[i : _block_end(rc, i) + 1]
                kept = [b for b in blk[1:] if re.fullmatch(child, b.strip())]
                if kept:
                    out += [blk[0], *kept, rc.comment]
    return out


def _feature_run(s: CliSession, feat: str, head: str, child: str | None) -> str:
    return (f"!Command: show running-config {feat}\n\nfeature {feat}\n\n"
            + "".join(ln + "\n" for ln in _section(s, head, child)))


def h_run_ospf(s, c):
    return _feature_run(s, "ospf", r"router ospf .*", r"ip router ospf .*|ip ospf .*")


def h_run_bgp(s, c):
    return _feature_run(s, "bgp", r"router bgp .*", None)


def h_run_sec(s, c):
    what = c.w[2]
    head = {"interface": r"interface .*", "vlan": r"vlan \d+", "vrf": r"vrf context .*"}[what]
    out = [y for x in _blocks(s, head) for y in x]
    return f"!Command: show running-config {what}\n\n" + "".join(ln + "\n" for ln in out)


def _blocks(s: CliSession, head: str) -> list[list[str]]:
    rc = s.runcfg
    return [[*rc.lines[i : _block_end(rc, i) + 1], rc.comment] for i, ln in enumerate(rc.lines)
            if ln and ln[0] != " " and re.fullmatch(head, ln)]


def h_show_hostname(s, c):
    return hostname(s) + "\n"


def h_show_feature(s, c):
    out = ["Feature Name          Instance  State", "--------------------  --------  --------"]
    out += [f"{f:<21} 1         {'enabled' if enabled(s, f) else 'disabled'}" for f in sorted(FEATURES)]
    return "\n".join(out) + "\n"


def h_version(s, c):
    v = iosxe._target_version(s.runcfg) or "unknown"
    return (
        "Cisco Nexus Operating System (NX-OS) Software\n"
        "NetGeo emulated console: no NX-OS image runs on this device.\n"
        f"Software\n  NXOS: version {v}\n\nHardware\n  cisco Nexus9000 (emulated)\n\n"
        f"  Device name: {hostname(s)}\n"
        f"  Kernel uptime is {int(s.net.now) // 86400} day(s), {int(s.net.now) % 86400 // 3600} hour(s), "
        f"{int(s.net.now) % 3600 // 60} minute(s), {int(s.net.now) % 60} second(s) (simulated clock)\n"
    )


def _rows(s: CliSession) -> list[dict]:
    return view(s, _VIRTUAL)


def h_ipbrief(s, c):
    out = ['IP Interface Status for VRF "default"(1)', f"{'Interface':<20} {'IP Address':<15} Interface Status"]
    for r in _rows(s):
        if not r["routed"] and not r["ip"]:
            continue
        link = "up" if r["up"] else "down"
        out.append(f"{short(r['name']):<20} {str(r['ip'].ip) if r['ip'] else 'unassigned':<15} "
                   f"protocol-{link}/link-{link}/admin-{'up' if r['enabled'] else 'down'}")
    return "\n".join(out) + "\n"


def _speed(i) -> str:
    bps = i.cable.bandwidth_bps if i is not None and i.cable else 0
    return f"{int(bps / 1e6)}(D)" if bps else "auto(D)"


def h_ifbrief(s, c):
    rows = _rows(s)
    phys = [r for r in rows if not r["virtual"]]
    rule = "-" * 80
    out = [rule, "Ethernet      VLAN    Type Mode   Status  Reason                   Speed     Port",
           "Interface                                                                    Ch #", rule]
    for r in phys:
        mode = "routed" if r["routed"] else "access" if r["sim"] is None or r["sim"].vlan_mode != "trunk" else "trunk"
        vlan = "--" if r["routed"] or r["sim"] is None else "1" if r["sim"].vlan_mode == "trunk" else str(r["sim"].access_vlan)
        why = "none" if r["up"] else "Administratively down" if not r["enabled"] else "Link not connected"
        out.append(f"{short(r['name']):<13} {vlan:<7} {'eth':<4} {mode:<6} {'up' if r['up'] else 'down':<7} {why:<24} {_speed(r['sim']):>9} --")
    virt = [r for r in rows if r["virtual"] and not r["name"].startswith("mgmt")]
    if virt:
        out += ["", rule, "Interface     Status     Description", rule]
        out += [f"{short(r['name']):<13} {'up' if r['up'] else 'down':<10} {r['desc'] or '--'}" for r in virt]
    return "\n".join(out) + "\n"


def h_interface_(s, c):
    rows = [r for r in _rows(s) if r["name"] == c.w[2]]
    if not rows:
        raise Bad(2)
    r, i = rows[0], rows[0]["sim"]
    state = "up" if r["up"] else "administratively down" if not r["enabled"] else "down"
    mac = _mac(i.mac) if i is not None else "0000.0000.0000"
    out = [f"{r['name']} is {state}", f"admin state is {'up' if r['enabled'] else 'down'},",
           f"  Hardware: {'Loopback' if r['name'].startswith('loopback') else '1000/10000 Ethernet'}, address: {mac}",
           *([f"  Description: {r['desc']}"] if r["desc"] else []),
           *([f"  Internet Address is {r['ip']}"] if r["ip"] else []), f"  MTU {r['mtu']} bytes"]
    if i is not None:
        k = i.counters
        out += [f"    {k.rx_frames} input packets  {k.rx_bytes} bytes", f"    {k.tx_frames} output packets  {k.tx_bytes} bytes"]
    return "\n".join(out) + "\n"


def h_route(s, c):
    dev = s.device
    flt = {"ospf": ("ospf",), "static": ("static",), "direct": ("connected",), "bgp": ("ebgp", "ibgp")}.get(re.sub(r"-\w+$", "", c.w[3])) if len(c.w) > 3 and c.w[3] != "vrf" else None
    if len(c.w) > 3 and c.w[3] != "vrf" and flt is None:
        return "% Invalid command at '^' marker.\n"
    vrf = c.w[4] if len(c.w) > 4 and c.w[3] == "vrf" else None
    if vrf and f"vrf context {vrf}" not in s.runcfg.lines and vrf not in getattr(dev, "vrfs", {}) and vrf != "default":
        return f'% VRF "{vrf}" does not exist\n'
    rows = route_rows(s, None if vrf == "default" else vrf)
    if flt:
        rows = [r for r in rows if r["source"] in flt]
    ospf, bgp = s._proc("ospf"), s._proc("bgp")
    by: dict[IPv4Network, list[str]] = {}
    attached: set[IPv4Network] = set()

    def via(r: dict) -> str:
        nh = f"{r['next_hop']}, " if r["next_hop"] else ""
        itf = f"{short(r['iface'])}, " if r["iface"] else ""
        age = uptime(s)
        src = r["source"]
        tail = ("direct" if src == "connected" else f"ospf-{getattr(ospf, 'pid', 1)}, intra" if src == "ospf"
                else f"bgp-{bgp.asn}, {'internal' if src == 'ibgp' else 'external'}, tag {bgp.asn}" if src in ("ibgp", "ebgp") and bgp
                else src)
        return f"    *via {nh}{itf}[{r['ad']}/{r['metric']}], {age}, {tail}"

    for r in rows:
        net = IPv4Network(r["prefix"])
        if r["source"] == "connected":
            attached.add(net)
            ip = next((i.ips[0].ip for i in dev.interfaces.values() if i.ips and i.ips[0].network == net), None)
            by.setdefault(net, []).append(f"    *via {ip}, {short(r['iface'])}, [0/0], {uptime(s)}, direct")
            if ip:
                by.setdefault(IPv4Network(f"{ip}/32"), []).append(f"    *via {ip}, {short(r['iface'])}, [0/0], {uptime(s)}, local")
                attached.add(IPv4Network(f"{ip}/32"))
        else:
            by.setdefault(net, []).append(via(r))
    out = [f'IP Route Table for VRF "{vrf or "default"}"', "'*' denotes best ucast next-hop", "'**' denotes best mcast next-hop",
           "'[x/y]' denotes [preference/metric]", "'%<string>' in via output denotes VRF <string>", ""]
    for net in sorted(by, key=lambda n: (int(n.network_address), n.prefixlen)):
        out.append(f"{net}, ubest/mbest: {len(by[net])}/0{', attached' if net in attached else ''}")
        out += by[net]
    return "\n".join(out) + "\n"


def h_show_ospf(s, c):
    proc = s._proc("ospf")
    if proc is None:
        return ""
    rows = proc.neighbor_rows()
    out = [f" OSPF Process ID {getattr(proc, 'pid', 1)} VRF default", f" Total number of neighbors: {len(rows)}",
           " Neighbor ID     Pri State            Up Time  Address         Interface"]
    out += [f" {n['router_id']:<15} {n['priority']:>3} {_vs.ospf_state(n, ' '):<16} {uptime(s)[:8]:<8} {n['ip']:<15} {short(n['iface'] or '')}"
            for n in rows]
    return "\n".join(out) + "\n"


def h_show_bgp(s, c):
    proc = s._proc("bgp")
    rc = s.runcfg
    cfg_as = next((ln.split()[2] for ln in rc.lines if ln.startswith("router bgp ")), None)
    if proc is None and cfg_as is None:
        return ""
    if proc is not None:
        rid, asn = proc.router_id, proc.asn
        peers = [(p["neighbor"], p["remote_as"], p["state"], p["prefixes_received"]) for p in proc.summary_rows()]
    else:
        i = rc.lines.index(f"router bgp {cfg_as}")
        blk = rc.lines[i : _block_end(rc, i) + 1]
        rid = next((ln.split()[1] for ln in blk if ln.startswith("  router-id ")), "0.0.0.0")
        asn = cfg_as
        peers = []
        for j, ln in enumerate(blk):
            if m := re.fullmatch(r"  neighbor (\S+)", ln):
                ras = next((x.split()[1] for x in blk[j + 1 : j + 6] if x.startswith("    remote-as ")), "0")
                peers.append((m[1], ras, "Idle", 0))
    out = ["BGP summary information for VRF default, address family IPv4 Unicast",
           f"BGP router identifier {rid}, local AS number {asn}",
           f"BGP table version is 1, IPv4 Unicast config peers {len(peers)}, capable peers {sum(str(p[2]).lower() == 'established' for p in peers)}",
           "", "Neighbor        V    AS MsgRcvd MsgSent   TblVer  InQ OutQ Up/Down  State/PfxRcd"]
    for nb, ras, st, pfx in peers:
        est = str(st).lower() == "established"
        out.append(f"{nb:<15} 4 {ras:>5} {0:>7} {0:>7} {0:>8} {0:>4} {0:>4} {'00:00:00' if est else 'never':<9} "
                   f"{pfx if est else str(st).capitalize()}")
    return "\n".join(out) + "\n"


def h_showvlan(s, c):
    names: dict[int, str] = {1: "default"}
    ports: dict[int, list[str]] = {}
    for _, ctx, st in s.runcfg._parse():
        if not ctx and (m := re.fullmatch(r"vlan (\d+)", st)):
            names.setdefault(int(m[1]), f"VLAN{int(m[1]):04d}")
        elif len(ctx) == 1 and st.startswith("name ") and (m := re.fullmatch(r"vlan (\d+)", ctx[0])):
            names[int(m[1])] = st.split(None, 1)[1]
    for i in s.device.interfaces.values():
        if getattr(i, "vlan_mode", None) == "access":
            ports.setdefault(i.access_vlan, []).append(short(i.name))
            names.setdefault(i.access_vlan, f"VLAN{i.access_vlan:04d}")
    out = ["VLAN Name                             Status    Ports", "---- -------------------------------- --------- -------------------------------"]
    out += [f"{v:<4} {nm:<32} {'active':<9} {', '.join(ports.get(v, []))}".rstrip() for v, nm in sorted(names.items())]
    return "\n".join(out) + "\n"


def h_arp(s, c):
    out = ["Flags: * - Adjacencies learnt on non-active FHRP router", "Address         Age       MAC Address     Interface"]
    for ip, (mac, ifname) in sorted(getattr(s.device, "arp_table", {}).items(), key=lambda kv: str(kv[0])):
        out.append(f"{ip!s:<15} {'00:00:00':<9} {_mac(mac):<15} {short(ifname)}")
    return "\n".join(out) + "\n"


def _after(c) -> str:
    return c.w[1]


def h_ping(s, c):
    dst = _dst(s, _after(c))
    if dst is None:
        return f"ping: unknown host {_after(c)}\n"
    opt = [w.lower() for w in c.w[2:]]
    count = int(opt[opt.index("count") + 1]) if "count" in opt[:-1] and opt[opt.index("count") + 1].isdigit() else 5
    try:
        d = s.net.ping(s.device.name, dst, count=count).as_dict()
    except ValueError:
        return "ping: sendto failed: Network is unreachable\n"
    out = [f"PING {dst} ({dst}): 56 data bytes"]
    out += [f"64 bytes from {dst}: icmp_seq={n} ttl=254 time={ms:.3f} ms" for n, ms in enumerate(d["rtts_ms"])]
    out += [f"Request {n} timed out" for n in range(d["received"], d["sent"])]
    out += ["", f"--- {dst} ping statistics ---",
            f"{d['sent']} packets transmitted, {d['received']} packets received, {d['loss_pct']:.2f}% packet loss"]
    if d["rtts_ms"]:
        out.append(f"round-trip min/avg/max = {d['min_ms']:.3f}/{d['avg_ms']:.3f}/{d['max_ms']:.3f} ms")
    return "\n".join(out) + "\n"


def h_trace(s, c):
    dst = _dst(s, _after(c))
    if dst is None:
        return f"traceroute: unknown host {_after(c)}\n"
    try:
        tr = s.net.traceroute(s.device.name, dst).as_dict()
    except ValueError:
        return "traceroute: Network is unreachable\n"
    out = [f"traceroute to {dst} ({dst}), 30 hops max, 40 byte packets"]
    for h in tr["hops"]:
        if h["address"] is None:
            out.append(f"{h['hop']:>2}  * * *")
        else:
            ms = f"{h['rtt_ms']:.3f} ms"
            out.append(f"{h['hop']:>2}  {h['address']} ({h['address']})  {ms}  {ms}  {ms}")
    return "\n".join(out) + "\n"


def start(s: CliSession) -> None:
    """NX-OS has no ``enable``: a session opens privileged. A device without a render still gets a config to edit."""
    s.mode, s.dry, s.last_h = "priv", False, ""
    if s.runcfg is None:
        s.runcfg = RunningConfig(f"!\nhostname {s.device.name}\n", (), "!", None, ("no",))


def h_ipaddr(s, c):
    args = c.w[2:]
    if c.neg:
        if not args:
            _del(s, "ip address")
            return ""
        ip, used = eos._addr(args, 2)
        _del(s, " ".join(["ip address", str(ip), *args[used:]]), exact=True)
        return ""
    if not args:
        raise Incomplete
    ip, used = eos._addr(args, 2)
    second = len(args) > used and args[used].lower() == "secondary"
    if len(args) > used and not second:
        raise Bad(2 + used)
    _put(s, f"ip address {ip}" + (" secondary" if second else ""))
    return ""


def h_cfg(s, c):
    return iosxe.h_cfg(s, c)  # IPv4 ACLs included: acl4.sync enforces `ip access-list` + `ip access-group` (N-20)


_SHARED = ("noop", "ghost", "hostname", "desc", "shut", "vname", "rid", "rd", "swmode", "swaccess", "swnative",
           "swtrunk", "vlan", "mtu", "aceno")
FAM.handlers.update({
    **{n: getattr(iosxe, "h_" + n) for n in _SHARED},
    "switchport": eos.h_switchport, "ghost_ospf": iosxe.h_ghost, "ghost_bgp": iosxe.h_ghost,
    **{k[2:]: v for k, v in globals().items() if k.startswith("h_") and callable(v)},
})


# =============================== RC24 N-17: common show commands over vshow ==========================
from engine.netstack.cli import vshow as _vs

EXEC[:0] = _pats([
    ("show interface", "x_nxif", "u"), ("show interface status", "x_nxstatus", "u"),
    ("show ip bgp", "x_nxbgp", "u"), ("show bgp ipv4 unicast", "x_nxbgp", "u"), ("show ip bgp <addr>", "x_nxbgp_pfx", "u"),
    ("show ip bgp neighbors", "x_nxbgp_nbr", "u"), ("show ip bgp neighbors <peer>", "x_nxbgp_nbr", "u"),
    ("show ip bgp neighbors <peer> advertised-routes", "x_nxbgp_adj", "u"), ("show ip bgp neighbors <peer> routes", "x_nxbgp_adj", "u"),
    ("show mac address-table", "x_mac", "u"), ("show mac address-table dynamic", "x_mac", "u"),
    ("show spanning-tree", "x_stp", "u"), ("show spanning-tree vlan <id>", "x_stp", "u"), ("show spanning-tree summary", "x_stp_sum", "u"),
    ("show interface trunk", "x_iftrunk", "u"), ("show interface switchport", "x_ifsw", "u"), ("show interface description", "x_ifdesc", "u"),
    ("show interface counters", "x_ifcnt", "u"),
    ("show port-channel summary", "x_nxpo", "u"), ("show lacp neighbor", "x_nxlacp", "u"),
    ("show ip ospf database", "x_nxospfdb", "u"), ("show ip ospf neighbors", "show_ospf", "u"), ("show ip ospf", "x_nxospf", "u"),
    ("show vrrp", "x_nxvrrp", "u"), ("show vrrp brief", "x_nxvrrp", "u"), ("show vpc", "x_vpc", "u"), ("show vpc brief", "x_vpc", "u"),
    ("show nve peers", "x_nve", "u"), ("show lldp neighbors", "x_nxlldp", "u"), ("show cdp neighbors", "x_cdp", "u"),
    ("show clock", "x_clock", "u"), ("show logging", "x_logging", "u"), ("show inventory", "x_inventory", "u"),
    ("show environment <rest...>", "x_env", "u"), ("show processes <rest...>", "x_proc", "u"), ("show users", "x_users", "u"),
    ("show ntp peer-status", "x_ntp", "u"), ("show ntp status", "x_ntp", "u"), ("show snmp", "x_snmp", "u"),
    ("show ip interface <if>", "x_ipif", "u"), ("show module", "x_module", "u"), ("show system resources", "x_sysres", "u"),
    ("show ip route summary", "x_rsum", "u"), ("show ip access-lists", "x_acls", "u"), ("show ip prefix-list", "x_plist", "u"),
    ("show route-map", "x_rmap", "u"), ("clear counters", "x_clrcnt", "u"),
    ("clear ip bgp <peer>", "x_clrbgp", "u"), ("clear ip bgp <peer> soft <rest...>", "x_clrbgp", "u"),
])
CFG[:0] = _pats([("spanning-tree <rest...>", "cfg", "g if")])
NEEDS.update({"x_nxbgp": "bgp", "x_nxbgp_pfx": "bgp", "x_nxbgp_nbr": "bgp", "x_nxbgp_adj": "bgp", "x_nxospfdb": "ospf",
              "x_nxospf": "ospf", "x_nxvrrp": "vrrp", "x_nxlacp": "lacp", "x_vpc": "vpc", "x_nxlldp": "lldp"})
if "lldp" not in FEATURES:
    FEATURES = (*FEATURES, "lldp")


def h_x_nxif(s, c):
    return iosxe.h_interfaces(s, c)


def h_x_nxstatus(s, c):
    return _vs.ios_if_status(s, nx=True)


def h_x_nxbgp(s, c):
    return _vs.nxos_bgp_table(s)


def h_x_nxbgp_pfx(s, c):
    return _vs.ios_bgp_prefix(s, c.w[-1])


def h_x_nxbgp_nbr(s, c):
    return _vs.ios_bgp_neighbors(s, c.w[4] if len(c.w) > 4 else None)


def h_x_nxbgp_adj(s, c):
    rows = _vs.bgp_adj(s, c.w[4], out=c.w[-1] == "advertised-routes")
    return "% No such neighbor\n" if rows is None else _vs.nxos_bgp_table(s, rows)


def h_x_nxpo(s, c):
    return _vs.nxos_portchannel(s, s.net.now)


def h_x_nxlacp(s, c):
    return iosxe.cfgsim.ios_lacp_neighbor(s.device, s.net.now, s.net)


def h_x_nxospfdb(s, c):
    return _vs.ios_ospf_database(s, nx=True)


def h_x_nxospf(s, c):
    return iosxe.h_ospf_sum(s, c) or ""


def h_x_nxvrrp(s, c):
    return _vs.ios_vrrp(s, brief=True)


def h_x_vpc(s, c):
    return "vPC domain id                     : not configured\n% vPC is not configured\n" if not any(
        ln.startswith("vpc domain") for ln in s.runcfg.lines) else "vPC domain id                     : 1\nPeer status                       : peer link not configured\n"


def h_x_nve(s, c):
    return s._cisco_show("show nve peers") if s._proc("vxlan") else ""


def h_x_nxlldp(s, c):
    return _vs.ios_lldp(s, nx=True)


def h_x_cdp(s, c):
    return iosxe.h_cdp(s, c)


def h_x_module(s, c):
    return (f"Mod Ports             Module-Type                      Model           Status\n"
            f"--- ----- ----------------------------------- --------------------- ---------\n"
            f"1   {len(_vs.ports(s)):<5} {_vs.model_name(s)[:35]:<35} {'N9K-NETGEO':<21} active *\n")


def h_x_sysres(s, c):
    return ("Load average:   1 minute: 0.10   5 minutes: 0.10   15 minutes: 0.10\nProcesses:   400 total, 1 running\n"
            "CPU states  :   1.00% user,   1.00% kernel,   98.00% idle\n")


def h_x_acls(s, c):
    return iosxe.h_acls(s, c)


HANDLERS_RC24 = {k[2:]: v for k, v in globals().items() if k.startswith("h_x_") and callable(v)}
FAM.handlers.update({k: v for k, v in iosxe.HANDLERS.items() if k.startswith("x_")})
FAM.handlers.update(HANDLERS_RC24)
FAM.handlers.update({"x_rsum": eos.h_x_rsum})
