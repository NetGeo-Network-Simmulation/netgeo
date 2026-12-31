"""Nokia SR Linux console depth (founder plan C9): candidate datastore (shared / private / exclusive), path-based ``set`` /
``delete`` / ``info`` with schema validation, ``commit now|stay|confirmed``, ``discard``, ``diff``, checkpoints, show tables.

An emulated dialect over the sim tables; no SR Linux image runs here (the registry keeps ``byoi_kind`` ``srl`` for the real
container, oracle ``yang``). It serves ``nos == "srl"`` (config-gen's ``nokia_srlinux.j2``, pinned to SR Linux 26.7.2 in
``config-gen/targets.yaml``). The running config is the flat ``set / ...`` text config-gen rendered; typed commands are validated
against the schema below (names, list keys, enumerations and ranges were read from ``nokia/srlinux-yang-models`` v26.7.2,
BSD-3-Clause, and every path of the schema is swept against those models by ``tests/test_cli_srl.py`` when
``NETGEO_SRL_YANG_DIR`` is set) and merged into it leaf by leaf (:mod:`engine.netstack.cli.pathcfg`). Sim effects are applied on
commit only: interface / subinterface ``admin-state``, ``subinterface 0 ipv4 address`` and the ``default`` network-instance
static routes (:func:`facts`); OSPF, BGP, policies and VRFs change the running config only.

Commands, with the Nokia source for each family (facts only, read 2026-10-31):
- ``enter candidate [private|exclusive|shared] [name N]``, ``enter running``, ``commit stay`` (prints ``All changes have been
  committed. Starting new transaction.``), ``commit now``, ``commit confirmed`` (applies, reverts unless confirmed; default
  timeout 10 minutes), ``tools system configuration confirmed-accept|confirmed-reject``, ``discard now|stay``,
  ``info from running|state``, status line ``--{ * candidate shared default }--[ ctx ]--`` (``*`` uncommitted changes, ``+``
  running differs from startup), ``tools system configuration checkpoint N load|revert|clear`` with their output lines:
  Configuration management, https://documentation.nokia.com/srlinux/26-7/books/config-basics/configuration-management.html
  (the page does not cover ``diff``).
- ``diff`` / ``diff flat``: System Management Guide (https://documentation.nokia.com/srlinux/25-3/books/pdf/System_Management_Guide_25.3.pdf,
  NOT re-read for 26.7); the CLI chapter https://documentation.nokia.com/srlinux/26-3/books/system-mgmt/cli-interface.html (NOT fetched).
- ``set /`` / ``delete /`` paths and the examples ``network-instance default protocols bgp group/neighbor``, ``ospf instance``,
  ``interface ethernet-1/1 subinterface 0 ipv4 address``: https://documentation.nokia.com/srlinux/26-7/books/routing-protocols/bgp.html,
  .../ospf.html, .../books/config-basics/network-instances.html, .../books/interfaces/interfaces.html, .../subinterfaces.html,
  .../route-policies.html (the ``doc_urls`` of ``config-gen/targets.yaml``); schema facts from the YANG models above.
- ``show interface brief`` (Interfaces Guide https://documentation.nokia.com/srlinux/23-7/books/pdf/Interfaces-Guide_23.7.pdf),
  ``show network-instance default route-table`` (https://documentation.nokia.com/srlinux/26-7/books/advanced-solutions/acg2119-bgp-leak.html),
  ``show network-instance default protocols bgp neighbor|summary`` and ``ospf neighbor``, ``show system information``, ``show version``:
  the BGP / OSPF guides above for the commands; the table layouts are replicas.
- release: https://github.com/nokia/srlinux-container-image/releases/tag/26.7.2-519

UNVERIFIED (field memory, no primary page read): every error wording (``Parsing error: Unknown token 'x'.`` without the device's
``Options are [...]`` list, the value / incomplete-command messages, the commit-check messages, ``commit validate``); the
``commit now`` banner; ``commit confirmed timeout N`` seconds and its expiry banner; ``tools system configuration
generate-checkpoint [name N] [comment C]`` and its output; ``save startup`` text; ``..`` / ``/`` / ``exit`` navigation, and that
``exit`` leaves the candidate (and drops it); ``enter candidate`` of an existing named candidate; the table layouts of every ``show``
(box drawing, column set, ``Flags:`` line, the OSPF / BGP counters); ``show version`` lines; ``info from state`` adding only
``oper-state`` (interface) and ``session-state`` (BGP neighbor); the layout of ``diff`` (``+`` / ``-`` in column 0 over the tree);
the commit checks (OSPF interface not in the network-instance, BGP neighbor without its peer-group, static route with an unknown
next-hop-group) and their texts.

Deliberate simplifications (``ponytail:``):
- one-line prompt ``--{ ... }--[ ctx ]-- A:host#`` (the device prints two lines); a candidate is per session (``shared`` is not
  shared between two sessions, ``exclusive`` takes no lock); named candidates are labels;
- `commit confirmed` expires on the SIM clock and is checked when the next command is typed;
- IPv6 subinterface addresses are stored but have no sim effect; only ``ethernet-N/M`` style names map to sim interfaces;
- ``info`` (tree) keeps leaves first then containers in file order; ``info detail`` prints configured leaves only; ``info flat`` at
  the root prints the stored lines (comments included), below the root absolute ``set /`` lines;
- show output has no counters, no BGP uptime / packet counters and no OSPF dead timer.
"""
from __future__ import annotations

