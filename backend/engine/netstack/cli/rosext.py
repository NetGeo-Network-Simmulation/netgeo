"""RouterOS 7 menus added for RC24 (N-17 item 10, N-14): firewall filter/mangle/raw, DNS, DHCP client and leases, routing
views, system/tool basics. Menu and column names from help.mikrotik.com (Firewall Filter, DNS, DHCP, Routing/BGP,
OSPF, System pages); facts only.

List menus are config-backed like the rest of :mod:`.routeros` (``add``/``set``/``remove``/``print``/``export`` edit the
running-config lines). Views read the live sim. Menus whose only purpose is a forwarding effect the sim does not model
(firewall filter/mangle/raw, queue tree, routing filters, bonding/GRE/WireGuard, netwatch, DHCP client) print an empty list
and refuse add/set/remove with a clear "not simulated" failure instead of accepting a rule that does nothing.
shortcut: refusal until the router's ACL path takes RouterOS chains, then wire filter into it.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from engine.netstack.cli import vshow

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


def _menus() -> dict:
    from engine.netstack.cli.routeros import _m

    fw = ("chain action src-address dst-address src-address-list dst-address-list in-interface out-interface "
          "in-interface-list out-interface-list protocol src-port dst-port port connection-state connection-nat-state "
          "icmp-options log log-prefix jump-target reject-with place-before new-connection-mark new-routing-mark "
          "new-packet-mark passthrough")
    return {
        ("ip", "firewall", "filter"): _m("list", fw, "chain action protocol src-address dst-address in-interface"),
        ("ip", "firewall", "mangle"): _m("list", fw, "chain action new-routing-mark new-connection-mark"),
        ("ip", "firewall", "raw"): _m("list", fw, "chain action src-address dst-address"),
        ("ip", "firewall", "connection"): _m("view"),
        ("ip", "dns"): _m("single", "servers allow-remote-requests cache-size cache-max-ttl max-udp-packet-size"),
        ("ip", "dns", "cache"): _m("view"),
        ("ip", "dns", "static"): _m("list", "name address type ttl regexp", "name address ttl"),
        ("ip", "service"): _m("view"),
        ("ip", "dhcp-client"): _m("list", "interface add-default-route use-peer-dns use-peer-ntp default-route-distance",
                                  "interface use-peer-dns add-default-route"),
        ("ip", "dhcp-server", "lease"): _m("view"),
        ("ip", "neighbor"): _m("view"),
        ("routing", "route"): _m("view"),
        ("routing", "bgp", "advertisements"): _m("view"),
        ("routing", "ospf", "lsa"): _m("view"),
        ("routing", "filter", "rule"): _m("list", "chain rule disabled", "chain rule"),
        ("interface", "bonding"): _m("list", "name slaves mode lacp-rate transmit-hash-policy mtu", "name slaves mode"),
        ("interface", "gre"): _m("list", "name local-address remote-address mtu keepalive", "name local-address remote-address"),
        ("interface", "wireguard"): _m("list", "name listen-port mtu private-key", "name listen-port"),
        ("queue", "tree"): _m("list", "name parent packet-mark limit-at max-limit priority queue", "name parent max-limit"),
        ("system", "clock"): _m("view"), ("system", "package"): _m("view"), ("system", "health"): _m("view"),
        ("system", "routerboard"): _m("view"), ("system", "history"): _m("view"), ("system", "license"): _m("view"),
        ("tool", "netwatch"): _m("list", "host interval timeout type up-script down-script", "host interval"),
        ("user",): _m("view"), ("log",): _m("view"), ("file",): _m("view"),
    }


def _table(head: str, cols: list[str], rows: list[list[str]], legend: str = "") -> str:
    if not rows:
        return ""
    w = [max(len(c), *(len(r[i]) for r in rows)) for i, c in enumerate(cols)]
    width = len(str(len(rows) - 1))
    out = ([legend] if legend else []) + [f"Columns: {', '.join(cols)}",
                                          f"{'#':<{width}} {head}" + " ".join(c.ljust(n) for c, n in zip(cols, w)).rstrip()]
    out += [(f"{n:<{width}} " + " ".join(v.ljust(x) for v, x in zip(r, w))).rstrip() for n, r in enumerate(rows)]
    return "\n".join(out) + "\n"


def v_lease(s: CliSession, args) -> str:
    rows = []
    for pool in vshow.dhcp_pools(s):
        for mac, ip in sorted(pool.leases.items(), key=lambda kv: int(kv[1])):
            rows.append([str(ip), str(mac).upper(), "", "dhcp1", "bound"])
    return _table("  ", ["ADDRESS", "MAC-ADDRESS", "HOST-NAME", "SERVER", "STATUS"], [["D " + r[0], *r[1:]] for r in rows],
                  "Flags: D - DYNAMIC")


def v_pool_used(s: CliSession, args) -> str:
    """``/ip pool used print``: the addresses a DHCP server has leased out of its pools (N-47)."""
    rows = [[f"dhcp{n}", str(ip), str(mac).upper(), "dhcp"] for n, pool in enumerate(vshow.dhcp_pools(s), 1)
            for mac, ip in sorted(pool.leases.items(), key=lambda kv: int(kv[1]))]
    return _table("", ["POOL", "ADDRESS", "OWNER", "INFO"], rows)


def v_route(s: CliSession, args) -> str:
    from engine.netstack.cli import routeros

    return routeros._dispatch(s, ("ip", "route"), "print", [(a, 0) for a in args])


def v_bgp_adv(s: CliSession, args) -> str:
    p = vshow.proc(s, "bgp")
    rows = []
    for peer in (p.peers.values() if p else []):
        for r in vshow.bgp_adj(s, str(peer.ip), out=True) or []:
            rows.append([str(peer.ip), str(r["prefix"]), r["nh"], ",".join(str(a) for a in r["path"]), r["origin"],
                         str(r["lp"]) if r["ibgp"] else ""])
    return _table("", ["PEER", "PREFIX", "NEXTHOP", "AS-PATH", "ORIGIN", "LOCAL-PREF"], rows)


def v_lsa(s: CliSession, args) -> str:
    db = vshow.lsdb(s)
    kind = {1: "router", 2: "network", 3: "summary", 4: "summary-asbr", 5: "external"}
    rows = [["default-v2", "backbone" if a == 0 else str(a), kind[r["type"]], r["adv"], r["lsid"], vshow.seqhex(r["seq"]), "1s"]
            for a, rs in (db or {}).items() for r in rs]
    return _table("", ["INSTANCE", "AREA", "TYPE", "ORIGINATOR", "ID", "SEQUENCE", "AGE"], rows,
                  "Flags: S - SELF-ORIGINATED, F - FLUSHING, W - WRAPPING, D - DYNAMIC")


def v_conn(s: CliSession, args) -> str:
    rows = [["SAC" + ("s" if r["static"] else "d"), r["proto"], r["inside"], r["outside"], "established"]
            for r in (s.device.nat_rows() if hasattr(s.device, "nat_rows") else [])]
    return _table("", ["FLAGS", "PROTOCOL", "SRC-ADDRESS", "REPLY-DST-ADDRESS", "TCP-STATE"], rows,
                  "Flags: S - SEEN-REPLY, A - ASSURED, C - CONFIRMED, d - DSTNAT, s - SRCNAT")


def v_dns(s: CliSession, args) -> str:
    from engine.netstack.cli.routeros import rows_of

    st = (rows_of(s, ("ip", "dns")) or [None])[0]
    got = st.props if st else {}
    vals = {"servers": got.get("servers", ""), "dynamic-servers": "", "use-doh-server": "", "verify-doh-cert": "no",
            "allow-remote-requests": got.get("allow-remote-requests", "no"), "max-udp-packet-size": got.get("max-udp-packet-size", "4096"),
            "query-server-timeout": "2s", "query-total-timeout": "10s", "max-concurrent-queries": "100",
            "cache-size": got.get("cache-size", "2048KiB"), "cache-max-ttl": got.get("cache-max-ttl", "1w"), "cache-used": "25KiB"}
    return "".join(f"{k:>23}: {v}\n" for k, v in vals.items())


def v_dns_cache(s: CliSession, args) -> str:
    rows = [[name, str(ip), "1h"] for name, ip in sorted(getattr(s.device, "dns_cache", {}).items())]
    return _table("", ["NAME", "ADDRESS", "TTL"], rows)


def v_service(s: CliSession, args) -> str:
    rows = [["telnet", "23"], ["ftp", "21"], ["www", "80"], ["ssh", "22"], ["www-ssl", "443"], ["api", "8728"],
            ["winbox", "8291"], ["api-ssl", "8729"]]
    return _table("   ", ["NAME", "PORT", "CERTIFICATE"], [[("X " if n in ("www-ssl", "api-ssl") else "  ") + n, p, ""] for n, p in rows],
                  "Flags: X - DISABLED, I - INVALID")


def v_neighbor(s: CliSession, args) -> str:
    rows = [[i.name, str(p.ips[0].ip) if p.ips else "", str(p.mac).upper(), dev.name, getattr(dev, "nos", "")]
            for i, dev, p in vshow.cabled_neighbors(s)]
    return _table("", ["INTERFACE", "ADDRESS", "MAC-ADDRESS", "IDENTITY", "PLATFORM"], rows)


def v_clock(s: CliSession, args) -> str:
    d, t = vshow.clock_text(s, "ros")
    return f"                  time: {t}\n                  date: {d}\n  time-zone-autodetect: yes\n        time-zone-name: manual\n            gmt-offset: +00:00\n            dst-active: no\n"


def v_package(s: CliSession, args) -> str:
    return _table("", ["NAME", "VERSION", "BUILD-TIME", "SIZE"], [["routeros", "7.16 (simulated)", "", "12.0MiB"]])


def v_health(s: CliSession, args) -> str:
    return _table("", ["NAME", "VALUE", "TYPE"], [["voltage", "24.1", "V"], ["temperature", "40", "C"]])


def v_rb(s: CliSession, args) -> str:
    return (f"       routerboard: yes\n             model: {vshow.model_name(s).removeprefix('MikroTik ')}\n     serial-number: NG{__import__('zlib').crc32(s.device.name.encode()) % 10**8:08d}\n"
            "     firmware-type: simulated\n  current-firmware: 7.16\n")


def v_history(s: CliSession, args) -> str:
    return ""


def v_license(s: CliSession, args) -> str:
    return "  software-id: NETG-EO00\n        level: p-unlimited\n"


def v_user(s: CliSession, args) -> str:
    return _table("", ["NAME", "GROUP", "ADDRESS", "LAST-LOGGED-IN"], [["admin", "full", "", ""]], "Flags: X - DISABLED")


def v_log(s: CliSession, args) -> str:
    d, t = vshow.clock_text(s, "ros")
    return f"{d} {t} system,info,account user admin logged in via local\n"


def v_file(s: CliSession, args) -> str:
    return _table("", ["NAME", "TYPE", "SIZE", "CREATION-TIME"], [["flash", "disk", "", ""], ["flash/skins", "directory", "", ""]])


def v_bridge_host(s: CliSession, args) -> str:
    """``/interface bridge host print``: the bridge's learned MAC table (N-73)."""
    dev = s.device
    if not hasattr(dev, "mac_table_rows"):
        return ""
    br = next((n for n, i in dev.interfaces.items() if type(i).__name__ == "SviInterface"), "")
    rows = [[str(r["mac"]).upper(), r["port"], br] for r in dev.mac_table_rows() if r["port"] in dev.interfaces]
    return _table("   ", ["MAC-ADDRESS", "ON-INTERFACE", "BRIDGE"], [["  " + a, b, c] for a, b, c in rows],
                  "Flags: D - DYNAMIC; L - LOCAL")


