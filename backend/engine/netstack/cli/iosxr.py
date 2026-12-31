"""Cisco IOS-XR console depth (founder plan C9): two-stage commit, route-policy requirement for eBGP, show tables.

An emulated dialect over the sim tables; no XR image runs (the registry keeps ``byoi_kind`` null, oracle ``batfish``). It serves
``nos == "iosxr"`` (config-gen's ``cisco_iosxr.j2``, pinned to IOS-XR 26.3.1 in ``config-gen/targets.yaml``; release list
https://www.cisco.com/c/en/us/support/routers/ios-xrv-9000-router/products-release-notes-list.html). The command loop is the shared
:mod:`engine.netstack.cli.ciscofam`; the IOS-XE text helpers mirror typed statements into the running-config text.

Commit model (Cisco IOS XR configuration-management behaviour, facts only):
- ``configure`` [``terminal`` | ``exclusive``] opens a TARGET (candidate) copy of the running config. Config commands edit only the
  candidate (the sim is untouched, ``show running-config`` is unchanged).
- ``show configuration`` prints the uncommitted changes, ``commit [label X] [comment Y]`` merges the candidate into the running
  config (the difference is pushed into the sim: interface addresses, ``shutdown``, static routes) and records a commit
  (id 1000000001, 1000000002 ...), ``abort`` drops the candidate and returns to EXEC. ``end`` / ``exit`` from the top
  config level with uncommitted changes asks ``Uncommitted changes found, commit them before exiting(yes/no/cancel)? [cancel]:``;
  the next line is the answer (``yes`` commits and leaves, ``no`` discards and leaves, ``cancel`` / empty stays).
- ``show configuration commit changes last N`` / ``<id>`` print what a commit changed, ``show configuration commit list`` the
  records, ``rollback configuration last N`` / ``to <id>`` go back to the configuration before that commit as a NEW commit.
  Sources: CRS 5.3.x System Management Command Reference, "Configuration Management Commands"
  (https://www.cisco.com/c/en/us/td/docs/routers/crs/software/crs_r5-3/sysman/command/reference/b-sysman-cr53xcrs/
  b-sysman-cr53xcrs_chapter_0110.html: ``abort`` ends the session without saving, ``commit`` merges the target configuration into the
  running configuration, ``rollback configuration {last N | to ID}``) and the Cisco Community note "Understanding commit command in
  IOS XR" (https://community.cisco.com/t5/networking-knowledge-base/understanding-quot-commit-quot-command-in-ios-xr/ta-p/3154033:
  ``show configuration commit changes <id>``). The current 26.x System Management guide URL answered 404 when read 2026-10-31.
- A commit that references an undefined route-policy fails with the pseudo-atomic message and changes nothing
  (``show configuration failed`` explains).

eBGP policy requirement (RFC 8212 behaviour of IOS XR; Cisco "Implementing BGP" guide for XR, e.g.
https://www.cisco.com/c/en/us/td/docs/routers/xr12000/software/xr12k_r4-1/routing/configuration/guide/routing_cg41xr12k_chapter1.html,
and ``show bgp neighbor`` text "eBGP neighbor with no inbound or outbound policy; defaults to 'drop'"): an eBGP neighbor without a
``route-policy X in`` / ``out`` under its ``address-family ipv4 unicast`` accepts / advertises nothing. Modelled at commit: for each
sim BGP peer of an eBGP neighbor the in / out prefix list becomes a deny-all marker (:data:`_DROP`) until a policy is attached;
``bgp unsafe-ebgp-policy`` under ``router bgp`` switches the safeguard off. iBGP neighbors are never gated.

Other command families (all shape replicas over the sim tables): ``interface HundredGigE0/0/0/0`` / ``TenGigE`` / ``GigabitEthernet`` /
``Loopback`` (Cisco IOS XR Interface and Hardware Component Configuration Guide), ``ipv4 address A.B.C.D M.M.M.M``, ``router ospf <name>`` /
``area <a>`` / ``interface <if>`` (Routing Configuration Guide, "Implementing OSPF"), ``router bgp <asn>`` / ``neighbor`` / ``remote-as`` /
``address-family ipv4 unicast`` (Routing Configuration Guide, "Implementing BGP"), ``router static`` (Routing Configuration Guide,
"Implementing Static Routes"), ``show running-config``, ``show route``, ``show ipv4 interface brief``, ``show ospf neighbor``,
``show bgp summary``.

UNVERIFIED (field memory, no primary page read): every error wording (``% Invalid input detected at '^' marker.``, ``% Incomplete
command.``, ``% Ambiguous command:  "..."``), ``% No configuration changes to commit.``, the pseudo-atomic failure and
``show configuration failed`` text, the exit-question wording and its re-prompt, the rollback progress lines and its error for too many
commits, every config sub-mode prompt (``config-ospf-ar-if``, ``config-bgp-nbr-af``, ``config-static-afi``, ``config-vrf-import-rt`` ...),
the column layout of every show table, ``show bgp neighbors`` text beyond the quoted line, the ``configure`` banner (printed as nothing),
that ``enable`` does not exist (the session opens privileged), accepting ``vrf X`` / ``neighbor`` typed from a child mode (the
indentation-less paste of config-gen's render needs it; the device would require ``exit``), ``bgp unsafe-ebgp-policy`` as the exact knob
name.

Deliberate simplifications (``ponytail:``):
- OSPF / BGP / VRF / route-policy statements change the text only; sim effects are interface addresses, ``shutdown`` and the
  ``router static`` IPv4 routes of the default VRF; route-policy bodies are stored, never evaluated (any attached policy
  lifts the drop, whatever it does);
- no ``commit confirmed``, ``commit replace``, ``load``, ``configure exclusive`` locking, ``show configuration merge``, sub-interfaces,
  ``?`` descriptions beyond the keyword list, ``| utility``; a new statement is appended at the end of its block;
- the second line of a ``show configuration commit changes`` prints no timestamps (the sim clock is virtual).
"""
from __future__ import annotations

import re
from ipaddress import IPv4Network, ip_address
from typing import TYPE_CHECKING