import re
from ipaddress import IPv4Interface, IPv6Interface, ip_address

from engine.netstack.cli import nosim
from engine.netstack.cli import pathcfg as pc
from engine.netstack.cli.ciscofam import route_rows
from engine.netstack.cli.pathcfg import BOOL, IP4, IPPFX4, Cfg, E, Keyed, Leaf, N, R, S
from engine.netstack.cli.runcfg import RunningConfig

ADM = E("disable", "enable")
_ASN = N(1, 4294967295)


def _ipa(v: str) -> bool:
    try:
        ip_address(v)
        return True
    except ValueError:
        return False


def _ippfx6(v: str) -> bool:
    try:
        IPv6Interface(v)
        return "/" in v
    except ValueError:
        return False


IPA = Leaf(chk=_ipa, what="an IP address", sample="10.0.0.1")
PFXA = Leaf(chk=lambda v: pc._pfx4(v) or (_ippfx6(v)), what="an IP prefix", sample="10.0.0.0/24")
_AREA = Leaf(chk=lambda v: v.isdigit() or pc._ip4(v), what="an area id a.b.c.d", sample="0.0.0.0")
_POL = R(many=True, sample="NETGEO-ACCEPT-ALL")
_TRANSPORT = {"local-address": IPA, "passive-mode": BOOL}
_PEER = {"peer-as": _ASN, "description": S(), "admin-state": ADM, "import-policy": _POL, "export-policy": _POL, "next-hop-self": BOOL,
         "transport": _TRANSPORT}

SCHEMA = {
    "system": {"name": {"host-name": R(sample="srl1"), "domain-name": R(sample="example.net")}},
    "interface": Keyed((R(sample="ethernet-1/1"),), {
        "description": S(), "admin-state": ADM, "mtu": N(1450, 9500), "vlan-tagging": BOOL,
        "ethernet": {"auto-negotiate": BOOL, "duplex-mode": E("full", "half"),
                     "port-speed": E("10M", "100M", "1G", "2.5G", "5G", "10G", "25G", "40G", "50G", "100G", "200G", "400G")},
        "subinterface": Keyed((N(0, 9999),), {
            "description": S(), "admin-state": ADM, "ip-mtu": N(1280, 9486),
            "vlan": {"encap": {"single-tagged": {"vlan-id": N(1, 4094)}}},
            "ipv4": {"admin-state": ADM, "address": Keyed((IPPFX4,), {})},
            "ipv6": {"admin-state": ADM, "address": Keyed((Leaf(chk=_ippfx6, what="an IPv6 address with prefix length", sample="2001:db8::1/64"),), {})},
        }),
    }),
    "network-instance": Keyed((R(sample="default"),), {
        "type": E("default", "ip-vrf", "mac-vrf", "host", "bridged"), "admin-state": ADM, "description": S(), "router-id": IP4,
        "interface": Keyed((R(sample="ethernet-1/1.0"),), {}),
        "next-hop-groups": {"group": Keyed((R(sample="NH-1"),), {
            "admin-state": ADM,
            "nexthop": Keyed((N(0, 65535),), {"ip-address": IPA, "admin-state": ADM}),
        })},
        "static-routes": {"route": Keyed((PFXA,), {"next-hop-group": R(sample="NH-1"), "admin-state": ADM,
                                                   "metric": N(0, 4294967295), "preference": N(0, 255)})},
        "protocols": {
            "ospf": {"instance": Keyed((R(sample="main"),), {
                "admin-state": ADM, "version": E("ospf-v2", "ospf-v3"), "router-id": IP4,
                "area": Keyed((_AREA,), {"interface": Keyed((R(sample="ethernet-1/1.0"),), {
                    "admin-state": ADM, "passive": BOOL, "interface-type": E("broadcast", "point-to-point"), "metric": N(0, 65535),
                })}),
            })},
            "bgp": {
                "admin-state": ADM, "autonomous-system": _ASN, "router-id": IPA, "import-policy": _POL, "export-policy": _POL,
                "afi-safi": Keyed((E("ipv4-unicast", "ipv6-unicast", "l3vpn-ipv4-unicast", "l3vpn-ipv6-unicast",
                                      "ipv4-labeled-unicast", "ipv6-labeled-unicast", "evpn"),), {"admin-state": ADM}),
                "group": Keyed((R(sample="G1"),), _PEER),
                "neighbor": Keyed((IPA,), {**_PEER, "peer-group": R(sample="G1")}),
            },
            "bgp-ipvpn": {"bgp-instance": Keyed((N(1, 2),), {"admin-state": ADM, "encapsulation-type": E("mpls", "srv6")})},
            "bgp-vpn": {"bgp-instance": Keyed((N(1, 2),), {
                "route-distinguisher": {"rd": R(sample="65000:1")},
                "route-target": {"import-rt": R(sample="target:65000:1"), "export-rt": R(sample="target:65000:1")},
            })},
        },
    }),
    "routing-policy": {"policy": Keyed((R(sample="P1"),), {"default-action": {"policy-result": E("accept", "reject", "next-policy")}})},
}
CFG = Cfg(SCHEMA, "set / ", "[", "]", " ")
_ST = "set / "
_NOT_CAND = "Parsing error: Unknown token '{}'.\n"


