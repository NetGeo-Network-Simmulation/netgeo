"""Nokia SR OS MD-CLI console depth (founder plan C9): configuration modes, the configure tree with path validation, candidate /
commit / confirmed commit / rollback, tree and flat ``info``, ``compare``, show tables.

An emulated dialect over the sim tables; no SR OS image runs (registry ``byoi_kind`` null, oracle ``yang``). It serves
``nos == "sros"`` (config-gen's ``nokia_sros.j2``, pinned to SR OS 26.7.R1 in ``config-gen/targets.yaml``). The running
config is the flat ``/configure ...`` text config-gen rendered; typed commands are validated against the schema below
(:mod:`engine.netstack.cli.pathcfg`) and merged into it leaf by leaf. Sim effects are applied on ``commit`` only:
``port admin-state``, router-interface ``port`` / ``ipv4 primary address`` / ``admin-state`` and ``static-routes route`` of
the Base router (:func:`facts`); everything else (OSPF, IS-IS, BGP, VPRN, policies) changes the running config only.

Commands, with the Nokia source for each family (facts only; pages read 2026-10-31 unless marked NOT fetched):
- ``edit-config private|exclusive|global|read-only`` (explicit workflow, context ``/``), ``configure private|exclusive|global``
  (implicit workflow, region ``/configure``), the two-line prompt ``(pr)[/configure ...]`` / ``*[ex:/configure ...]`` (``*`` =
  uncommitted changes; folded into one line here), ``INFO: CLI #2060`` / ``#2054`` / ``#2070`` / ``#2061`` entry banners,
  ``INFO: CLI #2064`` on ``quit-config``, the discard question and ``#2071`` / ``#2072`` / ``#2073`` on exit with changes,
  ``MINOR: CLI #2069: Operation not allowed - cannot navigate out of configuration region`` for ``show`` in the implicit
  workflow, ``MINOR: MGMT_CORE #2201: Unknown element``, ``#2301: Invalid element value``, ``#236: .. - Missing mandatory fields``:
  MD-CLI User Guide, "Editing configuration" (https://documentation.nokia.com/sr/23-7-2/books/7x50-shared/md-cli-user/
  edit-configuration.html; the 26.7 edition was not found at the same path, 23.7.2 is the nearest page that was readable).
- ``commit``, ``commit comment``, ``commit confirmed [timeout 1..65535 minutes, default 10] | accept | cancel``, ``compare``
  ``[summary|flat|full-context|lines N]``, ``discard [path]``, ``validate``, ``rollback [commit-id|startup]``, ``load``: MD-CLI
  Command Reference, "Configuration mode commands" (https://documentation.nokia.com/sr/25-3/7750-sr/books/md-cli-command-
  reference/_config_modes.html) and the quick reference (https://documentation.nokia.com/sr/22-10/books/md-cli-quick-reference/
  configuration-workflow-commands.html). ``+`` / ``-`` marks in column 0 of ``compare`` lines, ``{ ... }`` for a whole entry in
  ``compare summary``, ``Loaded N lines in S seconds from file`` after ``rollback``, ``INFO: CLI #2090: Commit confirmed -
  automatic rollback in N minutes M seconds``: the edit-configuration page above.
- ``info`` (tree, 4-space indent), ``info flat``, ``info detail``: MD-CLI User Guide, "Displaying configuration and state
  information" (https://documentation.nokia.com/sr/25-3/7x50-shared/md-cli-user/display-information.html).
- configure tree: ``router "Base" interface .. ipv4 primary address .. prefix-length ..``, ``port .. admin-state``, ``ospf 0 area ..
  interface``, ``isis 0``, ``bgp group/neighbor``, ``static-routes route .. route-type unicast next-hop``, ``service vprn``:
  the pages in ``config-gen/targets.yaml`` (sros ``doc_urls``, 26.7 IP router configuration, BGP, IS-IS, VPRN, peering quick
  reference) and the schema checked against ``nokia/7x50_YangModels`` ``sros_26.7.r1`` by ``tests/test_sros_yang.py`` for the
  statements config-gen renders (that test stays skipped unless ``NETGEO_SROS_YANG_DIR`` is set).
- ``show router interface|route-table|ospf neighbor|bgp summary|isis adjacency|arp``, ``show port``, ``show system information``,
  ``show version``: 7750 SR Interface / OSPF / BGP / Port command references per chapter (NOT fetched); the shapes are replicas.
- release: https://documentation.nokia.com/sr/26-7/7750-sr/html/product/release-info.html

UNVERIFIED (field memory, no primary page read): every ``MINOR`` / ``INFO`` wording and number not listed above (the
missing-value text has no number here, the read-only banner has none); the keyword set of enum errors; ``configure`` without a
mode entering global; ``top`` / ``back`` / ``exit`` / ``exit all`` semantics and ``pwc`` output; ``admin save`` text; the show
table layouts (``show router interface``, ``route-table``, ``ospf neighbor``, ``bgp summary``, ``show port``, ``show system
information`` columns, ruler widths, ``Flags:`` lines); ``Rtr Base OSPFv2 Instance 0 Neighbors`` heading; OSPF ``interface-type`` /
``metric`` / ``passive``, ISIS ``interface-type``, BGP ``admin-state`` / ``router-id`` / neighbor ``peer-as`` and port ``description``
leaves (not in the config-gen template); the commit checks (VPRN without ``service-id`` / ``customer``, BGP neighbor without an
existing ``group``, protocol interface that is not a Base-router interface) and their wording; that ``edit-config`` of an entry
creates it on navigation; `commit confirmed cancel` banner; the confirmed-commit expiry banner; vprn / bgp-ipvpn leaves beyond
the template.

Deliberate simplifications (``ponytail:``):
- one-line prompt; operational commands inside the candidate follow the workflow (explicit: allowed, implicit: ``/show`` only);
- no exclusive-lock arbitration between sessions, no per-session baseline (a commit replaces the running config with the
  candidate); the candidate lives on the session, the commit history (``rollback N``) on the device;
- `commit confirmed` expires on the SIM clock and is evaluated when the next command is typed (virtual time does not tick
  while the sim is stopped); no restriction on editing during a confirmed commit;
- `info detail` / `full-context` print the configured leaves only (no defaults); `load`, `tree`, `annotate`, `rollback`
  ``compare`` of rollback files and `save` are not modelled;
- show output has no counters, no BGP uptime / packet counts and no OSPF dead timer (printed 0).
"""
from __future__ import annotations

