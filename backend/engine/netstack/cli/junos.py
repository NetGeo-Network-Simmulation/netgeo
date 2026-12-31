"""Juniper Junos console depth (Slice 3.6): candidate/commit model, hierarchy, abbreviation, show, pipes, load.

An emulated dialect over the sim tables; no Juniper image is used or bundled. It serves ``nos == "junos"``
(config-gen's ``junos.j2``, pinned to Junos 26.2R1, marked PROVISIONAL in ``config-gen/targets.yaml``).

Configuration is a TREE (:class:`N`), not text. ``set`` / ``delete`` / ``deactivate`` / ``activate`` / ``rename`` /
``insert`` / ``load`` edit the CANDIDATE only; ``commit`` makes it the active configuration (pushing a snapshot on
the rollback history, newest first, 50 deep) and applies the DIFFERENCE between old and new active to the
simulator. The config-gen render (``set`` lines, including its ``delete`` lines) is replayed into the first active
tree, so ``show configuration | display set`` is the render's effective statements (``# comments`` and ``delete``
lines are gone, ``neighbor X`` + ``neighbor X description`` collapse to the deeper line, exactly as a device prints
set form); ``show configuration`` is the curly-brace form, and pasting either back (``load set terminal`` /
``load merge terminal``) rebuilds an identical tree. A schema (``SCH``: keyword, argument count, children) turns a
statement into segments (``unit 0``, ``family inet``, ``address 10.0.0.1/24``), gives unique-prefix keyword
abbreviation, closed containers (an unknown keyword is ``syntax error.``) and open ones (``"*"``: any further
statement is stored as a leaf). State (active, candidate, history, edit level) lives on the DEVICE
(``dev.junos_state``), so a second console session sees the same candidate, as the shared candidate of a device.

Commit model: TWO-STAGE with a shared candidate. ``commit`` / ``commit check`` / ``commit confirmed N`` /
``commit and-quit`` / ``commit comment "x"`` / ``rollback [N]`` (0..49; 0 = discard the candidate) / ``exit`` with
an "Exit with uncommitted changes?" question. ``commit confirmed N`` is ACCEPTED and answers its warning, a later
plain ``commit`` confirms it, but there is NO automatic rollback after N minutes (the sim runs on virtual time, not
the wall clock); ``rollback 1`` + ``commit`` undoes it by hand.

Sim effects, applied on ``commit`` (nothing before): ``family inet|inet6 address`` of ``unit 0`` (interface
addresses + connected routes), ``disable`` on the physical interface or ``unit 0`` (administrative state),
``routing-options static route .. next-hop`` (global and per ``routing-instances``, IPv4 + IPv6; the instance must
already exist in the sim), ``family ethernet-switching interface-mode`` / ``vlan members`` / ``native-vlan-id``
(port mode, access VLAN, trunk list; VLAN names resolve through ``vlans <name> vlan-id``). ``system host-name``
changes the prompt and ``show`` output after commit. Everything else (OSPF, BGP, IS-IS, VRF, policies, firewall
filters, vlans) changes the active configuration only; the sim keeps the processes it was built with.

Verified 2026-10-18 against juniper.net (junos13.1 "Entering and Exiting Configuration Mode"; the Junos 15.1X49
"commit / rollback" SRX guide, third-party hosted PDF on juniper.net): ``Entering configuration mode``, the
``[edit]`` banner, ``The configuration has been changed but not committed``, ``Exit with uncommitted changes?
[yes,no] (yes)``, ``Exiting configuration mode``, ``exit configuration-mode``, ``commit complete``, ``configuration
check succeeds``, ``commit confirmed will be automatically rolled back in N minutes unless confirmed``,
``rollback N`` -> ``load complete``, ``rollback 0`` discards, the check-out failure shape ``Missing mandatory
statement: '..'`` / ``error: configuration check-out failed: (missing mandatory statements)``, and ``+`` / ``-`` lines
under ``[edit ...]`` headers in ``show | compare``. The pages for 26.2 are JavaScript-rendered, so nothing was read
for the pinned release itself.

UNVERIFIED (remembered from consoles, no primary page read): the indentation of ``show | compare`` lines (marker +
three spaces + four per level), the ``!`` lines for activate/deactivate in it, and header selection (deepest
container present on both sides); every error wording other than the ones above: ``syntax error.`` (config mode,
caret line first), ``unknown command.`` (operational top level), ``missing argument.``, ``invalid value.``,
``'x' is ambiguous.`` with ``Possible completions:``, ``warning: statement not found``, ``error: device X not
found``, ``error: rollback index out of range``, the ``load`` error lines and ``load complete (N errors)``, ``error:
table X does not exist``; the ``(yes)`` / ``(no)`` default handling of the exit question (``yes`` leaves,
``no`` stays; the candidate survives the exit as on a device); the ``[Type ^D at a new line to end input]`` line of
``load .. terminal`` (the input ends on a line holding ``^D`` / Ctrl-D); the schema's keyword lists (closed containers
may reject something a real release accepts: ``interfaces``, ``unit``, ``family``, ``protocols`` top level, ``ospf``,
``bgp``, ``isis``, ``routing-options``, ``routing-instances``, ``vlans``; everything under an open ``*`` is accepted
unchecked); the validators (MTU range 64..65535, ``vlan-id`` 1..4094, unit 0..16385, AS 1..4294967295, RD shape);
the commit checks (external BGP group without ``peer-as``, ``vrf`` without ``route-distinguisher``, ``bgp`` without
``autonomous-system``); ``set cli screen-length`` answering ``Screen length set to N``; the shape of every ``show``
table (``show route`` protocol/preference table with ``Direct/0 Local/0 Static/5 OSPF/10 IS-IS/18 BGP/170``,
``show interfaces terse`` columns and ``--> 0/0`` on a loopback, ``show ospf neighbor``, ``show bgp summary``,
``show isis adjacency``, ``show vlans``, ``show arp``, ``show lldp neighbors``, ``show version``, ``show interfaces``
detail), ``OSPF instance is not running`` / ``error: BGP is not running``; ping / traceroute text (Junos prints a
BSD-style ``PING`` block and ``traceroute to .. 30 hops max, 40 byte packets``; ``Request timeout for icmp_seq N``,
``ping: cannot resolve X: Name or service not known``, ``ping: sendto: No route to host``); ``| count`` as
``Count: N lines``; ``| match`` / ``| except`` as case-sensitive regex search; ``| last`` default 10.

Deliberate simplifications (``ponytail:``):
- show output is a shape replica over the sim tables: the sim has no OSPF dead timer, BGP packet counters or
  uptimes, those print as ``-`` / 0; route age is the sim clock since start; ping defaults to 5 echoes (a device
  pings until Ctrl-C) and prints replies before timeouts (the sim reports no order);
- no ``?`` help, no ``copy`` / ``annotate`` / ``wildcard`` / ``load replace|patch|update`` / groups / ``configure
  exclusive`` locking (``configure private|exclusive`` open the same shared candidate), no commit scripts;
- the sim has one admin flag per interface, so ``disable`` on ``unit 0`` also takes the physical interface down
  (``show interfaces terse`` then prints the port ``down`` as well); only unit 0 maps to the sim interface; an
  Enter on the exit question is swallowed by the session (answer ``yes`` / ``no``);
- ``replace:`` / ``protect:`` tags in loaded text and ``version`` statements are ignored; ``load merge`` also takes
  set-style lines;
- ``delete`` without a path (delete this level) and ``rename`` / ``insert`` across differently shaped statements
  answer with an error instead of prompting.
"""
from __future__ import annotations

import copy
import re
import statistics
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Interface, IPv4Network, ip_address, ip_network
from typing import TYPE_CHECKING

from engine.netstack.addr import parse_ip_interface6
from engine.netstack.cli import acl4, acl6
from engine.netstack.cli.iosxe import Err, _pats, _resolve, _slot, _walk
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.iface import SubInterface
from engine.netstack.protocols.bgp import uptime_text
from engine.netstack.routing import AclRule, Route, Router
from engine.netstack.switching import Switch

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession

USER = "user"


# =============================== config tree ====================================
@dataclass
class N:
    """One statement: the ordered children keyed by their segment tuple (``("unit", "0")``)."""

    kids: dict[tuple[str, ...], N] = field(default_factory=dict)
    inactive: bool = False


class JErr(Exception):
    """Parse/semantic problem at token ``idx`` (``kind``: syntax | missing | invalid | ambig)."""

    def __init__(self, kind: str, idx: int, extra: list[str] | None = None) -> None:
        super().__init__(kind)
        self.kind, self.idx, self.extra, self.off = kind, idx, extra or [], 0