# =============================== state ==========================================
def start(s) -> None:
    s.mode, s.cand_kind, s.cand_name, s.sctx = "running", "shared", "default", ()
    if s.runcfg is None:      # a device without a render still gets a config to edit
        s.runcfg = RunningConfig("", (), "#")


def name(s) -> str:
    for ln in s.runcfg.lines if s.runcfg else []:
        if m := re.fullmatch(r"set / system name host-name (\S+)", ln.strip()):
            return m[1]
    return s.device.name


def _dirty(s) -> bool:
    return s.candidate is not None and s.candidate.lines != s.runcfg.lines


def prompt(s) -> str:
    host = f"A:{name(s)}#"
    if s.mode != "candidate":
        return host
    st = pc.store(s)
    ind = ("*" if _dirty(s) else "") + ("+" if st.startup is not None and st.startup != s.runcfg.lines else "")
    return f"--{{ {ind + ' ' if ind else ''}candidate {s.cand_kind} {s.cand_name} }}--[ {' '.join(s.sctx)} ]-- {host}"


def _node(ctx: tuple[str, ...]) -> dict:
    return CFG.parse(pc.tokens(" ".join(ctx))).node if ctx else CFG.root


# =============================== sim facts ======================================
def facts(lines: list[str]) -> tuple[dict, set]:
    """Interface addresses / admin state (``subinterface 0`` is the port itself, another one is a VLAN of it) and static routes of network-instance default."""
    ifs: dict[str, dict] = {}
    groups: dict[str, list[str]] = {}
    sroutes: list[tuple[str, str]] = []
    off: set[str] = set()
    for path, val in CFG.leaves(lines):
        kw = [x.split(" ", 1)[0] for x in path]
        key = [x.split(" ", 1)[1] if " " in x else "" for x in path]
        v = (val or "").strip('"')
        if kw[0] == "interface":
            d = ifs.setdefault(key[0], {"ips": [], "shut": None, "virtual": re.fullmatch(r"lo\d+|system0", key[0]) is not None})
            if kw[1:] == ["admin-state"] or (kw[1:] == ["subinterface", "admin-state"] and key[1] == "0"):
                if v == "disable" or d["shut"] is None:
                    d["shut"] = v == "disable"
            elif kw[1:] == ["subinterface", "ipv4", "address"] and key[1] == "0" and val is None:
                d["ips"].append(IPv4Interface(key[3]))
            elif kw[1:2] == ["subinterface"] and key[1] != "0":  # its own VLAN of a `vlan-tagging true` port
                e = ifs.setdefault(f"{key[0]}.{key[1]}", {"ips": [], "shut": None, "sub": (key[0], None)})
                if kw[2:] == ["vlan", "encap", "single-tagged", "vlan-id"]:
                    e["sub"] = (key[0], int(v))
                elif kw[2:] == ["ipv4", "address"] and val is None:
                    e["ips"].append(IPv4Interface(key[3]))
                elif kw[2:] == ["admin-state"]:
                    e["shut"] = v == "disable"
        elif kw[0] == "network-instance" and key[0] == "default":
            if kw[1:] == ["next-hop-groups", "group", "nexthop", "ip-address"]:
                groups.setdefault(key[2], []).append(v)
            elif kw[1:] == ["static-routes", "route", "next-hop-group"]:
                sroutes.append((key[2], v))
            elif kw[1:] == ["static-routes", "route", "admin-state"] and v == "disable":
                off.add(key[2])
    routes = {(p, nh) for p, g in sroutes if p not in off for nh in groups.get(g, [])}
    return ifs, routes