import re
from ipaddress import IPv4Interface

from engine.netstack.cli import nosim
from engine.netstack.cli import pathcfg as pc
from engine.netstack.cli.ciscofam import route_rows
from engine.netstack.cli.pathcfg import BOOL, IP4, PFX4, Cfg, E, Keyed, Leaf, N, R, S
from engine.netstack.cli.runcfg import RunningConfig

ADM = E("enable", "disable")
_ASN = N(1, 4294967295)
_PORT = R(chk=lambda v: re.fullmatch(r"\d+/\d+(?:/c?\d+){1,2}", v) is not None, what="a port id slot/mda/port", sample="1/1/1")
_AREA = Leaf(chk=lambda v: v.isdigit() or pc._ip4(v), what="an area id", sample="0.0.0.0")
_PRIMARY = {"address": IP4, "prefix-length": N(1, 32)}
_NH = Keyed((S(),), {"admin-state": ADM, "metric": N(0, 65535), "preference": N(1, 255)})
_ROUTE = Keyed((PFX4, E("unicast", "multicast")), {"next-hop": _NH}, ("route-type",))
_ROUTER = {
    "router-id": IP4, "autonomous-system": _ASN,
    "interface": Keyed((S(),), {
        "admin-state": ADM, "description": S(), "port": R(sample="1/1/1"), "loopback": BOOL, "ipv4": {"primary": _PRIMARY},
    }),
    "ospf": Keyed((N(0, 31),), {"admin-state": ADM, "area": Keyed((_AREA,), {"interface": Keyed((S(),), {
        "interface-type": E("point-to-point", "broadcast"), "metric": N(1, 65535), "passive": BOOL, "admin-state": ADM,
    })})}),
    "isis": Keyed((N(0, 31),), {
        "admin-state": ADM, "area-address": R(many=True, sample="49.0001"), "system-id": R(sample="0100.0000.0001"),
        "level-capability": E("1", "2", "1/2"),
        "interface": Keyed((S(),), {"interface-type": E("point-to-point", "broadcast"), "admin-state": ADM}),
    }),
    "bgp": {
        "admin-state": ADM, "router-id": IP4,
        "group": Keyed((S(),), {
            "peer-as": _ASN, "local-address": S(), "description": S(), "admin-state": ADM,
            "ebgp-default-reject-policy": {"import": BOOL, "export": BOOL}, "export": {"policy": R(many=True, sample="EXPORT")},
        }),
        "neighbor": Keyed((S(),), {"group": S(), "description": S(), "peer-as": _ASN, "admin-state": ADM, "export": {"policy": R(many=True, sample="EXPORT")}}),
    },
    "static-routes": {"route": _ROUTE},
}
_VPRN = Keyed((S(),), {
    "admin-state": ADM, "service-id": N(1, 2147483647), "customer": S(),
    "bgp-ipvpn": {"mpls": {"admin-state": ADM, "route-distinguisher": S(), "vrf-target": {
        "community": S(), "import-community": S(), "export-community": S()}}},
    "interface": Keyed((S(),), {"admin-state": ADM, "ipv4": {"primary": _PRIMARY}, "sap": Keyed((R(sample="1/1/1"),), {})}),
    "static-routes": {"route": _ROUTE},
})
CONFIGURE = {
    "system": {"name": S(), "location": S(), "contact": S()},
    "port": Keyed((_PORT,), {"admin-state": ADM, "description": S(), "ethernet": {"mode": E("access", "network", "hybrid"), "encap-type": E("null", "dot1q", "qinq")}}),
    "router": Keyed((S(sample="Base"),), _ROUTER),
    "service": {"vprn": _VPRN},
    "policy-options": {"policy-statement": Keyed((S(),), {"entry": Keyed((N(1, 4294967295),), {
        "from": {"protocol": {"name": R(many=True, sample="direct")}}, "action": {"action-type": E("accept", "reject")}})})},
}
CFG = Cfg({"configure": CONFIGURE}, "/")