# ----- schema: keyword -> (argument count, children) ------------------------------
# children: None = leaf; dict = container; "*" in the dict = open (anything else is a stored leaf);
# "<name>" = a list keyed by its first token. argument count -1 = the rest of the line.
F, V, R = (0, None), (1, None), (-1, None)
O: dict = {"*": 1}
OPEN = (0, O)
_BGPC = {
    "description": V, "type": V, "peer-as": V, "local-address": V, "export": V, "import": V, "family": (1, O),
    "local-as": (1, O), "authentication-key": V, "multihop": OPEN, "ttl": V, "bfd-liveness-detection": OPEN,
    "remove-private": OPEN, "as-override": F, "passive": F, "allow": V, "preference": V, "hold-time": V,
    "keep": V, "disable": F, "local-interface": V, "metric-out": OPEN, "damping": F, "log-updown": F,
    "graceful-restart": OPEN, "multipath": OPEN, "cluster": V, "out-delay": V, "mtu-discovery": F,
    "accept-remote-nexthop": F, "vpn-apply-export": F, "apply-groups": V, "authentication-algorithm": V,
    "outbound-route-filter": OPEN, "traceoptions": OPEN, "path-selection": OPEN, "advertise-inactive": F,
    "advertise-peer-as": F, "no-aggregator-id": F, "precision-timers": F, "optimal-route-reflection": OPEN,
}
_BGPN = dict(_BGPC)
_BGPG = {**_BGPC, "neighbor": (1, _BGPN)}
_BGP = {**_BGPG, "group": (1, _BGPG)}
_OSPFI = {
    "passive": F, "metric": V, "priority": V, "interface-type": V, "hello-interval": V, "dead-interval": V,
    "authentication": OPEN, "bfd-liveness-detection": OPEN, "disable": F, "retransmit-interval": V,
    "transit-delay": V, "flood-reduction": F, "te-metric": V, "neighbor": V, "ldp-synchronization": OPEN,
    "apply-groups": V, "secondary": F, "demand-circuit": F, "no-interface-state-traps": F, "link-protection": F,
}
_OSPF = {
    "area": (1, {
        "interface": (1, _OSPFI), "stub": OPEN, "nssa": OPEN, "area-range": (1, O), "virtual-link": OPEN,
        "network-summary-export": V, "inter-area-prefix-export": V, "label-switched-path": OPEN,
        "authentication-type": V, "context-identifier": V, "apply-groups": V,
    }),
    "reference-bandwidth": V, "export": V, "import": V, "overload": OPEN, "spf-options": OPEN, "traceoptions": OPEN,
    "rib-group": V, "external-preference": V, "preference": V, "prefix-export-limit": V, "graceful-restart": OPEN,
    "domain-id": V, "no-rfc-1583": F, "no-nssa-abr": F, "database-protection": OPEN, "disable": F, "realm": V,
    "topology": OPEN, "traffic-engineering": OPEN, "lsa-refresh-interval": V, "backup-spf-options": OPEN,
    "sham-link": OPEN, "sham-link-remote": (1, O), "labeled-preference": V, "apply-groups": V,
    "source-packet-routing": OPEN,
}
_ISISL = {
    "metric": V, "disable": F, "passive": F, "priority": V, "hello-interval": V, "hold-time": V, "te-metric": V,
    "ipv4-multicast-metric": V, "ipv6-unicast-metric": V, "hello-authentication-key": V,
    "hello-authentication-type": V,
}
_ISIS = {
    "interface": (1, {
        "level": (1, _ISISL), "point-to-point": F, "passive": F, "disable": F, "lsp-interval": V,
        "csnp-interval": V, "hello-padding": V, "ldp-synchronization": OPEN, "bfd-liveness-detection": OPEN,
        "link-protection": F, "node-link-protection": F, "no-adjacency-down-notification": F,
        "no-ipv4-multicast": F, "no-ipv6-multicast": F, "mesh-group": V, "apply-groups": V,
    }),
    "level": (1, {
        "disable": F, "wide-metrics-only": F, "authentication-key": V, "authentication-type": V,
        "external-preference": V, "preference": V, "prefix-export-limit": V, "no-csnp-authentication": F,
        "no-hello-authentication": F, "no-psnp-authentication": F, "post-convergence-lfa": OPEN,
        "proxy-gateway": OPEN,
    }),
    "export": V, "import": V, "reference-bandwidth": V, "overload": OPEN, "spf-options": OPEN, "traceoptions": OPEN,
    "lsp-lifetime": V, "no-ipv4-routing": F, "no-ipv6-routing": F, "topologies": OPEN, "graceful-restart": OPEN,
    "disable": F, "rib-group": V, "preference": V, "backup-spf-options": OPEN, "source-packet-routing": OPEN,
    "traffic-engineering": OPEN, "clns-routing": F, "apply-groups": V, "authentication-key": V,
}
_PROTO = {
    "ospf": (0, _OSPF), "ospf3": (0, _OSPF), "bgp": (0, _BGP), "isis": (0, _ISIS),
    **{k: OPEN for k in ["rip", "ripng", "ldp", "mpls", "rsvp", "lldp", "lldp-med", "rstp", "mstp", "vstp", "igmp", "igmp-snooping", "mld", "pim", "msdp", "bfd", "evpn", "vrrp", "l2circuit", "layer2-control", "connections", "sflow", "dot1x", "oam", "router-advertisement", "neighbor-discovery", "router-discovery", "dcbx", "esis", "sampling", "ptp", "lacp", "dvmrp", "mvpn", "vpls", "l2-learning", "sap", "flow-monitoring"]},
    "apply-groups": V,
}
_STATIC_R = {
    "next-hop": V, "discard": F, "reject": F, "receive": F, "preference": V, "metric": V, "tag": V, "install": F,
    "no-install": F, "readvertise": F, "no-readvertise": F, "retain": F, "no-retain": F, "passive": F, "active": F,
    "community": V, "qualified-next-hop": (1, {"preference": V, "metric": V, "interface": V}), "resolve": F,
    "no-resolve": F, "as-path": OPEN, "next-table": V, "apply-groups": V,
}
_STATIC = {"route": (1, _STATIC_R), "defaults": OPEN, "rib-group": V}
_ROPT = {
    "router-id": V, "autonomous-system": (1, {"loops": V, "asdot-notation": F, "independent-domain": OPEN}),
    "static": (0, _STATIC), "aggregate": (0, {"route": (1, O), "defaults": OPEN}), "generate": OPEN,
    "rib": (1, {"static": (0, _STATIC), "*": 1}), "rib-groups": OPEN, "forwarding-table": OPEN, "martians": OPEN,
    "graceful-restart": OPEN, "maximum-paths": V, "multipath": OPEN, "interface-routes": OPEN,
    "instance-import": V, "instance-export": V, "resolution": OPEN, "source-routing": OPEN, "fate-sharing": OPEN,
    "flow": OPEN, "nonstop-routing": F, "validation": OPEN, "apply-groups": V, "options": OPEN,
}
_ADDR = {
    "primary": F, "preferred": F, "destination": V, "broadcast": V, "master-only": F, "arp": (1, O),
    "vrrp-group": (1, {
        "virtual-address": V, "priority": V, "accept-data": F, "preempt": OPEN, "authentication-type": V,
        "authentication-key": V, "advertise-interval": V, "track": OPEN, "*": 1,
    }),
}
_FAMILY = {
    "address": (1, _ADDR), "filter": (0, {"input": V, "output": V, "input-list": V, "output-list": V}), "mtu": V,
    "dhcp": OPEN, "rpf-check": OPEN, "sampling": OPEN, "policer": OPEN, "no-redirects": F, "targeted-broadcast": OPEN,
    "unnumbered-address": (1, O), "interface-mode": V, "vlan": (0, {"members": V}), "native-vlan-id": V,
    "storm-control": V, "recovery-timeout": V, "service": OPEN, "max-sessions": V, "apply-groups": V,
    "ipsec-sa": V, "disable": F,
}
_UNIT = {
    "description": V, "disable": F, "enable": F, "vlan-id": V, "family": (1, _FAMILY), "bandwidth": V,
    "encapsulation": V, "apply-groups": V, "proxy-arp": OPEN, "arp-resp": F, "point-to-point": F, "multipoint": F,
    "peer-unit": V, "tunnel": OPEN, "clear-dont-fragment-bit": F, "input-vlan-map": OPEN, "output-vlan-map": OPEN,
    "vlan-tags": OPEN, "traps": F, "no-traps": F, "accounting-profile": V, "inner-vlan-id": V,
    "layer2-policer": OPEN, "dynamic-call-admission-control": OPEN,
}
_IFACE = {
    "description": V, "mtu": V, "disable": F, "enable": F, "vlan-tagging": F, "flexible-vlan-tagging": F,
    "native-vlan-id": V, "speed": V, "link-mode": V, "encapsulation": V, "unit": (1, _UNIT),
    "gigether-options": OPEN, "ether-options": OPEN, "aggregated-ether-options": OPEN, "fastether-options": OPEN,
    "redundant-ether-options": OPEN, "serial-options": OPEN, "sonet-options": OPEN, "hold-time": OPEN,
    "damping": OPEN, "apply-groups": V, "no-traps": F, "traps": F, "mac": V, "per-unit-scheduler": F,
    "flow-control": F, "no-flow-control": F, "clocking": V, "shared-scheduler": F, "schedulers": V,
}
_TERM = (1, {"from": OPEN, "to": OPEN, "then": OPEN, "apply-groups": V})
_POPT = {
    "policy-statement": (1, {"term": _TERM, "from": OPEN, "to": OPEN, "then": OPEN, "apply-groups": V}),
    "community": (1, {"members": V, "invert-match": F}), "prefix-list": (1, O), "as-path": (2, None),
    "as-path-group": (1, O), "route-filter-list": (1, O), "condition": (1, O), "damping": (1, O),
    "apply-groups": V,
}
_FW = {
    "family": (1, {"filter": (1, {"term": _TERM, "interface-specific": F, "apply-groups": V}), "*": 1}),
    "filter": (1, {"term": _TERM, "interface-specific": F, "apply-groups": V}), "policer": (1, O),
    "prefix-action": (1, O), "apply-groups": V,
}
_RINST = {
    "instance-type": V, "route-distinguisher": V, "interface": V, "vrf-target": R, "vrf-import": V, "vrf-export": V,
    "routing-options": (0, _ROPT), "protocols": (0, _PROTO), "vrf-table-label": F, "forwarding-options": OPEN,
    "apply-groups": V, "description": V, "no-vrf-advertise": F, "vrf-propagate-ttl": F, "no-vrf-propagate-ttl": F,
    "mvpn": OPEN,
}
_VLAN = {
    "vlan-id": V, "description": V, "l3-interface": V, "interface": V, "vlan-id-list": V, "no-local-switching": F,
    "filter": OPEN, "vxlan": OPEN, "isolated-vlan": V, "apply-groups": V,
}
SCH: dict = {
    "system": (0, {
        "host-name": V, "domain-name": V, "domain-search": V, "time-zone": V, "name-server": V,
        "root-authentication": OPEN, "login": OPEN, "services": OPEN, "syslog": OPEN, "ntp": OPEN,
        "static-host-mapping": (1, O), "*": 1,
    }),
    "interfaces": (0, {"interface-range": (1, O), "apply-groups": V, "<name>": (0, _IFACE)}),
    "routing-options": (0, _ROPT),
    "protocols": (0, _PROTO),
    "policy-options": (0, _POPT),
    "firewall": (0, _FW),
    "routing-instances": (0, {"apply-groups": V, "<name>": (0, _RINST)}),
    "vlans": (0, {"<name>": (0, _VLAN)}),
    "bridge-domains": (0, {"<name>": (0, O)}),
    "groups": (1, O), "apply-groups": V,
    **{k: OPEN for k in ["chassis", "snmp", "forwarding-options", "services", "security", "class-of-service", "event-options", "applications", "access", "multi-chassis", "switch-options", "ethernet-switching-options", "poe", "virtual-chassis", "accounting-options", "logical-systems", "tenants"]},
}

# a leaf with these keywords holds ONE value: setting another replaces it
SINGLE = frozenset(
    ["host-name", "domain-name", "description", "mtu", "router-id", "autonomous-system", "vlan-id", "type", "peer-as", "local-address", "instance-type", "route-distinguisher", "interface-mode", "native-vlan-id", "preference", "metric", "hold-time", "speed", "reference-bandwidth", "encapsulation", "link-mode", "vrf-target"])
INLINE = frozenset(("from", "then", "route"))   # printed on one line when they hold a single leaf


def _lkey(seg: tuple[str, ...]) -> tuple[str, ...]:
    return seg[:2] if seg[0] == "vrf-target" and len(seg) > 2 and seg[1] in ("import", "export") else seg[:1]


# ----- validators (value tokens of a keyword) --------------------------------------
def _num(lo: int, hi: int):
    return lambda a, _p: a[0].isdigit() and lo <= int(a[0]) <= hi


def _asn(a, _p) -> bool:
    return bool(re.fullmatch(r"\d+(\.\d+)?", a[0])) and 1 <= int(a[0].split(".")[0]) <= 4294967295


def _ip(a, _p) -> bool:
    try:
        ip_address(a[0])
    except ValueError:
        return False
    return True


def _addr(a, p) -> bool:
    if p is None or p[0] != "family":
        return True
    try:
        if p[1] == "inet":
            IPv4Interface(a[0])
        elif p[1] == "inet6":
            parse_ip_interface6(a[0])
    except ValueError:
        return False
    return True


def _route(a, _p) -> bool:
    try:
        ip_network(a[0], strict=False)
    except ValueError:
        return a[0] == "default"
    return True


def _area(a, _p) -> bool:
    return a[0].isdigit() or _ip(a, None)


def _in(*ok: str):
    return lambda a, _p: a[0] in ok


_RD = re.compile(r"(\d+(\.\d+)?|\d+\.\d+\.\d+\.\d+):\d+")
VAL = {
    "mtu": _num(64, 65535), "vlan-id": _num(1, 4094), "unit": _num(0, 16385), "autonomous-system": _asn,
    "peer-as": _asn, "router-id": _ip, "local-address": _ip, "address": _addr, "route": _route, "area": _area,
    "interface-mode": _in("access", "trunk"),
    "instance-type": _in("vrf", "virtual-router", "forwarding", "l2vpn", "vpls", "virtual-switch", "mac-vrf",
                         "evpn", "no-forwarding", "layer2-control", "mpls-internet-multicast"),
    "route-distinguisher": lambda a, _p: bool(_RD.fullmatch(a[0])),
    "type": lambda a, p: p is None or p[0] != "group" or a[0] in ("internal", "external"),
    "neighbor": lambda a, p: p is None or p[0] != "group" or _ip(a, None),
    "native-vlan-id": _num(1, 4094),
}


def _lookup(sch: dict, tok: str, i: int):
    if tok in sch and tok not in ("*", "<name>"):
        return tok, sch[tok]
    if "<name>" in sch:
        return tok, sch["<name>"]
    hit = [k for k in sch if k not in ("*", "<name>") and k.startswith(tok)]
    if len(hit) > 1:
        raise JErr("ambig", i, sorted(hit))
    return (hit[0], sch[hit[0]]) if hit else (None, None)


def parse(toks: list[str], sch: dict | None, partial: bool = False) -> list[tuple[str, ...]]:
    """Statement tokens -> segments, abbreviations expanded. ``partial`` lets the last segment lack arguments
    (delete / show paths)."""
    segs: list[tuple[str, ...]] = []
    i = 0
    while i < len(toks):
        if sch is None:
            raise JErr("syntax", i)
        kw, ent = _lookup(sch, toks[i], i)
        if ent is None:
            if "*" in sch:
                segs.append(tuple(toks[i:]))
                return segs
            raise JErr("syntax", i)
        n, kids = ent
        need = len(toks) - i if n < 0 else 1 + n
        if i + need > len(toks) or (n < 0 and need < 2):
            if partial:
                segs.append((kw, *toks[i + 1:]))
                return segs
            raise JErr("missing", len(toks))
        seg = (kw, *toks[i + 1:i + need])
        if kw in VAL and len(seg) > 1 and not VAL[kw](seg[1:], segs[-1] if segs else None):
            raise JErr("invalid", i + 1)
        segs.append(seg)
        i += need
        sch = kids
    return segs


def _sch_after(segs: list[tuple[str, ...]]) -> dict | None:
    """Children schema below an (already canonical) segment path; None for a leaf."""
    sch: dict | None = SCH
    for seg in segs:
        if sch is None:
            return None
        _, ent = _lookup(sch, seg[0], 0)
        sch = ent[1] if ent else None
    return sch


# ----- tree operations ------------------------------------------------------------------
def _put(root: N, segs: list[tuple[str, ...]]) -> N:
    n = root
    for i, seg in enumerate(segs):
        if i == len(segs) - 1 and seg[0] in SINGLE and len(seg) > 1 and seg not in n.kids:
            lk = _lkey(seg)
            old = [k for k in n.kids if _lkey(k) == lk]
            if old:
                n.kids = {(seg if k == old[0] else k): (N() if k == old[0] else v)
                          for k, v in n.kids.items() if k == old[0] or k not in old}
        n = n.kids.setdefault(seg, N())
    return n