def routing(lines: list[str]) -> list[str]:
    """``network-instance default protocols ospf|bgp`` -> the statements :func:`cfgsim.apply_routing` reads. An export policy whose
    default action accepts announces the connected networks."""
    ospf, ifs, on, off, asn, bgp = [], [], False, set(), None, []
    groups: dict[str, dict[str, str]] = {}
    peers: dict[str, dict[str, str]] = {}
    accept, export = set(), ""
    for path, val in CFG.leaves(lines):
        kw = [x.split(" ", 1)[0] for x in path]
        key = [x.split(" ", 1)[1].strip('"') if " " in x else "" for x in path]
        v = (val or "").strip('"')
        if kw == ["routing-policy", "policy", "default-action", "policy-result"] and v == "accept":
            accept.add(key[1])
        if kw[:2] != ["network-instance", "protocols"] or key[0] != "default":
            continue
        k = kw[2:]
        if k[:2] == ["ospf", "instance"]:
            if k[2:] == ["version"] and v == "ospf-v3" or k[2:] == ["admin-state"] and v == "disable":
                off.add("ospf")
            elif k[2:] == ["router-id"]:
                ospf.append(f" router-id {v}")
            elif k[2:4] == ["area", "interface"]:
                on, n = True, key[5].rsplit(".", 1)[0]
                if k[4:] == ["admin-state"] and v == "disable":
                    off.add(n)
                elif k[4:] == ["passive"] and v == "true":
                    ospf.append(f" passive-interface {n}")
                elif k[4:] == ["metric"]:
                    ifs += [f"interface {n}", f" ip ospf cost {v}"]
                ifs += [f"interface {n}", f" ip ospf 1 area {key[4]}"]
        elif k == ["bgp", "autonomous-system"]:
            asn = v
        elif k == ["bgp", "router-id"]:
            bgp.append(f" bgp router-id {v}")
        elif k == ["bgp", "admin-state"] and v == "disable":
            off.add("bgp")
        elif k == ["bgp", "export-policy"]:
            export += " " + v
        elif k[1:2] in (["group"], ["neighbor"]) and k[0] == "bgp":
            (groups if k[1] == "group" else peers).setdefault(key[3], {})["/".join(k[2:])] = v
    for ip, p in peers.items():
        g = groups.get(p.get("peer-group", ""), {})
        ras = p.get("peer-as") or g.get("peer-as")
        if ras and "disable" not in (p.get("admin-state"), g.get("admin-state")):
            bgp.append(f" neighbor {ip} remote-as {ras}")
            bgp += [f" neighbor {ip} next-hop-self"] if "true" in (p.get("next-hop-self"), g.get("next-hop-self")) else []
            export += " " + (p.get("export-policy") or g.get("export-policy") or "")
    if accept & set(re.findall(r"[\w.-]+", export)):
        bgp.append(" redistribute connected")
    ifs = [x for a, b in zip(ifs[::2], ifs[1::2]) if a.split(" ", 1)[1] not in off for x in (a, b)]
    return (["router ospf", *ospf, *ifs] if on and "ospf" not in off else []) + ([f"router bgp {asn}", *bgp] if asn and peers and "bgp" not in off else [])


def _ifs(s) -> list[dict]:
    rows = []
    cfg, _ = facts(s.runcfg.lines)
    for nm in dict.fromkeys([*(i for i in s.device.interfaces), *cfg]):
        sim, c = s.device.interfaces.get(nm), cfg.get(nm, {"ips": [], "shut": None})
        adm = (not c["shut"]) if c["shut"] is not None else (sim.enabled if sim is not None else False)
        ip = (c["ips"] or (sim.ips if sim is not None else []) or [None])[0]
        rows.append({"name": nm, "sim": sim, "adm": adm, "up": bool(adm and sim is not None and sim.is_up), "ip": ip})
    return rows


# =============================== run ============================================
def _perr(p: pc.Parsed) -> str:
    code, _, txt = p.err
    if code == "unknown":
        return _NOT_CAND.format(txt)
    if code == "value":
        return f"Parsing error: {txt}\n"                            # UNVERIFIED wording
    return f"Parsing error: Incomplete command, '{txt}' needs more arguments\n"   # UNVERIFIED wording


def run(s, line: str) -> str:
    st = pc.store(s)
    note = ""
    if pc.expire(s, st, facts, routing):
        if s.candidate is not None:
            s.candidate = RunningConfig(s.runcfg.text(), s.runcfg.shapes, s.runcfg.comment)
        note = "Confirmed commit timed out, the previous configuration has been restored\n"
    return note + _run(s, st, line)


def _run(s, st, line: str) -> str:
    if line.startswith("#"):
        return ""
    tk = pc.tokens(line)
    head, cand, rc = tk[0], s.candidate, s.runcfg
    if head == "enter":
        return _enter(s, tk[1:])
    if head in ("quit", "exit"):
        if s.mode == "candidate":
            s.mode, s.candidate, s.sctx = "running", None, ()
        return ""
    if head == "info":
        return _info(s, tk[1:])
    if head == "show":
        return pc.pipe(_show(s, pc.tokens(line.split(" | ")[0])), line.split(" | ")[1:])
    if head in ("ping", "traceroute") and len(tk) >= 2:
        if head == "ping":
            n = int(tk[tk.index("-c") + 1]) if "-c" in tk[:-1] and tk[tk.index("-c") + 1].isdigit() else 5
            return s._do_ping(tk[1], count=n)
        return s._do_traceroute(tk[1])
    if head == "save" and tk[1:] == ["startup"]:
        st.startup = list(rc.lines)
        return "/system configuration:\n    Saved current running configuration as initial (startup) configuration '/etc/opt/srlinux/config.json'\n"
    if head == "tools":
        return _tools(s, st, tk[1:])
    if s.mode == "candidate" and cand is not None:
        return _cand(s, st, tk, line)
    return _NOT_CAND.format(next((w for w in tk if w not in ("set", "/")), head))