_MODES = {"private": "pr", "exclusive": "ex", "global": "gl", "read-only": "ro"}
_LONG = {v: k for k, v in _MODES.items()}
_ENTER = {
    "ex": "INFO: CLI #2060: Entering exclusive configuration mode\n",
    "gl": "INFO: CLI #2054: Entering global configuration mode\n",
    "pr": "INFO: CLI #2070: Entering private configuration mode\nINFO: CLI #2061: Uncommitted changes are discarded on configuration mode exit\n",
    "ro": "INFO: CLI: Entering read-only configuration mode\n",
}
_OPS = frozenset(["show", "ping", "traceroute", "admin", "tools", "clear", "monitor", "environment", "logout"])
_RO = "MINOR: CLI #2069: Operation not allowed - currently in read-only mode\n"
_REGION = "MINOR: CLI #2069: Operation not allowed - cannot navigate out of configuration region\n"
_UNREC = "MINOR: CLI Unrecognized command.\n"        # UNVERIFIED wording and number (operational unknown command)


# =============================== state ==========================================
def start(s) -> None:
    s.mode, s.cmode, s.sctx, s.impl, s.pend = "oper", "pr", (), False, None
    if s.runcfg is None:      # a device without a render still gets a config to edit
        s.runcfg = RunningConfig("", (), "#")


def name(s) -> str:
    for ln in s.runcfg.lines if s.runcfg else []:
        if m := re.fullmatch(r'/configure system name "(.*)"', ln.strip()):
            return m[1]
    return s.device.name


def _dirty(s) -> bool:
    return s.candidate is not None and s.candidate.lines != s.runcfg.lines


def prompt(s) -> str:
    host = f"A:admin@{name(s)}#"
    if s.mode != "candidate":
        return host
    path = "/" + " ".join(s.sctx)
    ctx = f"[{s.cmode}:{path}]" if s.impl else f"({s.cmode})[{path}]"
    return f"{'*' if _dirty(s) else ''}{ctx} {host}"


def _node(s, ctx: tuple[str, ...]) -> dict:
    return CFG.parse(pc.tokens(" ".join(ctx))).node if ctx else CFG.root


def _path(s, toks: list[str], ctx: tuple[str, ...]) -> pc.Parsed:
    """Parse a path argument (``delete`` / ``discard`` / ``info``) relative to ``ctx``, or absolute when it starts with ``/``."""
    if toks and toks[0].startswith("/"):
        return CFG.parse([toks[0][1:], *toks[1:]] if toks[0] != "/" else toks[1:], CFG.root, (), delete=True)
    return CFG.parse(toks, _node(s, ctx), ctx, delete=True)


# =============================== sim facts ======================================
def facts(lines: list[str]) -> tuple[dict, set]:
    """Interface addresses / admin state (keyed by the sim interface = the bound port) and Base-router static routes."""
    ports: dict[str, bool] = {}
    ifs: dict[str, dict] = {}
    routes: set[tuple[str, str]] = set()
    for path, val in CFG.leaves(lines):
        if val is None or len(path) < 3 or path[0] != "configure":
            continue
        kw = [x.split(" ", 1)[0] for x in path]
        key = [x.split(" ", 1)[1] if " " in x else "" for x in path]
        v = val.strip('"')
        if kw[1:] == ["port", "admin-state"]:
            ports[key[1]] = v == "disable"
        elif kw[1] == "router" and key[1] == '"Base"' and kw[2] == "interface":
            d = ifs.setdefault(key[2].strip('"'), {"port": None, "addr": None, "plen": None, "adm": None})
            if kw[3:] == ["port"]:
                d["port"] = v
            elif kw[3:] == ["loopback"]:
                d["virtual"] = v == "true"
            elif kw[3:] == ["admin-state"]:
                d["adm"] = v == "disable"
            elif kw[3:] == ["ipv4", "primary", "address"]:
                d["addr"] = v
            elif kw[3:] == ["ipv4", "primary", "prefix-length"]:
                d["plen"] = v
        elif kw[1:] == ["router", "static-routes", "route", "next-hop", "admin-state"] and key[1] == '"Base"' and v == "enable":
            routes.add((key[3].split()[0], key[4].strip('"')))
    out: dict[str, dict] = {p: {"ips": [], "shut": sh} for p, sh in ports.items()}
    for nm, d in ifs.items():
        e = out.setdefault(d["port"] or nm, {"ips": [], "shut": None})
        port, _, tag = (d["port"] or "").partition(":")  # `port 1/1/1:10`: VLAN 10 of a dot1q port
        if tag.isdigit():
            e["sub"] = (port, int(tag))
        if not d["port"] and (nm == "system" or d.get("virtual")):
            e["virtual"] = True
        if d["addr"] and d["plen"]:
            e["ips"].append(IPv4Interface(f"{d['addr']}/{d['plen']}"))
        if d["adm"] is not None:
            e["shut"] = True if d["adm"] else (e["shut"] if e["shut"] else False)
    return out, routes