def _find(root: N, segs: list[tuple[str, ...]]) -> list[tuple[N, tuple[str, ...], N]]:
    """(parent, key, node) of every statement matching the path; each segment matches by token prefix."""
    cur = [(root, None, root)]
    for seg in segs:
        cur = [(n, k, c) for _, _, n in cur for k, c in n.kids.items() if k[:len(seg)] == seg]
    return [] if not segs else cur


def _kids(n: N, kw: str) -> list[tuple[tuple[str, ...], N]]:
    return [(k, c) for k, c in n.kids.items() if k[0] == kw]


def _prune(root: N, segs: list[tuple[str, ...]]) -> N:
    """A copy holding only the statements matching ``segs`` (and their ancestors)."""
    out = N()

    def walk(src: N, dst: N, rest: list[tuple[str, ...]]) -> None:
        for k, c in src.kids.items():
            if k[:len(rest[0])] == rest[0]:
                d = N(inactive=c.inactive)
                if len(rest) == 1:
                    d.kids = copy.deepcopy(c.kids)
                else:
                    walk(c, d, rest[1:])
                if len(rest) == 1 or d.kids:
                    dst.kids[k] = d
    if segs:
        walk(root, out, segs)
    return out


# ----- rendering ----------------------------------------------------------------------------
def _hdr(path: list[tuple[str, ...]]) -> str:
    return "[edit" + "".join(" " + " ".join(k) for k in path) + "]"


def _curly(n: N, ind: int = 0) -> list[str]:
    out, pad, items = [], "    " * ind, list(n.kids.items())
    i = 0
    while i < len(items):
        k, c = items[i]
        pre = "inactive: " if c.inactive else ""
        head = " ".join(k)
        if k[0] == "members" and len(k) == 2 and not c.kids:      # members [ a b ]; as a device folds them
            j = i
            while j + 1 < len(items) and items[j + 1][0][0] == "members" and len(items[j + 1][0]) == 2:
                j += 1
            if j > i:
                out.append(f"{pad}{pre}members [ {' '.join(items[x][0][1] for x in range(i, j + 1))} ];")
                i = j + 1
                continue
        if not c.kids:
            out.append(f"{pad}{pre}{head};")
        elif (k[0] in INLINE and len(c.kids) == 1 and not next(iter(c.kids.values())).kids
              and not next(iter(c.kids.values())).inactive):
            out.append(f"{pad}{pre}{head} {' '.join(next(iter(c.kids)))};")
        else:
            out.append(f"{pad}{pre}{head} {{")
            out += _curly(c, ind + 1)
            out.append(f"{pad}}}")
        i += 1
    return out


def _setlines(n: N, pre: tuple[str, ...] = ()) -> list[str]:
    out = []
    for k, c in n.kids.items():
        p = pre + k
        out += _setlines(c, p) if c.kids else ["set " + " ".join(p)]
        if c.inactive:
            out.append("deactivate " + " ".join(p))
    return out


def display_set(text_or_tree: str | N) -> str:
    """The ``| display set`` text of a ``set`` script (config-gen's render) or a tree."""
    tree = load_set_text(text_or_tree)[0] if isinstance(text_or_tree, str) else text_or_tree
    lines = _setlines(tree)
    return "\n".join(lines) + "\n" if lines else ""


def _compare(old: N, new: N) -> str:
    out: list[str] = []
    cur: list = [None]

    def emit(path: tuple, line: str) -> None:
        if cur[0] != path:
            out.append(_hdr(list(path)))
            cur[0] = path
        out.append(line)

    def tree(path: tuple, mark: str, k: tuple, c: N) -> None:
        for ln in _curly(N({k: c})):
            emit(path, f"{mark}   {ln}")

    def rec(path: tuple, o: N, n: N) -> None:
        gone = [k for k in o.kids if k not in n.kids]
        for k, c in n.kids.items():
            oc = o.kids.get(k)
            if oc is None:
                for g in [g for g in gone if _lkey(g) == _lkey(k) and len(g) == len(k)]:
                    tree(path, "-", g, o.kids[g])
                    gone.remove(g)
                tree(path, "+", k, c)
                continue
            if oc.inactive != c.inactive:
                emit(path, f"!   {'inactive' if c.inactive else 'active'}: {' '.join(k)};")
            if oc.kids != c.kids:
                rec(path + (k,), oc, c)
        for g in gone:
            tree(path, "-", g, o.kids[g])

    rec((), old, new)
    return "\n".join(out) + "\n" if out else ""


# ----- loading text --------------------------------------------------------------------------
_TOK = re.compile(r'"[^"]*"|\[|\]|[^\s"\[\]]+')
_CTOK = re.compile(r'"[^"]*"|[{};]|\[|\]|[^\s{};"\[\]]+')


def _toks(line: str) -> tuple[list[str], list[int]]:
    ms = list(_TOK.finditer(line))
    return [m.group() for m in ms], [m.start() for m in ms]


def _expand(toks: list[str], offs: list[int]) -> list[tuple[list[str], list[int]]]:
    if "[" not in toks:
        return [(toks, offs)]
    i = toks.index("[")
    if "]" not in toks[i:]:
        raise JErr("syntax", len(toks))
    j = toks.index("]", i)
    return [(toks[:i] + [t] + toks[j + 1:], offs[:i] + [o] + offs[j + 1:])
            for t, o in zip(toks[i + 1:j], offs[i + 1:j])]


VERBS = ("set", "delete", "deactivate", "activate", "rename", "insert")


def _apply(root: N, verb: str, toks: list[str], offs: list[int], edit: list[tuple[str, ...]], end: int) -> str:
    """One ``set``-family statement against ``root`` below ``edit``. Returns a warning text ('' = silent)."""
    sch = _sch_after(edit)
    try:
        if verb in ("set", "deactivate", "activate") or (verb == "delete"):
            if not toks:
                raise JErr("missing", 0)
            warn = ""
            for tk, of in _expand(toks, offs):
                try:
                    segs = parse(tk, sch, partial=verb == "delete")
                except JErr as e:
                    e.off = of[e.idx] if e.idx < len(of) else end
                    raise
                if verb == "set":
                    _put(root, edit + segs)
                    continue
                hits = _find(root, edit + segs)
                if not hits:
                    warn = "warning: statement not found\n"
                for parent, key, node in hits:
                    if verb == "delete":
                        parent.kids.pop(key, None)
                    else:
                        node.inactive = verb == "deactivate"
            return warn
        return _rename_insert(root, verb, toks, offs, edit, sch, end)
    except JErr as e:
        if not e.off:
            e.off = offs[e.idx] if e.idx < len(offs) else end
        raise


def _rename_insert(root, verb, toks, offs, edit, sch, end) -> str:
    word = "to" if verb == "rename" else None
    cut = next((i for i, t in enumerate(toks) if t == word or (word is None and t in ("before", "after"))), None)
    if cut is None or cut == 0:
        raise JErr("missing", len(toks))
    if cut + 1 >= len(toks):
        raise JErr("missing", len(toks))
    segs = parse(toks[:cut], sch)
    hits = _find(root, edit + segs)
    if len(hits) != 1:
        return "warning: statement not found\n"
    parent, key, _node = hits[0]
    rest = toks[cut + 1:]
    psch = _sch_after(edit + segs[:-1])
    if verb == "rename":
        new = tuple(rest) if len(rest) == len(key) else (key[0], *rest)
        if len(new) != len(key):
            raise JErr("syntax", cut + 1)
        if new in parent.kids:
            raise JErr("invalid", cut + 1)
        parent.kids = {(new if k == key else k): v for k, v in parent.kids.items()}
        return ""
    sib = parse(rest if rest[0] == key[0] else [key[0], *rest], psch)[-1]
    if sib not in parent.kids or sib == key:
        raise JErr("invalid", cut + 1)
    order = [k for k in parent.kids if k != key]
    order.insert(order.index(sib) + (toks[cut] == "after"), key)
    parent.kids = {k: parent.kids[k] for k in order}
    return ""


def load_set_text(text: str) -> tuple[N, str | None]:
    """Replay a ``set`` script (config-gen's render: ``# comments``, ``set``, ``delete``) into a fresh tree."""
    root, ver = N(), None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            m = re.match(r"#\s*target:.*?(\S+)$", line)
            ver = ver or (m[1] if m else None)
            continue
        toks, offs = _toks(line)
        if toks and toks[0] in VERBS:
            try:
                _apply(root, toks[0], toks[1:], offs[1:], [], len(line))
            except JErr:
                pass
    return root, ver


def _curly_ops(text: str) -> list[tuple[str, list[str]]]:
    """Curly-brace text -> ``set`` / ``deactivate`` statements (absolute token lists)."""
    body = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.DOTALL)
    ops: list[tuple[str, list[str]]] = []
    path: list[list[str]] = []
    cur: list[str] = []

    def clean(toks: list[str]) -> tuple[list[str], bool]:
        off = bool(toks) and toks[0] == "inactive:"
        toks = toks[1:] if off else toks
        return ([t for t in toks if t not in ("replace:", "protect:")], off)

    for t in _CTOK.findall(body):
        if t == "{":
            toks, off = clean(cur)
            path.append(toks)
            flat = [x for p in path for x in p]
            ops.append(("set", flat))
            if off:
                ops.append(("deactivate", flat))
            cur = []
        elif t == "}":
            if cur or not path:
                raise JErr("syntax", 0)
            path.pop()
        elif t == ";":
            toks, off = clean(cur)
            cur = []
            flat = [x for p in path for x in p] + toks
            if not toks or (not path and toks[0] == "version"):
                continue
            ops.append(("set", flat))
            if off:
                ops.append(("deactivate", flat))
        else:
            cur.append(t)
    if path or cur:
        raise JErr("syntax", 0)
    return ops


# =============================== state ==========================================
@dataclass
class State:
    active: N
    version: str | None = None
    cand: N | None = None
    hist: list[N] = field(default_factory=list)       # previous actives, newest first (rollback 1 = hist[0])
    edit: list[tuple[str, ...]] = field(default_factory=list)
    confirm_pending: int | None = None
    loading: str | None = None
    buf: list[str] = field(default_factory=list)
    fmt: str = ""                                      # per-command: "set" for | display set
    cmp: int | None = None                             # per-command: compare against rollback N (0 = active)
    do_cmp: bool = False


def start(s: CliSession) -> None:
    """Attach (or create) the device's configuration state. A device without a config-gen render gets a config
    holding its host name."""
    dev = s.device
    s.confirm = None
    bare = s.runcfg is None
    if bare:
        s.runcfg = RunningConfig("", (), "#", None, (), "delete")
    st = getattr(dev, "junos_state", None)
    if st is None:
        root, ver = load_set_text(s.runcfg.text())
        if bare:
            _put(root, [("system",), ("host-name", dev.name)])
        st = dev.junos_state = State(root, ver)
    s.j = st
    _sync_runcfg(s)


def _sync_runcfg(s: CliSession) -> None:
    lines = display_set(s.j.active).splitlines()
    s.runcfg.lines = lines


def hostname(s: CliSession) -> str:
    for _, c in _kids(s.j.active, "system"):
        for k, _c in _kids(c, "host-name"):
            return k[1]
    return s.device.name


def prompt(s: CliSession) -> str:
    return f"{USER}@{hostname(s)}{'#' if s.mode == 'config' else '>'}"


def _dirty(st: State) -> bool:
    return st.cand is not None and st.cand != st.active


# =============================== errors / pipes ==================================
class _Out(Exception):
    def __init__(self, text: str) -> None:
        self.text = text


def _caret(s: CliSession, off: int) -> str:
    return " " * (len(prompt(s)) + 1 + off) + "^\n"


def _jfail(s: CliSession, e: JErr, line: str) -> str:
    off = e.off
    if e.kind == "missing":
        return _caret(s, len(line.rstrip())) + "missing argument.\n"
    if e.kind == "invalid":
        return _caret(s, off) + "invalid value.\n"
    if e.kind == "ambig":
        tok = line[off:].split()[0] if line[off:].split() else ""
        return (_caret(s, off) + f"'{tok}' is ambiguous.\nPossible completions:\n"
                + "".join(f"  {k}\n" for k in e.extra))
    return _caret(s, off) + "syntax error.\n"


_PIPES = ("compare", "count", "display", "except", "find", "last", "match", "no-more")


def _split(line: str) -> tuple[str, list[tuple[list[str], list[int]]]]:
    """``cmd | p1 | p2`` -> (cmd, [(tokens, offsets)]); ``|`` inside quotes does not split."""
    cuts, q = [], False
    for i, ch in enumerate(line):
        if ch == '"':
            q = not q
        elif ch == "|" and not q:
            cuts.append(i)
    if not cuts:
        return line, []
    pipes = []
    for a, b in zip(cuts, [*cuts[1:], len(line)]):
        toks, offs = _toks(line[a + 1:b])
        pipes.append((toks, [o + a + 1 for o in offs]))
    return line[:cuts[0]], pipes