def _enter(s, a: list[str]) -> str:
    if a == ["running"]:
        s.mode, s.candidate, s.sctx = "running", None, ()
        return ""
    if a[:1] != ["candidate"]:
        return _NOT_CAND.format(a[0] if a else "enter")
    opts = a[1:]
    kind = "shared"
    if opts and opts[0] in ("private", "exclusive", "shared"):
        kind, opts = opts[0], opts[1:]
    if opts and (opts[0] != "name" or len(opts) != 2):
        return _NOT_CAND.format(opts[0])
    rc = s.runcfg
    if s.mode != "candidate":
        s.candidate = RunningConfig(rc.text(), rc.shapes, rc.comment)
    s.mode, s.cand_kind, s.cand_name = "candidate", kind, opts[1] if opts else "default"
    return ""


def _cand(s, st, tk: list[str], line: str) -> str:
    cand, rc = s.candidate, s.runcfg
    head = tk[0]
    if head == "commit":
        return _commit(s, st, tk[1:])
    if head == "discard" and tk[1:] in (["now"], ["stay"]):
        if tk[1] == "now":
            s.mode, s.candidate, s.sctx = "running", None, ()
        else:
            s.candidate = RunningConfig(rc.text(), rc.shapes, rc.comment)
        return ""
    if head == "diff":
        old, new = CFG.leaves(rc.lines), CFG.leaves(cand.lines)
        if tk[1:] == ["flat"]:
            return "".join([f"- {CFG.text(r)}\n" for r in old if r not in new] + [f"+ {CFG.text(r)}\n" for r in new if r not in old])
        if tk[1:]:
            return _NOT_CAND.format(tk[1])
        return CFG.diff(pc.relative(old, s.sctx), pc.relative(new, s.sctx))
    if head == "/" and len(tk) == 1:
        s.sctx = ()
        return ""
    if head == "..":
        s.sctx = s.sctx[:-1]
        return ""
    if head in ("set", "delete"):
        return _edit(s, head, tk[1:])
    # a bare path navigates
    absolute = head.startswith("/")
    toks = ([head[1:], *tk[1:]] if head != "/" else tk[1:]) if absolute else tk
    toks = [t for t in toks if t]
    p = CFG.parse(toks, CFG.root if absolute else _node(s.sctx), () if absolute else s.sctx)
    if p.err:
        return _perr(p)
    if p.sets and any(r[1] is not None for r in p.sets):
        return _NOT_CAND.format(head)           # a leaf is set with `set`
    s.sctx = p.segs
    return ""


def _edit(s, verb: str, a: list[str]) -> str:
    if not a:
        return f"Parsing error: Incomplete command, '{verb}' needs a path\n"
    absolute = a[0].startswith("/")
    toks = ([a[0][1:], *a[1:]] if a[0] != "/" else a[1:]) if absolute else a
    toks = [t for t in toks if t]
    node, pre = (CFG.root, ()) if absolute else (_node(s.sctx), s.sctx)
    cand = s.candidate
    if verb == "delete":
        p = CFG.parse(toks, node, pre, delete=True)
        if p.err:
            return _perr(p)
        if p.prefix and p.prefix != pre:
            CFG.remove(cand.lines, p.prefix)
        return ""
    p = CFG.parse(toks, node, pre, create=True)
    if p.err:
        return _perr(p)
    if p.sets:
        CFG.set(cand.lines, p)
    return ""


def _check(lines: list[str]) -> str | None:
    """Commit checks. UNVERIFIED: which checks a device runs and their wording."""
    recs = CFG.leaves(lines)
    ents = {p[: n + 1] for p, _ in recs for n in range(len(p))}
    for p, v in recs:
        if p[0].startswith("network-instance ") and len(p) >= 4 and p[1] == "protocols":
            ni = p[0]
            if p[2] == "ospf" and p[-1 if v is None else -2].startswith("interface "):
                ifn = p[-1 if v is None else -2].split(" ", 1)[1]
                if (ni, f"interface {ifn}") not in ents:
                    return f"Error: Commit failed - {ni} protocols ospf: interface {ifn} is not a member of the network-instance\n"
            if len(p) == 5 and p[3].startswith("neighbor ") and p[4] == "peer-group" and (ni, "protocols", "bgp", f"group {v}") not in ents:
                return f"Error: Commit failed - {ni} protocols bgp {p[3]}: peer-group {v} does not exist\n"
        if p[0].startswith("network-instance ") and len(p) == 4 and p[1] == "static-routes" and p[3] == "next-hop-group" \
                and (p[0], "next-hop-groups", f"group {v}") not in ents:
            return f"Error: Commit failed - {p[0]} static-routes {p[2]}: next-hop-group {v} does not exist\n"
    return None