def routing(lines: list[str]) -> list[str]:
    """Base-router ``ospf`` / ``bgp`` -> the statements :func:`cfgsim.apply_routing` reads. An export policy with an accepting
    entry from protocol direct announces the connected networks."""
    recs = [([x.split(" ", 1)[0] for x in p], [x.split(" ", 1)[1].strip('"') if " " in x else "" for x in p], (v or "").strip('"')) for p, v in CFG.leaves(lines)]
    port, ospf, ifs, on = {}, [], [], False
    asn, bgp, off, export = None, [], set(), set()
    entries: dict[tuple, dict[str, str]] = {}
    groups: dict[str, dict[str, str]] = {}
    peers: dict[str, dict[str, str]] = {}
    for kw, key, v in recs:
        if kw[1:4] == ["router", "interface", "port"]:
            port[key[2]] = v
        elif kw[1:4] == ["policy-options", "policy-statement", "entry"]:
            entries.setdefault((key[2], key[3]), {})[kw[-1]] = v
    for kw, key, v in recs:
        if kw[1:2] != ["router"] or key[1] != "Base":
            continue
        k = kw[2:]
        if k == ["router-id"]:
            ospf.append(f" router-id {v}")
        elif k == ["autonomous-system"]:
            asn = v
        elif k[:1] == ["ospf"]:
            on = True
            if k == ["ospf", "admin-state"] and v == "disable":
                off.add("ospf")
            if k[1:3] == ["area", "interface"]:
                n = port.get(key[4], key[4])
                if k[3:] == ["admin-state"] and v == "disable":
                    off.add(n)
                elif k[3:] == ["passive"] and v == "true":
                    ospf.append(f" passive-interface {n}")
                elif k[3:] == ["metric"]:
                    ifs += [f"interface {n}", f" ip ospf cost {v}"]
                ifs += [f"interface {n}", f" ip ospf 1 area {key[3]}"]
        elif k[:1] == ["bgp"]:
            if k == ["bgp", "admin-state"] and v == "disable":
                off.add("bgp")
            elif k == ["bgp", "router-id"]:
                bgp.append(f" bgp router-id {v}")
            elif k[1:2] in (["group"], ["neighbor"]):
                (groups if k[1] == "group" else peers).setdefault(key[3], {})["/".join(k[2:])] = v
    for ip, p in peers.items():
        g = groups.get(p.get("group", ""), {})
        ras = p.get("peer-as") or g.get("peer-as")
        if ras and "disable" not in (p.get("admin-state"), g.get("admin-state")):
            bgp.append(f" neighbor {ip} remote-as {ras}")
            export |= set(re.findall(r"[\w.-]+", p.get("export/policy") or g.get("export/policy") or ""))
    if any(n in export and e.get("action-type") == "accept" and "direct" in e.get("name", "") for (n, _i), e in entries.items()):
        bgp.append(" redistribute connected")
    ifs = [x for a, b in zip(ifs[::2], ifs[1::2]) if a.split(" ", 1)[1] not in off for x in (a, b)]
    return (["router ospf", *ospf, *ifs] if on and "ospf" not in off else []) + ([f"router bgp {asn}", *bgp] if asn and peers and "bgp" not in off else [])


def _ifs(s) -> list[dict]:
    """Base-router interfaces: those the config declares, then sim interfaces it does not mention."""
    rows, seen = [], set()
    recs = CFG.leaves(s.runcfg.lines)
    names = [p[2].split(" ", 1)[1].strip('"') for p, _ in recs if len(p) >= 3 and p[1] == 'router "Base"' and p[2].startswith("interface ")]
    for nm in dict.fromkeys(names):
        get = {p[3:]: v for p, v in recs if len(p) > 3 and p[1] == 'router "Base"' and p[2] == f'interface "{nm}"' and v is not None}
        port = (get.get(("port",)) or "").strip('"') or ("system" if nm == "system" else "")
        sim = s.device.interfaces.get(port or nm)
        ip = None
        if ("ipv4", "primary", "address") in get and ("ipv4", "primary", "prefix-length") in get:
            ip = IPv4Interface(f"{get[('ipv4', 'primary', 'address')]}/{get[('ipv4', 'primary', 'prefix-length')]}")
        elif sim is not None and sim.ips:
            ip = sim.ips[0]
        adm = get.get(("admin-state",)) != "disable"
        rows.append({"name": nm, "port": port or nm, "ip": ip, "adm": adm, "sim": sim,
                     "opr": bool(adm and (sim.is_up if sim is not None and port != "system" else sim is not None and sim.enabled))})
        seen.add(port or nm)
    for i in s.device.interfaces.values():
        if i.name not in seen:
            rows.append({"name": i.name, "port": i.name, "ip": i.ips[0] if i.ips else None, "adm": i.enabled, "sim": i,
                         "opr": i.is_up})
    return rows


def _rname(s, sim_name: str | None) -> str:
    """Router-interface name for a sim interface name (config maps a port to a differently named interface)."""
    return next((r["name"] for r in _ifs(s) if r["port"] == sim_name), sim_name or "")


# =============================== run ============================================
def run(s, line: str) -> str:
    st = pc.store(s)
    note = ""
    if pc.expire(s, st, facts, routing):
        s.candidate = RunningConfig(s.runcfg.text(), s.runcfg.shapes, s.runcfg.comment) if s.candidate is not None else None
        note = "INFO: CLI: Commit confirmed - timeout expired, configuration rolled back\n"
    return note + _run(s, st, line)