def _pipes(s: CliSession, pipes: list[tuple[list[str], list[int]]]) -> list[tuple[str, list[str]]]:
    """Consume ``display set`` / ``compare`` into the state, return the text filters still to run."""
    st = s.j
    st.fmt, st.cmp, st.do_cmp = "", None, False
    rest = []
    for toks, offs in pipes:
        if not toks:
            e = JErr("missing", 0)
            e.off = 0
            raise _Out(_jfail(s, e, ""))
        hit = [p for p in _PIPES if p == toks[0] or p.startswith(toks[0])]
        hit = [toks[0]] if toks[0] in hit else hit
        if len(hit) > 1:
            raise _Out(_caret(s, offs[0]) + f"'{toks[0]}' is ambiguous.\nPossible completions:\n"
                       + "".join(f"  {k}\n" for k in hit))
        if not hit:
            raise _Out(_caret(s, offs[0]) + "syntax error.\n")
        verb = hit[0]
        if verb == "display":
            if toks[1:2] != ["set"]:
                raise _Out(_caret(s, offs[1] if len(toks) > 1 else offs[0] + 7) + "syntax error.\n")
            st.fmt = "set"
        elif verb == "compare":
            st.do_cmp = True
            if len(toks) > 1:
                if toks[1] != "rollback" or len(toks) < 3 or not toks[2].isdigit():
                    raise _Out(_caret(s, offs[1]) + "syntax error.\n")
                st.cmp = int(toks[2])
        else:
            if verb in ("match", "except", "find") and len(toks) < 2:
                raise _Out(_caret(s, offs[0] + len(toks[0]) + 1) + "missing argument.\n")
            rest.append((verb, toks[1:]))
    return rest


def _filter(out: str, rest: list[tuple[str, list[str]]]) -> str:
    for verb, args in rest:
        lines = out.splitlines()
        rx = None
        if args and verb in ("match", "except", "find"):
            try:
                rx = re.compile(args[0].strip('"'))
            except re.error:
                raise _Out("error: invalid regular expression\n") from None
        if verb == "match":
            lines = [x for x in lines if rx.search(x)]
        elif verb == "except":
            lines = [x for x in lines if not rx.search(x)]
        elif verb == "find":
            i = next((n for n, x in enumerate(lines) if rx.search(x)), len(lines))
            lines = lines[i:]
        elif verb == "last":
            lines = lines[-(int(args[0]) if args and args[0].isdigit() else 10):]
        elif verb == "count":
            out = f"Count: {len(lines)} lines\n"
            continue
        out = "".join(x + "\n" for x in lines)
    return out


# =============================== entry point =====================================
def run(s: CliSession, line: str) -> str:
    st = s.j
    line = line.strip()
    pend = getattr(s, "confirm", None)
    if pend is not None:
        s.confirm = None
        return pend(line.lower() in ("", "y", "yes"))
    if st.loading:
        return _load_line(s, line)
    if not line or (line.startswith("#") and s.mode == "config"):
        return ""
    try:
        head, raw = _split(line)
        rest = _pipes(s, raw)
        out = _cfg(s, head, line) if s.mode == "config" else _op(s, head, line)
        return _filter(out, rest)
    except _Out as o:
        return o.text
    finally:
        st.fmt, st.cmp, st.do_cmp = "", None, False


# =============================== operational mode ================================
_GHOST_SHOW = ["chassis", "system", "log", "ethernet-switching", "spanning-tree", "vrrp", "mpls", "ldp", "rsvp", "evpn", "firewall", "class-of-service", "security", "ntp", "snmp", "pfe", "bfd", "igmp", "pim", "multicast", "services", "sampling", "policer", "lacp", "rip", "ripng", "bridge", "dot1x", "poe", "virtual-chassis", "task", "ipv6", "cli", "policy"]
_GHOST_TOP = ["clear", "request", "restart", "start", "telnet", "ssh", "test", "monitor", "file", "help", "mtrace", "save", "load"]
OP = _pats([
    ("configure <m?>", "configure", "*"), ("exit", "oexit", "*"), ("quit", "oexit", "*"),
    ("set cli <rest...>", "setcli", "*"),
    ("show configuration <rest...>", "showcfg", "*"),
    ("show interfaces", "ifaces", "*"), ("show interfaces terse", "iterse", "*"),
    ("show interfaces terse <if>", "iterse", "*"), ("show interfaces <if>", "ifaces", "*"),
    ("show interfaces <if> terse", "iterse", "*"), ("show interfaces <if> detail", "ifaces", "*"),
    ("show interfaces <if> extensive", "ifaces", "*"), ("show interfaces <if> brief", "ifaces", "*"),
    ("show interfaces detail", "ifaces", "*"), ("show interfaces extensive", "ifaces", "*"),
    ("show interfaces brief", "ifaces", "*"), ("show interfaces descriptions", "idesc", "*"),
    ("show route", "route", "*"), ("show route table <t>", "route", "*"), ("show route protocol <p>", "route", "*"),
    ("show route <pfx>", "route", "*"), ("show route detail", "route", "*"), ("show route <pfx> detail", "route", "*"),
    ("show ospf overview", "ospf_overview", "*"), ("show ospf interface", "ospf_iface", "*"),
    ("show ospf neighbor", "ospf_nbr", "*"), ("show ospf <rest...>", "ghost", "*"),
    ("show bgp summary", "bgp_sum", "*"), ("show bgp neighbor", "bgp_nbr", "*"), ("show bgp neighbor <peer>", "bgp_nbr", "*"),
    ("show bgp <rest...>", "ghost", "*"),
    ("show isis adjacency", "isis_adj", "*"), ("show isis database", "isis_db", "*"), ("show isis <rest...>", "ghost", "*"),
    ("show vlans", "vlans", "*"), ("show version", "version", "*"), ("show arp", "arp", "*"),
    ("show arp no-resolve", "arp", "*"), ("show lldp neighbors", "lldp", "*"),
    *[(f"show {g} <rest...>", "ghost", "*") for g in _GHOST_SHOW],
    ("ping <host> <rest...>", "ping", "*"), ("traceroute <host> <rest...>", "trace", "*"),
    *[(f"{g} <rest...>", "ghost", "*") for g in _GHOST_TOP],
])


def _op(s: CliSession, head: str, line: str) -> str:
    words, offs = _toks(head)
    if not words:
        return ""
    try:
        pat, canon = _resolve(OP, words)
    except Err as e:
        return _op_fail(s, e, words, offs, head)
    return OPH[pat.h](s, canon)


def _op_fail(s: CliSession, e: Err, words: list[str], offs: list[int], head: str) -> str:
    if e.kind == "incomplete":
        return _caret(s, len(head.rstrip())) + "missing argument.\n"
    if e.kind == "ambiguous":
        cands, _ = _walk(OP, words[:e.idx])
        tok = words[e.idx].lower()
        kws = sorted({t for p in cands if (t := _slot(p, e.idx)) and t[0] != "<" and t.startswith(tok)})
        return (_caret(s, offs[e.idx]) + f"'{words[e.idx]}' is ambiguous.\nPossible completions:\n"
                + "".join(f"  {k}\n" for k in kws))
    return _caret(s, offs[e.idx]) + ("unknown command.\n" if e.idx == 0 else "syntax error.\n")


def h_configure(s, w):
    st = s.j
    s.mode, st.edit = "config", []
    if st.cand is None:
        st.cand = copy.deepcopy(st.active)
    return "Entering configuration mode\n" + ("The configuration has been changed but not committed\n"
                                              if _dirty(st) else "")


def h_oexit(s, w):
    return ""


def h_setcli(s, w):
    for k, msg in (("screen-length", "Screen length set to"), ("screen-width", "Screen width set to")):
        if len(w) > 3 and k.startswith(w[2]) and w[3].isdigit():
            return f"{msg} {w[3]}\n"
    return ""


def h_ghost(s, w):
    return f"error: {' '.join(w[:2] if w[0] == 'show' else w[:1])} is not implemented in the NetGeo console.\n"


# ----- config / route views --------------------------------------------------------------------
def _show_tree(s: CliSession, tree: N, edit: list, path: list[tuple[str, ...]], top: bool) -> str:
    st = s.j
    full = edit + path
    if st.do_cmp:
        base = st.active if st.cmp in (None, 0) else _roll(st, st.cmp)
        return _compare(base, tree)
    if st.fmt == "set":
        return display_set(_prune(tree, full) if full else tree)
    node = _prune(tree, full) if full else tree
    for seg in edit:
        node = node.kids.get(seg) or N()
    lines = _curly(node)
    if top and not full and st.version:
        lines.insert(0, f"version {st.version};")
    return "".join(x + "\n" for x in lines)


def _roll(st: State, n: int) -> N:
    if not 0 < n <= len(st.hist):
        raise _Out("error: rollback index out of range\n")
    return st.hist[n - 1]


def h_showcfg(s, w):
    toks = w[2:]
    try:
        path = parse(toks, SCH, partial=True) if toks else []
    except JErr as e:
        e.off = _toks(" ".join(w))[1][2 + e.idx] if e.idx < len(toks) else 0
        raise _Out(_jfail(s, e, " ".join(w))) from None
    return _show_tree(s, s.j.active, [], path, True)


# --- interfaces ----------------------------------------------------------------------------------
def _lif(name: str) -> str:
    return name if "." in name else name + ".0"


def _cfg_ifaces(s: CliSession) -> dict[str, N]:
    return {k[0]: c for _, ifs in _kids(s.j.active, "interfaces") for k, c in ifs.kids.items()
            if k[0] not in ("interface-range", "apply-groups")}


def _units(node: N) -> list[tuple[str, N]]:
    return [(k[1], c) for k, c in _kids(node, "unit")]


def _families(unit: N) -> list[tuple[str, list[str]]]:
    out = []
    for k, f in _kids(unit, "family"):
        out.append((k[1], [a[1] for a, _c in _kids(f, "address")]))
    return out


def _all_ifnames(s: CliSession) -> list[str]:
    names = [n for n, i in s.device.interfaces.items() if not isinstance(i, SubInterface)]  # a unit is a row under its port
    names += [n for n in _cfg_ifaces(s) if n not in names]
    return names


def _up(s: CliSession, name: str, cfg: N | None) -> tuple[bool, bool]:
    """(admin up, link up)."""
    sim = s.device.interfaces.get(name)
    off = cfg is not None and bool(_kids(cfg, "disable"))
    if sim is not None:
        return sim.enabled and not off, (sim.enabled if name.startswith("lo") else sim.is_up)
    return not off, name.startswith("lo") and not off


_PROTO_COL = {"ethernet-switching": "eth-switch"}


def h_iterse(s, w):
    want = next((x for x in w[3:] + w[2:3] if x not in ("terse", "interfaces")), None)
    wphys, _, wunit = (want or "").partition(".")
    cfg = _cfg_ifaces(s)
    names = _all_ifnames(s)
    if want and wphys not in names:
        return f"error: device {wphys} not found\n"
    out = [f"{'Interface':<24}{'Admin':<6}{'Link':<5}{'Proto':<9}{'Local':<22}Remote"]
    for name in names:
        if wphys and name != wphys:
            continue
        node = cfg.get(name)
        admin, link = _up(s, name, node)
        row = f"{name:<24}{'up' if admin else 'down':<6}{'up' if link else 'down'}"
        units = _units(node) if node else []
        if not wunit:
            out.append(row.rstrip())
        for u, un in units:
            if wunit and u != wunit:
                continue
            uadmin = admin and not _kids(un, "disable")
            ulink = link and uadmin
            fams = _families(un)
            lo = name.startswith("lo")
            rows = []
            for fam, addrs in fams or [("", [])]:
                for a in addrs or [""]:
                    shown = a.split("/")[0] if lo and a else a
                    rows.append((_PROTO_COL.get(fam, fam), shown, "--> 0/0" if lo and a and fam == "inet" else ""))
            head = f"{name + '.' + u:<24}{'up' if uadmin else 'down':<6}{'up' if ulink else 'down':<5}"
            for i, (fam, a, rem) in enumerate(rows):
                pre = head if i == 0 else " " * 35
                out.append(f"{pre}{fam:<9}{a:<22}{rem}".rstrip())
    return "\n".join(out) + "\n"


def h_ifaces(s, w):
    want = next((x for x in w[2:] if x not in ("detail", "extensive", "brief")), None)
    cfg = _cfg_ifaces(s)
    names = _all_ifnames(s)
    if want and want not in names:
        return f"error: device {want} not found\n"
    out = []
    for name in names:
        if want and name != want:
            continue
        node = cfg.get(name)
        admin, link = _up(s, name, node)
        sim = s.device.interfaces.get(name)
        desc = next((k[1].strip('"') for k, _c in _kids(node, "description")), None) if node else None
        mtu = next((k[1] for k, _c in _kids(node, "mtu")), "1514") if node else "1514"
        out.append(f"Physical interface: {name}, {'Enabled' if admin else 'Administratively down'}, "
                   f"Physical link is {'Up' if link else 'Down'}")
        if desc:
            out.append(f"  Description: {desc}")
        out.append(f"  Link-level type: Ethernet, MTU: {mtu}")
        if sim is not None:
            c = sim.counters
            out += [f"  Current address: {sim.mac}, Hardware address: {sim.mac}",
                    f"  Input packets : {c.rx_frames}", f"  Output packets: {c.tx_frames}",
                    f"  Input bytes  : {c.rx_bytes}", f"  Output bytes : {c.tx_bytes}"]
        for u, un in (_units(node) if node else []):
            out.append(f"  Logical interface {name}.{u}")
            ud = next((k[1].strip('"') for k, _c in _kids(un, "description")), None)
            if ud:
                out.append(f"    Description: {ud}")
            for fam, addrs in _families(un):
                out.append(f"    Protocol {fam}")
                for a in addrs:
                    ifc = IPv4Interface(a) if fam == "inet" else None
                    out.append("      Addresses, Flags: Is-Preferred Is-Primary")
                    out.append(f"        Destination: {ifc.network if ifc else a}, Local: {a.split('/')[0]}")
        out.append("")
    return "\n".join(out) + "\n" if out else ""