def _commit(s, st, a: list[str]) -> str:
    cand = s.candidate
    if a[:1] == ["validate"]:
        return _check(cand.lines) or ""
    if not a or a[0] not in ("now", "stay", "confirmed"):
        return _NOT_CAND.format(a[0]) if a else "Parsing error: Incomplete command, 'commit' needs now, stay or confirmed\n"
    if err := _check(cand.lines):
        return err
    secs = 0
    if a[0] == "confirmed":
        secs = int(a[2]) if a[1:2] == ["timeout"] and a[2:3] and a[2].isdigit() else 600
    before = list(s.runcfg.lines)
    pc.push(s, st, list(cand.lines), facts, routing)
    st.confirm = (s.net.now + secs, before) if secs else None
    note = nosim.commit_note(s, set(s.runcfg.lines) - set(before))
    if a[0] == "now":
        s.mode, s.candidate, s.sctx = "running", None, ()
        return "All changes have been committed. Leaving candidate mode.\n" + note
    if a[0] == "stay":
        return "All changes have been committed. Starting new transaction.\n" + note
    s.candidate = RunningConfig(s.runcfg.text(), s.runcfg.shapes, s.runcfg.comment)
    return f"All changes have been committed. Confirm within {secs} seconds or the configuration will be reverted.\n" + note


def _tools(s, st, a: list[str]) -> str:
    if a[:2] != ["system", "configuration"]:
        return _NOT_CAND.format(a[1] if len(a) > 1 else "tools")
    a = a[2:]
    if a[:1] in (["confirmed-accept"], ["confirmed-reject"]):
        if st.confirm is None:
            return "Error: no confirmed commit is in progress\n"
        old, st.confirm = st.confirm[1], None
        if a[0] == "confirmed-reject":
            pc.push(s, st, old, facts, routing)
            if s.candidate is not None:
                s.candidate = RunningConfig(s.runcfg.text(), s.runcfg.shapes, s.runcfg.comment)
        return ""
    if a[:1] == ["generate-checkpoint"]:
        opts = {a[i]: a[i + 1] for i in range(1, len(a) - 1, 2)}
        n = opts.get("name", f"checkpoint-{int(s.net.now)}")
        st.checkpoints.insert(0, {"name": n, "comment": opts.get("comment", ""), "lines": list(s.runcfg.lines)})
        del st.checkpoints[10:]
        return f"/system configuration:\n    Generated checkpoint '/etc/opt/srlinux/checkpoint/checkpoint-0.json' with name '{n}'\n"
    if a[:1] == ["checkpoint"] and len(a) == 3 and a[1].isdigit() and a[2] in ("load", "revert", "clear"):
        i = int(a[1])
        head = f"/system/configuration/checkpoint[id={i}]:\n"
        if i >= len(st.checkpoints):
            return f"Error: checkpoint {i} does not exist\n"
        cp = st.checkpoints[i]
        path = f"/etc/opt/srlinux/checkpoint/checkpoint-{i}.json"
        if a[2] == "clear":
            del st.checkpoints[i]
            return f"{head}    Cleared checkpoint '{path}'\n"
        if a[2] == "load":
            if s.mode != "candidate":
                return "Error: loading a checkpoint requires candidate mode\n"
            s.candidate.lines = list(cp["lines"])
            return f"{head}    Loaded checkpoint '{path}'\n"
        pc.push(s, st, list(cp["lines"]), facts, routing)
        if s.candidate is not None:
            s.candidate = RunningConfig(s.runcfg.text(), s.runcfg.shapes, s.runcfg.comment)
        return (f"{head}    Reverting to checkpoint {i} (name '{cp['name']}'\ncomment '{cp['comment']}')\n"
                "/:\n    Successfully reverted configuration\n")
    return _NOT_CAND.format(a[0] if a else "configuration")


# =============================== info ============================================
def _state_recs(s, recs: list[pc.Rec]) -> list[pc.Rec]:
    """Running records plus the operational leaves the sim can answer."""
    out = list(recs)
    up = {r["name"]: r["up"] for r in _ifs(s)}
    for nm, ok in up.items():
        out.append(((f"interface {nm}", "oper-state"), "up" if ok else "down"))
    bgp = s._proc("bgp")
    if bgp is not None:
        for p in bgp.summary_rows():
            out.append((("network-instance default", "protocols", "bgp", f"neighbor {p['neighbor']}", "session-state"),
                        str(p["state"]).lower()))
    return out