from engine.netstack.cli import cfgsim, ciscofam, eos, iosxe
from engine.netstack.cli import vshow as _vs
from engine.netstack.cli.ciscofam import Family, apply_diff, route_rows, uptime, view
from engine.netstack.cli.iosxe import (
    _RD,
    Bad,
    CliErr,
    Incomplete,
    _block_end,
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
from engine.netstack.lag import LagInterface
from engine.netstack.protocols.bgp import PrefixRule

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession

_DROP = PrefixRule("deny", IPv4Network("0.0.0.0/0"), None, 32)   # RFC 8212 default: nothing passes without a policy

_GHOST_EXEC = _words(
    "attach clear clock copy debug delete dir exit-all format install monitor mkdir pwd reload run send ssh telnet "
    "terminal test undebug where"
)
_GHOST_SHOW = _words(
    "aaa access-lists cdp clock controllers environment inventory install lldp logging mpls platform policy-map "
    "processes route-policy segment-routing snmp ssh tech-support users vrf"
)

EXEC = _pats([
    ("exit", "noop", "u"), ("configure", "conf", "u"), ("configure terminal", "conf", "u"), ("configure exclusive", "conf", "u"),
    ("show version", "version", "u"),
    ("show running-config", "run", "u"), ("show running-config interface <if>", "run_if", "u"),
    ("show running-config router ospf", "run_sec", "u"), ("show running-config router bgp", "run_sec", "u"),
    ("show running-config router static", "run_sec", "u"),
    ("show configuration", "showconf", "cfg"),
    ("show configuration failed", "showfailed", "u"),
    ("show configuration commit changes last <n>", "commit_changes", "u"),
    ("show configuration commit changes <id>", "commit_changes", "u"),
    ("show configuration commit list", "commit_list", "u"),
    ("rollback configuration last <n>", "rollback", "u"), ("rollback configuration to <id>", "rollback", "u"),
    ("show route", "route", "u"), ("show route ipv4", "route", "u"), ("show route vrf <name>", "route", "u"),
    ("show route <name>", "route", "u"),
    ("show ipv4 interface brief", "ipbrief", "u"), ("show interfaces <if>", "interface_", "u"),
    ("show ospf neighbor", "show_ospf", "u"),
    ("show bgp summary", "show_bgp", "u"), ("show bgp ipv4 unicast summary", "show_bgp", "u"),
    ("show bgp neighbors <peer>", "show_bgp_nbr", "u"),
    ("show hsrp brief", "show_fhrp", "u"), ("show vrrp brief", "show_fhrp", "u"),
    ("show bundle", "show_bundle", "u"), ("show bundle brief", "show_bundle", "u"),
    ("ping <dst> <rest...>", "ping", "u"), ("ping ipv4 <dst> <rest...>", "ping", "u"),
    ("traceroute <dst> <rest...>", "trace", "u"), ("traceroute ipv4 <dst> <rest...>", "trace", "u"),
    *[(f"{g} <rest...>", "ghost", "u") for g in _GHOST_EXEC],
    *[(f"show {g} <rest...>", "ghost", "u") for g in _GHOST_SHOW],
    ("show bgp <rest...>", "ghost", "u"), ("show ospf <rest...>", "ghost", "u"), ("show ipv4 <rest...>", "ghost", "u"),
    ("show route <rest...>", "ghost", "u"), ("show interfaces <rest...>", "ghost", "u"),
    ("show running-config <rest...>", "ghost", "u"), ("show configuration <rest...>", "ghost", "u"),
])
_CFG_SHOW = frozenset({"run", "run_if", "run_sec", "showconf", "showfailed", "commit_changes", "commit_list"})

_GLOBAL_GEN = _words(
    "aaa banner cdp class-map clock control-plane domain ipv6 line lldp logging mpls ntp policy-map prefix-set "
    "as-path-set community-set extcommunity-set snmp-server ssh segment-routing tacacs-server telnet username"
)
_IF_GEN = _words(
    "bandwidth bundle carrier-delay cdp dampening delay duplex encapsulation flow-control lacp lldp load-interval negotiation "
    "service-policy speed transceiver"
)
_IF_IPV4 = _words("access-group bgp helper-address redirects unnumbered unreachables verify forwarding-enable")
_OSPF_GEN = _words(
    "auto-cost bfd default-information distance log mpls nsf packet-size redistribute timers maximum protocol "
    "passive security"
)
_AR_GEN = _words("nssa range stub cost authentication mpls")
_ARIF_GEN = _words(
    "cost network passive hello-interval dead-interval priority authentication bfd mtu-ignore retransmit-interval "
    "transmit-delay demand-circuit flood-reduction"
)
_BGP_GEN = _words("bfd bmp bgp-gen ibgp mpls nsr rpki socket timers default-information")
_BGP_BGP = _words(
    "log graceful-restart bestpath cluster-id confederation default enforce-first-as fast-external-fallover "
    "redistribute-internal update-delay always-compare-med unsafe-ebgp-policy"
)
_BGP_AF_GEN = _words("redistribute maximum-paths aggregate-address allocate-label additional-paths nexthop")
_NBR_GEN = _words("ebgp-multihop password timers use local-as bfd ttl-security")
_NBR_AF_GEN = _words(
    "send-community-ebgp send-extended-community-ebgp next-hop-self soft-reconfiguration route-reflector-client "
    "maximum-prefix default-originate allowas-in remove-private-as"
)
_AFI = ("ipv4", "ipv6", "l2vpn", "vpnv4", "vpnv6")
_SAFI = ("unicast", "multicast", "labeled-unicast", "evpn", "mdt")

CFG = _pats([
    ("exit", "exit", "*"), ("end", "end", "*"), ("do <rest...>", "do", "*"),
    ("abort", "abort", "*"), ("commit", "commit", "*"), ("commit <rest...>", "commit", "*"),
    # ---- interface
    ("ipv4 address <rest...>", "ipaddr", "if"), ("ipv6 address <rest...>", "cfg", "if"),
    ("shutdown", "shut", "if nbr"), ("description <rest...>", "desc", "if nbr vrf"),
    ("mtu <n?>", "mtu", "if"),
    *[(f"{k} <rest...>", "cfg", "if") for k in _IF_GEN],
    *[(f"ipv4 {k} <rest...>", "cfg", "if") for k in _IF_IPV4],
    # ---- router ospf / area / area interface
    ("router-id <ip?>", "rid", "ospf"),
    ("area <area?>", "area", "ospf ospf-ar ospf-ar-if"),
    *[(f"{k} <rest...>", "cfg", "ospf") for k in _OSPF_GEN],
    ("interface <ifraw> <n?>", "ospf_if", "ospf-ar ospf-ar-if"),
    *[(f"{k} <rest...>", "cfg", "ospf-ar") for k in _AR_GEN],
    *[(f"{k} <rest...>", "cfg", "ospf-ar-if") for k in _ARIF_GEN],
    # ---- router hsrp / vrrp: interface, address-family ipv4, group
    ("router hsrp", "router_fh", "g"), ("router vrrp", "router_fh", "g"),
    ("interface <ifraw> <n?>", "fh_if", "hsrp vrrp fh-if fh-af fh-grp"),
    ("address-family ipv4", "fh_af", "fh-if fh-grp"),
    ("hsrp version <n>", "cfg", "fh-if"),
    ("hsrp <n>", "fh_grp", "fh-af fh-grp"), ("vrrp <n>", "fh_grp", "fh-af fh-grp"),
    ("priority <n>", "cfg", "fh-grp"), ("preempt", "cfg", "fh-grp"), ("preempt disable", "cfg", "fh-grp"),
    ("address <ip>", "cfg", "fh-grp"),
    # ---- router bgp (+ vrf, neighbor, address-family)
    ("bgp router-id <ip?>", "rid", "bgp bgp-vrf"),
    *[(f"bgp {k} <rest...>", "cfg", "bgp bgp-vrf") for k in _BGP_BGP],
    *[(f"{k} <rest...>", "cfg", "bgp") for k in _BGP_GEN],
    ("neighbor <peer>", "nbr", "bgp bgp-vrf"),
    ("remote-as <asn?>", "remoteas", "nbr"), ("update-source <if>", "cfg", "nbr"),
    *[(f"{k} <rest...>", "cfg", "nbr") for k in _NBR_GEN],
    ("route-policy <name> in", "cfg", "nbr-af"), ("route-policy <name> out", "cfg", "nbr-af"),
    *[(f"{k} <rest...>", "cfg", "nbr-af") for k in _NBR_AF_GEN],
    ("address-family <afi> <safi>", "af", "bgp bgp-vrf nbr vrf static"),
    ("network <pfx>", "bgpnet", "bgp-af"), ("network <pfx> route-policy <name>", "bgpnet", "bgp-af"),
    *[(f"{k} <rest...>", "cfg", "bgp-af") for k in _BGP_AF_GEN],
    ("rd <rd?>", "rd", "bgp-vrf"),
    # ---- vrf (global) and route-targets
    ("import route-target", "rtblk", "vrf-af"), ("export route-target", "rtblk", "vrf-af"),
    ("<rt>", "rtval", "rt"),
    # ---- router static
    ("<pfx> <rest...>", "xrroute", "static-af"),
    # ---- route-policy body
    ("end-policy", "endpol", "rpl"), ("<rest...>", "cfg", "rpl"),
    # ---- global (also reachable from any block: the open block closes)
    ("hostname <name?>", "hostname", "g"),
    ("interface <ifraw> <n?>", "interface", "g"),
    ("router ospf <name?>", "router_ospf", "g"), ("router bgp <asn?>", "router_bgp", "g"), ("router static", "router_static", "g"),
    ("vrf <name?>", "vrf", "g if bgp bgp-af nbr nbr-af bgp-vrf"),
    ("route-policy <name?>", "rpl", "g"),
    *[(f"{k} <rest...>", "cfg", "g") for k in _GLOBAL_GEN],
])


# =============================== names ===========================================
_TYPES = {"gigabitethernet": "GigabitEthernet", "gi": "GigabitEthernet", "gigabit": "GigabitEthernet",
          "tengige": "TenGigE", "te": "TenGigE", "hundredgige": "HundredGigE", "hu": "HundredGigE",
          "fortygige": "FortyGigE", "fo": "FortyGigE", "twentyfivegige": "TwentyFiveGigE", "twe": "TwentyFiveGigE",
          "fourhundredgige": "FourHundredGigE", "fh": "FourHundredGigE", "loopback": "Loopback", "lo": "Loopback",
          "bundle-ether": "Bundle-Ether", "be": "Bundle-Ether", "mgmteth": "MgmtEth", "mg": "MgmtEth"}
_VIRTUAL = ("Loopback", "Bundle-Ether")


def canon_if(s: CliSession, tok: str) -> str | None:
    """Interface name from an abbreviation (``hu0/0/0/0``, ``Te0/0/0/1``, ``lo0``) the sim or running config knows."""
    by_low = {n.lower(): n for n in s.device.interfaces}
    if tok.lower() in by_low:
        return by_low[tok.lower()]
    if name := cfgsim.subif_name(s, tok, canon_if):
        return name
    m = re.fullmatch(r"([A-Za-z][A-Za-z-]*?)\s*(\d\S*)", tok)
    if not m:
        return None
    typ = _TYPES.get(m[1].lower()) or next((v for k, v in _TYPES.items() if k.startswith(m[1].lower()) and len(m[1]) > 3), None)
    if typ is None:
        return None
    name = typ + m[2]
    if name.lower() in by_low:
        return by_low[name.lower()]
    for ln in s.runcfg.lines if s.runcfg else ():
        if ln.lower() == f"interface {name}".lower():
            return ln.split(None, 1)[1]
    return name if typ in _VIRTUAL or not any(n.lower().startswith(typ.lower()) for n in by_low) else None


_SINGLE = (
    "hostname", "ipv4 address", "mtu", "description", "router-id", "bgp router-id", "rd", "shutdown", "remote-as",
    "update-source", "vrf", "speed", "duplex", "bandwidth", "cost",
)


def _key(stmt: str) -> str | None:
    """Identity of a single-valued statement: the stored line it replaces in place."""
    st = stmt.removeprefix("no ")
    if st.endswith(" secondary"):
        return None
    for k in _SINGLE:
        if st == k or st.startswith(k + " "):
            return k
    return None


def _kind(s: CliSession) -> str:
    if not s.stack:
        return "g"
    h = s.stack[-1][1].split()
    up = [t.split() for _, t in s.stack[:-1]]
    p = up[-1] if up else []
    fh = next((t[1] for t in up[:1] if t[:1] == ["router"] and t[1:] in (["hsrp"], ["vrrp"])), None)
    if fh:
        return {"interface": "fh-if", "address-family": "fh-af", "hsrp": "fh-grp", "vrrp": "fh-grp"}.get(h[0], "other")
    if h[0] == "interface":
        return "ospf-ar-if" if p[:1] == ["area"] else "if"
    if h[0] == "router":
        return h[1] if len(h) > 1 and h[1] in ("ospf", "bgp", "static", "hsrp", "vrrp") else "other"
    if h[0] == "area":
        return "ospf-ar"
    if h[0] == "vrf":
        return "bgp-vrf" if up and up[0][:2] == ["router", "bgp"] else "vrf"
    if h[0] == "neighbor":
        return "nbr"
    if h[0] == "address-family":
        if p[:1] == ["neighbor"]:
            return "nbr-af"
        if p[:2] == ["router", "static"]:
            return "static-af"
        return "bgp-af" if p[:2] == ["router", "bgp"] or (p[:1] == ["vrf"] and up[0][:2] == ["router", "bgp"]) else "vrf-af"
    if h[0] in ("import", "export"):
        return "rt"
    return "rpl" if h[0] == "route-policy" else "other"


_SUB = {"if": "if", "ospf": "ospf", "ospf-ar": "ospf-ar", "ospf-ar-if": "ospf-ar-if", "bgp": "bgp", "bgp-vrf": "bgp-vrf",
        "bgp-af": "bgp-af", "nbr": "bgp-nbr", "nbr-af": "bgp-nbr-af", "vrf": "vrf", "vrf-af": "vrf-af", "static": "static",
        "static-af": "static-afi", "rpl": "rpl"}


def prompt(s: CliSession) -> str:
    head = f"RP/0/RP0/CPU0:{hostname(s)}"
    if s.mode == "priv":
        return f"{head}#"
    k = _kind(s)
    if k in ("hsrp", "vrrp") or k.startswith("fh-"):
        proto = s.stack[0][1].split()[1]
        tail = {"fh-if": "-if", "fh-af": "-ipv4" if proto == "hsrp" else "-address-family", "fh-grp": "-virtual-router"}
        return f"{head}(config-{proto}{tail.get(k, '')})#"
    return f"{head}(config{'-' + (_SUB.get(k) or (s.stack[-1][1].split()[0] if k == 'rt' else '')) if s.stack else ''})#".replace("-)", ")")


def _pending(s: CliSession) -> bool:
    return s.xr_cand is not None and s.xr_cand.lines != s.runcfg.lines


FAM = Family(
    name="iosxr", exec_=EXEC, cfg=CFG, handlers={}, kind=_kind, prompt=prompt, canon_if=canon_if,
    invalid="% Invalid input detected at '^' marker.",
    incomplete=lambda s, line: "% Incomplete command.\n",
    ambiguous=lambda s, line, off: f'% Ambiguous command:  "{line}"\n',
    pipes=("include", "exclude", "begin", "count", "no-more"), staged=True,
    nostage=frozenset({"exit", "end", "do", "abort", "commit"}),
    cfg_show=lambda p: "cfg" in p.ctxs or p.h in _CFG_SHOW,
)


def _pre(s: CliSession, line: str) -> str | None:
    """The answer to the open ``yes/no/cancel`` exit question (any other text asks again)."""
    ask = s.xr_ask
    if ask is None:
        return None
    a = line.strip().lower()
    if a in ("", "c", "ca", "can", "canc", "cance", "cancel"):
        s.xr_ask = None
        return ""
    if a in ("y", "ye", "yes"):
        s.xr_ask = None
        out = _commit(s, [])
        if out:
            return out
        return _leave_now(s)
    if a in ("n", "no"):
        s.xr_ask = None
        return _leave_now(s)
    return "Please enter yes, no or cancel.\n" + _QUESTION


FAM.pre = _pre
_QUESTION = "Uncommitted changes found, commit them before exiting(yes/no/cancel)? [cancel]:\n"


def run(s: CliSession, line: str) -> str:
    return ciscofam.run(FAM, s, line)


# =============================== mode handlers ====================================
def _leave_now(s: CliSession) -> str:
    s.stack.clear()
    s.mode, s.current_iface, s.xr_cand = "priv", None, None
    return ""


def _leave(s: CliSession) -> str:
    if _pending(s):
        s.xr_ask = True
        return _QUESTION
    return _leave_now(s)


def h_exit(s, c):
    if s.mode == "priv":
        return ""
    if s.stack:
        s.stack.pop()
        s.dialect.sync(s)
        return ""
    return _leave(s)


def h_end(s, c):
    s.stack.clear()
    s.dialect.sync(s)
    return _leave(s)


def h_conf(s, c):
    rc = s.runcfg
    s.xr_cand = RunningConfig(rc.text(), rc.shapes, rc.comment, rc.trailer, rc.negations, rc.flat_delete)
    s.mode, s.current_iface = "config", None
    s.stack.clear()
    return ""


def h_do(s, c):
    if len(c.w) < 2:
        raise Incomplete
    return ciscofam.exec_(FAM, s, c.line[c.offs[1]:], c.base + c.offs[1])


def h_abort(s, c):
    return _leave_now(s)


# =============================== commit / rollback ================================
def _commits(s: CliSession) -> list[dict]:
    if getattr(s.device, "xr_commits", None) is None:
        s.device.xr_commits = []
    return s.device.xr_commits


def _verify(s: CliSession) -> str:
    """Semantic check of the candidate: every attached route-policy must be defined."""
    lines = s.xr_cand.lines
    defined = {ln.split()[1] for ln in lines if re.fullmatch(r"route-policy \S+", ln)}
    used = {m[1] for ln in lines if (m := re.fullmatch(r"\s+route-policy (\S+) (?:in|out)", ln))}
    used |= {m[1] for ln in lines if (m := re.fullmatch(r"\s+network \S+ route-policy (\S+)", ln))}
    missing = sorted(used - defined)
    s.xr_failed = "".join(f"!! SEMANTIC ERRORS: route-policy {n} is referenced but not defined\n" for n in missing)
    if not missing:
        return ""
    return ("% Failed to commit one or more configuration items during a pseudo-atomic operation. All changes made have been "
            "reverted. Please issue 'show configuration failed' from this session to view the errors\n")


def _bgp_view(lines: list[str]) -> tuple[int | None, bool, dict[str, dict]]:
    """(local asn, unsafe-ebgp-policy, {neighbor: {remote_as, in, out}}) of the default-VRF router bgp."""
    asn, unsafe, nbrs = None, False, {}
    cur = False
    nb = ""
    for ln in lines:
        st = ln.strip()
        if ln and ln[0] != " ":
            cur = st.startswith("router bgp ")
            if cur:
                asn = int(st.split()[2].split(".")[0])
            nb = ""
            continue
        if not cur:
            continue
        ind = len(ln) - len(ln.lstrip())
        if st == "bgp unsafe-ebgp-policy":
            unsafe = True
        elif ind == 1 and (m := re.fullmatch(r"neighbor (\S+)", st)):
            nb = m[1]
            nbrs[nb] = {"remote_as": None, "in": False, "out": False}
        elif ind == 1:
            nb = ""
        elif nb and (m := re.fullmatch(r"remote-as (\d+)", st)):
            nbrs[nb]["remote_as"] = int(m[1])
        elif nb and (m := re.fullmatch(r"route-policy \S+ (in|out)", st)):
            nbrs[nb][m[1]] = True
    return asn, unsafe, nbrs


def _gate_ebgp(s: CliSession) -> None:
    proc = s._proc("bgp")
    if proc is None:
        return
    asn, unsafe, nbrs = _bgp_view(s.runcfg.lines)
    for ip, peer in proc.peers.items():
        n = nbrs.get(str(ip))
        ebgp = n is not None and n["remote_as"] is not None and n["remote_as"] != asn
        for side, attr in (("in", "plist_in"), ("out", "plist_out")):
            cur = getattr(peer, attr)
            drop = ebgp and not unsafe and not n[side]
            if drop and not cur:
                setattr(peer, attr, (_DROP,))
            elif not drop and cur == (_DROP,):
                setattr(peer, attr, ())


def _commit(s: CliSession, words: list[str]) -> str:
    cand, run_ = s.xr_cand, s.runcfg
    if cand is None or cand.lines == run_.lines:
        return "% No configuration changes to commit.\n"
    if err := _verify(s):
        return err
    old = list(run_.lines)
    run_.lines, run_.shapes = list(cand.lines), cand.shapes
    apply_diff(s, old, run_.lines)
    _gate_ebgp(s)
    cs = _commits(s)
    label = words[words.index("label") + 1] if "label" in words[:-1] else ""
    cs.append({"id": 1000000000 + len(cs) + 1, "label": label, "before": old, "after": list(run_.lines), "at": uptime(s)})
    return ""


def h_commit(s, c):
    if len(c.w) > 1 and c.w[1].lower() not in ("label", "comment", "best-effort", "force"):
        raise Bad(1)
    return _commit(s, c.w[1:])


def _changes(s: CliSession, old: list[str], new: list[str]) -> str:
    shapes = s.runcfg.shapes

    def parse(lines):
        return RunningConfig("\n".join(lines), shapes, "!")._parse()

    po, pn = parse(old), parse(new)
    so, sn = {(c, t) for _, c, t in po}, {(c, t) for _, c, t in pn}
    adds = [(c, t) for _, c, t in pn if (c, t) not in so]
    keyed = {(c, _key(t)) for c, t in adds if _key(t)}
    rems = [(c, t) for _, c, t in po if (c, t) not in sn and (c, _key(t)) not in keyed]   # an edited single-value line is one change
    out: list[str] = []

    def emit(items, neg):
        heads = {c + (t,) for c, t in items}
        gone = {c + (t,) for c, t in rems} if neg else set()
        last: tuple = ()
        for c, t in items:
            if any(c[:k + 1] in gone for k in range(len(c))) or (not neg and any(h[:len(c) + 1] == c + (t,) and len(h) > len(c) + 1 for h in heads)):
                continue
            if c[:1] != last[:1] and out and out[-1] != "!":
                out.append("!")
            for d, h in enumerate(c):
                if last[:d + 1] != c[:d + 1]:
                    out.append(" " * d + h)
            out.append(" " * len(c) + (("no " + t if not t.startswith("no ") else t[3:]) if neg else t))
            last = c

    emit(adds, False)
    emit(rems, True)
    if not out:
        return ""
    ver = iosxe._target_version(s.runcfg) or "unknown"
    return f"Building configuration...\n!! IOS XR Configuration {ver}\n" + "\n".join(out) + "\n!\nend\n"


def h_showconf(s, c):
    return _changes(s, s.runcfg.lines, s.xr_cand.lines) if s.xr_cand is not None else ""


def h_showfailed(s, c):
    return getattr(s, "xr_failed", "") or ""


def _find(s: CliSession, c) -> dict:
    cs = _commits(s)
    if "last" in c.w:
        n = int(c.w[-1]) if c.w[-1].isdigit() else 0
        if not 1 <= n <= len(cs):
            raise CliErr("% No such configuration commit found\n")
        return cs[-n]
    cid = c.w[-1]
    hit = next((r for r in cs if str(r["id"]) == cid), None)
    if hit is None:
        raise CliErr(f"% Commit ID {cid} not found\n")
    return hit


def h_commit_changes(s, c):
    r = _find(s, c)
    return _changes(s, r["before"], r["after"]) or ""


def h_commit_list(s, c):
    out = ["SN ID         Label/ID   User       Client     Time Stamp", "~~ ~~         ~~~~~~~~   ~~~~       ~~~~~~     ~~~~~~~~~~"]
    out += [f"{n:<2} {r['id']:<10} {r['label'] or '-':<10} admin      CLI        uptime {r['at']}" for n, r in enumerate(reversed(_commits(s)), 1)]
    return "\n".join(out) + "\n"


def h_rollback(s, c):
    cs = _commits(s)
    if c.w[2] == "last":
        n = int(c.w[3]) if c.w[3].isdigit() else 0
        if not 1 <= n <= len(cs):
            return f"% Failed to rollback: only {len(cs)} commit(s) available\n"
        target = cs[-n]["before"]
    else:
        hit = next((r for r in cs if str(r["id"]) == c.w[3]), None)
        if hit is None:
            return f"% Failed to rollback: commit {c.w[3]} not found\n"
        target = hit["after"]
    if s.xr_cand is not None and _pending(s):
        return "% Rollback is refused while there are uncommitted changes in this session\n"
    rc = s.runcfg
    old = list(rc.lines)
    rc.lines = list(target)
    apply_diff(s, old, rc.lines)
    _gate_ebgp(s)
    cs.append({"id": 1000000000 + len(cs) + 1, "label": "", "before": old, "after": list(rc.lines), "at": uptime(s)})
    if s.xr_cand is not None:
        s.xr_cand.lines = list(rc.lines)
    return ("Loading Rollback Changes.\nLoaded Rollback Changes in 1 sec\nCommitting.\n 1 items committed in 1 sec (0)items/sec\n"
            "Updating.\nUpdated Commit database in 1 sec\n"
            f"Configuration successfully rolled back {c.w[3] if c.w[2] == 'last' else 'to ' + c.w[3]} commits.\n")


# =============================== config handlers ==================================
def _open(s: CliSession, stmt: str) -> str:
    _put(s, stmt, header=True)
    s.dialect.sync(s)
    return ""


def h_interface(s, c):
    if len(c.w) < 2:
        raise Incomplete
    name = canon_if(s, c.w[1] + (c.w[2] if len(c.w) > 2 else ""))
    if name is None:
        raise Bad(1)
    if c.neg:
        return _negate(s, f"interface {name}")
    s.current_iface = name if name in s.device.interfaces else None
    return _open(s, f"interface {name}")


def h_ospf_if(s, c):
    if len(c.w) < 2:
        raise Incomplete
    name = canon_if(s, c.w[1] + (c.w[2] if len(c.w) > 2 else ""))
    if name is None:
        raise Bad(1)
    del s.stack[2:]
    if c.neg:
        return _negate(s, f"interface {name}")
    return _open(s, f"interface {name}")


def h_router_fh(s, c):
    del s.stack[:]
    stmt = f"router {c.w[1]}"
    return _negate(s, stmt) if c.neg else _open(s, stmt)


def h_fh_if(s, c):
    name = canon_if(s, c.w[1] + (c.w[2] if len(c.w) > 2 else ""))
    if name is None:
        raise Bad(1)
    del s.stack[1:]
    return _negate(s, f"interface {name}") if c.neg else _open(s, f"interface {name}")


def h_fh_af(s, c):
    del s.stack[2:]
    return _negate(s, "address-family ipv4") if c.neg else _open(s, "address-family ipv4")


def h_fh_grp(s, c):
    if not c.w[1].isdigit() or c.w[0] != s.stack[0][1].split()[1]:
        raise Bad(1)
    del s.stack[3:]
    stmt = f"{c.w[0]} {c.w[1]}"
    return _negate(s, stmt) if c.neg else _open(s, stmt)


def h_show_fhrp(s, c):
    kind = c.w[1]
    rows = [p.status_row() for p in s.device.processes if p.proto == "vrrp" and p.kind == kind]
    out = [f"{'Interface':<28} {'Grp':>4} {'Pri':>4} P {'State':<8} Virtual IP"]
    out += [f"{r['iface']:<28} {r['vrid']:>4} {r['priority']:>4} {'P' if r['preempt'] else ' '} {r['state']:<8} {r['vip']}" for r in rows]
    return "\n".join(out) + "\n"


def h_show_bundle(s, c):
    out = []
    for lag in s.device.interfaces.values():
        if not isinstance(lag, LagInterface):
            continue
        r = lag.status_row(s.net.now)
        n = sum(m["bundled"] for m in r["members"])
        out += [lag.name, f"  Status: {'Up' if n else 'Down'}", f"  Active links: {n} of {len(r['members'])} configured",
                f"  LACP: {'Not operational' if r['mode'] == 'static' else 'Operational'}",
                f"  {'Port':<28} State"]
        out += [f"  {m['name']:<28} {'Active' if m['bundled'] else 'Configured'}" for m in r["members"]]
    return "\n".join(out) + "\n" if out else "% No bundle interfaces are configured\n"


def h_area(s, c):
    if len(c.w) < 2:
        raise Incomplete
    if not (c.w[1].isdigit() or _ipv4(c.w[1]) is not None):
        raise Bad(1)
    del s.stack[1:]
    if c.neg:
        return _negate(s, f"area {c.w[1]}")
    return _open(s, f"area {c.w[1]}")


def h_router_ospf(s, c):
    if len(c.w) < 3:
        raise Incomplete
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", c.w[2]):
        raise Bad(2)
    return _negate(s, f"router ospf {c.w[2]}") if c.neg else _open(s, f"router ospf {c.w[2]}")


def h_router_static(s, c):
    return _negate(s, "router static") if c.neg else _open(s, "router static")


def _asn_ok(tok: str) -> bool:
    return bool(re.fullmatch(r"\d+(\.\d+)?", tok)) and 1 <= int(tok.split(".")[0]) <= 4294967295


def h_router_bgp(s, c):
    if len(c.w) < 3:
        raise Incomplete
    if not _asn_ok(c.w[2]):
        raise Bad(2)
    if c.neg:
        return _negate(s, f"router bgp {c.w[2]}")
    have = [ln.split()[2] for ln in s.runcfg.lines if ln.startswith("router bgp ")]
    if have and have[0] != c.w[2]:
        return f"% BGP is already running with AS number {have[0]}\n"
    return _open(s, f"router bgp {c.w[2]}")


def h_vrf(s, c):
    """``vrf X``: an interface statement, a block inside ``router bgp``, a global VRF definition otherwise."""
    k = _kind(s)
    if len(c.w) < 2:
        raise Incomplete
    if k == "if":
        if c.neg:
            return _negate(s, "vrf")
        _put(s, f"vrf {c.w[1]}")
        return ""
    if k in ("bgp", "bgp-af", "nbr", "nbr-af", "bgp-vrf"):
        del s.stack[1:]
    stmt = f"vrf {c.w[1]}"
    return _negate(s, stmt) if c.neg else _open(s, stmt)


def h_rpl(s, c):
    if len(c.w) < 2:
        raise Incomplete
    stmt = f"route-policy {c.w[1]}"
    return _negate(s, stmt) if c.neg else _open(s, stmt)


def h_endpol(s, c):
    rc = s.runcfg
    head = next(i for i in range(len(rc.lines) - 1, -1, -1) if rc.lines[i] == s.stack[-1][1])
    if _block_end(rc, head) + 1 >= len(rc.lines) or rc.lines[_block_end(rc, head) + 1] != "end-policy":
        rc.lines.insert(_block_end(rc, head) + 1, "end-policy")   # XR prints it at the policy's own indent
    s.stack.pop()
    s.dialect.sync(s)
    return ""


def h_nbr(s, c):
    peer = c.w[1]
    try:
        ip_address(peer)
    except ValueError:
        raise Bad(1) from None
    _trim_to_bgp(s)
    return _negate(s, f"neighbor {peer}") if c.neg else _open(s, f"neighbor {peer}")


def _trim_to_bgp(s: CliSession) -> None:
    keep = 2 if len(s.stack) > 1 and s.stack[1][1].startswith("vrf") else 1
    del s.stack[keep:]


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
    if c.w[1] not in _AFI:
        raise Bad(1)
    if c.w[2] not in _SAFI:
        raise Bad(2)
    stmt = f"address-family {c.w[1]} {c.w[2]}"
    return _negate(s, stmt) if c.neg else _open(s, stmt)


def h_bgpnet(s, c):
    try:
        n = IPv4Network(c.w[1])
    except ValueError:
        raise Bad(1) from None
    if "/" not in c.w[1]:
        raise Bad(1)
    stmt = " ".join([c.w[0], str(n), *c.w[2:]])
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_rtblk(s, c):
    stmt = f"{c.w[0]} route-target"
    return _negate(s, stmt) if c.neg else _open(s, stmt)


def h_rtval(s, c):
    if not _RD.fullmatch(c.w[0]):
        raise Bad(0)
    return _negate(s, c.w[0]) if c.neg else (_put(s, c.w[0]) or "")


def h_xrroute(s, c):
    try:
        net = IPv4Network(c.w[0], strict=False)
    except ValueError:
        raise Bad(0) from None
    if "/" not in c.w[0]:
        raise Bad(0)
    rest = c.w[1:]
    if not rest and not c.neg:
        raise Incomplete
    nh = _ipv4(rest[0]) if rest else None
    if rest and nh is None and rest[0].lower() != "null0" and canon_if(s, rest[0]) is None:
        raise Bad(1)
    if len(rest) > 1 and not (rest[1].isdigit() and 1 <= int(rest[1]) <= 254):
        raise Bad(2)
    stmt = " ".join([str(net), *([str(nh) if nh else rest[0]] if rest else []), *rest[1:]])
    return _negate(s, stmt) if c.neg else (_put(s, stmt) or "")


def h_ipaddr(s, c):
    args = c.w[2:]
    if c.neg:
        if not args:
            iosxe._del(s, "ipv4 address")
            return ""
        ip, used = eos._addr(args, 2)
        iosxe._del(s, f"ipv4 address {ip.ip} {ip.netmask}" + (" secondary" if args[used:] else ""), exact=True)
        return ""
    if not args:
        raise Incomplete
    ip, used = eos._addr(args, 2)
    second = len(args) > used and args[used].lower() == "secondary"
    if len(args) > used and not second:
        raise Bad(2 + used)
    _put(s, f"ipv4 address {ip.ip} {ip.netmask}" + (" secondary" if second else ""))
    return ""


# =============================== exec / show handlers =============================
def h_run(s, c):
    return s.runcfg.text()


def h_run_if(s, c):
    blk = _iface_block(s.runcfg, c.w[3])
    if blk is None:
        raise Bad(3)
    return "".join(ln + "\n" for ln in [*blk, "!"])


def h_run_sec(s, c):
    head = " ".join(c.w[2:])
    rc = s.runcfg
    out = [x for i, ln in enumerate(rc.lines) if ln and ln[0] != " " and ln.startswith(head)
           for x in [*rc.lines[i : _block_end(rc, i) + 1], "!"]]
    return "".join(ln + "\n" for ln in out)


def h_version(s, c):
    v = iosxe._target_version(s.runcfg) or "unknown"
    t = int(s.net.now)
    return (f"Cisco IOS XR Software, Version {v}\nNetGeo emulated console: no IOS XR image runs on this device.\n\n"
            f"{hostname(s)} uptime is {t // 86400} days, {t % 86400 // 3600} hours, {t % 3600 // 60} minutes (simulated clock)\n")


def _rows(s: CliSession) -> list[dict]:
    return view(s, _VIRTUAL)


def h_ipbrief(s, c):
    out = [f"{'Interface':<30} {'IP-Address':<15} {'Status':<15} {'Protocol':<8} Vrf-Name"]
    for r in _rows(s):
        st = "Up" if r["up"] else "Down" if r["enabled"] else "Shutdown"
        out.append(f"{r['name']:<30} {str(r['ip'].ip) if r['ip'] else 'Unassigned':<15} {st:<15} {'Up' if r['up'] else 'Down':<8} "
                   f"{next((ln.split()[1] for ln in _iface_block(s.runcfg, r['name']) or [] if ln.strip().startswith('vrf ')), 'default')}")
    return "\n".join(out) + "\n"


def h_interface_(s, c):
    r = next((r for r in _rows(s) if r["name"] == c.w[2]), None)
    if r is None:
        raise Bad(2)
    i = r["sim"]
    state = "up" if r["up"] else "administratively down" if not r["enabled"] else "down"
    mac = _mac(i.mac) if i is not None else "0000.0000.0000"
    out = [f"{r['name']} is {state}, line protocol is {'up' if r['up'] else 'down'}",
           "  Interface state transitions: 0",
           f"  Hardware is {'Loopback interface(s)' if r['name'].startswith('Loopback') else 'GigabitEthernet'}, address is {mac}",
           *([f"  Description: {r['desc']}"] if r["desc"] else []),
           *([f"  Internet address is {r['ip']}"] if r["ip"] else []), f"  MTU {r['mtu']} bytes"]
    if i is not None:
        k = i.counters
        out += [f"     {k.rx_frames} packets input, {k.rx_bytes} bytes", f"     {k.tx_frames} packets output, {k.tx_bytes} bytes"]
    return "\n".join(out) + "\n"


_CODE = {"connected": "C", "static": "S", "ospf": "O", "ebgp": "B", "ibgp": "B", "isis": "i L2", "rip": "R", "vpnv4": "B"}


def h_route(s, c):
    vrf = c.w[3] if c.w[2:3] == ["vrf"] else None
    if vrf and f"vrf {vrf}" not in s.runcfg.lines:
        return f"% VRF {vrf} does not exist\n"
    flt = None
    if len(c.w) > 2 and c.w[2] != "vrf" and c.w[2] != "ipv4":
        flt = {"ospf": ("ospf",), "static": ("static",), "connected": ("connected",), "bgp": ("ebgp", "ibgp")}.get(c.w[2])
        if flt is None:
            return "% Invalid input detected at '^' marker.\n"
    rows = route_rows(s, vrf)
    if flt:
        rows = [r for r in rows if r["source"] in flt]
    dev = s.device
    ents: list[tuple[IPv4Network, str]] = []
    age = uptime(s)
    for r in rows:
        net = IPv4Network(r["prefix"])
        code = _CODE.get(r["source"], "?")
        if r["source"] == "connected":
            ents.append((net, f"C    {net} is directly connected, {age}, {r['iface']}"))
            ip = next((i.ips[0].ip for i in dev.interfaces.values() if i.ips and i.ips[0].network == net), None)
            if ip:
                ents.append((IPv4Network(f"{ip}/32"), f"L    {ip}/32 is directly connected, {age}, {r['iface']}"))
        else:
            via = f" via {r['next_hop']}" if r["next_hop"] else ""
            ents.append((net, f"{code:<4} {net} [{r['ad']}/{r['metric']}]{via}, {age}" + (f", {r['iface']}" if r["iface"] and r["next_hop"] else "")))
    dflt = next((t for n, t in ents if n.prefixlen == 0), None)
    out = ["Codes: C - connected, S - static, R - RIP, B - BGP, (>) - Diversion path",
           "       D - EIGRP, EX - EIGRP external, O - OSPF, IA - OSPF inter area",
           "       N1 - OSPF NSSA external type 1, N2 - OSPF NSSA external type 2",
           "       E1 - OSPF external type 1, E2 - OSPF external type 2, E - EGP",
           "       i - ISIS, L1 - IS-IS level-1, L2 - IS-IS level-2, ia - IS-IS inter area",
           "       su - IS-IS summary null, * - candidate default, U - per-user static route",
           "       o - ODR, L - local, G - DAGR, l - LISP, A - access/subscriber, a - Application route",
           "       M - mobile route, r - RPL, t - Traffic Engineering, (!) - FRR Backup path", "",
           f"Gateway of last resort is {'set' if dflt else 'not set'}", ""]
    out += [t for _, t in sorted(ents, key=lambda e: (int(e[0].network_address), e[0].prefixlen))]
    return "\n".join(out) + "\n"


def h_show_ospf(s, c):
    proc = s._proc("ospf")
    if proc is None:
        return ""
    rows = proc.neighbor_rows()
    out = [f"Neighbors for OSPF {getattr(proc, 'pid', 1)}", "",
           "Neighbor ID     Pri   State           Dead Time   Address         Interface"]
    for n in rows:
        out += [f"{n['router_id']:<15} {n['priority']:<5} {_vs.ospf_state(n, ' '):<15} {_vs.ospf_dead(s, proc, n):<11} {n['ip']:<15} {n['iface']}",
                f"    Neighbor is up for {uptime(s)}"]
    out += ["", f"Total neighbor count: {len(rows)}"]
    return "\n".join(out) + "\n"


def h_show_bgp(s, c):
    proc = s._proc("bgp")
    rc = s.runcfg
    cfg_as, _, nbrs = _bgp_view(rc.lines)
    if proc is None and cfg_as is None:
        return ""
    if proc is not None:
        rid, asn = proc.router_id, proc.asn
        peers = [(p["neighbor"], p["remote_as"], p["state"], p["prefixes_received"]) for p in proc.summary_rows()]
    else:
        rid = next((ln.split()[2] for ln in rc.lines if ln.startswith(" bgp router-id ")), "0.0.0.0")
        asn = cfg_as
        peers = [(ip, n["remote_as"] or 0, "Idle", 0) for ip, n in nbrs.items()]
    out = [f"BGP router identifier {rid}, local AS number {asn}", "BGP generic scan interval 60 secs",
           "BGP main routing table version 1", "",
           "Process       RcvTblVer   bRIB/RIB   LabelVer  ImportVer  SendTblVer  StandbyVer",
           "Speaker               1          1          1          1           1           1", "",
           "Neighbor        Spk    AS MsgRcvd MsgSent   TblVer  InQ OutQ  Up/Down  St/PfxRcd"]
    for nb, ras, st, pfx in peers:
        est = str(st).lower() == "established"
        out.append(f"{nb:<15} {0:>3} {ras:>5} {0:>7} {0:>7} {0:>8} {0:>4} {0:>4} {'00:00:00' if est else 'never':<8} "
                   f"{pfx if est else 'Idle' if str(st).lower() == 'idle' else str(st).capitalize()}")
    return "\n".join(out) + "\n"


def h_show_bgp_nbr(s, c):
    asn, unsafe, nbrs = _bgp_view(s.runcfg.lines)
    n = nbrs.get(c.w[3])
    if n is None:
        return f"% No such neighbor {c.w[3]}\n"
    ebgp = n["remote_as"] is not None and n["remote_as"] != asn
    proc = s._proc("bgp")
    peer = next((p for ip, p in (proc.peers.items() if proc else ()) if str(ip) == c.w[3]), None)
    out = [f"BGP neighbor is {c.w[3]}", f" Remote AS {n['remote_as']}, local AS {asn}, {'external' if ebgp else 'internal'} link",
           f"  BGP state = {str(peer.state).capitalize() if peer else 'Idle'}"]
    out.append(f"  Policy for incoming advertisements is {'configured' if n['in'] else 'not configured'}")
    out.append(f"  Policy for outgoing advertisements is {'configured' if n['out'] else 'not configured'}")
    if ebgp and not unsafe and not n["in"] and not n["out"]:
        out.append("  eBGP neighbor with no inbound or outbound policy; defaults to 'drop'")
    return "\n".join(out) + "\n"


def h_ping(s, c):
    if c.w[1] == "ipv4":
        c.w.pop(1)
    return iosxe.h_ping(s, c)


def h_trace(s, c):
    if c.w[1] == "ipv4":
        c.w.pop(1)
    return iosxe.h_trace(s, c)


def start(s: CliSession) -> None:
    """IOS-XR has no ``enable``: a session opens privileged. A device without a render still gets a config to edit."""
    s.mode, s.dry, s.last_h, s.xr_cand, s.xr_ask, s.xr_failed = "priv", False, "", None, None, ""
    if s.runcfg is None:
        s.runcfg = RunningConfig(f"!\nhostname {s.device.name}\n!\nend\n", (), "!", "end", ("no",))


_SHARED = ("noop", "ghost", "cfg", "hostname", "desc", "shut", "rid", "rd", "mtu")
FAM.handlers.update({
    **{n: getattr(iosxe, "h_" + n) for n in _SHARED},
    **{k[2:]: v for k, v in globals().items() if k.startswith("h_") and callable(v)},
})
FAM.handlers["ospf_if"] = h_ospf_if
FAM.handlers["interface_"] = h_interface_