def h_idesc(s, w):
    out = [f"{'Interface':<16}{'Admin':<6}{'Link':<5}Description"]
    for name, node in _cfg_ifaces(s).items():
        admin, link = _up(s, name, node)
        desc = next((k[1].strip('"') for k, _c in _kids(node, "description")), "")
        out.append(f"{name:<16}{'up' if admin else 'down':<6}{'up' if link else 'down':<5}{desc}")
    return "\n".join(out) + "\n"


# --- routes ------------------------------------------------------------------------------------------
_PROTO_PREF = {"connected": ("Direct", 0), "local": ("Local", 0), "static": ("Static", 5), "ospf": ("OSPF", 10),
               "isis": ("IS-IS", 18), "ebgp": ("BGP", 170), "ibgp": ("BGP", 170), "vpnv4": ("BGP", 170),
               "rip": ("RIP", 100)}
_RT_PROTOS = ("bgp", "direct", "isis", "local", "ospf", "rip", "static")


def _age(s: CliSession) -> str:
    t = int(s.display_now)
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"


def _egress(s: CliSession, r: dict) -> str | None:
    if r["iface"]:
        return _lif(r["iface"])
    if r["next_hop"]:
        nh = ip_address(r["next_hop"])
        for i in s.device.interfaces.values():
            if any(nh in ip.network for ip in [*i.ips, *i.ips6]):
                return _lif(i.name)
    return None


def _vrf_names(s: CliSession) -> set[str]:
    names = set(getattr(s.device, "vrfs", {}))
    names |= {k[0] for _, ri in _kids(s.j.active, "routing-instances") for k in ri.kids}
    return names


def _route_table(s: CliSession, table: str | None, v6: bool, protocol: str | None, pfx, exact: bool = False, detail: bool = False) -> str:
    dev = s.device
    rows: list[dict] = []
    if isinstance(dev, Router):
        if v6:
            rows = [dict(r) for r in dev.route_table_rows6()]
        elif table is None:
            rows = [dict(r) for r in dev.route_table_rows()]
            have = {r["prefix"] for r in rows}
            for i in dev.interfaces.values():
                rows += [{"prefix": f"{ip.ip}/32", "next_hop": None, "iface": i.name, "source": "local",
                          "ad": 0, "metric": 0} for ip in i.ips if i.l3_up and f"{ip.ip}/32" not in have]
        else:
            rows = [dict(r) for r in dev.vrf_route_rows(table)]
    groups: dict = {}
    for r in rows:
        net = ip_network(r["prefix"])
        name, pref = _PROTO_PREF.get(r["source"], (r["source"], 255))
        if name == "OSPF" and r.get("external"):
            pref = 150  # OSPF external routes (Junos default preference)
        elif name == "Static":
            pref = r["ad"] if table is None else pref
        if protocol and name.lower().replace("-", "") != protocol.replace("-", "") and not (
                protocol == "direct" and name == "Direct"):
            continue
        if pfx is not None and not (pfx.version == net.version and (net == pfx if exact else pfx.subnet_of(net))):
            continue
        groups.setdefault(net, []).append((pref, name, r))
    title = ("inet6.0" if v6 else "inet.0") if table is None else f"{table}.inet.0"
    n_routes = sum(len(v) for v in groups.values())
    out = [f"{title}: {len(groups)} destinations, {n_routes} routes ({len(groups)} active, 0 holddown, 0 hidden)",
           "+ = Active Route, - = Last Active, * = Both", ""]
    age = _age(s)
    for net in sorted(groups, key=lambda n: (n.network_address, n.prefixlen)):
        entries = sorted(groups[net], key=lambda e: e[0])
        if detail:  # `show route ... detail` (N-72): one block per entry, the fields the sim knows
            out.append(f"{net} ({len(entries)} entr{'y' if len(entries) == 1 else 'ies'}, 1 announced)")
            for i, (pref, name, r) in enumerate(entries):
                eg = _egress(s, r)
                out += [f"        {'*' if i == 0 else ' '}{name:<7} Preference: {pref}",
                        f"                Next hop type: {'Local' if name == 'Local' else 'Router' if r['next_hop'] else 'Interface'}"]
                if r["next_hop"] or eg:
                    out.append(f"                Next hop: {r['next_hop'] + ' via ' if r['next_hop'] else ''}{eg or ''}{', selected' if i == 0 else ''}")
                out += [f"                State: <{'Active ' if i == 0 else ''}{'Ext' if name == 'BGP' else 'Int'}>",
                        f"                Age: {age}" + (f"     Metric: {r['metric']}" if name in ("OSPF", "IS-IS", "BGP") else ""),
                        f"                Task: {name}", "                AS path: I"]
            continue
        for i, (pref, name, r) in enumerate(entries):
            lead = f"{net!s:<19}" if i == 0 else " " * 19
            star = "*" if i == 0 else " "
            extra = ""
            if name == "OSPF" or name == "IS-IS":
                extra = f", metric {r['metric']}"
            elif name == "BGP":
                extra = ", localpref 100"
            out.append(f"{lead}{star}[{name}/{pref}] {age}{extra}")
            eg = _egress(s, r)
            if name == "Local":
                out.append(f"{'':<22}Local via {eg}")
            elif r["next_hop"]:
                out.append(f"{'':<20}> to {r['next_hop']}" + (f" via {eg}" if eg else ""))
            else:
                out.append(f"{'':<20}> via {eg}")
    return "\n".join(out) + "\n"


def h_route(s, w):
    table = protocol = pfx = None
    v6 = False
    detail = "detail" in w[2:]
    w = [x for x in w if x != "detail"]
    if len(w) > 2 and w[2] == "table":
        t = w[3]
        if t in ("inet.0", "inet6.0"):
            v6 = t == "inet6.0"
        elif t.endswith(".inet.0") and t[:-7] in _vrf_names(s):
            table = t[:-7]
        else:
            return f"error: table {t} does not exist\n"
    elif len(w) > 2 and w[2] == "protocol":
        hit = [p for p in _RT_PROTOS if p.startswith(w[3])]
        if len(hit) != 1:
            return f"error: invalid protocol {w[3]}\n"
        protocol = hit[0]
    elif len(w) > 2:
        try:
            pfx = ip_network(w[2], strict=False)
        except ValueError:
            return f"error: invalid destination {w[2]}\n"
        v6 = pfx.version == 6
    return _route_table(s, table, v6, protocol, pfx, detail=detail)


# --- protocols ----------------------------------------------------------------------------------------
def h_ospf_nbr(s, w):
    proc = s._proc("ospf")
    if proc is None:
        return "OSPF instance is not running\n"
    out = [f"{'Address':<17}{'Interface':<23}{'State':<16}{'ID':<17}{'Pri':<5}Dead"]
    for n in proc.neighbor_rows():
        out.append(f"{n['ip']:<17}{_lif(n['iface']):<23}{str(n['state']).capitalize():<16}"
                   f"{n['router_id']:<17}{n['priority']:<5}{int(max(0, proc.dead_for(n['iface']) - (s.net.now - n['last_seen'])))}")
    return "\n".join(out) + "\n"


def _junos_area(area: int) -> str:
    return str(ip_address(area))


def h_ospf_overview(s, w):
    proc = s._proc("ospf")
    if proc is None:
        return "OSPF instance is not running\n"
    areas = proc.my_areas()
    out = [
        "Instance: master",
        f"  Router ID: {proc.router_id}",
        "  Route table index: 0",
        f"  Number of areas: {len(areas)}",
    ]
    for area in areas:
        ifaces = [i for i in proc._enabled_ifaces() if proc.iface_area(i.name) == area]
        passive = getattr(proc, "passive", set())
        out += [
            f"  Area: {_junos_area(area)}",
            f"    Number of interfaces: {len(ifaces)}",
            f"    Active interfaces: {sum(i.is_up for i in ifaces)}",
            f"    Passive interfaces: {sum(i.name in passive for i in ifaces)}",
            f"    Area Border Router: {'yes' if proc.is_abr else 'no'}",
        ]
    return "\n".join(out) + "\n"


def h_ospf_iface(s, w):
    proc = s._proc("ospf")
    if proc is None:
        return "OSPF instance is not running\n"
    dr = {r["iface"]: r for r in proc.dr_rows()}
    out = [f"{'Interface':<21}{'State':<13}{'Area':<12}{'DR ID':<16}{'BDR ID':<16}Nbrs"]
    for iface in proc._enabled_ifaces():
        state = dr.get(iface.name)
        nbrs = sum(1 for n in proc.neighbors.values() if n.iface_name == iface.name)
        out.append(
            f"{_lif(iface.name):<21}{'DR' if state and state['state'] == 'dr' else 'PointToPoint':<13}"
            f"{_junos_area(proc.iface_area(iface.name)):<12}"
            f"{state['dr'] if state and state['dr'] else '0.0.0.0':<16}"
            f"{state['bdr'] if state and state['bdr'] else '0.0.0.0':<16}{nbrs}"
        )
    return "\n".join(out) + "\n"


_BGP_STATE = {"established": "Establ", "open-sent": "OpenSent", "open-confirm": "OpenConfirm"}


def h_bgp_sum(s, w):
    proc = s._proc("bgp")
    cfg = _kids(s.j.active, "protocols")
    groups = [(k[1], g) for _, p in cfg for _k, b in _kids(p, "bgp") for k, g in _kids(b, "group")]
    if proc is None and not groups:
        return "error: BGP is not running\n"
    if proc is not None:
        rows = proc.summary_rows()
        peers = [(p["neighbor"], p["remote_as"], p["state"], p["prefixes_received"]) for p in rows]
        stats = {p["neighbor"]: (p["msgs_in"], p["msgs_out"], uptime_text(p["up_since"], s.display_now, "00:00:00")) for p in rows}
    else:
        peers, stats = [], {}
        for _g, g in groups:
            asn = next((k[1] for k, _c in _kids(g, "peer-as")), None)
            for k, nb in _kids(g, "neighbor"):
                nas = next((x[1] for x, _c in _kids(nb, "peer-as")), asn) or "0"
                if nas == "0" and not asn and any(x[1] == "internal" for x, _c in _kids(g, "type")):
                    nas = next((x[1] for _, rt in _kids(s.j.active, "routing-options")
                                for x, _c in _kids(rt, "autonomous-system")), "0")
                peers.append((k[1], nas, "idle", 0))
    up = sum(str(p[2]) == "established" for p in peers)
    out = ["Threading mode: BGP I/O",
           f"Groups: {max(1, len(groups))} Peers: {len(peers)} Down peers: {len(peers) - up}",
           f"{'Table':<15}{'Tot Paths':>9} {'Act Paths':>9} {'Suppressed':>10} {'History':>10} {'Damp State':>10} {'Pending':>10}",
           f"{'inet.0':<15}{sum(p[3] for p in peers):>9} {sum(p[3] for p in peers):>9} {0:>10} {0:>10} {0:>10} {0:>10}",
           f"{'Peer':<24}{'AS':>7} {'InPkt':>10} {'OutPkt':>10} {'OutQ':>6} {'Flaps':>5} {'Last Up/Dwn':>11} State|#Active/Received/Accepted/Damped..."]
    for nb, ras, st, pfx in peers:
        state = _BGP_STATE.get(str(st), str(st).capitalize())
        mi, mo, upt = stats.get(nb, (0, 0, "00:00:00"))
        out.append(f"{nb:<24}{ras:>7} {mi:>10} {mo:>10} {0:>6} {0:>5} {upt:>11} {state}")
        if str(st) == "established":
            out.append(f"  inet.0: {pfx}/{pfx}/{pfx}/0")
    return "\n".join(out) + "\n"


def h_bgp_nbr(s, w):
    proc = s._proc("bgp")
    if proc is None:
        return "error: BGP is not running\n"
    out = []
    for r in proc.summary_rows():
        if len(w) > 3 and w[3] != r["neighbor"]:
            continue
        peer = proc.peers[IPv4Address(r["neighbor"])]
        kind = "External" if peer.remote_asn != proc.asn else "Internal"
        up = uptime_text(r["up_since"], s.display_now, "00:00:00")
        out += [f"Peer: {r['neighbor']}+179 AS {r['remote_as']}   Local: {proc.router_id}+0 AS {proc.asn}",
                f"  Type: {kind}    State: {str(r['state']).capitalize()}    Flags: <>",
                "  Last State: Idle    Last Event: RecvKeepAlive    Last Error: None",
                f"  Peer ID: {peer.router_id or '0.0.0.0'}    Up Time: {up}",
                f"  Received prefixes: {r['prefixes_received']}",
                f"  Input messages:  Total {r['msgs_in']}", f"  Output messages: Total {r['msgs_out']}", ""]
    return "\n".join(out) + "\n" if out else "error: peer not found\n"