def _info(s, a: list[str]) -> str:
    opts, rest, leaf_only = [], list(a), None
    src = "candidate" if s.mode == "candidate" else "running"
    while rest:
        if rest[0] in ("flat", "detail", "as-json", "with-context"):
            opts.append(rest.pop(0))
        elif rest[0] == "from" and len(rest) > 1 and rest[1] in ("running", "state", "candidate"):
            src = rest[1]
            del rest[:2]
        else:
            break
    if src == "candidate" and s.candidate is None:
        return _NOT_CAND.format("candidate")
    lines = s.candidate.lines if src == "candidate" else s.runcfg.lines
    ctx = s.sctx if s.mode == "candidate" else ()
    base = ctx
    if rest:
        absolute = rest[0].startswith("/")
        toks = ([rest[0][1:], *rest[1:]] if rest[0] != "/" else rest[1:]) if absolute else rest
        toks = [t for t in toks if t]
        if src == "state" and toks and toks[-1] in ("oper-state", "session-state"):
            leaf_only = toks.pop()  # state-only leaf: not in the config schema, so parse the parent and pick it
        p = CFG.parse(toks, CFG.root if absolute else _node(ctx), () if absolute else ctx, delete=True) if toks else None
        if p is not None and p.err:
            return _perr(p)
        base = p.prefix if p is not None else ()
    if "flat" in opts and not base and src != "state":
        return "\n".join(lines) + "\n" if lines else ""
    recs = CFG.leaves(lines)
    if src == "state":
        recs = _state_recs(s, recs)
    rel = pc.relative(recs, base)
    if leaf_only:
        rel = [r for r in rel if r[0] == (leaf_only,)]
        if not rel:
            return f"Parsing error: Unknown token '{leaf_only}'. Options are []\n"
    if not rel and (leaf := next((v for pth, v in recs if pth == base and v is not None), None)) is not None:
        if "flat" in opts:
            return f"{CFG.pre}{' '.join((*base, leaf))}\n"
        rel = [((base[-1],), leaf)]
    if "flat" in opts:
        return "".join(CFG.pre + " ".join((*base, *pth) if v is None else (*base, *pth, v)) + "\n" for pth, v in rel)
    return CFG.tree(rel, 1)


# =============================== show ============================================
def _table(head: list[str], rows: list[list[str]]) -> str:
    w = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(head)]
    line = "+" + "+".join("-" * (x + 2) for x in w) + "+"
    row = lambda cells: "| " + " | ".join(c.ljust(w[i]) for i, c in enumerate(cells)) + " |"
    return "\n".join([line, row(head), line.replace("-", "="), *[row(r) for r in rows], line]) + "\n"


def _sub(nm: str) -> str:
    return nm if "." in nm.rsplit("/", 1)[-1] else f"{nm}.0"


def _show_if(s, a: list[str]) -> str:
    rows = [[r["name"], "enable" if r["adm"] else "disable", "up" if r["up"] else "down",
             (f"{int(r['sim'].cable.bandwidth_bps / 1e9)}G" if r["sim"] is not None and r["sim"].cable and r["sim"].cable.bandwidth_bps else ""),
             "", ""] for r in _ifs(s) if not a or r["name"] == a[0]]
    return _table(["Port", "Admin State", "Oper State", "Speed", "Type", "Description"], rows)


_OWN = {"connected": ("local", "net_inst_mgr"), "static": ("static", "static_route_mgr"), "ospf": ("ospfv2", "ospf_mgr"),
        "isis": ("isis", "isis_mgr"), "ebgp": ("bgp", "bgp_mgr"), "ibgp": ("bgp", "bgp_mgr")}


def _show_rt(s, a: list[str]) -> str:
    rows = []
    for r in sorted(route_rows(s), key=lambda r: (int(IPv4Interface(str(r["prefix"])).network.network_address), str(r["prefix"]))):
        typ, own = _OWN.get(r["source"], (str(r["source"]), ""))
        direct = r["source"] == "connected"
        rows.append([str(r["prefix"]), "0", typ, own, "true", "default", str(r["metric"]), str(r["ad"]),
                     f"{r['next_hop'] or ''} ({'direct' if direct else 'indirect/local'})".strip(), _sub(r["iface"] or "")])
    return ("-" * 110 + "\nIPv4 unicast route table of network instance default\n" + "-" * 110 + "\n"
            + _table(["Prefix", "ID", "Route Type", "Route Owner", "Active", "Origin Network Instance", "Metric", "Pref",
                      "Next-hop (Type)", "Next-hop Interface"], rows)
            + "-" * 110 + f"\nIPv4 routes total                    : {len(rows)}\n" + "-" * 110 + "\n")