def _run(s, st, line: str) -> str:
    if line.startswith("#"):
        return ""
    tk = pc.tokens(line)
    if s.pend:
        return _answer(s, tk)
    if s.mode == "candidate":
        return _cand(s, st, line, tk)
    return _oper(s, st, line, tk)


def _perr(p: pc.Parsed) -> str:
    code, _, txt = p.err
    if code == "unknown":
        return f"MINOR: MGMT_CORE #2201: Unknown element - '{txt}'\n"
    if code == "value":
        return f"MINOR: MGMT_CORE #2301: Invalid element value - {txt}\n"
    return f"MINOR: CLI: Missing value - '{txt}' needs more arguments\n"       # UNVERIFIED wording and number


def _enter(s, kw: str, implicit: bool) -> str:
    if s.mode == "candidate":
        return "MINOR: CLI: Already in configuration mode\n"                    # UNVERIFIED
    if kw not in _MODES:
        return f"MINOR: MGMT_CORE #2201: Unknown element - '{kw}'\n"
    rc = s.runcfg
    s.mode, s.cmode, s.impl = "candidate", _MODES[kw], implicit
    s.sctx = ("configure",) if implicit else ()
    s.candidate = RunningConfig(rc.text(), rc.shapes, rc.comment)
    return _ENTER[s.cmode]


def _oper(s, st, line: str, tk: list[str]) -> str:
    if not tk:
        return ""
    head = tk[0]
    if head == "edit-config" and len(tk) >= 2:
        return _enter(s, tk[1], False)
    if head == "configure":
        return _enter(s, tk[1] if len(tk) > 1 else "global", True)
    if head in ("logout", "exit") and s.mode != "candidate":
        return ""
    if tk[:2] == ["admin", "save"]:
        st.startup = list(s.runcfg.lines)
        return "Writing configuration to cf3:\\config.cfg\nSaving configuration ... OK\nCompleted.\n"
    if tk[:3] == ["admin", "show", "configuration"] or (head == "info" and s.mode != "candidate"):
        return _info(s, ["info", *(["flat"] if "flat" in tk else [])], s.runcfg.lines, ())
    if head in ("ping", "traceroute") and len(tk) >= 2:
        if head == "ping":
            n = int(tk[tk.index("count") + 1]) if "count" in tk[:-1] and tk[tk.index("count") + 1].isdigit() else 5
            return s._do_ping(tk[1], count=n)
        return s._do_traceroute(tk[1])
    if head == "show":
        cmd, *pipes = line.split(" | ")
        if pipes:
            return pc.pipe(_oper(s, st, cmd, pc.tokens(cmd)), pipes)
        key = ["show", *[w for i, w in enumerate(tk[1:]) if not (i == 1 and tk[1] == "router" and w == "Base")]]
        for n in range(len(key), 1, -1):
            h = _SHOW.get(tuple(key[:n]))
            if h is not None:
                return h(s, key[n:])
    return _UNREC


# =============================== candidate ======================================
def _cand(s, st, line: str, tk: list[str]) -> str:
    cand, rc = s.candidate, s.runcfg
    head, ro = tk[0], s.cmode == "ro"
    if head in ("quit-config", "exit") and (head == "quit-config" or (len(tk) > 1 and tk[1] == "all") or len(s.sctx) <= (1 if s.impl else 0)):
        return _leave(s)
    if head in ("exit", "back"):
        s.sctx = s.sctx[:-1]
        return ""
    if head == "top":
        s.sctx = ("configure",) if s.impl else ()
        return ""
    if head == "pwc":
        return "Present Working Context:\n/" + " ".join(s.sctx) + "\n"
    if head == "commit":
        return _commit(s, st, tk[1:]) if not ro else _RO
    if head == "validate":
        return _check(cand.lines) or ""
    if head == "compare":
        return _compare(s, tk[1:])
    if head == "discard":
        if ro:
            return _RO
        if len(tk) == 1:
            cand.lines = list(rc.lines)
            return ""
        p = _path(s, tk[1:], s.sctx)
        if p.err:
            return _perr(p)
        CFG.remove(cand.lines, p.prefix)
        cand.lines += [CFG.text(r) for r in CFG.leaves(rc.lines) if pc._under(r[0], p.prefix)]
        return ""
    if head == "rollback":
        return _rollback(s, st, tk[1:]) if not ro else _RO
    if head == "info":
        return _info(s, tk, cand.lines, s.sctx)
    if head == "delete":
        if ro:
            return _RO
        p = _path(s, tk[1:], s.sctx)
        if p.err:
            return _perr(p)
        if p.prefix and p.prefix != s.sctx:
            CFG.remove(cand.lines, p.prefix)
            return ""
        return "MINOR: CLI: Missing value - 'delete' needs a path\n"
    absolute = head.startswith("/")
    toks = ([head[1:], *tk[1:]] if head != "/" else tk[1:]) if absolute else tk
    first = toks[0] if toks else ""
    if first in _OPS and (absolute or not s.impl):
        return _oper(s, st, " ".join(toks), toks)
    if first in _OPS:
        return _REGION
    if absolute and s.impl and first != "configure":
        return _REGION
    if not toks:
        s.sctx = ("configure",) if s.impl else ()
        return ""
    p = CFG.parse(toks, CFG.root if absolute else _node(s, s.sctx), () if absolute else s.sctx)
    if p.err:
        return _perr(p)
    if p.sets:
        if ro:
            return _RO
        CFG.set(cand.lines, p)
    if all(r[1] is None for r in p.sets):     # navigation (a leaf keeps the context)
        s.sctx = p.segs
    return ""