def h_isis_adj(s, w):
    proc = s._proc("isis")
    if proc is None:
        return "IS-IS instance is not running\n"
    out = [f"{'Interface':<22}{'System':<15}{'L':<3}{'State':<12}{'Hold (secs)':<12}SNPA"]
    for n in proc.neighbor_rows():
        out.append(f"{_lif(n['iface']):<22}{n['system_id']:<15}{2:<3}{str(n['state']).capitalize():<12}{'-':<12}")
    return "\n".join(out) + "\n"


def h_isis_db(s, w):
    proc = s._proc("isis")
    if proc is None:
        return "IS-IS instance is not running\n"
    out = ["IS-IS level 2 link-state database:", f"{'LSP ID':<25}{'Sequence':<12}{'Links':<8}"]
    out += [f"{r['system_id'] + '.00-00':<25}{hex(r['seq']):<12}{r['links']:<8}" for r in proc.lsdb_rows()]
    return "\n".join(out) + f"\n  {len(proc.lsdb)} LSPs\n"


def h_vlans(s, w):
    names = {k[0]: next((x[1] for x, _c in _kids(c, "vlan-id")), "") for _, v in _kids(s.j.active, "vlans")
             for k, c in v.kids.items()}
    members: dict[str, list[str]] = {n: [] for n in names}
    dev = s.device
    if isinstance(dev, Switch):
        ids = {v: n for n, v in names.items()}
        for i in dev.interfaces.values():
            vs = [i.access_vlan] if i.vlan_mode == "access" else sorted(i.trunk_vlans or [])
            for v in vs:
                if str(v) in ids:
                    members[ids[str(v)]].append(f"{_lif(i.name)}{'*' if i.is_up else ''}")
    out = [f"{'Routing instance':<24}{'VLAN name':<22}{'Tag':<13}Interfaces"]
    for n, tag in names.items():
        out.append(f"{'default-switch':<24}{n:<22}{tag:<13}".rstrip())
        out += [f"{'':<59}{m}" for m in members[n]]
    return "\n".join(out) + "\n"


def h_version(s, w):
    return (f"Hostname: {hostname(s)}\nModel: NetGeo emulated {s.device.kind}\n"
            f"Junos: {s.j.version or 'unknown'}\n"
            "NetGeo emulated console: no Juniper image runs on this device.\n")


def h_arp(s, w):
    dev = s.device
    rows = []
    for ip, (mac, ifname) in sorted(getattr(dev, "arp_table", {}).items()):
        rows.append(f"{mac!s:<18}{ip!s:<16}{ip!s:<26}{_lif(ifname):<24}none")
    return "\n".join([f"{'MAC Address':<18}{'Address':<16}{'Name':<26}{'Interface':<24}Flags", *rows,
                      f"Total entries: {len(rows)}"]) + "\n"


def h_lldp(s, w):
    out = [f"{'Local Interface':<19}{'Parent Interface':<20}{'Chassis Id':<20}{'Port info':<19}System Name"]
    for i in s.device.interfaces.values():
        p = i.peer()
        if p is None or not isinstance(p.device, (Router, Switch)):
            continue
        out.append(f"{i.name:<19}{'-':<20}{p.mac!s:<20}{p.name:<19}{p.device.name}")
    return "\n".join(out) + "\n"


# --- ping / traceroute -------------------------------------------------------------------------------
def _dst(s: CliSession, tok: str):
    try:
        return ip_address(tok)
    except ValueError:
        return getattr(s.device, "dns_cache", {}).get(tok)


def h_ping(s, w):
    dst = _dst(s, w[1])
    if dst is None:
        return f"ping: cannot resolve {w[1]}: Name or service not known\n"
    count, size, rapid, source, i, rest = 5, 56, False, None, 0, w[2:]
    df = "do-not-fragment" in rest  # Junos pings fragment unless told not to (N-48)
    while i < len(rest):
        k = rest[i]
        if k in ("rapid", "do-not-fragment"):
            rapid = rapid or k == "rapid"
        elif k in ("count", "size") and i + 1 < len(rest) and rest[i + 1].isdigit() and int(rest[i + 1]) > 0:
            if k == "count":
                count = int(rest[i + 1])
            else:
                size = int(rest[i + 1])
            i += 1
        elif k in ("count", "size", "source", "interval", "wait", "ttl", "routing-instance", "interface", "tos"):
            if i + 1 >= len(rest):
                return "missing argument.\n"
            if k in ("count", "size"):
                return "invalid value.\n"
            if k == "source":
                try:
                    source = ip_address(rest[i + 1])
                except ValueError:
                    iface = next(
                        (x for name, x in s.device.interfaces.items()
                         if name.lower() == rest[i + 1].lower()),
                        None,
                    )
                    source = iface.ips[0].ip if iface is not None and iface.ips else None
                    if source is None:
                        return "ping: sendto: No route to host\n"
            i += 1
        i += 1
    try:
        d = s.net.ping(s.device.name, dst, count=count, source=source, size=size, df=df).as_dict()
    except ValueError:
        return "ping: sendto: No route to host\n"
    out = [f"PING {dst} ({dst}): {size} data bytes"]
    if rapid:
        out.append("!" * d["received"] + "." * (d["sent"] - d["received"]))
    else:
        ttls = d.get("reply_ttls") or [64] * len(d["rtts_ms"])
        out += [f"{size + 8} bytes from {dst}: icmp_seq={n} ttl={ttl} time={ms:.3f} ms"
                for n, (ms, ttl) in enumerate(zip(d["rtts_ms"], ttls))]
        out += [f"Request timeout for icmp_seq {n}" for n in range(d["received"], d["sent"])]
    out += ["", f"--- {dst} ping statistics ---",
            (f"{d['sent']} packets transmitted, {d['received']} packets received, "
            f"{int(d['loss_pct']) if d['loss_pct'] == int(d['loss_pct']) else d['loss_pct']}% packet loss")]
    if d["rtts_ms"]:
        sd = statistics.pstdev(d["rtts_ms"])
        out.append(f"round-trip min/avg/max/stddev = {d['min_ms']:.3f}/{d['avg_ms']:.3f}/{d['max_ms']:.3f}/{sd:.3f} ms")
    return "\n".join(out) + "\n"


def h_trace(s, w):
    dst = _dst(s, w[1])
    if dst is None:
        return f"traceroute: unknown host {w[1]}\n"
    noresolve = "no-resolve" in w[2:]
    try:
        tr = s.net.traceroute(s.device.name, dst).as_dict()
    except ValueError:
        return "traceroute: sendto: No route to host\n"
    out = [f"traceroute to {dst} ({dst}), 30 hops max, 40 byte packets"]
    for h in tr["hops"]:
        if h["address"] is None:
            out.append(f"{h['hop']:>2}  * * *")
        else:
            ms = f"{h['rtt_ms']:.3f} ms"
            who = h["address"] if noresolve else f"{h['address']} ({h['address']})"
            out.append(f"{h['hop']:>2}  {who}  {ms}  {ms}  {ms}")
    return "\n".join(out) + "\n"


OPH = {k[2:]: v for k, v in globals().items() if k.startswith("h_") and callable(v)}


# =============================== configuration mode ==============================
_CFG_VERBS = ("activate", "annotate", "commit", "copy", "deactivate", "delete", "edit", "exit", "help", "insert",
              "load", "quit", "rename", "rollback", "run", "save", "set", "show", "status", "top", "up", "wildcard")
_CFG_GHOST = ("annotate", "copy", "help", "save", "status", "wildcard")


def _cfg(s: CliSession, head: str, line: str) -> str:
    toks, offs = _toks(head)
    if not toks:
        return ""
    verbs = [v for v in _CFG_VERBS if v == toks[0] or v.startswith(toks[0])]
    verbs = [toks[0]] if toks[0] in verbs else verbs
    if len(verbs) != 1:
        if verbs:
            return (_caret(s, offs[0]) + f"'{toks[0]}' is ambiguous.\nPossible completions:\n"
                    + "".join(f"  {v}\n" for v in verbs))
        return _caret(s, offs[0]) + "syntax error.\n"
    verb, args, aoffs = verbs[0], toks[1:], offs[1:]
    end = len(head.rstrip())
    try:
        if verb in VERBS:
            return _edit_cmd(s, verb, args, aoffs, end, head)
        return CFGH[verb](s, args, aoffs, end, head)
    except JErr as e:
        e.off = e.off or (aoffs[e.idx] if e.idx < len(aoffs) else end)
        return _jfail(s, e, head)


def _edit_cmd(s, verb, args, aoffs, end, head) -> str:
    st = s.j
    if (
        verb in ("set", "delete", "deactivate", "activate")
        and not st.edit
        and len(args) >= 2
        and "interfaces".startswith(args[0])
    ):
        name = args[1].split(".", 1)[0]
        logical = (
            name in ("interface-range", "apply-groups")
            or name.startswith(("lo", "irb", "ae", "vlan", "gr", "lt", "st", "em", "fxp", "mtun", "pime", "ipip"))
        )
        has_ports = any(not getattr(i, "virtual", False) for i in s.device.interfaces.values())
        if has_ports and name not in s.device.interfaces and not logical:
            raise JErr("invalid", 1)
    if st.cand is None:
        st.cand = copy.deepcopy(st.active)
    return _apply(st.cand, verb, args, aoffs, st.edit, end)


def c_ghost(s, args, offs, end, head):
    return f"error: {head.split()[0]} is not implemented in the NetGeo console.\n"


def _walk_edit(s, args, offs, end):
    """Segments for ``edit`` (a container path)."""
    if not args:
        raise JErr("missing", 0)
    segs = parse(args, _sch_after(s.j.edit))
    if _sch_after(s.j.edit + segs) is None:
        raise JErr("syntax", len(args) - 1)
    return segs


def c_edit(s, args, offs, end, head):
    segs = _walk_edit(s, args, offs, end)
    s.j.edit = s.j.edit + segs
    return _hdr(s.j.edit) + "\n"


def c_up(s, args, offs, end, head):
    n = int(args[0]) if args and args[0].isdigit() else 1
    s.j.edit = s.j.edit[:max(0, len(s.j.edit) - n)]
    return _hdr(s.j.edit) + "\n"


def c_top(s, args, offs, end, head):
    s.j.edit = []
    return _hdr([]) + "\n"


def _leave(s: CliSession) -> str:
    s.mode, s.j.edit = "oper", []
    return "Exiting configuration mode\n"


def c_exit(s, args, offs, end, head):
    st = s.j
    if args and "configuration-mode".startswith(args[0]) and len(args[0]) >= 1:
        warn = "The configuration has been changed but not committed\n" if _dirty(st) else ""
        return warn + _leave(s)
    if args:
        raise JErr("syntax", 0)
    if st.edit:
        st.edit.pop()
        return _hdr(st.edit) + "\n"
    if not _dirty(st):
        return _leave(s)

    def answer(yes: bool) -> str:
        return _leave(s) if yes else ""

    s.confirm = answer
    return "The configuration has been changed but not committed\nExit with uncommitted changes? [yes,no] (yes) "


def c_run(s, args, offs, end, head):
    if not args:
        raise JErr("missing", 0)
    mode, s.mode = s.mode, "oper"
    try:
        return _op(s, head.split(None, 1)[1], head)
    finally:
        s.mode = mode


def c_show(s, args, offs, end, head):
    st = s.j
    if st.cand is None:
        st.cand = copy.deepcopy(st.active)
    path = parse(args, _sch_after(st.edit), partial=True) if args else []
    return _show_tree(s, st.cand, st.edit, path, not st.edit)


def c_rollback(s, args, offs, end, head):
    n = 0
    if args:
        if not args[0].isdigit():
            raise JErr("invalid", 0)
        n = int(args[0])
    st = s.j
    if n >= 50 or n > len(st.hist):
        return "error: rollback index out of range\n"
    st.cand = copy.deepcopy(st.active if n == 0 else st.hist[n - 1])
    return "load complete\n"