def _bgp_peers(s) -> list[tuple]:
    proc = s._proc("bgp")
    if proc is not None:
        return [(p["neighbor"], p["remote_as"], str(p["state"]).lower(), p["prefixes_received"]) for p in proc.summary_rows()]
    recs = CFG.leaves(s.runcfg.lines)
    grp = {p[3].split(" ", 1)[1]: v for p, v in recs if len(p) == 5 and p[0] == "network-instance default" and p[3].startswith("group ") and p[4] == "peer-as"}
    pas = {p[3].split(" ", 1)[1]: v for p, v in recs if len(p) == 5 and p[3].startswith("neighbor ") and p[4] == "peer-as"}
    return [(p[3].split(" ", 1)[1], pas.get(p[3].split(" ", 1)[1]) or grp.get(v, "0"), "idle", 0)
            for p, v in recs if len(p) == 5 and p[0] == "network-instance default" and p[3].startswith("neighbor ") and p[4] == "peer-group"]


def _show_bgp_nbr(s, a: list[str]) -> str:
    peers = _bgp_peers(s)
    if not peers and s._proc("bgp") is None:
        return "Error: BGP is not configured in network-instance default\n"
    grp = {p[3].split(" ", 1)[1]: v for p, v in CFG.leaves(s.runcfg.lines)
           if len(p) == 5 and p[3].startswith("neighbor ") and p[4] == "peer-group"}
    rows = [["default", str(nb), grp.get(str(nb), ""), "S", str(ras), st, "-", "ipv4-unicast", f"[{pfx}/{pfx}/0]" if st == "established" else "[0/0/0]"]
            for nb, ras, st, pfx in peers]
    return ("-" * 110 + '\nBGP neighbor summary for network-instance "default"\nFlags: S static, D dynamic, L discovered by LLDP, '
            "B BFD enabled, - disabled, * slow\n" + "-" * 110 + "\n"
            + _table(["Net-Inst", "Peer", "Group", "Flags", "Peer-AS", "State", "Uptime", "AFI/SAFI", "[Rx/Active/Tx]"], rows) + "-" * 110 + "\n")


def _show_bgp_sum(s, a: list[str]) -> str:
    proc = s._proc("bgp")
    recs = CFG.leaves(s.runcfg.lines)
    asn = proc.asn if proc is not None else next((v for p, v in recs if p[-2:] == ("bgp", "autonomous-system")), None)
    if asn is None:
        return "Error: BGP is not configured in network-instance default\n"
    rid = proc.router_id if proc is not None else next((v for p, v in recs if p[-2:] == ("bgp", "router-id")), "0.0.0.0")
    peers = _bgp_peers(s)
    est = sum(p[2] == "established" for p in peers)
    return ("-" * 60 + "\nSummary for network-instance default\n" + "-" * 60 + "\n"
            f"BGP is enabled and up in network-instance \"default\"\nGlobal AS number  : {asn}\nBGP identifier    : {rid}\n"
            f"Total paths       : 0\nTotal neighbors   : {len(peers)}\nConfigured neighbors : {len(peers)}, 0 dynamic\n"
            f"Established neighbors : {est}\n" + "-" * 60 + "\n")


def _show_ospf_nbr(s, a: list[str]) -> str:
    proc = s._proc("ospf")
    if proc is None:
        return "Error: OSPF is not running in network-instance default\n"
    rows = [[_sub(n["iface"] or ""), str(n["router_id"]), str(n["state"]).lower(), str(n["priority"]), str(n["ip"])] for n in proc.neighbor_rows()]
    return ("-" * 90 + "\nOSPFv2 neighbors of network-instance default\n" + "-" * 90 + "\n"
            + _table(["Interface", "Neighbor Router ID", "State", "Priority", "Address"], rows) + "-" * 90 + "\n")


def _show_sys(s, a: list[str]) -> str:
    t = int(s.net.now)
    return "\n".join(["-" * 60, f"Hostname             : {name(s)}", "Chassis Type         : 7220 IXR (emulated)",
                      "Software Version     : v26.7.2 (NetGeo emulated console, no SR Linux image runs)",
                      f"System Up Time       : {t // 86400}d {t % 86400 // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}", "-" * 60]) + "\n"


_SHOW = {
    ("show", "interface", "brief"): _show_if,
    ("show", "network-instance", "default", "route-table"): _show_rt,
    ("show", "network-instance", "default", "protocols", "bgp", "neighbor"): _show_bgp_nbr,
    ("show", "network-instance", "default", "protocols", "bgp", "summary"): _show_bgp_sum,
    ("show", "network-instance", "default", "protocols", "ospf", "neighbor"): _show_ospf_nbr,
    ("show", "system", "information"): _show_sys, ("show", "version"): _show_sys,
}


def _show(s, tk: list[str]) -> str:
    for n in range(len(tk), 1, -1):
        h = _SHOW.get(tuple(tk[:n]))
        if h is not None:
            return h(s, tk[n:])
    return _NOT_CAND.format(tk[1] if len(tk) > 1 else "show")