def _info(s, tk: list[str], lines: list[str], ctx: tuple[str, ...]) -> str:
    rest = list(tk[1:])
    opts = []
    while rest and rest[0] in ("flat", "detail", "full-context"):
        opts.append(rest.pop(0))
    base = ctx
    if rest:
        p = _path(s, rest, ctx)
        if p.err:
            return _perr(p)
        base = p.prefix
    if "flat" in opts and not rest and not ctx:
        return "\n".join(lines) + "\n" if lines else ""
    recs = CFG.leaves(lines)
    rel = pc.relative(recs, base) or [((base[-1],), v) for pth, v in recs if pth == base and v is not None][:1]
    if "flat" in opts:
        return "".join(" ".join(pth if v is None else (*pth, v)) + "\n" for pth, v in rel)
    return CFG.tree(rel, 1)


def _compare(s, args: list[str]) -> str:
    old, new = CFG.leaves(s.runcfg.lines), CFG.leaves(s.candidate.lines)
    if "flat" in args:
        return "".join([f"- {CFG.text(r)}\n" for r in old if r not in new] + [f"+ {CFG.text(r)}\n" for r in new if r not in old])
    return CFG.diff(pc.relative(old, s.sctx), pc.relative(new, s.sctx), "summary" in args)


def _check(lines: list[str]) -> str | None:
    """Commit checks. UNVERIFIED: which checks a device runs and their wording."""
    recs = CFG.leaves(lines)
    ents = {p[: n + 1] for p, _ in recs for n in range(len(p))}
    for p, v in recs:
        if len(p) >= 4 and p[1] == 'router "Base"' and p[2].split(" ", 1)[0] in ("ospf", "isis") and p[-2 if v else -1].startswith("interface "):
            ifc = p[-2 if v else -1].split(" ", 1)[1]
            if ("configure", p[1], f"interface {ifc}") not in ents:
                return f"MINOR: MGMT_CORE: Invalid reference - {p[2]} interface {ifc}: no such interface in router \"Base\"\n"
        if len(p) == 5 and v and p[3].startswith("neighbor ") and p[4] == "group" and ("configure", p[1], "bgp", f"group {v}") not in ents:
            return f"MINOR: MGMT_CORE: Invalid reference - {p[3]} group {v}: no such group\n"
    for p in sorted({p[:3] for p, _ in recs if len(p) >= 3 and p[1] == "service" and p[2].startswith("vprn ")}):
        have = {q[3] for q, _ in recs if q[:3] == p and len(q) == 4}
        if not {"service-id", "customer"} <= have:
            return f"MINOR: MGMT_CORE #236: configure service {p[2]} - Missing mandatory fields\n"
    return None


def _commit(s, st, args: list[str]) -> str:
    rc, cand = s.runcfg, s.candidate
    if args[:2] == ["confirmed", "accept"]:
        if st.confirm is None:
            return "MINOR: MGMT_CORE: No commit confirmed in progress\n"
        st.confirm = None
        return ""
    if args[:2] == ["confirmed", "cancel"]:
        if st.confirm is None:
            return "MINOR: MGMT_CORE: No commit confirmed in progress\n"
        old, st.confirm = st.confirm[1], None
        pc.push(s, st, old, facts, routing)
        cand.lines = list(old)
        return "INFO: CLI: Commit confirmed canceled - configuration rolled back\n"
    if err := _check(cand.lines):
        return err
    mins = 0
    if args[:1] == ["confirmed"]:
        mins = int(args[1]) if len(args) > 1 and args[1].isdigit() else 10
        if not 1 <= mins <= 65535:
            return f"MINOR: MGMT_CORE #2301: Invalid element value - {mins} out of range 1..65535\n"
    before = list(rc.lines)
    pc.push(s, st, list(cand.lines), facts, routing)
    if mins:
        st.confirm = (s.net.now + mins * 60, before)
        return f"INFO: CLI #2090: Commit confirmed - automatic rollback in {mins} minutes 0 seconds\n"
    st.confirm = None
    seen = s.__dict__.setdefault("nosim_seen", set())
    bgp = next((p for p in getattr(s.device, "processes", ()) if p.proto == "bgp"), None)
    if bgp is not None and nosim._SROS not in seen and any(p.remote_asn != bgp.asn for p in bgp.peers.values()) and not re.search(r"ebgp-default-reject-policy.*import false", "\n".join(rc.lines)):
        seen.add(nosim._SROS)
        return f"NetGeo: {nosim._SROS}\n"
    return ""


def _rollback(s, st, args: list[str]) -> str:
    if args == ["startup"]:
        src = st.startup
    elif len(args) == 1 and args[0].isdigit():
        src = st.hist[int(args[0])] if int(args[0]) < len(st.hist) else None
    else:
        return "MINOR: CLI: Missing value - 'rollback' needs a rollback id or 'startup'\n"
    if src is None:
        return "MINOR: MGMT_CORE: Rollback checkpoint does not exist\n"
    s.candidate.lines = list(src)
    return f"Loaded {len(src)} lines in 0.0 seconds from file\n"