# --- commit ------------------------------------------------------------------------------------
def _check(root: N) -> list[str]:
    errs = []
    bgp = [(g, c) for _, p in _kids(root, "protocols") for _k, b in _kids(p, "bgp") for g, c in _kids(b, "group")]
    asn = any(_kids(rt, "autonomous-system") for _, rt in _kids(root, "routing-options"))
    if bgp and not asn:
        errs.append("[edit routing-options]\n  'autonomous-system'\n    Missing mandatory statement: 'autonomous-system'")
    for k, g in bgp:
        ext = any(x[1] == "external" for x, _c in _kids(g, "type"))
        if ext and not _kids(g, "peer-as"):
            for nk, nb in _kids(g, "neighbor"):
                if not _kids(nb, "peer-as"):
                    errs.append(f"[edit protocols bgp group {k[1]}]\n  'neighbor {nk[1]}'\n"
                                "    Missing mandatory statement: 'peer-as'")
    for _, ri in _kids(root, "routing-instances"):
        for k, c in ri.kids.items():
            if any(x[1] == "vrf" for x, _c in _kids(c, "instance-type")) and not _kids(c, "route-distinguisher"):
                errs.append(f"[edit routing-instances {k[0]}]\n  'instance-type vrf'\n"
                            "    Missing mandatory statement: 'route-distinguisher'")
    return errs


def c_commit(s, args, offs, end, head):
    st = s.j
    if st.cand is None:
        st.cand = copy.deepcopy(st.active)
    kinds = ("and-quit", "at", "check", "comment", "confirmed", "synchronize", "force", "peers-synchronize")
    mode, n, quit_, i = None, 10, False, 0
    while i < len(args):
        hit = [k for k in kinds if k == args[i] or k.startswith(args[i])]
        hit = [args[i]] if args[i] in hit else hit
        if len(hit) != 1:
            raise JErr("syntax", i)
        k = hit[0]
        if k == "and-quit":
            quit_ = True
        elif k == "check":
            mode = "check"
        elif k == "confirmed":
            mode = "confirmed"
            if i + 1 < len(args) and args[i + 1].isdigit():
                i += 1
                n = int(args[i])
                if not 1 <= n <= 65535:
                    raise JErr("invalid", i)
        elif k in ("comment", "at"):
            if i + 1 >= len(args):
                raise JErr("missing", len(args))
            i += 1
        i += 1
    errs = _check(st.cand)
    if errs:
        return "\n".join(errs) + "\nerror: configuration check-out failed: (missing mandatory statements)\n"
    if mode == "check":
        return "configuration check succeeds\n"
    old = st.active
    st.hist.insert(0, old)
    del st.hist[50:]
    st.active = copy.deepcopy(st.cand)
    st.cand = None
    _sim(s, old, st.active)
    _sync_runcfg(s)
    out = ""
    if mode == "confirmed":
        st.confirm_pending = n
        out = f"commit confirmed will be automatically rolled back in {n} minutes unless confirmed\n"
    else:
        st.confirm_pending = None
    out += "commit complete\n"
    return out + _leave(s) if quit_ else out


# --- load ---------------------------------------------------------------------------------------
def c_load(s, args, offs, end, head):
    kinds = [k for k in ("merge", "set", "override", "replace", "patch", "update") if args and k.startswith(args[0])]
    if not args or len(kinds) != 1:
        raise JErr("syntax" if args else "missing", 0)
    if len(args) < 2:
        raise JErr("missing", 1)
    if "terminal".startswith(args[1]) is False:
        return f"error: file {args[1]} not found\n"
    if kinds[0] in ("replace", "patch", "update"):
        return f"error: load {kinds[0]} is not implemented in the NetGeo console.\n"
    s.j.loading, s.j.buf = kinds[0], []
    if s.j.cand is None:
        s.j.cand = copy.deepcopy(s.j.active)
    return "[Type ^D at a new line to end input]\n"


def _load_line(s: CliSession, line: str) -> str:
    st = s.j
    if line.lower() not in ("^d", "\x04"):
        st.buf.append(line)
        return ""
    kind, text = st.loading, "\n".join(st.buf)
    st.loading, st.buf = None, []
    return _load_text(s, kind, text)


