"""MikroTik RouterOS 7 console depth (Slice 3.3).

Menu navigation, item commands and sim views for the dialect in
:mod:`engine.netstack.cli.dialects`. The running config is the text config-gen
rendered (``/menu add k=v ...`` lines); item commands read and rewrite those lines,
so ``/export`` after any session is still a valid paste.

Facts read on 2026-10-16 from help.mikrotik.com (CLI + Console pages) and
manual.mikrotik.com/docs/cli-reference (property tables of every menu below):
- a path is typed ``/ip address`` or ``/ip/address``; ``/`` is home, ``..`` goes up,
  the prompt shows ``/ip/address>``; any command/argument may be abbreviated to an
  unambiguous prefix (docs example ``pi 10.1 c 3 si 100``);
- ``add`` takes the ``set`` arguments, ``set`` takes an item number (or a list),
  ``set [ find default-name=ether5 ] ...`` selects by property, ``print`` has
  ``detail`` / ``where`` / ``count-only``, ``export`` has ``verbose``;
- ``print`` shows ``Flags: X - disabled, I - invalid, D - dynamic`` then a ``#`` header.

UNVERIFIED (no primary page quotes them, taken from field memory): every error
string except the 3.1 ``bad command name`` (the CLI and Console pages quote none);
the ``/ip route`` Flags legend (the Command Line Interface page shows an older
``D - dynamic; X - disabled, I - inactive, A - active; C - connect, S - static ...``
form, 7.x prints lowercase codes); the ``Columns:`` line and exact column
widths of ``print``; ``;;; comment`` lines above a row; ``find``/``where`` operators
beyond ``=`` and implicit AND; the ``/ping`` and ``/tool traceroute`` table shapes;
that ``add`` prints nothing interactively.

Deliberate simplifications (``ponytail:``):
- item numbers are valid at any time (the device only honours them after a ``print``);
- ``export verbose`` prints the same text (config-gen renders no defaults to add);
- ``copy-from`` and standalone ``find`` / ``get`` / ``move`` are absent;
- an exact repeat of a stored ``add`` is a silent no-op (the 3.2 paste contract; the
  device would answer ``failure: already have such ...``);
- an interface the sim does not know by that exact name gets the config line only.
"""
from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Interface, IPv4Network, ip_address
from typing import TYPE_CHECKING

from engine.netstack.cli import rosext
from engine.netstack.cli.runcfg import RunningConfig
from engine.netstack.iface import SubInterface
from engine.netstack.protocols.bgp import default_router_id
from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.routing import Route, Router

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


class Ros(Exception):
    """A RouterOS error line."""


@dataclass(frozen=True)
class Menu:
    kind: str                           # list | single | view (legacy sim print) | iface
    props: frozenset[str] | None = None  # settable names (None = not validated)
    cols: tuple[str, ...] = ()          # default print columns
    need: tuple[str, ...] = ()
    sim_print: bool = False             # print comes from the legacy sim table


def _m(kind: str, props: str | None = None, cols: str = "", need: str = "", sim_print: bool = False) -> Menu:
    return Menu(kind, frozenset(props.split()) | {"disabled", "comment"} if props is not None else None,
                tuple(cols.split()), tuple(need.split()), sim_print)


_BGP_COMMON = (
    "name routing-table vrf templates as nexthop-choice multihop hold-time keepalive-time afi "
    "cisco-vpls-nlri-len-fmt use-bfd save-to output.remove-private-as output.as-override output.add-path "
    "output.affinity output.redistribute output.filter-select output.filter-chain output.network "
    "output.network-blackhole output.default-originate output.default-prepend "
    "output.no-client-to-client-reflection output.no-early-cut output.keep-sent-attributes input.add-path "
    "input.attr-error-handling input.affinity input.filter input.filter-nlri input.allow-as input.accept-nlri "
    "input.filter-communities input.filter-ext-communities input.filter-large-communities "
    "input.accept-communities input.accept-ext-communities input.accept-large-communities input.filter-unknown "
    "input.limit-process-routes-ipv4 input.limit-process-routes-ipv6"
)
_BRIDGE = (
    "name mtu arp arp-timeout protocol-mode fast-forward igmp-snooping multicast-router multicast-querier "
    "querier-uses-bridge-address startup-query-count last-member-query-count last-member-interval "
    "last-member-query-interval membership-interval querier-interval query-interval query-response-interval "
    "startup-query-interval igmp-version mld-version auto-mac admin-mac ageing-time priority max-message-age "
    "forward-delay transmit-hold-count region-name region-revision max-hops vlan-filtering ether-type pvid "
    "frame-types ingress-filtering dhcp-snooping dhcp-snooping-vlan-ids dhcp-agent-circuit-id "
    "dhcp-agent-remote-id arp-inspection dhcpv6-snooping dhcpv6-agent-circuit-id dhcpv6-agent-remote-id "
    "ip-source-guard ra-guard port-cost-mode mvrp forward-reserved-addresses max-learned-entries "
    "mlag-peer-port mlag-priority mlag-heartbeat mlag-init-delay mlag-lacp-fallback"
)

# menu path -> Menu. Property tables: manual.mikrotik.com/docs/cli-reference (see docstring).
MENUS: dict[tuple[str, ...], Menu] = {
    ("system", "identity"): _m("single", "name"),
    ("ip", "address"): _m("list", "address network netmask broadcast interface",
                          "address network interface", "address interface"),
    ("ip", "route"): _m("list", "dst-address routing-table pref-src gateway blackhole check-gateway distance "
                        "scope target-scope vrf-interface suppress-hw-offload", "dst-address gateway distance"),
    ("ip", "vrf"): _m("list", "name interfaces", "name interfaces", "name interfaces"),
    ("ip", "firewall", "address-list"): _m("list", None, "list address"),
    ("ip", "firewall", "nat"): _m(
        "list", "chain action src-address dst-address src-address-list dst-address-list in-interface out-interface "
        "in-interface-list out-interface-list protocol src-port dst-port to-addresses to-ports log log-prefix "
        "connection-state place-before", "chain action out-interface src-address"),
    ("ip", "pool"): _m("list", "name ranges next-pool", "name ranges"),
    ("ip", "pool", "used"): _m("view"),
    ("ip", "dhcp-relay"): _m("list", "name interface dhcp-server local-address delay-threshold add-relay-info disabled",
                             "name interface dhcp-server"),
    ("ip", "dhcp-server"): _m("list", "name interface address-pool lease-time authoritative add-arp use-radius relay",
                              "name interface address-pool lease-time"),
    ("ip", "dhcp-server", "network"): _m("list", "address gateway dns-server netmask domain", "address gateway dns-server"),
    ("ip", "arp"): _m("view"),
    ("interface",): _m("iface", "disabled comment mtu arp", "name type actual-mtu mac-address"),
    ("interface", "ethernet"): _m("iface", "disabled comment mtu arp", "name type actual-mtu mac-address"),
    ("interface", "bridge"): _m("list", _BRIDGE, "name"),
    ("interface", "bridge", "vlan"): _m("list", None, "bridge vlan-ids tagged untagged"),
    ("interface", "bridge", "port"): _m("list", None, "interface bridge pvid"),
    ("interface", "bridge", "host"): _m("view"),
    ("interface", "vlan"): _m("list", None, "name vlan-id interface"),
    ("interface", "vxlan"): _m("list", None, "name vni interface", sim_print=True),
    ("interface", "vrrp"): _m("list", None, "name interface vrid priority", sim_print=True),
    ("routing", "ospf", "instance"): _m("list", "name version vrf router-id out-filter-select out-filter-chain "
                                        "originate-default in-filter-chain routing-table mpls-te-address "
                                        "mpls-te-area domain-id domain-tag use-dn redistribute",
                                        "name version router-id"),
    ("routing", "ospf", "area"): _m("list", "name instance area-id type no-summaries default-cost "
                                    "nssa-translator", "name area-id instance", "instance"),
    ("routing", "ospf", "interface-template"): _m("list", "area interfaces instance-id networks prefix-list type "
                                                  "retransmit-interval transmit-delay hello-interval dead-interval "
                                                  "priority cost passive auth auth-key auth-id use-bfd",
                                                  "area interfaces networks"),
    ("routing", "ospf", "neighbor"): _m("view"),
    ("routing", "bgp", "instance"): _m("list", "name routing-table vrf router-id as cluster-id "
                                       "ignore-as-path-len multipath always-compare-med", "name as router-id"),
    ("routing", "bgp", "connection"): _m(
        "list", _BGP_COMMON + " instance remote.address remote.port remote.as remote.ttl remote.allowed-as "
        "local.address local.port local.ttl local.role tcp-md5-key connect listen router-id",
        "name remote.address remote.as local.role"),
    ("routing", "bgp", "template"): _m("list", _BGP_COMMON + " router-id", "name as"),
    ("routing", "bgp", "session"): _m("view"),
    ("routing", "bgp", "vpn"): _m("list", "name instance route-distinguisher vrf label-allocation-policy "
                                  "import.route-targets export.route-targets import.filter-chain "
                                  "export.filter-select export.filter-chain export.redistribute",
                                  "name vrf route-distinguisher"),
    ("ipv6", "address"): _m("view"),
    ("ipv6", "route"): _m("view"),
    ("ipv6", "neighbor"): _m("view"),
    ("system", "resource"): _m("view"),
    ("queue",): _m("view"),
    ("queue", "simple"): _m("view"),
}
MENUS.update(rosext._menus())   # RC24 N-17 item 10: firewall filter, DNS, DHCP client/leases, routing views
_ROOT_CMDS = ("ping", "export")
_VERBS = {
    "list": ("add", "set", "remove", "enable", "disable", "comment", "print", "export"),
    "single": ("set", "print", "export"),
    "iface": ("set", "enable", "disable", "comment", "print", "export"),
    "view": ("print", "export"),
}
_ALL_VERBS = frozenset(v for vs in _VERBS.values() for v in vs) | {"traceroute"}
_NODES = {p[:n] for p in MENUS for n in range(1, len(p) + 1)} | {("tool",)}
_ORDER = tuple(" ".join(p) for p in (  # where a new menu lands: config-gen's template order
    ("system", "identity"), ("interface", "bridge"), ("interface", "bridge", "vlan"), ("interface", "vlan"),
    ("ip", "address"), ("ip", "pool"), ("ip", "dhcp-server"), ("ip", "dhcp-server", "network"), ("ip", "dhcp-relay"),
    ("ip", "vrf"), ("interface", "vxlan"), ("interface", "bridge", "port"),
    ("routing", "ospf", "instance"), ("routing", "ospf", "area"), ("routing", "ospf", "interface-template"),
    ("ip", "firewall", "address-list"), ("routing", "bgp", "instance"), ("routing", "bgp", "template"),
    ("routing", "bgp", "connection"), ("routing", "bgp", "vpn"), ("ip", "firewall", "nat"), ("ip", "route"), ("interface", "vrrp"),
    ("interface", "ethernet")))