def _leave(s) -> str:
    if _dirty(s) and not s.pend:
        s.pend = "leave"
        mode = _LONG[s.cmode]
        return (f"INFO: CLI #2071: Uncommitted changes are present in the candidate configuration.\n"
                f"Exiting {mode} configuration mode will discard those changes.\n\nDiscard uncommitted changes? [y,n] ")
    return _exit(s, False)


def _exit(s, discarded: bool) -> str:
    mode = _LONG[s.cmode]
    s.mode, s.candidate, s.sctx, s.pend = "oper", None, (), None
    if discarded:
        return f"WARNING: CLI #2073: Exiting {mode} configuration mode - uncommitted changes are discarded\n"
    return f"INFO: CLI #2064: Exiting {mode} configuration mode\n"


def _answer(s, tk: list[str]) -> str:
    s.pend = None
    if tk and tk[0].lower() in ("y", "yes"):
        return _exit(s, True)
    return f"INFO: CLI #2072: Exit {_LONG[s.cmode]} configuration mode canceled\n"


# =============================== show ============================================
def _hms(s) -> str:
    t = int(s.net.now)
    return f"{t // 3600:02d}h{t % 3600 // 60:02d}m{t % 60:02d}s"


_EQ = "=" * 79
_DASH = "-" * 79


def _show_rif(s, a: list[str]) -> str:
    rows = [r for r in _ifs(s) if not a or r["name"] == a[-1]]
    out = [_EQ, "Interface Table (Router: Base)", _EQ,
           f"{'Interface-Name':<32} {'Adm':<9} {'Opr(v4/v6)':<11} {'Mode':<7} Port/SapId",
           f"   {'IP-Address':<60} PfxState", _DASH]
    for r in rows:
        out.append(f"{r['name']:<32} {'Up' if r['adm'] else 'Down':<9} {('Up' if r['opr'] else 'Down') + '/Down':<11} {'Network':<7} "
                   f"{'system' if r['name'] == 'system' else r['port']}")
        out.append(f"   {str(r['ip']) if r['ip'] else 'n/a':<60} n/a")
    return "\n".join([*out, _DASH, f"Interfaces : {len(rows)}", _EQ]) + "\n"


_PROTO = {"connected": ("Local", "Local"), "static": ("Remote", "Static"), "ospf": ("Remote", "OSPF"), "isis": ("Remote", "ISIS"),
          "ebgp": ("Remote", "BGP"), "ibgp": ("Remote", "BGP"), "rip": ("Remote", "RIP")}


def _show_rt(s, a: list[str]) -> str:
    rows = [r for r in route_rows(s) if not a or str(r["prefix"]) == a[0]]
    out = [_EQ, "Route Table (Router: Base)", _EQ,
           f"{'Dest Prefix[Flags]':<46}{'Type':<8}{'Proto':<10}{'Age':<11}Pref", f"      {'Next Hop[Interface Name]':<62}Metric", _DASH]
    for r in sorted(rows, key=lambda r: (int(IPv4Interface(str(r["prefix"])).network.network_address), str(r["prefix"]))):
        typ, proto = _PROTO.get(r["source"], ("Remote", str(r["source"]).upper()))
        nh = _rname(s, r["iface"]) if r["source"] == "connected" or not r["next_hop"] else str(r["next_hop"])
        out.append(f"{r['prefix']!s:<46}{typ:<8}{proto:<10}{_hms(s):<11}{r['ad']}")
        out.append(f"       {nh:<62}{r['metric']}")
    return "\n".join([*out, _DASH, f"No. of Routes: {len(rows)}",
                      "Flags: n = Number of times nexthop is repeated", "       B = BGP backup route available",
                      "       L = LFA nexthop available", "       S = Sticky ECMP requested", _EQ]) + "\n"


def _show_ospf(s, a: list[str]) -> str:
    proc = s._proc("ospf")
    if proc is None:
        return "MINOR: CLI: OSPFv2 instance 0 is not configured\n"
    area = {}
    for p, _ in CFG.leaves(s.runcfg.lines):
        if len(p) == 6 and p[2].startswith("ospf ") and p[3].startswith("area ") and p[4].startswith("interface "):
            area[p[4].split(" ", 1)[1].strip('"')] = p[3].split(" ", 1)[1]
    rows = proc.neighbor_rows()
    out = [_EQ, "Rtr Base OSPFv2 Instance 0 Neighbors", _EQ,
           f"{'Interface-Name':<32} {'Rtr Id':<15} {'State':<10} {'Pri':<4} {'RetxQ':<7} TTL", "   Area-Id", _DASH]
    for n in rows:
        ifn = _rname(s, n["iface"])
        out += [f"{ifn:<32} {n['router_id']:<15} {str(n['state']).capitalize():<10} {n['priority']:<4} {0:<7} {0}",
                f"   {area.get(ifn, '0.0.0.0')}"]
    return "\n".join([*out, _DASH, f"No. of Neighbors: {len(rows)}", _EQ]) + "\n"