def _load_text(s: CliSession, kind: str, text: str) -> str:
    st = s.j
    if kind == "override":
        st.cand = N()
    root, errs, out = st.cand, 0, []
    setstyle = kind == "set" or any(ln.split()[:1] and ln.split()[0] in VERBS
                                    for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#"))
    if setstyle:
        edit: list = []
        for n, raw in enumerate(text.splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            toks, offs = _toks(line)
            if toks[0] not in VERBS:
                errs += 1
                out.append(f"error: syntax error at line {n}: {line}\n")
                continue
            try:
                w = _apply(root, toks[0], toks[1:], offs[1:], edit, len(line))
                out.append(w)
            except JErr as e:
                errs += 1
                out.append(f"error: {'missing argument' if e.kind == 'missing' else 'invalid value' if e.kind == 'invalid' else 'syntax error'}"
                           f" at line {n}: {line}\n")
    else:
        try:
            ops = _curly_ops(text)
        except JErr:
            return "error: syntax error\nerror: error recovery ignores input until this point\nload complete (1 errors)\n"
        for verb, flat in ops:
            try:
                _apply(root, verb, flat, [0] * len(flat), [], 0)
            except JErr:
                errs += 1
                out.append(f"error: syntax error in statement: {' '.join(flat)}\n")
    return "".join(out) + (f"load complete ({errs} errors)\n" if errs else "load complete\n")


CFGH = {
    "edit": c_edit, "up": c_up, "top": c_top, "exit": c_exit, "quit": c_exit, "show": c_show, "run": c_run,
    "rollback": c_rollback, "commit": c_commit, "load": c_load, **dict.fromkeys(_CFG_GHOST, c_ghost),
}


# =============================== sim effects =====================================
def _live(root: N) -> N:
    """The tree without what ``deactivate`` switched off."""
    if not any(c.inactive or c.kids for c in root.kids.values()):
        return root
    out = copy.copy(root)
    out.kids = {k: _live(c) for k, c in root.kids.items() if not c.inactive}
    return out


def _facts(root: N) -> dict[str, set]:
    root = _live(root)
    f: dict[str, set] = {k: set() for k in ("addr", "addr6", "down", "static", "static6", "switch", "sub")}
    vlan_ids = {k[0]: next((x[1] for x, _c in _kids(c, "vlan-id")), None)
                for _, v in _kids(root, "vlans") for k, c in v.kids.items()}
    for _, ifs in _kids(root, "interfaces"):
        for (port, *_r), ic in ifs.kids.items():
            if port in ("interface-range", "apply-groups"):
                continue
            if _kids(ic, "disable"):
                f["down"].add(port)
            native = next((x[1] for x, _c in _kids(ic, "native-vlan-id")), None)
            for u, un in _units(ic):
                name, vid = port, next((x[1] for x, _c in _kids(un, "vlan-id")), None)
                if u != "0" or vid:  # a logical unit of its own VLAN: an 802.1Q sub-interface
                    if port.startswith(("irb", "lo", "gr-", "st", "vlan")):
                        continue
                    name = f"{port}.{u}"
                    f["sub"].add((name, port, int(vid) if vid else None, vid is not None and vid == native))
                if _kids(un, "disable"):
                    f["down"].add(name)
                for k, fam in _kids(un, "family"):
                    if k[1] == "inet":
                        f["addr"] |= {(name, a[1]) for a, _c in _kids(fam, "address")}
                    elif k[1] == "inet6":
                        f["addr6"] |= {(name, a[1]) for a, _c in _kids(fam, "address")}
                    elif k[1] == "ethernet-switching":
                        mode = next((x[1] for x, _c in _kids(fam, "interface-mode")), "access")
                        mem = tuple(sorted(vlan_ids.get(m[1], m[1]) or m[1]
                                           for _, vl in _kids(fam, "vlan") for m, _c in _kids(vl, "members")))
                        nat = next((x[1] for x, _c in _kids(fam, "native-vlan-id")), "")
                        f["switch"].add((name, mode, mem, nat))

    def statics(owner: N, inst: str) -> None:
        for _, ro in _kids(owner, "routing-options"):
            # `static route` and `rib inet6.0|inet.0 static route` (the only Junos spelling of an IPv6 static route)
            for _k, st in [*_kids(ro, "static"), *(x for _r, rib in _kids(ro, "rib") for x in _kids(rib, "static"))]:
                for rk, rc in _kids(st, "route"):
                    for nk, _c in [*_kids(rc, "next-hop"), *_kids(rc, "qualified-next-hop")]:
                        try:
                            nh = ip_address(nk[1])
                        except ValueError:
                            continue
                        f["static" if nh.version == 4 else "static6"].add((inst, rk[1], nk[1]))

    statics(root, "")
    for _, ri in _kids(root, "routing-instances"):
        for k, c in ri.kids.items():
            statics(c, k[0])
    return f


def _filters6(root: N, family: str = "inet6") -> tuple[dict, dict]:
    """``firewall family inet6 filter`` bound by ``family inet6 filter input|output`` -> (acl6_in, acl6_out).
    ``family="inet"``: the IPv4 filters, same shape (RC23 N-20)."""
    filters: dict[str, list] = {}
    term_rules = acl6.junos_term if family == "inet6" else acl4.junos_term
    for _, fw in _kids(root, "firewall"):
        for fk, fam in _kids(fw, "family"):
            if fk[1:] != (family,) or fam.inactive:
                continue
            for (_f, name), flt in _kids(fam, "filter"):
                rules = []
                for _t, term in _kids(flt, "term"):
                    if term.inactive:
                        continue
                    frm: dict[str, list[str]] = {}
                    for _k, fn in _kids(term, "from"):
                        for k in fn.kids:
                            frm.setdefault(k[0], []).extend(k[1:])
                    then = {k[0] for _k, tn in _kids(term, "then") for k in tn.kids}
                    action = "deny" if "reject" in then else "discard" if "discard" in then else "permit"
                    rules += term_rules(frm, action)
                filters[name] = [*rules, AclRule("discard")]  # the implicit end of a Junos filter is a silent discard
    acl_in: dict[str, list] = {}
    acl_out: dict[str, list] = {}
    for _, ifs in _kids(root, "interfaces"):
        for (ifname, *_r), ic in ifs.kids.items():
            for u, un in _units(ic):
                for fk, fam in _kids(un, "family"):
                    if u != "0" or fk[1:] != (family,):
                        continue
                    for _k, fl in _kids(fam, "filter"):
                        for d, *name in fl.kids:
                            if d in ("input", "output") and name and name[0] in filters:
                                (acl_in if d == "input" else acl_out)[ifname] = filters[name[0]]
    return acl_in, acl_out


def sim_filters(dev, root: N) -> None:
    """Committed inet / inet6 firewall filters -> the device's ACL tables (also replayed on a lab rebuild)."""
    if not isinstance(dev, Router):
        return
    dev.acl_out_local = True
    dev.acl6_in, dev.acl6_out = _filters6(root)
    acl_in, acl_out = _filters6(root, "inet")
    tables = (("in", acl_in), ("out", acl_out))
    acl4.apply(dev, {f"{d}:{i}": [(f"#{k}", r) for k, r in enumerate(rules)] for d, t in tables for i, rules in t.items()},
               [(i, f"{d}:{i}", d) for d, t in tables for i in t])


def sim_port(s: CliSession, name: str) -> None:
    """Give a port that appeared during the commit (``aeN``) its addresses, admin state and VLANs."""
    empty, full = _facts(N()), _facts(s.j.active)
    keep = {k: {r for r in v if (r[0] if isinstance(r, tuple) else r) == name} for k, v in full.items()
            if k in ("addr", "addr6", "down", "switch")}
    _sim_diff(s, empty, {**empty, **keep})


def _sim(s: CliSession, old: N, new: N) -> None:
    """Push the difference between two active configurations into the simulator."""
    sim_filters(s.device, new)
    _sim_diff(s, _facts(old), _facts(new))


def _sim_diff(s: CliSession, a: dict, b: dict) -> None:
    dev = s.device
    ifs = dev.interfaces
    for name, port, vlan, native in b["sub"] - a["sub"]:
        if isinstance(dev, Router):
            s.net.add_subif(dev, name, port, vlan, native)
    for name in {r[0] for r in a["sub"]} - {r[0] for r in b["sub"]}:
        if name in ifs:
            ifs.pop(name).release()
    for name, addr in a["addr"] - b["addr"]:
        if name in ifs:
            ifs[name].ips = [i for i in ifs[name].ips if i != IPv4Interface(addr)]
    for name, addr in b["addr"] - a["addr"]:
        if name in ifs and IPv4Interface(addr) not in ifs[name].ips:
            ifs[name].ips = [*ifs[name].ips, IPv4Interface(addr)]
    for name, addr in a["addr6"] - b["addr6"]:
        if name in ifs:
            ifs[name].ips6 = [i for i in ifs[name].ips6 if i != parse_ip_interface6(addr)]
    for name, addr in b["addr6"] - a["addr6"]:
        if name in ifs and parse_ip_interface6(addr) not in ifs[name].ips6:
            ifs[name].ips6 = [*ifs[name].ips6, parse_ip_interface6(addr)]
    for name in a["down"] - b["down"]:
        if name in ifs:
            ifs[name].enabled = True
    for name in b["down"] - a["down"]:
        if name in ifs:
            ifs[name].enabled = False
    for name in {r[0] for r in a["switch"]} - {r[0] for r in b["switch"]}:
        if name in ifs:   # the switching family is gone: back to the default VLAN
            ifs[name].vlan_mode, ifs[name].access_vlan, ifs[name].trunk_vlans = "access", 1, None
    for name, mode, mem, nat in b["switch"] - a["switch"]:
        i = ifs.get(name)
        if i is None:
            continue
        ids = [int(m) for m in mem if str(m).isdigit()]
        i.vlan_mode = mode
        if mode == "access":
            i.access_vlan = ids[0] if ids else 1
        else:
            i.trunk_vlans = None if "all" in mem or not mem else set(ids)
        if nat.isdigit():
            i.native_vlan = int(nat)
    if isinstance(dev, Router):
        for inst, pfx, nh in a["static"] - b["static"]:
            net, hop = IPv4Network(pfx, strict=False), ip_address(nh)
            tbl = dev if not inst else dev.vrfs.get(inst)
            if tbl is not None:
                tbl.routes = [r for r in tbl.routes if not (r.source == "static" and r.prefix == net and r.next_hop == hop)]
        for inst, pfx, nh in b["static"] - a["static"]:
            net, hop = IPv4Network(pfx, strict=False), ip_address(nh)
            if not inst:
                if not any(r.source == "static" and r.prefix == net and r.next_hop == hop for r in dev.routes):
                    dev.add_static_route(net, hop)
            elif inst in dev.vrfs:
                dev.vrfs[inst].install(Route(net, hop, None, "static"))   # ponytail: install() keeps one next hop per prefix
        for _inst, pfx, nh in a["static6"] - b["static6"]:
            dev.routes6 = [r for r in dev.routes6 if not (r.source == "static" and str(r.prefix) == str(ip_network(pfx, strict=False)) and str(r.next_hop) == nh)]
        for inst, pfx, nh in b["static6"] - a["static6"]:
            if not inst:
                dev.add_static_route6(pfx, nh)
        dev.sync_connected_routes()


# =============================== RC24 N-17/N-04: common operational commands ======================
from engine.netstack.cli import vshow as _vs

OP[:0] = _pats([
    ("show route <pfx> exact", "x_rexact", "*"),
    ("show route advertising-protocol bgp <peer>", "x_radv", "*"), ("show route receive-protocol bgp <peer>", "x_radv", "*"),
    ("show ethernet-switching table", "x_esw", "*"), ("show spanning-tree bridge", "x_stpb", "*"),
    ("show spanning-tree interface", "x_stpi", "*"), ("show lacp interfaces", "x_lacp", "*"),
    ("show ospf database", "x_ospfdb", "*"), ("show vrrp", "x_vrrp", "*"), ("show vrrp summary", "x_vrrp", "*"),
    ("show system uptime", "x_uptime", "*"), ("show system information", "x_sysinfo", "*"), ("show system alarms", "x_alarms", "*"),
    ("show chassis alarms", "x_alarms", "*"), ("show chassis hardware", "x_chw", "*"), ("show chassis environment", "x_cenv", "*"),
    ("show log messages", "x_log", "*"), ("show system users", "x_users", "*"), ("show ntp associations", "x_ntp", "*"),
    ("show system storage", "x_storage", "*"), ("show system commit", "x_commits", "*"), ("show bfd session", "x_bfd", "*"),
    ("show system processes", "x_procs", "*"), ("clear interfaces statistics all", "x_clrif", "*"),
    ("clear interfaces statistics <if>", "x_clrif", "*"),
])


def h_x_rexact(s, w):
    try:
        pfx = ip_network(w[2], strict=False)
    except ValueError:
        return f"error: invalid destination {w[2]}\n"
    return _route_table(s, None, pfx.version == 6, None, pfx, exact=True)


def h_x_radv(s, w):
    out = w[2] == "advertising-protocol"
    if s._proc("bgp") is None:
        return ""
    rows = _vs.bgp_adj(s, w[4], out=out)
    if rows is None:
        return ""
    lines = [f"inet.0: {len(rows)} destinations, {len(rows)} routes ({len(rows)} active, 0 holddown, 0 hidden)",
             "  Prefix                  Nexthop              MED     Lclpref    AS path"]
    for r in rows:
        path = " ".join(str(a) for a in (r["path"][1:] if out and not r["ibgp"] else r["path"]))
        nh = "Self" if out else r["nh"]
        lp = str(r["lp"]) if r["ibgp"] else ""
        lines.append(f"* {r['prefix']!s:<23} {nh:<20} {r['med'] or '':<7} {lp:<10} {path + ' ' if path else ''}{r['origin'][0].upper()}")
    return "\n".join(lines) + "\n"


def h_x_esw(s, w):
    rows = _vs.mac_rows(s)
    if rows is None:
        return "error: the ethernet-switching subsystem is not running\n"
    out = ["", "MAC flags (S - static MAC, D - dynamic MAC, L - locally learned, P - Persistent static",
           "           SE - statistics enabled, NM - non configured MAC, R - remote PE MAC, O - ovsdb MAC)", "",
           f"Ethernet switching table : {len(rows)} entries, {len(rows)} learned", "Routing instance : default-switch",
           "   Vlan                MAC                 MAC         Age    Logical                NH        RTR ",
           "   name                address             flags              interface              Index     ID"]
    out += [f"   {('vlan-' + str(r['vlan'])):<19} {r['mac']!s:<19} {'D':<11} {'-':<6} {_lif(r['port']):<22} 0         0" for r in rows]
    return "\n".join(out) + "\n"


def h_x_stpb(s, w):
    st = _vs.stp(s)
    if st is None or not st["enabled"]:
        return "error: spanning-tree is not enabled\n" if st is None else "STP is not configured\n"
    return "\n".join([
        "STP bridge parameters", "Routing instance name               : GLOBAL", "Context ID                          : 0",
        "Enabled protocol                    : RSTP",
        f"  Root ID                           : {st['root_prio']}.{st['root_mac']}",
        *([] if st["is_root"] else [f"  Root cost                         : {st['cost']}", f"  Root port                         : {st['root_port']}"]),
        "  Hello time                        : 2 seconds", "  Maximum age                       : 20 seconds",
        "  Forward delay                     : 15 seconds", "  Local parameters ",
        f"    Bridge ID                       : {st['prio']}.{st['mac']}", "    Extended system ID              : 0"]) + "\n"


def h_x_stpi(s, w):
    st = _vs.stp(s)
    if st is None or not st["enabled"]:
        return "error: spanning-tree is not enabled\n" if st is None else "STP is not configured\n"
    out = ["", "Spanning tree interface parameters for instance 0", "",
           "Interface                  Port ID    Designated         Designated         Port    State  Role",
           "                                       port ID           bridge ID          Cost"]
    role = {"root": "ROOT", "designated": "DESG", "alternate": "ALT", "backup": "BKUP", "blocked": "ALT"}
    state = {"forwarding": "FWD", "blocking": "BLK", "learning": "LRN", "listening": "LIS"}
    for r in st["ports"]:
        out.append(f"{r['name']:<26} 128:{r['num']:<6} 128:{r['num']:<14} {st['root_prio']}.{st['root_mac']:<10} "
                   f"{r['cost']:<7} {state.get(r['state'], 'FWD'):<6} {role.get(r['role'], 'DESG')}")
    return "\n".join(out) + "\n"


def h_x_lacp(s, w):
    ls = _vs.lags(s)
    if not ls:
        return "warning: lacp subsystem not running - not needed by configuration.\n"
    out = []
    for lag in ls:
        r = lag.status_row(s.net.now)
        out += [f"Aggregated interface: {lag.name}", "    LACP state:       Role   Exp   Def  Dist  Col  Syn  Aggr  Timeout  Activity"]
        for m in r["members"]:
            yes = "Yes" if m["bundled"] else "No"
            out.append(f"      {m['name']:<16}Actor    No    No   {yes:<4} {yes:<4} {yes:<4} Yes   Fast    {'Active' if lag.mode == 'lacp' else 'Passive'}")
        out += ["    LACP protocol:        Receive State  Transmit State          Mux State "]
        out += [f"      {m['name']:<16} {'Current' if m['bundled'] else 'Defaulted':<14} Fast periodic {'Collecting distributing' if m['bundled'] else 'Detached'}"
                for m in r["members"]]
    return "\n".join(out) + "\n"


def h_x_ospfdb(s, w):
    db = _vs.lsdb(s)
    if db is None:
        return "OSPF instance is not running\n"
    names = {1: "Router", 2: "Network", 3: "Summary", 4: "ASBRSum", 5: "Extern"}
    out = []
    for area, rows in db.items():
        out += ["", f"    OSPF database, Area {_junos_area(area)}", " Type       ID               Adv Rtr           Seq      Age  Opt  Cksum  Len "]
        p = s._proc("ospf")
        out += [f"{names[r['type']]:<8}{'*' if r['adv'] == p.router_id else ' '}  {r['lsid']:<16} {r['adv']:<17} {_vs.seqhex(r['seq']).lower():<8} "
                f"{1:>5}  0x22 0x0    {36 + 12 * r.get('links', 0):<4}" for r in rows if r["type"] != 5]
    ext = [r for rows in db.values() for r in rows if r["type"] == 5]
    if ext:
        out += ["", "    OSPF AS SCOPE link state database", " Type       ID               Adv Rtr           Seq      Age  Opt  Cksum  Len "]
        out += [f"Extern     {r['lsid']:<16} {r['adv']:<17} {_vs.seqhex(r['seq']).lower():<8} {1:>5}  0x22 0x0    36" for r in ext]
    return "\n".join(out) + "\n"


def h_x_vrrp(s, w):
    rows = _vs.vrrp_rows(s)
    if not rows:
        return ""
    out = ["Interface     State       Group   VR state       VR Mode    Timer    Type   Address"]
    for r in rows:
        out.append(f"{_lif(r['iface']):<13} up {r['vrid']:>13}   {r['state']:<14} Active     A  {r['adv_interval']:.3f} vip    {r['vip']}")
    return "\n".join(out) + "\n"


def h_x_uptime(s, w):
    up = _vs.duration(_vs.uptime(s))
    now = _vs.clock_text(s, "junos")
    return (f"Current time: {now}\nTime Source:  LOCAL CLOCK \nSystem booted: 2026-01-01 00:00:00 UTC ({up} ago)\n"
            f"Protocols started: 2026-01-01 00:00:00 UTC ({up} ago)\n"
            f"Last configured: {now} by netgeo\n {now[11:16]}  up {up}, 1 user, load averages: 0.10, 0.10, 0.10\n")


def h_x_sysinfo(s, w):
    return (f"Model: {_vs.model_name(s)}\nFamily: junos\nJunos: {_version_of(s)}\nHostname: {hostname(s)}\n")


def _version_of(s) -> str:
    m = re.search(r"Junos: (\S+)", h_version(s, ["show", "version"]))
    return m[1] if m else "unknown"


def h_x_alarms(s, w):
    return "No alarms currently active\n"


def h_x_chw(s, w):
    return ("Hardware inventory:\nItem             Version  Part number  Serial number     Description\n"
            f"Chassis                                NG{__import__('zlib').crc32(s.device.name.encode()) % 10**8:08d}        {_vs.model_name(s)}\n"
            "Routing Engine 0                       (simulated)       NetGeo routing engine\n")


def h_x_cenv(s, w):
    return ("Class Item                           Status     Measurement\nTemp  Routing Engine                 OK         40 degrees C / 104 degrees F\n"
            "Fans  Fan Tray 0 Fan 0               OK         Spinning at normal speed\n"
            "(NetGeo: fixed defaults, the simulation has no sensors)\n")


def h_x_log(s, w):
    return f"{_vs.clock_text(s, 'junos')[5:19].replace('-', ' ')}  {hostname(s)} mgd: UI_COMMIT: User 'netgeo' requested 'commit' operation\n"


def h_x_users(s, w):
    return (f" {_vs.clock_text(s, 'junos')[11:16]}  up {_vs.duration(_vs.uptime(s))}, 1 user, load averages: 0.10, 0.10, 0.10\n"
            "USER     TTY      FROM                              LOGIN@  IDLE WHAT\nnetgeo   u0       -                                 00:00       - cli\n")


def h_x_ntp(s, w):
    return "ntpq: read: Connection refused\n"   # no NTP server configured: ntpd is not running


def h_x_storage(s, w):
    return ("Filesystem              Size       Used      Avail  Capacity  Mounted on\n"
            "/dev/gpt/junos           20G       2.1G        16G       12%  /.mount\n")


def h_x_commits(s, w):
    return f"0   {_vs.clock_text(s, 'junos')} by netgeo via cli\n"


def h_x_bfd(s, w):
    return "\n0 sessions, 0 clients\nCumulative transmit rate 0.0 pps, cumulative receive rate 0.0 pps\n"


def h_x_procs(s, w):
    return "  PID  TT  STAT        TIME COMMAND\n    1  -   ILs      0:00.01 /sbin/init --\n"


def h_x_clrif(s, w):
    _vs.clear_counters(s)
    return ""


OPH.update({k[2:]: v for k, v in globals().items() if k.startswith("h_x_") and callable(v)})