_YES = ("yes", "true")
_ROUTE_CODE = {"connected": "c", "static": "s", "ospf": "o", "isis": "i", "ebgp": "b", "ibgp": "b",
               "rip": "r", "vpnv4": "y"}


# =============================== lexing =========================================
def tokenize(text: str) -> list[tuple[str, int]]:
    """Whitespace split that keeps ``"quoted values"`` and ``[ nested expressions ]`` whole."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text[i].isspace():
            i += 1
            continue
        j, depth, quoted = i, 0, False
        while j < n and (quoted or depth or not text[j].isspace()):
            c = text[j]
            if c == "\\":
                j += 1
            elif c == '"':
                quoted = not quoted
            elif not quoted:
                depth += (c == "[") - (c == "]" and depth > 0)
            j += 1
        out.append((text[i:j], i))
        i = j
    return out


def unq(v: str) -> str:
    return v[1:-1].replace('\\"', '"').replace("\\\\", "\\") if len(v) >= 2 and v[0] == v[-1] == '"' else v


def _fmt(k: str, v: str) -> str:
    quote = k == "comment" or not v or re.search(r"[^\w.\-:/,@*+%]", v)
    return f'{k}="{v}"' if quote else f"{k}={v}"


_KV = re.compile(r"([A-Za-z][\w.\-]*)=(.*)", re.DOTALL)


def _parse_line(ln: str) -> tuple[tuple[str, ...], str, list[tuple[str, str]], list[str]] | None:
    """``/ip address add a=b`` -> (path, verb, [(key, raw value)], bare words)."""
    toks = [t for t, _ in tokenize(ln.strip())]
    if not toks or not toks[0].startswith("/"):
        return None
    path: list[str] = []
    for n, t in enumerate(toks):
        if t in _ALL_VERBS and n:
            kvs, bare = [], []
            for a in toks[n + 1:]:
                m = _KV.fullmatch(a)
                (kvs.append((m[1], m[2])) if m else bare.append(a))
            return tuple(path), t, kvs, bare
        path += [w for w in t.split("/") if w]
    return None


def _line_menu(ln: str) -> str:
    p = _parse_line(ln)
    return " ".join(p[0]) if p else ""


# =============================== rows ===========================================
_ROUTE_FLAGS = {"static": "s", "connect": "c", "ospf": "o", "bgp": "b", "rip": "r", "is-is": "i", "bgp-mpls-vpn": "y"}


@dataclass
class Row:
    stored: dict[str, str]                       # what the config line holds (unquoted)
    props: dict[str, str] = field(default_factory=dict)   # stored + computed, for print/where
    flags: str = ""
    line: int | None = None                      # index in rc.lines; None = lives only in the sim
    dynamic: bool = False

    def __post_init__(self) -> None:
        self.props = {**self.stored, **self.props}

    @property
    def off(self) -> bool:
        return self.stored.get("disabled") in _YES

    def get(self, k: str) -> str | None:
        if k in self.props:
            return self.props[k]
        return {"disabled": "yes" if "X" in self.flags else "no", "dynamic": "yes" if self.dynamic else "no",
                "invalid": "yes" if "I" in self.flags else "no", "inactive": "yes" if "I" in self.flags else "no",
                "active": "yes" if "A" in self.flags else "no", "running": "yes" if "R" in self.flags else "no",
                **{w: "yes" if c in self.flags else "no" for w, c in _ROUTE_FLAGS.items()},  # `print where bgp` (N-72)
                }.get(k)


def _cfg_rows(rc: RunningConfig, path: tuple[str, ...], m: Menu) -> list[Row]:
    want = "set" if m.kind == "single" else "add"
    rows = []
    for i, ln in enumerate(rc.lines):
        p = _parse_line(ln)
        template_set = path == ("routing", "bgp", "template") and p and p[1] == "set" and len(p[3]) == 1
        if p and p[0] == path and (p[1] == want or template_set):
            st = {k: unq(v) for k, v in p[2]}
            if template_set:
                st = {"name": unq(p[3][0]), **st}
            rows.append(Row(st, flags="X" if st.get("disabled") in _YES else "", line=i))
    return rows


def bridge_plan(rc: RunningConfig) -> dict:
    """``{"bridges": {name: vlan_filtering}, "ports": {iface: (bridge, pvid)}, "tagged": {iface: {vid}},
    "untagged": {iface: {vid}}}`` from the enabled ``/interface bridge`` rows (N-73)."""
    def rows(path):
        return [r.stored for r in _cfg_rows(rc, path, MENUS[path]) if not r.off]

    bridges = {r["name"]: r.get("vlan-filtering") in _YES for r in rows(("interface", "bridge")) if r.get("name")}
    ports = {r["interface"]: (r["bridge"], int(r.get("pvid", "1")) if r.get("pvid", "1").isdigit() else 1)
             for r in rows(("interface", "bridge", "port")) if r.get("interface") and r.get("bridge") in bridges}
    tagged: dict[str, set[int]] = {}
    untagged: dict[str, set[int]] = {}
    for r in rows(("interface", "bridge", "vlan")):
        vids = {int(v) for v in re.split(r"[,\s]+", r.get("vlan-ids", "")) if v.isdigit()}
        for key, out in (("tagged", tagged), ("untagged", untagged)):
            for name in filter(None, re.split(r"[,\s]+", r.get(key, ""))):
                out.setdefault(name, set()).update(vids)
    return {"bridges": bridges, "ports": ports, "tagged": tagged, "untagged": untagged}


def apply_bridge(dev, plan: dict) -> None:
    """Bridge ports switch; every other physical port routes; with vlan-filtering a port's pvid is its access VLAN and its
    tagged VLANs make it a trunk (N-73)."""
    dev.routed_ports = {n for n, i in dev.interfaces.items() if n not in plan["ports"] and not getattr(i, "virtual", False)}
    for name, (br, pvid) in plan["ports"].items():
        i = dev.interfaces.get(name)
        if i is None:
            continue
        if not plan["bridges"].get(br):  # no vlan-filtering: the bridge carries every frame as it is
            i.vlan_mode, i.access_vlan = "access", 1
        elif name in plan["tagged"]:
            i.vlan_mode, i.native_vlan = "trunk", pvid
            i.trunk_vlans = set(plan["tagged"][name]) | ({pvid} if pvid in plan["untagged"].get(name, {pvid}) else set())
        else:
            i.vlan_mode, i.access_vlan = "access", pvid


def _iface(s: CliSession, name: str | None):
    return s.device.interfaces.get(name or "")


def _ip4(text: str | None) -> IPv4Interface | None:
    try:
        return IPv4Interface(text or "")
    except ValueError:
        return None


def _addr_rows(s: CliSession, cfg: list[Row]) -> list[Row]:
    seen = set()
    for r in cfg:
        ip = _ip4(r.stored.get("address"))
        if ip:
            r.props["network"] = str(ip.network.network_address)
            r.props.setdefault("actual-interface", r.stored.get("interface", ""))
            if not r.off and (ifc := _iface(s, r.stored.get("interface"))) and ip in ifc.ips:
                seen.add((ifc.name, ip))
    for ifc in s.device.interfaces.values():
        for ip in ifc.ips:
            if (ifc.name, ip) not in seen:
                st = {"address": str(ip), "interface": ifc.name}
                cfg.append(Row(st, {"network": str(ip.network.network_address), "actual-interface": ifc.name}))
    return cfg


def _route_rows(s: CliSession, cfg: list[Row]) -> list[Row]:
    dev = s.device
    if not isinstance(dev, Router):
        return cfg
    rows, left = [], list(cfg)
    for r in dev.route_table_rows():
        code = _ROUTE_CODE.get(r["source"], "?")
        gw = r["next_hop"] or r["iface"] or ""
        dist = str(r["ad"])
        hit = None
        if r["source"] == "static":
            hit = next((c for c in left if _norm_net(c.stored.get("dst-address", "0.0.0.0/0")) == r["prefix"]
                        and c.stored.get("gateway") in (r["next_hop"], r["iface"])), None)
        if hit:
            left.remove(hit)
            hit.flags, hit.props = ("A" if r["active"] else "") + "s", {**hit.props, "gateway": hit.stored.get("gateway", gw), "distance": dist}
            rows.append(hit)
        else:
            static = r["source"] == "static"
            st = {"dst-address": r["prefix"], "gateway": gw}
            rows.append(Row(st, {"distance": dist}, ("" if static else "D") + ("A" if r["active"] else "") + code, None, not static))
    for c in left:
        c.flags = ("X" if c.off else "") + "s"
        c.props.setdefault("dst-address", "0.0.0.0/0")
        c.props.setdefault("distance", "1")
    return rows + left


def _norm_net(text: str) -> str | None:
    try:
        return str(IPv4Network(text, strict=False))
    except ValueError:
        return None


def _if_rows(s: CliSession, cfg: list[Row]) -> list[Row]:
    rows = []
    bridges = {r.stored.get("name") for r in _cfg_rows(s.runcfg, ("interface", "bridge"), MENUS[("interface", "bridge")])}
    for i in s.device.interfaces.values():
        mtu = str(i.cable.mtu if i.cable else 1500)
        rows.append(Row({"default-name": i.name},
                        {"name": i.name, "type": "bridge" if i.name in bridges else "vlan" if isinstance(i, SubInterface) else "ether", "actual-mtu": mtu, "mac-address": str(i.mac)},
                        ("X" if not i.enabled else "") + ("R" if i.is_up else "")))
    return rows


def _ident_rows(s: CliSession, cfg: list[Row]) -> list[Row]:
    return cfg or [Row({"name": s.device.name})]


def _ospf_instance_rows(s: CliSession, cfg: list[Row]) -> list[Row]:
    proc = next((p for p in getattr(s.device, "processes", []) if getattr(p, "proto", "") == "ospf"), None)
    effective_rid = proc.router_id if proc is not None else default_router_id(s.device)
    for row in cfg:
        # RouterOS defaults an OSPF instance to v2.  Show the effective
        # values even when they were omitted from the add command.
        row.props.setdefault("version", "2")
        row.props.setdefault("router-id", effective_rid)
    return cfg


def _bgp_template_rows(s: CliSession, cfg: list[Row]) -> list[Row]:
    """RouterOS 7 ships one undeletable template named ``default``."""
    default = next((r for r in cfg if r.stored.get("name") == "default"), Row({"name": "default"}))
    return [default, *(r for r in cfg if r is not default)]


_EXT = {("system", "identity"): _ident_rows, ("ip", "address"): _addr_rows, ("ip", "route"): _route_rows, ("interface",): _if_rows,
        ("interface", "ethernet"): _if_rows,
        ("routing", "ospf", "instance"): _ospf_instance_rows,
        ("routing", "bgp", "template"): _bgp_template_rows}


def rows_of(s: CliSession, path: tuple[str, ...]) -> list[Row]:
    m = MENUS[path]
    cfg = [] if m.kind == "iface" else _cfg_rows(s.runcfg, path, m)
    return _EXT[path](s, cfg) if path in _EXT else cfg


# =============================== where / find ===================================
_COND = re.compile(r"(!?)([\w.\-]+)(?:(>=|<=|!=|=|~|<|>)(.*))?", re.DOTALL)


def _cond(r: Row, tok: str) -> bool:
    m = _COND.fullmatch(tok)
    if not m:
        raise Ros("syntax error")
    neg, key, op, want = m[1], m[2], m[3], unq(m[4] or "")
    have = r.get(key)
    if op is None:
        return (have in _YES) != bool(neg)
    if have is None:
        have = ""
    if have in _YES + ("no", "false") and want in _YES + ("no", "false"):
        have, want = ("yes" if have in _YES else "no"), ("yes" if want in _YES else "no")
    if op == "~":
        try:
            return re.search(want, have) is not None
        except re.error:
            raise Ros("syntax error") from None
    if op in ("=", "!="):
        return (have == want) == (op == "=")
    try:
        a, b = float(have), float(want)
    except ValueError:
        a, b = have, want
    return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]


def where(r: Row, toks: list[str]) -> bool:
    """Space / ``and`` / ``&&`` = AND, ``or`` / ``||`` = OR."""
    groups: list[list[str]] = [[]]
    for t in toks:
        if t in ("or", "||"):
            groups.append([])
        elif t not in ("and", "&&"):
            groups[-1].append(t)
    return any(all(_cond(r, c) for c in g) for g in groups)


def _find(rows: list[Row], expr: str) -> list[Row]:
    inner = [t for t, _ in tokenize(expr[1:-1])]
    if not inner or inner[0] != "find":
        raise Ros("syntax error")
    conds = [t for t in inner[1:] if t != "where"]
    return [r for r in rows if where(r, conds)]


def select(rows: list[Row], tok: str) -> list[Row]:
    if tok.startswith("["):
        return _find(rows, tok)
    out = []
    for part in unq(tok).split(","):
        if part.isdigit() and int(part) < len(rows):
            out.append(rows[int(part)])
        elif part.startswith("*") and re.fullmatch(r"\*[0-9A-Fa-f]+", part) and 0 < int(part[1:], 16) <= len(rows):
            out.append(rows[int(part[1:], 16) - 1])
        elif r := next((r for r in rows if part and r.props.get("name") == part), None):
            out.append(r)
        else:
            raise Ros("no such item")
    return out


# =============================== print ==========================================
_LEGEND = {
    ("ip", "route"): "Flags: D - dynamic, X - disabled, I - inactive, A - active, c - connect, s - static, "
                     "o - ospf, b - bgp, i - is-is, r - rip, y - bgp-mpls-vpn",
    ("interface",): "Flags: R - running, X - disabled",
    ("interface", "ethernet"): "Flags: R - running, X - disabled",
}


def _cell(r: Row, col: str) -> str:
    return r.props.get(col, "")


def render(path: tuple[str, ...], m: Menu, rows: list[Row], args: list[str]) -> str:
    if m.kind == "single":
        return "".join(f"{k}: {v}\n" for k, v in (rows[0].props if rows else {}).items())
    words = []
    where_toks: list[str] = []
    it = iter(args)
    for a in it:
        if a == "where" or (len(a) >= 2 and "where".startswith(a)):
            where_toks = list(it)
            break
        words.append(a)
    names = ("detail", "brief", "count-only", "without-paging", "as-value")
    opts = set()
    for w in words:
        hit = [n for n in names if n.startswith(w)]
        if len(hit) != 1 or "=" in w:
            raise Ros("expected end of command")
        opts.add(hit[0])
    if where_toks:
        rows = [r for r in rows if where(r, where_toks)]
    if "count-only" in opts:
        return f"{len(rows)}\n"
    if not rows:
        return ""
    legend = _LEGEND.get(path, "Flags: X - disabled, I - invalid, D - dynamic")
    width = len(str(len(rows) - 1))
    fw = max(1, *(len(r.flags) for r in rows))
    if "detail" in opts:
        out = [legend]
        for n, r in enumerate(rows):
            if c := r.stored.get("comment"):
                out.append(f";;; {c}")
            pre = f" {n:<{width}} {r.flags:<{fw}} "
            body = " ".join(_fmt(k, v) for k, v in r.props.items() if k != "comment" and v != "")
            out.append(textwrap.fill(body, 79, initial_indent=pre, subsequent_indent=" " * len(pre),
                                     break_long_words=False, break_on_hyphens=False))
        return "\n".join(out) + "\n"
    cols = list(m.cols) or list(dict.fromkeys(k for r in rows for k in r.props if k not in ("comment", "disabled")))[:5]
    w = [max(len(c), *(len(_cell(r, c)) for r in rows)) for c in cols]
    out = [legend, "Columns: " + ", ".join(c.upper() for c in cols),
           f"{'#':<{width}} {'':<{fw}} " + " ".join(c.upper().ljust(n) for c, n in zip(cols, w)).rstrip()]
    for n, r in enumerate(rows):
        if c := r.stored.get("comment"):
            out.append(f";;; {c}")
        out.append((f"{n:<{width}} {r.flags:<{fw}} " + " ".join(_cell(r, c).ljust(x) for c, x in zip(cols, w))).rstrip())
    return "\n".join(out) + "\n"


# =============================== sim effects ====================================
def _route_args(p: dict[str, str]) -> tuple[IPv4Network, str] | None:
    net = _norm_net(p.get("dst-address", "0.0.0.0/0"))
    gw = p.get("gateway", "")
    if net is not None and not gw and p.get("blackhole") in _YES and p.get("routing-table", "main") == "main":
        return IPv4Network(net), ""   # blackhole: dropped silently
    if net is None or not gw or "@" in gw or p.get("routing-table", "main") != "main":
        return None     # VRF and unparsable routes stay config-only
    return IPv4Network(net), gw


def _static_match(r: Route, net: IPv4Network, gw: str) -> bool:
    return r.source == "static" and r.prefix == net and (r.blackhole if not gw else gw in (str(r.next_hop), r.iface_name))


def _apply(s: CliSession, path: tuple[str, ...], p: dict[str, str], on: bool) -> None:
    """Mirror one enabled item into the sim (``on``) or take it out of it."""
    dev = s.device
    if path == ("interface", "bridge") and p.get("name"):
        # a bridge is a virtual port: it owns addresses and OSPF can advertise it as a stub network
        if on and p["name"] not in dev.interfaces:
            s.net.add_iface(dev, p["name"]).virtual = True
        elif not on and (b := dev.interfaces.get(p["name"])) and b.attachment is None:
            del dev.interfaces[p["name"]]
            if isinstance(dev, Router):
                dev.sync_connected_routes()
    elif path == ("interface", "vlan") and isinstance(dev, Router) and p.get("name") and p.get("vlan-id", "1").isdigit():
        from engine.netstack.l3switch import L3Switch, SviInterface

        name, port, vid = p["name"], p.get("interface", ""), int(p.get("vlan-id", "1"))
        if on and isinstance(dev, L3Switch) and isinstance(dev.interfaces.get(port), SviInterface):
            dev.ensure_svi(s.net, vid, name).vlan_id = vid  # a VLAN of the bridge: the router's leg into it
        elif on:
            s.net.add_subif(dev, name, port, vid)
        elif isinstance(gone := dev.interfaces.get(name), (SubInterface, SviInterface)):
            del dev.interfaces[name]
            if isinstance(gone, SubInterface):
                gone.release()
        dev.sync_connected_routes()
    elif path == ("ip", "address"):
        if on and p.get("interface") == "lo" and "lo" not in dev.interfaces:
            s.net.add_iface(dev, "lo").virtual = True
        ifc, ip = _iface(s, p.get("interface")), _ip4(p.get("address"))
        if ifc is None or ip is None:
            return
        if on and ip not in ifc.ips:
            ifc.ips.append(ip)
        elif not on and ip in ifc.ips:
            ifc.ips.remove(ip)
        if isinstance(dev, Router):
            dev.sync_connected_routes()
    elif path == ("ip", "route") and isinstance(dev, Router) and (a := _route_args(p)):
        net, gw = a
        have = [r for r in dev.routes if _static_match(r, net, gw)]
        dist = p.get("distance", "")
        if on and not have and not gw:
            dev.routes.append(Route(prefix=net, next_hop=None, iface_name=None, source="static", blackhole=True))
        elif on and not have:
            try:
                dev.add_static_route(net, gw)
            except ValueError:   # gateway is an interface, not an address
                if _iface(s, gw):
                    dev.routes.append(Route(prefix=net, next_hop=None, iface_name=gw, source="static"))
        elif not on:
            dev.routes = [r for r in dev.routes if r not in have]
        for r in dev.routes:
            if on and _static_match(r, net, gw):
                r.distance = int(dist) if dist.isdigit() else None


def _area_num(text: str) -> int:
    return int(IPv4Address(text)) if "." in text else int(text)


def _sync_ospf(s: CliSession) -> None:
    """(Re)build the device's OSPF process from the ``/routing ospf`` rows: instance -> router-id, area -> area-id,
    interface-template -> the ports (by ``interfaces=`` or by ``networks=`` containing the port address) that join it."""
    from engine.netstack.cli import cfgsim

    dev = s.device
    if not isinstance(dev, Router):
        return
    on = lambda leaf: [r.stored for r in _cfg_rows(s.runcfg, ("routing", "ospf", leaf), MENUS[("routing", "ospf", leaf)]) if not r.off]
    inst, areas, templates = on("instance"), {"backbone": 0}, on("interface-template")
    for a in on("area"):
        if a.get("name") and a.get("area-id"):
            areas[a["name"]] = _area_num(a["area-id"])
    joined: dict[str, int] = {}
    cfg: dict = {"iface": {}, "passive": set(), "stub": {areas[a["name"]]: ("no-summaries" in a and a["no-summaries"] != "no", int(a.get("default-cost", "1")))
                                                    for a in on("area") if a.get("type") == "stub" and a.get("name") in areas}}
    secs = lambda text: float(sum(int(n) * {"h": 3600, "m": 60}.get(u, 1) for n, u in re.findall(r"(\d+)([hms]?)", text)))
    for t in templates:
        own = {k: secs(t[f]) for k, f in (("h", "hello-interval"), ("d", "dead-interval")) if t.get(f)}
        if t.get("cost", "").isdigit():
            own["cost"] = int(t["cost"])
        if t.get("auth") == "simple":
            own |= {"type": "text", "key": t.get("auth-key", "")}
        elif t.get("auth"):  # md5, sha1, sha256, ...: one keyed digest to the simulation, both ends need the same one
            own |= {"type": "md5", "md5": f"{t.get('auth-id', '0')}:{'' if t['auth'] == 'md5' else t['auth'] + ':'}{t.get('auth-key', '')}"}
        nets = [IPv4Network(n, strict=False) for n in t.get("networks", "").split(",") if _norm_net(n)]
        names = [n for n in t.get("interfaces", "").split(",") if n]
        for name, ifc in dev.interfaces.items():
            if name not in joined and (name in names or any(ip.ip in n for ip in ifc.ips for n in nets)):  # the first match counts
                joined[name], cfg["iface"][name] = areas.get(t.get("area", "backbone"), 0), own
                if "passive" in t and t["passive"] != "no":
                    cfg["passive"].add(name)
    rows = bool(inst or templates or on("area"))
    olds = [p for p in dev.processes if p.proto == "ospf" and (rows or getattr(p, "from_cli", False))]
    for old in olds:
        old.stop()
    if inst and joined:
        red = {src: {} for word in inst[0].get("redistribute", "").split(",") for src in cfgsim._REDIST.get(word, ())}
        proc = OspfProcess(dev, router_id=inst[0].get("router-id"), hello_interval=10.0, dead_interval=40.0, ifaces=list(joined),
                           areas=joined, redistribute=red)
        if inst[0].get("originate-default", "never") != "never":
            proc.default_info = (inst[0]["originate-default"] == "always", 1, 1)
        for old in olds:
            proc.replace(old)
        proc.from_cli = True
        proc.instance_name = inst[0].get("name")  # recorded for write-back/config-gen only
        proc.area_names = {n: name for name, n in areas.items() if name != "backbone"}  # area number -> user's name, for config-gen
        cfgsim.apply_ospf_iface(s.net, proc, cfg)
        if s.net._started:
            proc.start(s.net)


def _sync_bgp(s: CliSession) -> None:
    """``/routing bgp connection`` rows (``as`` from the row, its template or the instance) -> the BGP speaker (N02)."""
    from engine.netstack.cli import cfgsim

    if not isinstance(s.device, Router):
        return
    on = lambda leaf: [r.stored for r in _cfg_rows(s.runcfg, ("routing", "bgp", leaf), MENUS[("routing", "bgp", leaf)]) if not r.off]
    inst, tmpl = on("instance"), {t.get("name"): t for t in on("template")}
    cfg: dict = {"asn": None, "router_id": None, "neighbors": {}, "networks": [], "connected": False, "opts": {},
                 "cluster_id": (inst[0].get("cluster-id") if inst else None) or None}
    for c in on("connection"):
        base = tmpl.get((c.get("templates") or "default").split(",")[0], {})
        asn = c.get("as") or base.get("as") or (inst[0].get("as") if inst else None)
        try:
            ip = IPv4Address(c["remote.address"].split("/")[0])
            cfg["neighbors"][ip] = int(c["remote.as"])
            cfg["asn"] = cfg["asn"] or int(asn)
        except (KeyError, TypeError, ValueError):
            continue
        # local.role=ibgp-rr: this side reflects to the peer (a client); nexthop-choice=force-self sets next-hop-self
        cfg["opts"][ip] = {f for f, on_ in (("rr_client", c.get("local.role") == "ibgp-rr"),
                                            ("next_hop_self_all", (c.get("nexthop-choice") or base.get("nexthop-choice")) == "force-self")) if on_}
        cfg["router_id"] = cfg["router_id"] or c.get("router-id") or base.get("router-id")
        red = (c.get("output.redistribute") or base.get("output.redistribute") or "").split(",")
        cfg["connected"] |= "connected" in red
        # RouterOS 7: the name of an address list whose prefixes are announced; a literal prefix is read as well
        lists = [r.stored for r in _cfg_rows(s.runcfg, ("ip", "firewall", "address-list"), MENUS[("ip", "firewall", "address-list")]) if not r.off]
        for x in (c.get("output.network") or base.get("output.network") or "").split(","):
            cfg["networks"] += [n for n in map(_norm_net, [r.get("address") or "" for r in lists if r.get("list") == x] or [x]) if n]
    cfg["networks"] = [IPv4Network(n) for n in cfg["networks"]]
    cfg["router_id"] = cfg["router_id"] or (inst[0].get("router-id") if inst else None)
    cfgsim.apply_bgp(s, cfg if cfg["asn"] else None)


def _sync_nat_dhcp(s: CliSession) -> None:
    """`/ip firewall nat` masquerade/srcnat rows -> the router's PAT (every other addressed port is inside);
    `/ip dhcp-server` + `network` + `/ip pool` rows -> DHCP pools served on the bound port.
    shortcut: one outside port (the engine's NAT44 is per outside port), upgrade with per-rule NAT."""
    from engine.netstack.routing import DhcpPool

    dev = s.device
    if not isinstance(dev, Router):
        return
    rows = lambda *path: [r.stored for r in _cfg_rows(s.runcfg, path, MENUS[path]) if not r.off]
    rule = next((n for n in rows("ip", "firewall", "nat")
                 if n.get("chain") == "srcnat" and n.get("action") in ("masquerade", "src-nat") and n.get("out-interface") in dev.interfaces), None)
    if rule:
        out = rule["out-interface"]
        dev.enable_nat([n for n, i in dev.interfaces.items() if n != out and i.ips], out)
        src = _ip4_net(rule.get("src-address"))
        dev.nat_sources = [src] if src else None
    else:
        dev.disable_nat()
    pools = {p.get("name"): p.get("ranges", "") for p in rows("ip", "pool")}
    nets = rows("ip", "dhcp-server", "network")
    dev.dhcp_pools = [p for p in dev.dhcp_pools if not getattr(p, "from_cli", False)]
    dev.dhcp_helpers = {}
    for r in rows("ip", "dhcp-relay"):  # RC23 N-27: a relay forwards the port's client broadcasts to dhcp-server
        if r.get("interface") in dev.interfaces and (srv := _ip4(r.get("dhcp-server"))):
            dev.dhcp_helpers.setdefault(r["interface"], []).append(srv.ip)
    for srv in rows("ip", "dhcp-server"):
        ifc = dev.interfaces.get(srv.get("interface", ""))
        if ifc is None or not ifc.ips:
            continue
        net = ifc.ips[0].network
        relay = _ip4(srv.get("relay"))
        if relay is not None and int(relay.ip) not in (0, 0xFFFFFFFF):  # serves the clients behind that relay (giaddr)
            net = next((n for n in map(_ip4_net, (x.get("address") for x in nets)) if n and relay.ip in n), relay.network)
        nrow = next((n for n in nets if _ip4_net(n.get("address")) == net), {})
        gw, dns = _ip4(nrow.get("gateway")), _ip4((nrow.get("dns-server") or "").split(",")[0])
        pool = DhcpPool(network=net, gateway=gw.ip if gw else (ifc.ips[0].ip if ifc.ips[0].ip in net else net.network_address + 1),
                        dns=dns.ip if dns else None)
        lo, _, hi = pools.get(srv.get("address-pool"), "").split(",")[0].partition("-")
        base = int(net.network_address)
        if _ip4(lo) and _ip4(hi):
            pool.range_start, pool.range_end = int(_ip4(lo).ip) - base, int(_ip4(hi).ip) - base
        pool.from_cli = True
        dev.add_dhcp_pool(pool)


def _ip4_net(text: str | None):
    try:
        return IPv4Network(text or "", strict=False)
    except ValueError:
        return None


def _sync_vrrp(s: CliSession) -> None:
    """``/interface vrrp`` rows + the ``/ip address`` on each VRRP interface (the VIP) -> VRRP groups (RC23 N-26)."""
    from engine.netstack.cli import cfgsim

    if not isinstance(s.device, Router):
        return
    on = lambda path: [r.stored for r in _cfg_rows(s.runcfg, path, MENUS[path]) if not r.off]
    addrs = on(("ip", "address"))
    want = {}
    for n, r in enumerate(on(("interface", "vrrp")), 1):
        name = r.get("name") or f"vrrp{n}"
        vip = next((_ip4(a.get("address")) for a in addrs if a.get("interface") == name), None)
        try:
            if vip is not None and r.get("interface"):
                want[(r["interface"], int(r.get("vrid", 1)), "vrrp")] = {
                    "vip": str(vip.ip), "priority": int(r.get("priority", 100)),
                    "preempt": r.get("preemption-mode", "yes") in _YES, "version": 1}
        except ValueError:
            continue
    cfgsim.apply_fhrp(s, want)


_FW_KEYS = {"chain", "action", "protocol", "src-address", "dst-address", "src-port", "dst-port", "in-interface",
            "out-interface", "icmp-options", "comment", "disabled", "log", "log-prefix", "place-before"}


def _fw_rule(r: dict, dev) -> tuple[str | None, str | None, list] | None:
    """One ``/ip firewall filter`` row -> (in-iface, out-iface, [AclRule]); None when the sim cannot apply it."""
    from engine.netstack.cli.acl6 import _PORTS
    from engine.netstack.routing import AclRule

    if set(r) - _FW_KEYS or r.get("chain") not in ("input", "forward") or r.get("action") not in ("accept", "drop", "reject"):
        return None
    if r.get("chain") == "input" and r.get("out-interface"):
        return None
    if r.get("in-interface") and r.get("out-interface"):
        return None  # shortcut: one ACL per port, so an in+out pair cannot be expressed; upgrade with a chain-aware filter
    try:
        port = lambda v: int(v) if v.isdigit() else _PORTS[v]
        proto = r.get("protocol")
        rule = AclRule({"accept": "permit", "drop": "discard"}.get(r["action"], "deny"),  # drop is silent, reject answers unreachable {"icmp": "icmp", "tcp": "tcp", "udp": "udp"}.get(proto, proto),
                       src=IPv4Network(r["src-address"], strict=False) if r.get("src-address") else None,
                       dst=IPv4Network(r["dst-address"], strict=False) if r.get("dst-address") else None,
                       src_port=port(r["src-port"]) if r.get("src-port") else None,
                       dst_port=port(r["dst-port"]) if r.get("dst-port") else None)
        if r.get("icmp-options"):
            rule.icmp_type = int(r["icmp-options"].split(":")[0])
    except (KeyError, ValueError):
        return None
    if (rule.src_port or rule.dst_port) and proto not in ("tcp", "udp"):
        return None
    if r["chain"] == "input":  # only traffic addressed to this router (its addresses, broadcast, multicast)
        mine = [IPv4Network(f"{ip.ip}/32") for i in dev.interfaces.values() for ip in i.ips]
        mine += [IPv4Network("224.0.0.0/4"), IPv4Network("255.255.255.255/32")]
        dsts = [d for d in mine if rule.dst is None or d.overlaps(rule.dst)]
        from dataclasses import replace

        rules = [replace(rule, dst=d) for d in dsts]
    else:
        rules = [rule]
    for x in rules:
        if x.src is None and x.dst is None:
            x.src = IPv4Network("0.0.0.0/0")  # IPv4-scoped: an IPv4 filter never touches IPv6
    return r.get("in-interface"), r.get("out-interface"), rules


def _sync_filter(s: CliSession) -> str:
    """``/ip firewall filter`` (chains input/forward; accept/drop/reject) enforced on the router's IPv4 ACL path, like an
    IOS ``ip access-group`` (RC23 N-17 item 10). Per ingress port: the input rules (scoped to this router's addresses),
    then accept-to-router, then the forward rules, then accept: each chain keeps its own order and the default accept.
    Rules with ``out-interface`` go to that port's egress list. Rows the sim cannot apply never match, and are named."""
    from engine.netstack.routing import AclRule

    dev = s.device
    if not isinstance(dev, Router):
        return ""
    rows = [r.stored for r in _cfg_rows(s.runcfg, ("ip", "firewall", "filter"), MENUS[("ip", "firewall", "filter")]) if not r.off]
    for d, ifname in getattr(dev, "ros_fw_bound", set()):
        (dev.acl_in if d == "in" else dev.acl_out).pop(ifname, None)
    dev.ros_fw_bound = set()
    parsed = [(r, _fw_rule(r, dev)) for r in rows]
    bad = [r for r, x in parsed if x is None]
    good = [(r, x) for r, x in parsed if x is not None]
    if good:
        mine = [IPv4Network(f"{ip.ip}/32") for i in dev.interfaces.values() for ip in i.ips]
        to_me = [AclRule("permit", None, dst=d) for d in [*mine, IPv4Network("224.0.0.0/4"), IPv4Network("255.255.255.255/32")]]
        for name, iface in dev.interfaces.items():
            if iface.virtual and not iface.ips:
                continue
            inp = [y for r, (i, o, rs) in good if r["chain"] == "input" and i in (None, name) for y in rs]
            fwd = [y for r, (i, o, rs) in good if r["chain"] == "forward" and o is None and i in (None, name) for y in rs]
            out = [y for r, (i, o, rs) in good if o == name for y in rs]
            if inp or fwd:
                dev.acl_in[name] = [*inp, *to_me, *fwd, AclRule("permit")]
                dev.ros_fw_bound.add(("in", name))
                dev.acl6_in.setdefault(name, [])
            if out:
                dev.acl_out[name] = [*out, AclRule("permit")]
                dev.ros_fw_bound.add(("out", name))
                dev.acl6_out.setdefault(name, [])
    new = {" ".join(f"{k}={v}" for k, v in r.items()) for r in bad}
    warn, s.ros_fw_warned = new - getattr(s, "ros_fw_warned", set()), new
    return "".join(f"NetGeo: filter rule not simulated (never matches) - {w}\n" for w in sorted(warn))


def _resync(s: CliSession, path: tuple[str, ...], old: dict | None, new: dict | None) -> str | None:
    if path == ("interface", "vrrp"):
        return _sync_vrrp(s)
    if path == ("ip", "firewall", "filter"):
        return _sync_filter(s)
    if path[:2] in (("ip", "firewall"), ("ip", "pool"), ("ip", "dhcp-server"), ("ip", "dhcp-relay")) and path != ("ip", "firewall", "address-list"):
        return _sync_nat_dhcp(s)
    if path[:2] == ("routing", "ospf"):
        return _sync_ospf(s)
    if path[:2] == ("routing", "bgp") or path == ("ip", "firewall", "address-list"):
        return _sync_bgp(s)
    if old is not None and old.get("disabled") not in _YES:
        _apply(s, path, old, False)
    if new is not None and new.get("disabled") not in _YES:
        _apply(s, path, new, True)
    if path == ("ip", "address"):
        _sync_ospf(s)  # a template given by `networks=` follows the port addresses
        _sync_filter(s)  # input-chain rules are scoped to this router's addresses
        _sync_bgp(s)   # output.redistribute=connected follows them too
        _sync_vrrp(s)  # an address on a VRRP interface is its virtual IP


# =============================== item commands ==================================
def _keys(m: Menu, toks: list[tuple[str, int]]) -> list[tuple[str, str]]:
    """``k=v`` tokens with prefix-completed keys; unknown ones are the vendor's
    ``expected end of command`` at their column."""
    out = []
    for t, col in toks:
        kv = _KV.fullmatch(t) or (re.fullmatch(r"(passive|blackhole)()", t) if m.props and t in m.props else None)
        if not kv:
            raise Ros(f"expected end of command (line 1 column {col + 1})")
        k, kv = kv[1], (kv if kv[2] else [None, None, "yes"])
        if m.props is not None and k not in m.props:
            hit = [p for p in m.props if p.startswith(k)]
            if len(hit) != 1:
                raise Ros(f"expected end of command (line 1 column {col + 1})")
            k = hit[0]
        out.append((k, kv[2]))
    return out


def _virtual_names(s: CliSession) -> set[str]:
    """Names of bridges / VLAN interfaces the running config declares (they are not sim ports)."""
    out = set()
    for path in (("interface", "bridge"), ("interface", "vlan")):
        out |= {r.stored["name"] for r in _cfg_rows(s.runcfg, path, MENUS[path]) if r.stored.get("name")}
    vr = ("interface", "vrrp")
    return out | {r.stored.get("name") or f"vrrp{n}" for n, r in enumerate(_cfg_rows(s.runcfg, vr, MENUS[vr]), 1)}


def _check(s: CliSession, path: tuple[str, ...], p: dict[str, str]) -> None:
    if path == ("ip", "address") and "address" in p and _ip4(p["address"]) is None:
        raise Ros("invalid value for argument address")
    # a bare device (no ports) takes a pasted render as-is; one with ports rejects a name it does not have
    if path == ("ip", "address") and "interface" in p:
        virt = _virtual_names(s)
        if {*s.device.interfaces} - virt and p["interface"] not in {*s.device.interfaces, *virt, "lo"}:  # v7 ships `lo`
            raise Ros("input does not match any value of interface")
    if path == ("ip", "route") and "dst-address" in p and _norm_net(p["dst-address"]) is None:
        raise Ros("invalid value for argument dst-address")
    if p.get("disabled", "no") not in _YES + ("no", "false"):
        raise Ros("invalid value for argument disabled")


def _place(rc: RunningConfig, path: tuple[str, ...]) -> int:
    key = " ".join(path)
    same = [i for i, ln in enumerate(rc.lines) if _line_menu(ln) == key]
    if same:
        return same[-1] + 1
    rank = _ORDER.index(key) if key in _ORDER else len(_ORDER)
    for i, ln in enumerate(rc.lines):
        k = _line_menu(ln)
        if k in _ORDER and _ORDER.index(k) > rank:
            return i
    return len(rc.lines)


def _insert(rc: RunningConfig, rows: list[Row], path: tuple[str, ...], text: str) -> int:
    pos = _place(rc, path)
    rc.lines.insert(pos, text)
    for r in rows:
        if r.line is not None and r.line >= pos:
            r.line += 1
    return pos


def _edit(rc: RunningConfig, idx: int, changes: dict[str, str | None]) -> None:
    path, verb, kvs, bare = _parse_line(rc.lines[idx])   # type: ignore[misc]
    left = dict(changes)
    out = []
    for k, raw in kvs:
        if k not in left:
            out.append(f"{k}={raw}")
        elif (v := left.pop(k)) is not None:
            out.append(_fmt(k, v))
    out += [_fmt(k, v) for k, v in left.items() if v is not None]
    rc.lines[idx] = " ".join([f"/{' '.join(path)} {verb}", *bare, *out])


def _add(s: CliSession, path: tuple[str, ...], m: Menu, args: list[tuple[str, int]]) -> str:
    rc = s.runcfg
    kvs = _keys(m, args)
    new = {k: unq(v) for k, v in kvs}
    _check(s, path, new)
    before = new.pop("place-before", None)
    kvs = [(k, v) for k, v in kvs if k != "place-before"]
    if any(r.stored == new for r in _cfg_rows(rc, path, m)):
        return ""
    if miss := [k for k in m.need if k not in new]:
        raise Ros(f"missing value(s) of argument(s) {', '.join(miss)}")
    rows = rows_of(s, path)
    if path == ("ip", "address") and any(
            r.line is not None and _ip4(r.stored.get("address")) == _ip4(new["address"])
            and r.stored.get("interface") == new["interface"] for r in rows):
        raise Ros("failure: already have such address")
    if "name" in new and path[0] != "ip" and any(r.stored.get("name") == new["name"] for r in rows):
        raise Ros("failure: already have such name")
    line = f"/{' '.join(path)} add " + " ".join(f"{k}={v}" for k, v in kvs)
    if before is None:
        _insert(rc, rows, path, line)
    elif before.isdigit() and int(before) < len(rows) and (at := rows[int(before)].line) is not None:
        rc.lines.insert(at, line)
    else:
        raise Ros("no such item")
    return _resync(s, path, None, new) or ""


def _materialize(s: CliSession, path: tuple[str, ...], rows: list[Row], r: Row) -> None:
    """A row that exists only in the sim becomes a config line the first time it is edited."""
    if path == ("routing", "bgp", "template") and r.stored.get("name") == "default":
        vals = [_fmt(k, v) for k, v in r.stored.items() if k != "name"]
        line = f"/routing bgp template set default{' ' if vals else ''}{' '.join(vals)}"
    else:
        line = f"/{' '.join(path)} add " + " ".join(_fmt(k, v) for k, v in r.stored.items())
    r.line = _insert(s.runcfg, rows, path, line)


def _split_args(m: Menu, verb: str, args: list[tuple[str, int]]) -> tuple[str | None, list[tuple[str, int]]]:
    """(selector token, remaining args). ``numbers=`` is the keyword form of the selector."""
    if m.kind == "single":
        return None, args
    for n, (t, _) in enumerate(args):
        if t.startswith("numbers="):
            return t[8:], args[:n] + args[n + 1:]
        if _KV.fullmatch(t) is None:
            return t, args[:n] + args[n + 1:]
    return None, args


def _mutate(s: CliSession, path: tuple[str, ...], m: Menu, verb: str, args: list[tuple[str, int]]) -> str:
    rc = s.runcfg
    sel, rest = _split_args(m, verb, args)
    if verb == "comment":                               # `comment <numbers> <text>` or `comment=<text>`
        text = [t for t, _ in rest if not t.startswith("comment=")]
        rest = [(f"comment={t}", 0) for t in text[:1]] or rest
    if m.kind != "single" and sel is None:
        raise Ros("missing value(s) of argument(s) numbers")
    changes = {k: unq(v) for k, v in _keys(m, rest)}
    if verb in ("enable", "disable"):
        changes = {"disabled": "no" if verb == "enable" else "yes"}
    _check(s, path, changes)
    for k in [k for k, v in changes.items() if (k == "disabled" and v in ("no", "false")) or (k == "comment" and v == "")]:
        changes[k] = None  # type: ignore[assignment]
    if m.kind == "iface":
        return _iface_set(s, path, sel, changes)
    rows = rows_of(s, path)
    if m.kind == "single":
        if cfg := _cfg_rows(rc, path, m):
            _edit(rc, cfg[0].line, changes)  # type: ignore[arg-type]
        else:
            _insert(rc, rows, path, f"/{' '.join(path)} set " + " ".join(_fmt(k, v) for k, v in changes.items() if v))
        return ""
    for r in select(rows, sel):                         # type: ignore[arg-type]
        if r.dynamic:
            raise Ros("failure: cannot change dynamic item")
        old = dict(r.stored)
        if r.line is None:
            _materialize(s, path, rows, r)
        elif path == ("routing", "bgp", "template") and r.stored.get("name") == "default":
            parsed = _parse_line(rc.lines[r.line])
            if parsed and parsed[1] == "add":
                vals = [_fmt(k, v) for k, v in parsed[2] if k != "name"]
                rc.lines[r.line] = f"/routing bgp template set default{' ' if vals else ''}{' '.join(vals)}"
        _edit(rc, r.line, dict(changes))
        r.stored = {k: unq(v) for k, v in _parse_line(rc.lines[r.line])[2]}   # type: ignore[index]
        _resync(s, path, old, r.stored)
    return ""


def _remove(s: CliSession, path: tuple[str, ...], m: Menu, args: list[tuple[str, int]]) -> str:
    sel, rest = _split_args(m, "remove", args)
    if sel is None:
        raise Ros("missing value(s) of argument(s) numbers")
    if rest:
        raise Ros(f"expected end of command (line 1 column {rest[0][1] + 1})")
    rows = rows_of(s, path)
    hit = select(rows, sel)
    if any(r.dynamic for r in hit):
        raise Ros("failure: cannot remove dynamic item")
    for r in hit:
        _resync(s, path, r.stored, None)
    for i in sorted({r.line for r in hit if r.line is not None}, reverse=True):
        del s.runcfg.lines[i]
    if path[:2] in (("routing", "ospf"), ("routing", "bgp")) or path == ("ip", "firewall", "filter"):
        _resync(s, path, None, None)  # the rows are gone only now (R02: a removed bgp connection left its session)
    return ""


def _iface_set(s: CliSession, path: tuple[str, ...], sel: str | None, changes: dict) -> str:
    """`/interface set|enable|disable`: the sim flips ``enabled``; the config keeps the
    export form ``/interface ethernet set [ find default-name=X ] disabled=yes``."""
    rc = s.runcfg
    rows = rows_of(s, path)
    if sel is None:
        raise Ros("missing value(s) of argument(s) numbers")
    names = [r.stored["default-name"] for r in select(rows, sel)]
    if not names and sel.startswith("[") and (m := re.search(r"(?:default-)?name=(\S+?)\s*\]", sel)):
        names = [unq(m[1])]    # a pasted export line for an interface this sim does not have
    for name in names:
        if (ifc := _iface(s, name)) and "disabled" in changes:
            ifc.enabled = changes["disabled"] is None
        head = f"/interface ethernet set [ find default-name={name} ]"
        idx = next((i for i, ln in enumerate(rc.lines) if ln.startswith(head)), None)
        if idx is None:
            if any(v is not None for v in changes.values()):
                _insert(rc, [], ("interface", "ethernet"),
                        " ".join([head, *(_fmt(k, v) for k, v in changes.items() if v is not None)]))
        else:
            _edit(rc, idx, dict(changes))
            if rc.lines[idx].strip() == head:
                del rc.lines[idx]
    return ""


# =============================== exec & sim views ===============================
def _ms(ms: float) -> str:
    us = round(ms * 1000)
    return f"{us // 1000}ms{us % 1000}us" if us >= 1000 else f"{us}us"


_PING_KEYS = ("count", "size", "interval", "ttl", "src-address", "interface", "do-not-fragment")


def _ping(s: CliSession, args: list[tuple[str, int]]) -> str:
    if not args:
        raise Ros("missing value(s) of argument(s) address")
    target, count, source, size, df = args[0][0], 4, None, 28, False  # sends 4 (the device: until ^C); 56-byte packets
    for tok, col in args[1:]:
        if tok == "do-not-fragment":  # a flag, no value (N-48)
            df = True
            continue
        kv = _KV.fullmatch(tok)
        hit = [k for k in _PING_KEYS if kv and k.startswith(kv[1])]
        if len(hit) != 1:
            raise Ros(f"expected end of command (line 1 column {col + 1})")
        if hit[0] == "size":
            if not kv[2].isdigit() or not 14 <= int(kv[2]) <= 65535:
                raise Ros("invalid value for argument size")
            size = max(0, int(kv[2]) - 28)  # RouterOS size is the whole IP packet
        df = df or hit[0] == "do-not-fragment"
        if hit[0] == "count":
            if not kv[2].isdigit():
                raise Ros("invalid value for argument count")
            count = int(kv[2])
        elif hit[0] == "src-address":
            try:
                source = ip_address(kv[2])
            except ValueError:
                raise Ros("invalid value for argument src-address") from None
    try:
        dst = ip_address(target)
        rep = s.net.ping(s.device.name, dst, count=count, source=source, size=size, df=df)
    except ValueError as exc:
        return f"failure: {exc}\n"
    d = rep.as_dict()
    out = ["  SEQ HOST                                     SIZE TTL TIME       STATUS"]
    ttls = d.get("reply_ttls") or [64] * len(d["rtts_ms"])
    out += [
        f"{n:>5} {dst!s:<40} {size + 28:>4} {ttl:>3} {_ms(r)}"
        for n, (r, ttl) in enumerate(zip(d["rtts_ms"], ttls))
    ]
    out += [f"{n:>5} {dst!s:<40}                 timeout" for n in range(len(d["rtts_ms"]), d["sent"])]
    tail = f"    sent={d['sent']} received={d['received']} packet-loss={d['loss_pct']:.0f}%"
    if d["min_ms"] is not None:
        tail += f" min-rtt={_ms(d['min_ms'])} avg-rtt={_ms(d['avg_ms'])} max-rtt={_ms(d['max_ms'])}"
    return "\n".join([*out, tail]) + "\n"


def _traceroute(s: CliSession, args: list[tuple[str, int]]) -> str:
    if not args:
        raise Ros("missing value(s) of argument(s) address")
    try:
        tr = s.net.traceroute(s.device.name, ip_address(args[0][0]))
    except ValueError as exc:
        return f"failure: {exc}\n"
    out = [" # ADDRESS                          LOSS SENT    LAST     AVG    BEST   WORST STD-DEV STATUS"]
    for h in tr.as_dict()["hops"]:
        if h["address"]:
            ms = f"{h['rtt_ms']:.1f}ms"
            out.append(f"{h['hop']:>2} {h['address']:<32} {'0%':>4} {1:>4} {ms:>7} {h['rtt_ms']:>7.1f} {h['rtt_ms']:>7.1f} "
                       f"{h['rtt_ms']:>7.1f} {0:>7}")
        else:
            out.append(f"{h['hop']:>2} {'':<32} {'100%':>4} {1:>4} {'timeout':>7}")
    return "\n".join(out) + "\n"


def _export(rc: RunningConfig, path: tuple[str, ...]) -> str:
    if not path:
        return rc.text()    # ponytail: `verbose` prints the same text, config-gen holds no defaults to add
    key = " ".join(path)
    head = []
    for ln in rc.lines:
        if not ln.startswith("#"):
            break
        head.append(ln)
    body = [ln for ln in rc.lines if (k := _line_menu(ln)) == key or k.startswith(key + " ")]
    return "\n".join([*head, *body]) + "\n"


def _pick(word: str, options: list[str]) -> list[str]:
    return [word] if word in options else [o for o in options if o.startswith(word)]


def _children(path: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """(sub-menu names, command names) at ``path``."""
    menus = sorted({p[len(path)] for p in _NODES if len(p) > len(path) and p[: len(path)] == path})
    m = MENUS.get(path)
    cmds = list(_VERBS[m.kind]) if m else ["traceroute", "ping"] if path == ("tool",) else list(_ROOT_CMDS) if not path else ["export"]
    return menus, cmds


def identity(s: CliSession) -> str:
    rc = s.runcfg
    for ln in rc.lines if rc else ():
        p = _parse_line(ln)
        if p and p[0] == ("system", "identity") and p[1] == "set":
            return next((unq(v) for k, v in p[2] if k == "name"), s.device.name)
    return s.device.name


def run(s: CliSession, line: str) -> str:
    if s.runcfg is None:
        s.runcfg = RunningConfig("", (), "#")
    try:
        return _run(s, line)
    except Ros as exc:
        return f"{exc}\n"


def _run(s: CliSession, line: str) -> str:
    rc = s.runcfg
    low = " ".join(line.lower().split())
    if low in ("?", "help"):
        return s._mikrotik(line)
    if rc.is_comment(low):
        return ""
    toks = tokenize(line)
    if low == "/":
        s.menu = ""
        return ""
    if low == "..":
        s.menu = s.menu.rsplit(" ", 1)[0] if " " in s.menu else ""
        return ""
    absolute = toks[0][0].startswith("/")
    path = () if absolute or not s.menu else tuple(s.menu.lstrip("/").split())
    verb, args = None, []
    for n, (tok, off) in enumerate(toks):
        for m in re.finditer(r"[^/]+", tok):
            word, col, shown = m[0], off + m.start() + 1, m[0]
            if absolute and n == 0 and m.start() == 1:   # 3.1 shape: the first word keeps its slash
                col, shown = off + 1, tok[: m.end()]
            if word == "..":
                path = path[:-1]
                continue
            menus, cmds = _children(path)
            hit = _pick(word, menus + cmds)
            if len(hit) != 1:
                raise Ros(f"bad command name {shown} (line 1 column {col})")
            if hit[0] in cmds:
                verb, args = hit[0], toks[n + 1:]
                break
            path += (hit[0],)
        if verb:
            break
    if verb is None:
        s.menu = "/" + " ".join(path) if path else ""
        return ""
    return _dispatch(s, path, verb, args)


def _dispatch(s: CliSession, path: tuple[str, ...], verb: str, args: list[tuple[str, int]]) -> str:
    rc = s.runcfg
    if verb == "ping":
        return _ping(s, args)
    if verb == "traceroute":
        return _traceroute(s, args)
    if verb == "export":
        for tok, col in args:
            if not re.fullmatch(r"verbose|compact|terse|file=.*|hide-sensitive|show-sensitive", tok):
                raise Ros(f"expected end of command (line 1 column {col + 1})")
        return _export(rc, path)
    m = MENUS[path]
    if verb == "print":
        if path in rosext.VIEWS:   # RC24 N-17 item 10 / N-14: sim-backed views
            return rosext.VIEWS[path](s, [t for t, _ in args])
        if m.kind == "view" or (m.sim_print and not args):
            return s._mikrotik("/" + " ".join(path) + " print")
        return render(path, m, rows_of(s, path), [t for t, _ in args])
    if path in rosext.NOT_SIMULATED and verb != "export":   # refused, never accepted with no effect (RC24 coordination)
        raise Ros(f"failure: /{' '.join(path)} is not simulated in NetGeo; a rule here would have no effect on traffic")
    if verb == "add":
        return _add(s, path, m, args)
    if verb == "remove":
        return _remove(s, path, m, args)
    return _mutate(s, path, m, verb, args)