def _show_bgp(s, a: list[str]) -> str:
    proc = s._proc("bgp")
    recs = CFG.leaves(s.runcfg.lines)
    asn = next((v for p, v in recs if p[-1] == "autonomous-system" and len(p) == 3), None)
    rid = next((v for p, v in recs if p[-1] == "router-id" and len(p) == 3), "0.0.0.0")
    if proc is not None:
        rid, asn = proc.router_id, proc.asn
        peers = [(p["neighbor"], p["remote_as"], p["state"], p["prefixes_received"]) for p in proc.summary_rows()]
    else:
        if asn is None or not any(p[3:4] and p[3].startswith("neighbor ") for p, _ in recs if len(p) > 3):
            return "MINOR: CLI: BGP is not configured\n"
        grp = {p[3].split(" ", 1)[1]: v for p, v in recs if len(p) == 5 and p[3].startswith("group ") and p[4] == "peer-as"}
        peers = [(p[3].split(" ", 1)[1].strip('"'), grp.get(v, "0"), "Active", 0)
                 for p, v in recs if len(p) == 5 and p[3].startswith("neighbor ") and p[4] == "group"]
    est = sum(str(p[2]).lower() == "established" for p in peers)
    out = [_EQ, f" BGP Router ID:{rid:<15} AS:{asn:<10} Local AS:{asn}", _EQ,
           "BGP Admin State         : Up          BGP Oper State              : Up",
           f"Total Peer Groups       : {len({p[1] for p in peers}):<12}Total Peers                 : {len(peers)}",
           "Total BGP Paths         : 0           Total Path Memory           : 0",
           f"Establ Peers            : {est}", _EQ, "BGP Summary", _EQ, "Legend : D - Dynamic Neighbor", _EQ, "Neighbor",
           "                   AS PktRcvd InQ  Up/Down   State|Rcv/Act/Sent (Addr Family)", "                      PktSent OutQ", _DASH]
    for nb, ras, st, pfx in peers:
        up = str(st).lower() == "established"
        out += [str(nb), f"{ras!s:>20}{0:>8}{0:>5} {'00h00m00s':<9} " + (f"{pfx}/{pfx}/0 (IPv4)" if up else str(st).capitalize()),
                f"{0:>34}{0:>5}"]
    return "\n".join([*out, _DASH]) + "\n"


def _show_port(s, a: list[str]) -> str:
    recs = CFG.leaves(s.runcfg.lines)
    adm = {p[1].split(" ", 1)[1]: v for p, v in recs if len(p) == 3 and p[1].startswith("port ") and p[2] == "admin-state"}
    ids = list(dict.fromkeys([*(i for i in s.device.interfaces if re.fullmatch(r"\d+/\d+/.+", i)), *adm]))
    out = [_EQ, "Ports on Slot 1", _EQ,
           f"{'Port':<13} {'Admin':<5} {'Link':<4} {'Port':<7} {'Cfg':<4} {'Oper':<4} {'LAG/':<4} {'Port':<4} {'Port':<4} Port",
           f"{'Id':<13} {'State':<10} {'State':<7} {'MTU':<4} {'MTU':<4} {'Bndl':<4} {'Mode':<4} {'Encp':<4} Type", _DASH]
    for pid in ids:
        if a and pid != a[0]:
            continue
        i = s.device.interfaces.get(pid)
        up = i is not None and i.is_up
        a_up = adm.get(pid, ("enable" if i is not None and i.enabled else "disable")) == "enable"
        mtu = i.cable.mtu if i is not None and i.cable else 9212
        out.append(f"{pid:<13} {'Up' if a_up else 'Down':<5} {'Yes' if up else 'No':<4} {'Up' if up else 'Down':<7} {mtu:<4} {mtu:<4} "
                   f"{'-':<4} {'netw':<4} {'null':<4} cgige")
    return "\n".join([*out, _EQ]) + "\n"


def _show_sys(s, a: list[str]) -> str:
    t = int(s.net.now)
    loc = next((v.strip('"') for p, v in CFG.leaves(s.runcfg.lines) if p == ("configure", "system", "location")), "")
    return "\n".join([_EQ, "System Information", _EQ, f"System Name            : {name(s)}",
                      "System Type            : 7750 SR (emulated)", "Chassis Topology       : Standalone",
                      "System Version         : B-26.7.R1 (NetGeo emulated console, no SR OS image runs)",
                      "System Contact         : ", f"System Location        : {loc}",
                      f"System Up Time         : {t // 86400} days, {t % 86400 // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}.00 (hr:min:sec)",
                      _EQ]) + "\n"


_SHOW = {
    ("show", "router", "interface"): _show_rif, ("show", "router", "route-table"): _show_rt,
    ("show", "router", "ospf", "neighbor"): _show_ospf, ("show", "router", "bgp", "summary"): _show_bgp,
    ("show", "router", "isis", "adjacency"): lambda s, a: s._cisco_show("show isis neighbors"),
    ("show", "router", "arp"): lambda s, a: s._cisco_show("show arp"),
    ("show", "port"): _show_port, ("show", "system", "information"): _show_sys,
    ("show", "version"): lambda s, a: s._cisco_show("show version"),
}