NOT_SIMULATED = frozenset({
    ("ip", "firewall", "mangle"), ("ip", "firewall", "raw"), ("queue", "tree"),
    ("routing", "filter", "rule"), ("interface", "bonding"), ("interface", "gre"), ("interface", "wireguard"),
    ("tool", "netwatch"), ("ip", "dhcp-client"),
})


def v_empty(s: CliSession, args) -> str:
    return ""


VIEWS = {
    ("ip", "pool", "used"): v_pool_used,
    ("ip", "dhcp-server", "lease"): v_lease, ("routing", "route"): v_route, ("routing", "bgp", "advertisements"): v_bgp_adv,
    ("routing", "ospf", "lsa"): v_lsa, ("ip", "firewall", "connection"): v_conn, ("ip", "dns"): v_dns,
    ("ip", "dns", "cache"): v_dns_cache, ("ip", "service"): v_service, ("ip", "neighbor"): v_neighbor,
    ("system", "clock"): v_clock, ("system", "package"): v_package, ("system", "health"): v_health,
    ("system", "routerboard"): v_rb, ("system", "history"): v_history, ("system", "license"): v_license,
    ("user",): v_user, ("log",): v_log, ("file",): v_file, ("interface", "bridge", "host"): v_bridge_host,
}
VIEWS.update(dict.fromkeys(NOT_SIMULATED, v_empty))
