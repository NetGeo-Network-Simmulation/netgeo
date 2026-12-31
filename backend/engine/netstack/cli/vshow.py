"""Common show tables read from the live sim, rendered per vendor family (RC24 N-17/N-09/N-14).

One data helper per table (BGP Loc-RIB/Adj-RIB, MAC table, STP, switchport, OSPF LSDB, VRRP, LLDP-from-cabling,
DHCP pools, NAT counters) and small renderers in the column layout of each vendor's public command reference
(cisco.com IOS-XE / NX-OS, arista.com EOS user manual, juniper.net CLI explorer, huawei.com VRP command reference,
help.mikrotik.com). Facts only; every renderer is a shape replica over the sim state, never device-exact text.

When the sim has no state for a feature (not configured / not modelled), each renderer answers what the device
prints for an unconfigured feature: an empty table, the vendor's "not enabled"/"not running" line, never a fake row.
shortcut: counters the sim does not keep (BGP table version, LSA age/checksum, STP timers) print the protocol
defaults; upgrade when the engine exposes them.
"""
from __future__ import annotations

import re
from ipaddress import IPv4Address, IPv4Network
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


# =============================== data ===========================================
def proc(s: CliSession, name: str):
    return s._proc(name)


def bgp_paths(s: CliSession) -> tuple[object | None, list[dict]]:
    """Loc-RIB view: every path (local networks + each established peer's Adj-RIB-In), best flagged."""
    p = proc(s, "bgp")
    if p is None:
        return None, []
    rows: list[dict] = []
    local = set()
    for prefix, _comms, origin in p.networks:
        local.add(prefix)
        rows.append({"prefix": prefix, "nh": "0.0.0.0", "med": 0, "lp": None, "weight": 32768, "path": (),
                     "origin": origin, "best": True, "peer": None, "ibgp": False, "local": True})
    best = p.best_paths()
    for peer in p.peers.values():
        if peer.state != "established":
            continue
        ibgp = peer.remote_asn == p.asn
        for prefix, a in peer.rib_in.items():
            win = prefix not in local and prefix in best and best[prefix][1] == peer.ip
            rows.append({"prefix": prefix, "nh": a.next_hop, "med": a.med, "lp": a.local_pref if ibgp or a.local_pref != 100 else None,
                         "weight": 0, "path": a.as_path, "origin": a.origin, "best": win, "peer": str(peer.ip),
                         "ibgp": ibgp, "local": False, "originator": a.originator if a.cluster_list else "",
                         "cluster": a.cluster_list, "rr_client": peer.rr_client})
    rows.sort(key=lambda r: (int(r["prefix"].network_address), r["prefix"].prefixlen, not r["best"]))
    return p, rows


def bgp_peer(s: CliSession, ip: str):
    p = proc(s, "bgp")
    if p is None:
        return None, None
    try:
        return p, p.peers.get(IPv4Address(ip))
    except ValueError:
        return p, None


def bgp_adj(s: CliSession, ip: str, out: bool) -> list[dict] | None:
    """Adj-RIB-Out (advertised-routes) or Adj-RIB-In (received-routes) of one peer, None = no such peer."""
    p, peer = bgp_peer(s, ip)
    if peer is None:
        return None
    table = (peer.adj_out or {}) if out else peer.rib_in
    rows = []
    for prefix, a in sorted(table.items(), key=lambda kv: (int(IPv4Network(str(kv[0])).network_address), IPv4Network(str(kv[0])).prefixlen)):
        mine = out and not a.as_path[1:] and (a.as_path[:1] in ((), (p.asn,)))
        rows.append({"prefix": IPv4Network(str(prefix)), "nh": a.next_hop, "med": a.med, "lp": a.local_pref,
                     "weight": 32768 if mine else 0, "path": a.as_path, "origin": a.origin, "best": True,
                     "ibgp": peer.remote_asn == p.asn, "local": mine, "peer": ip})
    return rows


def origin_code(o: str) -> str:
    return {"igp": "i", "egp": "e"}.get(o, "?")


def is_switch(s: CliSession) -> bool:
    from engine.netstack.switching import Switch

    return isinstance(s.device, Switch)


def ports(s: CliSession) -> list:
    """Physical switch ports (no SVI / loopback / port-channel / unused combo twin)."""
    from engine.netstack.lag import LagInterface

    ifs = s.device.interfaces
    out = []
    for i in ifs.values():
        low = i.name.lower()
        if i.virtual or isinstance(i, LagInterface) or low.startswith(("vlan", "loopback", "lo", "port-channel", "irb", "vlanif", "eth-trunk", "mgmt", "management")):
            continue
        if i.name.endswith("-sfp") and i.name[:-4] in ifs and i.attachment is None:
            continue
        out.append(i)
    return out


def lags(s: CliSession) -> list:
    from engine.netstack.lag import LagInterface

    return [i for i in s.device.interfaces.values() if isinstance(i, LagInterface)]


def ospf_state(n: dict, gap: str = "") -> str:
    """``FULL/DR``, ``2WAY/DROTHER``, ``FULL/  -`` (``gap`` = the blanks a dialect prints before the dash)."""
    return f"{str(n['state']).upper().replace('2-WAY', '2WAY')}/{gap + '-' if n['role'] == '-' else n['role']}"


def ospf_dead(s: CliSession, proc, n: dict) -> str:
    """Time left of the dead interval since the neighbour's last hello, ``00:00:33``."""
    left = max(0, int(proc.dead_for(n["iface"]) - (s.net.now - n["last_seen"])))
    return f"{left // 3600:02d}:{left % 3600 // 60:02d}:{left % 60:02d}"


def speed_mbps(i) -> int:
    a = i.cable
    return int(a.bandwidth_bps // 1_000_000) if a else 0


def _iface_blocks(s: CliSession) -> dict[str, list[str]]:
    """Interface name -> its stripped statements in the running config."""
    out: dict[str, list[str]] = {}
    cur = None
    for ln in s.runcfg.lines if s.runcfg else ():
        if not ln.startswith(" "):
            w = ln.split()
            cur = out.setdefault(w[1], []) if w[:1] == ["interface"] and len(w) == 2 else None
        elif cur is not None:
            cur.append(ln.strip())
    return out


def stp(s: CliSession) -> dict | None:
    """Root/bridge identity and per-port role/state/cost (None: the device bridges nothing)."""
    dev = s.device
    if not is_switch(s):
        return None
    root_prio, root_mac, cost = dev._current_root(s.net) if dev.stp_enabled else (dev.priority, dev.bridge_mac, 0)
    rows = []
    portfast = {p for p, lines in _iface_blocks(s).items() if "spanning-tree portfast" in lines}
    for i in ports(s) + lags(s):
        if not i.is_up or i.lag_parent is not None or (getattr(i, "ips", None) and hasattr(dev, "routes")):
            continue
        rows.append({"name": i.name, "role": i.stp_role, "state": i.stp_state, "cost": dev.port_path_cost(i.name),
                     "prio": getattr(dev, "stp_port_prio", {}).get(i.name, 128), "edge": i.name in portfast, "num": list(dev.interfaces).index(i.name) + 1, "vlan": i.access_vlan if i.vlan_mode == "access" else 1})
    root_port = next((r["name"] for r in rows if r["role"] == "root"), None)
    return {"enabled": dev.stp_enabled, "prio": dev.priority, "mac": str(dev.bridge_mac), "root_prio": root_prio,
            "root_mac": str(root_mac), "cost": cost, "root_port": root_port,
            "is_root": (root_prio, str(root_mac)) == (dev.priority, str(dev.bridge_mac)), "ports": rows}


def mac_rows(s: CliSession) -> list[dict] | None:
    return s.device.mac_table_rows() if is_switch(s) else None


def lsdb(s: CliSession) -> dict[int, list[dict]] | None:
    """area -> LSA rows {type, lsid, adv, seq, links, extra}; None when OSPF is not running."""
    p = proc(s, "ospf")
    if p is None:
        return None
    out: dict[int, list[dict]] = {}
    for area, db in sorted(p.lsdb.items()):
        rows = []
        for key, lsa in db.items():
            kind = key.split("|", 1)[0]
            if kind == "rtr":
                rows.append({"type": 1, "lsid": lsa.router_id, "adv": lsa.router_id, "seq": lsa.seq, "links": len(lsa.links)})
            elif kind == "net":
                adv = getattr(lsa, "attached_routers", [""])
                rows.append({"type": 2, "lsid": lsa.dr_ip, "adv": _dr_rid(p, db, lsa), "seq": lsa.seq, "links": len(adv)})
            elif kind == "sum":
                rows.append({"type": 3, "lsid": str(IPv4Network(lsa.prefix).network_address), "adv": lsa.router_id,
                             "seq": lsa.seq, "prefix": lsa.prefix, "metric": lsa.metric})
            elif kind == "asbr":
                rows.append({"type": 4, "lsid": lsa.asbr_id, "adv": lsa.router_id, "seq": lsa.seq, "metric": lsa.metric})
            elif kind == "ext":
                rows.append({"type": 5, "lsid": str(IPv4Network(lsa.prefix).network_address), "adv": lsa.router_id,
                             "seq": lsa.seq, "prefix": lsa.prefix, "metric": lsa.metric, "mtype": lsa.metric_type})
        rows.sort(key=lambda r: (r["type"], tuple(int(x) for x in r["lsid"].split(".")), r["adv"]))
        out[area] = rows
    return out


def _dr_rid(p, db: dict, lsa) -> str:
    """The Network LSA's advertising router: the router whose transit link names that DR address."""
    for key, other in db.items():
        if key.startswith("rtr|") and any(kind == "transit" and ref == lsa.dr_ip for kind, ref, _c in other.links):
            for nb in getattr(p, "neighbors", {}).values():
                if str(getattr(nb, "ip", "")) == lsa.dr_ip:
                    return nb.router_id
    return p.router_id if any(str(ip.ip) == lsa.dr_ip for i in p.router.interfaces.values() for ip in i.ips) else lsa.dr_ip


def seqhex(seq: int) -> str:
    return f"0x{(0x80000000 + seq) & 0xFFFFFFFF:08X}"


def vrrp_rows(s: CliSession, kind: str | None = None) -> list[dict]:
    """Every HSRP/VRRP group on this device (``kind`` filters), plus the elected peer addresses seen on its segment."""
    rows = []
    for p in getattr(s.device, "processes", []):
        if getattr(p, "proto", "") != "vrrp" or (kind and p.kind != kind):
            continue
        r = p.status_row()
        me = p._iface()
        r["addr"] = str(me.ip.ip) if me is not None and me.ip else "unknown"
        peers = [(q, q._iface()) for d in s.net.devices.values() if d is not s.device
                 for q in getattr(d, "processes", []) if getattr(q, "proto", "") == "vrrp" and q.kind == p.kind
                 and q.vrid == p.vrid and q.vip == p.vip]
        peers = [(q, i) for q, i in peers if i is not None and i.ip is not None and i.is_up]
        master = next((i for q, i in peers if q.state == "master"), None)
        backup = next(((q, i) for q, i in peers if q.state == "backup"), None)
        r["master_addr"] = r["addr"] if p.state == "master" else str(master.ip.ip) if master else "unknown"
        r["standby_addr"] = (str(backup[1].ip.ip) if backup else "unknown") if p.state == "master" else (
            "local" if p.state == "backup" else "unknown")
        r["standby_prio"] = backup[0].priority if backup and p.state == "master" else None
        rows.append(r)
    return rows


def cabled_neighbors(s: CliSession) -> list[tuple]:
    """(local iface, peer device, peer iface) for every live cable: what LLDP/CDP would learn once enabled."""
    out = []
    for i in s.device.interfaces.values():
        p = i.peer() if i.attachment is not None else None
        if p is not None and i.is_up:
            out.append((i, p.device, p))
    return out


def dhcp_pools(s: CliSession) -> list:
    return list(getattr(s.device, "dhcp_pools", []) or [])


def uptime(s: CliSession) -> int:
    return int(s.display_now)


def clock_text(s: CliSession, fmt: str = "ios") -> str:
    """Simulated wall clock: 2026-01-01 00:00 UTC + sim time (the sim has no NTP)."""
    import datetime as dt

    t = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=s.display_now)
    if fmt == "ios":
        return t.strftime("*%H:%M:%S.") + f"{t.microsecond // 1000:03d}" + t.strftime(" UTC %a %b ") + f"{t.day} {t.year}"  # %-d is glibc-only (Windows: invalid format)
    if fmt == "junos":
        return t.strftime("%Y-%m-%d %H:%M:%S UTC")
    if fmt == "vrp":
        return t.strftime("%Y-%m-%d %H:%M:%S") + "\n" + t.strftime("%A") + "\nTime Zone(DefaultZoneName) : UTC"
    if fmt == "ros":
        return t.strftime("%Y-%m-%d"), t.strftime("%H:%M:%S")
    return t.strftime("%a %b %d %H:%M:%S UTC %Y")


def duration(sec: int) -> str:
    d, rem = divmod(int(sec), 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    parts = [f"{n} {u}{'' if n == 1 else 's'}" for n, u in ((d, "day"), (h, "hour"), (m, "minute")) if n]
    return ", ".join(parts) or "0 minutes"


def model_name(s: CliSession) -> str:
    return getattr(s.device, "model", None) or s.device.kind.capitalize()


def iface_desc(s: CliSession, name: str) -> str:
    rc = s.runcfg
    if rc is None:
        return ""
    on = False
    for ln in rc.lines:
        if not ln.startswith(" "):
            on = ln.strip().lower() == f"interface {name}".lower()
        elif on and ln.strip().startswith("description "):
            return ln.strip().split(None, 1)[1]
    return ""


def iface_cfg(s: CliSession, name: str) -> list[str]:
    rc = s.runcfg
    out, on = [], False
    for ln in rc.lines if rc else ():
        if not ln.startswith(" "):
            on = ln.strip().lower() == f"interface {name}".lower()
        elif on:
            out.append(ln.strip())
    return out


# =============================== Cisco family renderers ===========================
def _vlist(vs) -> str:
    if vs is None:
        return "1-4094"
    vs = sorted(vs)
    out, i = [], 0
    while i < len(vs):
        j = i
        while j + 1 < len(vs) and vs[j + 1] == vs[j] + 1:
            j += 1
        out.append(str(vs[i]) if i == j else f"{vs[i]}-{vs[j]}")
        i = j + 1
    return ",".join(out) or "none"


def ios_bgp_table(s: CliSession, rows: list[dict] | None = None, rid: str | None = None, flavor: str = "ios") -> str:
    p, all_rows = bgp_paths(s)
    if p is None:
        return "% BGP not active\n"
    rows = all_rows if rows is None else rows
    head = [f"BGP table version is {len(all_rows) + 1}, local router ID is {rid or p.router_id}"
            + (", vrf id 0" if flavor == "frr" else "")]
    if flavor == "frr":
        head.append(f"Default local pref 100, local AS {p.asn}")
    head += ["Status codes: s suppressed, d damped, h history, * valid, > best, i - internal,",
             "              r RIB-failure, S Stale, m multipath",
             "Origin codes: i - IGP, e - EGP, ? - incomplete", "",
             "     Network          Next Hop            Metric LocPrf Weight Path"]
    seen = set()
    for r in rows:
        net = "" if r["prefix"] in seen else str(r["prefix"])
        seen.add(r["prefix"])
        flags = "*" + (">" if r["best"] else " ") + ("i" if r["ibgp"] else " ")
        lp = str(r["lp"]) if r["lp"] is not None else ""
        path = " ".join(str(a) for a in r["path"])
        head.append(f" {flags:<4}{net:<17}{r['nh']:<20}{r['med']:>6} {lp:>6} {r['weight']:>6} {path + ' ' if path else ''}{origin_code(r['origin'])}")
    if flavor == "frr":
        head += ["", f"Displayed  {len(seen)} routes and {len(rows)} total paths"]
    return "\n".join(head) + "\n"


def ios_bgp_prefix(s: CliSession, text: str) -> str:
    p, rows = bgp_paths(s)
    if p is None:
        return "% BGP not active\n"
    try:
        want = IPv4Network(text, strict=False) if "/" in text else IPv4Address(text)
    except ValueError:
        return "% Invalid input\n"
    hit = [r for r in rows if (r["prefix"] == want if isinstance(want, IPv4Network) else want in r["prefix"])]
    if not hit:
        return "% Network not in table\n"
    pfx = max({r["prefix"] for r in hit}, key=lambda n: n.prefixlen)
    hit = [r for r in hit if r["prefix"] == pfx]
    out = [f"BGP routing table entry for {pfx}, version {len(rows) + 1}",
           f"Paths: ({len(hit)} available, best #{next((n + 1 for n, r in enumerate(hit) if r['best']), 1)})"]
    for r in hit:
        out.append("  " + (" ".join(str(a) for a in r["path"]) or "Local"))
        src = r["peer"] or "0.0.0.0"
        out.append(f"    {r['nh']} from {src} ({src})")
        out.append(f"      Origin {'IGP' if r['origin'] == 'igp' else r['origin']}, metric {r['med']}, localpref {r['lp'] or 100}, "
                   f"{'weight 32768, ' if r['local'] else ''}valid, {'internal' if r['ibgp'] else 'sourced, local' if r['local'] else 'external'}"
                   f"{', best' if r['best'] else ''}")
        if r.get("cluster"):  # RFC 4456 attributes on a reflected path
            out.append(f"      Originator: {r['originator']}, Cluster list: {', '.join(r['cluster'])}")
    return "\n".join(out) + "\n"


def ios_bgp_neighbors(s: CliSession, ip: str | None = None) -> str:
    p = proc(s, "bgp")
    if p is None:
        return "% BGP not active\n"
    from engine.netstack.protocols.bgp import uptime_text

    out = []
    for r in p.summary_rows():
        if ip and r["neighbor"] != ip:
            continue
        est = r["state"] == "established"
        kind = "internal" if r["remote_as"] == p.asn else "external"
        out += [f"BGP neighbor is {r['neighbor']},  remote AS {r['remote_as']}, {kind} link",
                "  BGP version 4, remote router ID " + (str(p.peers[IPv4Address(r['neighbor'])].router_id or "0.0.0.0")),
                f"  BGP state = {'Established' if est else str(r['state']).capitalize()}"
                + (f", up for {uptime_text(r['up_since'], s.display_now)}" if est else ""),
                "  Message statistics:", f"    Total: {r['msgs_out']} sent, {r['msgs_in']} received",
                f"  Prefixes received: {r['prefixes_received']}", ""]
    if ip and not out:
        return "% No such neighbor or address family\n"
    return "\n".join(out) + "\n" if out else ""


def ios_mac_table(s: CliSession, dynamic_only: bool = False, count: bool = False, eos: bool = False) -> str:
    rows = mac_rows(s)
    if rows is None:
        return "% Invalid input detected: this device has no MAC address table\n"
    if count:
        return (f"Mac Entries for all vlans :\n" f"Dynamic Address Count  : {len(rows)}\n"
                f"Static  Address Count  : 0\nTotal Mac Addresses    : {len(rows)}\n")
    head = ["          Mac Address Table", "-------------------------------------------", "",
            "Vlan    Mac Address       Type        Ports", "----    -----------       --------    -----"]
    out = [f"{r['vlan']:>4}    {_cisco_mac(r['mac']):<18}{'DYNAMIC':<12}{_short(r['port'])}" for r in rows]
    tail = [f"Total Mac Addresses for this criterion: {len(rows)}"]
    if eos:
        head = ["          Mac Address Table", "------------------------------------------------------------------", "",
                "Vlan    Mac Address       Type        Ports      Moves   Last Move",
                "----    -----------       ----        -----      -----   ---------"]
        out = [f"{r['vlan']:>4}    {_cisco_mac(r['mac']):<18}{'DYNAMIC':<12}{r['port']:<11}1       0:00:00 ago" for r in rows]
    return "\n".join(head + out + tail) + "\n"


def _cisco_mac(m: object) -> str:
    h = re.sub(r"[^0-9a-f]", "", str(m).lower())
    return f"{h[0:4]}.{h[4:8]}.{h[8:12]}" if len(h) == 12 else str(m)


_ABBR = (("TenGigabitEthernet", "Te"), ("TwentyFiveGigE", "Twe"), ("TwoPointFiveGigE", "Tw"), ("FortyGigabitEthernet", "Fo"),
         ("HundredGigE", "Hu"), ("GigabitEthernet", "Gi"), ("FastEthernet", "Fa"), ("Port-channel", "Po"),
         ("Ethernet", "Eth"))


def _short(name: str) -> str:
    for long, short in _ABBR:
        if name.startswith(long):
            return short + name[len(long):]
    return name


_ROLE = {"root": "Root", "designated": "Desg", "alternate": "Altn", "backup": "Back", "blocked": "Altn"}
_STATE = {"forwarding": "FWD", "blocking": "BLK", "learning": "LRN", "listening": "LIS"}


def ios_stp(s: CliSession, vlan: int | None = None, mode: str = "rstp", eos: bool = False) -> str:
    st = stp(s)
    if st is None:
        return "% Invalid input detected: this device has no bridge\n"
    if not st["enabled"]:
        return f"Spanning tree instance(s) for vlan {vlan or 1} does not exist.\n" if not eos else "Spanning-tree is disabled\n"
    rows = [r for r in st["ports"] if vlan in (None, r["vlan"])]
    if vlan is not None and not rows and vlan != 1:
        return f"Spanning tree instance(s) for vlan {vlan} does not exist.\n"
    inst = "MST0" if eos else f"VLAN{(vlan or 1):04d}"
    sysid = 0 if eos else (vlan or 1)
    out = [inst, f"  Spanning tree enabled protocol {mode}",
           f"  Root ID    Priority    {st['root_prio'] + sysid}", f"             Address     {_cisco_mac(st['root_mac'])}"]
    if st["is_root"]:
        out.append("             This bridge is the root")
    else:
        out += [f"             Cost        {st['cost']}", f"             Port        {_short(st['root_port'] or '')}"]
    out += ["             Hello Time   2 sec  Max Age 20 sec  Forward Delay 15 sec", "",
            f"  Bridge ID  Priority    {st['prio'] + sysid}  (priority {st['prio']} sys-id-ext {sysid})",
            f"             Address     {_cisco_mac(st['mac'])}",
            "             Hello Time   2 sec  Max Age 20 sec  Forward Delay 15 sec", "",
            "Interface           Role Sts Cost      Prio.Nbr Type",
            "------------------- ---- --- --------- -------- --------------------------------"]
    for r in rows:
        out.append(f"{_short(r['name']):<19} {_ROLE.get(r['role'], 'Desg'):<4} {_STATE.get(r['state'], 'FWD'):<3} "
                   f"{r['cost']:<9} {r['prio']}.{r['num']:<4}  P2p{' Edge' if r.get('edge') else ''}")
    return "\n".join(out) + "\n"


def ios_stp_summary(s: CliSession, mode: str = "rapid-pvst") -> str:
    st = stp(s)
    if st is None:
        return "% Invalid input detected: this device has no bridge\n"
    n = {k: sum(1 for r in st["ports"] if r["state"] == k) for k in ("blocking", "listening", "learning", "forwarding")}
    roots = "VLAN0001" if st["is_root"] else ""
    glob = {ln.strip() for ln in (s.runcfg.lines if s.runcfg else ()) if not ln.startswith(" ")}
    return "\n".join([
        f"Switch is in {mode} mode", f"Root bridge for: {roots or 'none'}",
        "Extended system ID                      is enabled",
        f"Portfast Default                        is {'enabled' if 'spanning-tree portfast default' in glob else 'disabled'}",
        f"PortFast BPDU Guard Default             is {'enabled' if 'spanning-tree portfast bpduguard default' in glob else 'disabled'}",
        "Portfast BPDU Filter Default            is disabled",
        "Loopguard Default                       is disabled", "EtherChannel misconfig guard            is enabled",
        "UplinkFast                              is disabled", "BackboneFast                            is disabled",
        "Pathcost method used                    is long", "",
        "Name                   Blocking Listening Learning Forwarding STP Active",
        "---------------------- -------- --------- -------- ---------- ----------",
        f"{'VLAN0001':<22} {n['blocking']:>8} {n['listening']:>9} {n['learning']:>8} {n['forwarding']:>10} {len(st['ports']):>10}",
        "---------------------- -------- --------- -------- ---------- ----------",
        f"{'1 vlan':<22} {n['blocking']:>8} {n['listening']:>9} {n['learning']:>8} {n['forwarding']:>10} {len(st['ports']):>10}",
    ]) + "\n"


def _duplex_speed(i) -> tuple[str, str]:
    sp = speed_mbps(i)
    if not i.is_up:
        return "auto", "auto"
    return "a-full", (f"a-{sp // 1000}G" if sp >= 1000 and sp % 1000 == 0 and sp > 1000 else f"a-{sp}")


def ios_if_status(s: CliSession, nx: bool = False) -> str:
    out = ["Port      Name               Status       Vlan       Duplex  Speed Type"] if not nx else [
        "--------------------------------------------------------------------------------",
        "Port          Name               Status    Vlan      Duplex  Speed   Type",
        "--------------------------------------------------------------------------------"]
    for i in ports(s) + lags(s):
        status = "connected" if i.is_up else ("disabled" if not i.enabled else "notconnect")
        routed = bool(i.ips) and hasattr(s.device, "routes")
        vlan = "routed" if routed else ("trunk" if i.vlan_mode == "trunk" else str(i.access_vlan))
        dup, sp = _duplex_speed(i)
        name = iface_desc(s, i.name)[:18]
        if nx:
            out.append(f"{_short(i.name):<13} {name:<18} {status if len(status) <= 9 else status[:9]:<9} {vlan:<9} "
                       f"{('full' if i.is_up else 'auto'):<7} {sp.removeprefix('a-'):<7} 10Gbase-SR")
        else:
            out.append(f"{_short(i.name):<9} {name:<18} {status:<12} {vlan:<10} {dup:>6} {sp:>6} "
                       f"{'10/100/1000BaseTX' if speed_mbps(i) <= 1000 else 'SFP-10GBase-SR'}")
    return "\n".join(out) + "\n"


def ios_if_trunk(s: CliSession) -> str:
    tr = [i for i in ports(s) + lags(s) if i.vlan_mode == "trunk" and i.lag_parent is None]
    if not tr:
        return ""
    short = (lambda n: "Et" + n[8:] if n.startswith("Ethernet") else _short(n)) if s.device.nos == "eos" else _short
    out = ["", "Port        Mode             Encapsulation  Status        Native vlan"]
    out += [f"{short(i.name):<11} {'on':<16} {'802.1q':<14} {'trunking' if i.is_up else 'not-trunking':<13} {i.native_vlan}" for i in tr]
    out += ["", "Port        Vlans allowed on trunk"]
    out += [f"{short(i.name):<11} {_vlist(i.trunk_vlans)}" for i in tr]
    known = {1} | {v for i in ports(s) for v in ([i.access_vlan] if i.vlan_mode == "access" else [])}
    for ln in s.runcfg.lines if s.runcfg else ():   # a VLAN created with `vlan N` is active even with no access port
        if m := re.fullmatch(r"vlan ([\d,]+)", ln.strip()):
            known |= {int(v) for v in m[1].split(",") if v}
    known -= getattr(s.device, "suspended_vlans", set())
    out += ["", "Port        Vlans allowed and active in management domain"]
    out += [f"{short(i.name):<11} {_vlist(sorted(known if i.trunk_vlans is None else known & set(i.trunk_vlans)))}" for i in tr]
    out += ["", "Port        Vlans in spanning tree forwarding state and not pruned"]
    out += [f"{short(i.name):<11} {_vlist(sorted(known if i.trunk_vlans is None else known & set(i.trunk_vlans))) if i.stp_state == 'forwarding' else 'none'}" for i in tr]
    return "\n".join(out) + "\n"


def ios_if_switchport(s: CliSession, only: str | None = None) -> str:
    out = []
    for i in ports(s) + lags(s):
        if only and i.name != only:
            continue
        routed = bool(i.ips) and hasattr(s.device, "routes") or "no switchport" in iface_cfg(s, i.name)
        out.append(f"Name: {_short(i.name)}")
        if routed:
            out += ["Switchport: Disabled", ""]
            continue
        mode = "trunk" if i.vlan_mode == "trunk" else "static access"
        out += ["Switchport: Enabled", f"Administrative Mode: {mode}",
                f"Operational Mode: {mode if i.is_up else 'down'}",
                "Administrative Trunking Encapsulation: dot1q", "Negotiation of Trunking: Off",
                f"Access Mode VLAN: {i.access_vlan} ({'default' if i.access_vlan == 1 else f'VLAN{i.access_vlan:04d}'})",
                f"Trunking Native Mode VLAN: {i.native_vlan} ({'default' if i.native_vlan == 1 else f'VLAN{i.native_vlan:04d}'})",
                "Voice VLAN: none", f"Trunking VLANs Enabled: {'ALL' if i.trunk_vlans is None else _vlist(i.trunk_vlans)}",
                "Pruning VLANs Enabled: 2-1001", ""]
    return "\n".join(out) + "\n" if out else ""


def ios_ip_interface(s: CliSession, only: str | None = None) -> str:
    out = []
    for i in s.device.interfaces.values():
        if only and i.name.lower() != only.lower():
            continue
        if i.name.endswith("-sfp") and i.name[:-4] in s.device.interfaces and i.attachment is None and not only:
            continue
        loop = i.name.lower().startswith("loopback")
        up = i.enabled if loop else i.is_up
        state = "up" if up else ("administratively down" if not i.enabled else "down")
        out.append(f"{i.name} is {state}, line protocol is {'up' if up else 'down'}")
        if not i.ips:
            out.append("  Internet protocol processing disabled")
            continue
        cfg = iface_cfg(s, i.name)
        acl = {d: next((c.split()[2] for c in cfg if re.fullmatch(rf"ip access-group \S+ {d}", c)), None) for d in ("in", "out")}
        out += [f"  Internet address is {i.ips[0]}", "  Broadcast address is 255.255.255.255",
                *[f"  Secondary address {x}" for x in i.ips[1:]],
                f"  MTU is {i.cable.mtu if i.cable else 1500} bytes",
                "  Helper address is " + (next((c.split()[2] for c in cfg if c.startswith("ip helper-address ")), None) or "not set"),
                "  Directed broadcast forwarding is disabled",
                "  Outgoing Common access list is not set",
                f"  Outgoing access list is {acl['out'] or 'not set'}",
                "  Inbound Common access list is not set",
                f"  Inbound  access list is {acl['in'] or 'not set'}",
                "  Proxy ARP is enabled", "  Security level is default", "  Split horizon is enabled",
                "  ICMP redirects are always sent", "  ICMP unreachables are always sent", "  ICMP mask replies are never sent",
                "  IP fast switching is enabled", "  IP CEF switching is enabled",
                "  Network address translation is " + ("enabled, interface in domain inside" if "ip nat inside" in cfg
                                                       else "enabled, interface in domain outside" if "ip nat outside" in cfg else "disabled")]
    if only and not out:
        return None
    return "\n".join(out) + "\n"


def ios_ospf_database(s: CliSession, nx: bool = False) -> str:
    db = lsdb(s)
    if db is None:
        return "" if not nx else "Note: process currently not running\n"
    p = proc(s, "ospf")
    out = ["", f"            OSPF Router with ID ({p.router_id}) (Process ID 1)" if not nx else
           f"        OSPF Router with ID ({p.router_id}) (Process ID 1 VRF default)"]
    titles = {1: "Router Link States", 2: "Net Link States", 3: "Summary Net Link States",
              4: "Summary ASB Link States", 5: "Type-5 AS External Link States"}
    ext = []
    for area, rows in db.items():
        for t in (1, 2, 3, 4):
            sub = [r for r in rows if r["type"] == t]
            if not sub:
                continue
            out += ["", f"                {titles[t]} (Area {area})", ""]
            out.append("Link ID         ADV Router      Age         Seq#       Checksum" + (" Link count" if t == 1 else ""))
            for r in sub:
                out.append(f"{r['lsid']:<15} {r['adv']:<15} {1:<11} {seqhex(r['seq'])} 0x00{'':4}"
                           + (f" {r['links']}" if t == 1 else ""))
        ext += [r for r in rows if r["type"] == 5 and r not in ext]
    if ext:
        out += ["", f"                {titles[5]}", "", "Link ID         ADV Router      Age         Seq#       Checksum Tag"]
        out += [f"{r['lsid']:<15} {r['adv']:<15} {1:<11} {seqhex(r['seq'])} 0x00{'':4} 0" for r in ext]
    return "\n".join(out) + "\n"


_HSRP_STATE = {"master": "Active", "backup": "Standby", "init": "Init"}


def ios_standby(s: CliSession, brief: bool) -> str:
    """IOS ``show standby [brief]`` over the live HSRP groups (RC23 N-26)."""
    rows = vrrp_rows(s, "hsrp")
    if brief:
        out = ["                     P indicates configured to preempt.", "                     |",
               "Interface   Grp  Pri P State   Active          Standby         Virtual IP"]
        for r in rows:
            act = "local" if r["state"] == "master" else r["master_addr"]
            out.append(f"{_short(r['iface']):<11} {r['vrid']:<4} {r['priority']:<3} {'P' if r['preempt'] else ' '} "
                       f"{_HSRP_STATE[r['state']]:<7} {act:<15} {r['standby_addr']:<15} {r['vip']}")
        return "\n".join(out) + "\n"
    out = []
    for r in rows:
        st = _HSRP_STATE[r["state"]]
        out += [f"{r['iface']} - Group {r['vrid']}" + (" (version 2)" if r["vmac"].startswith("00:00:0c:9f") else ""),
                f"  State is {st}", (f"    {r['changes']} state change{'s' if r['changes'] != 1 else ''}, last state change "
                f"{(t := int(s.net.now - r['since'])) // 3600:02d}:{t // 60 % 60:02d}:{t % 60:02d}"), f"  Virtual IP address is {r['vip']}",
                f"  Active virtual MAC address is {_cisco_mac(r['vmac']) if r['state'] != 'init' else 'unknown'}"
                + (" (MAC In Use)" if r["state"] == "master" else ""),
                f"    Local virtual MAC address is {_cisco_mac(r['vmac'])} (v{2 if r['vmac'].startswith('00:00:0c:9f') else 1} default)",
                "  Hello time 3 sec, hold time 10 sec",
                f"  Preemption {'enabled' if r['preempt'] else 'disabled'}",
                f"  Active router is {'local' if r['state'] == 'master' else r['master_addr']}",
                f"  Standby router is {r['standby_addr']}" + (f", priority {r['standby_prio']}" if r["standby_prio"] is not None else ""),
                f"  Priority {r['priority']} (configured {r['priority']})",
                f'  Group name is "hsrp-{_short(r["iface"])}-{r["vrid"]}" (default)', ""]
    return "\n".join(out) + "\n" if out else ""


def ios_vrrp(s: CliSession, brief: bool) -> str:
    rows = vrrp_rows(s, "vrrp")
    if not rows:
        return ""
    if brief:
        out = ["Interface          Grp Pri Time  Own Pre State   Master addr     Group addr"]
        for r in rows:
            out.append(f"{_short(r['iface']):<18} {r['vrid']:<3} {r['priority']:<3} {int(r['adv_interval'] * 1000):<5} "
                       f"{'Y' if r['priority'] == 255 else 'N':<3} {'Y' if r['preempt'] else 'N':<3} {r['state'].capitalize():<7} "
                       f"{r['master_addr']:<15} {r['vip']}")
        return "\n".join(out) + "\n"
    out = []
    for r in rows:
        out += [f"{r['iface']} - Group {r['vrid']}", f"  State is {r['state'].capitalize()}", f"  Virtual IP address is {r['vip']}",
                f"  Master Router is {'local' if r['state'] == 'master' else r['master_addr']}",
                f"  Virtual MAC address is {_cisco_mac(r['vmac'])}", f"  Advertisement interval is {r['adv_interval']:.3f} sec",
                f"  Preemption {'enabled' if r['preempt'] else 'disabled'}", f"  Priority is {r['priority']}", ""]
    return "\n".join(out) + "\n"


def lldp_enabled(s: CliSession, default: bool, on: tuple[str, ...] = ("lldp run",), off: tuple[str, ...] = ("no lldp run",)) -> bool:
    lines = [ln.strip() for ln in (s.runcfg.lines if s.runcfg else ())]
    if any(ln in off for ln in lines):
        return False
    return default or any(ln in on for ln in lines)


def ios_lldp(s: CliSession, nx: bool = False) -> str:
    nbrs = cabled_neighbors(s)
    out = ["Capability codes:", "    (R) Router, (B) Bridge, (T) Telephone, (C) DOCSIS Cable Device",
           "    (W) WLAN Access Point, (P) Repeater, (S) Station, (O) Other", "",
           "Device ID           Local Intf     Hold-time  Capability      Port ID"]
    from engine.netstack.switching import Switch

    for i, dev, p in nbrs:
        cap = "B,R" if isinstance(dev, Switch) and hasattr(dev, "routes") else "B" if isinstance(dev, Switch) else "S" if dev.kind == "host" else "R"
        out.append(f"{dev.name[:19]:<19} {_short(i.name):<14} {120:<10} {cap:<15} {_short(p.name)}")
    out += ["", f"Total entries displayed: {len(nbrs)}"]
    return "\n".join(out) + "\n"


def ios_dhcp_pool(s: CliSession) -> str:
    pools = dhcp_pools(s)
    rc = s.runcfg
    names = [ln.split()[3] for ln in (rc.lines if rc else ()) if re.fullmatch(r"ip dhcp pool \S+", ln)]
    out = []
    for n, pool in enumerate(pools):
        name = names[n] if n < len(names) else f"POOL{n + 1}"
        total = pool.range_end - pool.range_start + 1
        base = int(pool.network.network_address)
        ex = sum(min(hi, pool.range_end) - max(lo, pool.range_start) + 1 for lo, hi in pool.excluded if hi >= pool.range_start and lo <= pool.range_end)
        first = next((h for h in range(pool.range_start, pool.range_end + 1) if not any(lo <= h <= hi for lo, hi in pool.excluded)), pool.range_start)
        out += ["", f"Pool {name} :", " Utilization mark (high/low)    : 100 / 0", " Subnet size (first/next)       : 0 / 0 ",
                f" Total addresses                : {total}", f" Leased addresses               : {len(pool.leases)}",
                f" Excluded addresses             : {ex}", " Pending event                  : none",
                " 1 subnet is currently in the pool :",
                " Current index        IP address range                    Leased/Excluded/Total",
                (f" {IPv4Address(base + first + len(pool.leases))!s:<20} {IPv4Address(base + pool.range_start)!s:<15} - "
                f"{IPv4Address(base + pool.range_end)!s:<17} {len(pool.leases)} / {ex} / {total}")]
    if not out:
        for name in names:  # declared in the config but not served (no network statement yet)
            out += ["", f"Pool {name} :", " Utilization mark (high/low)    : 100 / 0", " Subnet size (first/next)       : 0 / 0 ",
                    " Total addresses                : 0", " Leased addresses               : 0", " Pending event                  : none",
                    " 0 subnet is currently in the pool :"]
    return "\n".join(out) + "\n" if out else ""


def ios_nat_stats(s: CliSession) -> str:
    dev = s.device
    rows = dev.nat_rows() if hasattr(dev, "nat_rows") else []
    inside = sorted(getattr(dev, "nat_inside", set()) or [])
    outside = getattr(dev, "nat_outside", None)
    stat = sum(1 for r in rows if r["static"])
    outside = ", ".join([outside, *sorted(getattr(dev, "nat_outside_also", ()))]) if outside else None
    return "\n".join([
        f"Total active translations: {len(rows)} ({stat} static, {len(rows) - stat} dynamic; {len(rows) - stat} extended)",
        "Outside interfaces:", f"  {outside}" if outside else "", "Inside interfaces: ", "  " + ", ".join(inside),
        f"Hits: {len(rows)}  Misses: 0", "Expired translations: 0", "Dynamic mappings:",
    ]).replace("\n\n", "\n") + "\n"


def ios_clock(s: CliSession) -> str:
    return clock_text(s, "ios") + "\n"


def ios_logging(s: CliSession) -> str:
    buf = [ln for ln in (s.runcfg.lines if s.runcfg else ()) if ln.startswith("logging ")]
    return "\n".join([
        "Syslog logging: enabled (0 messages dropped, 0 messages rate-limited, 0 flushes, 0 overruns, xml disabled, filtering disabled)",
        "", "No Active Message Discriminator.", "", "No Inactive Message Discriminator.", "",
        "    Console logging: level debugging, 0 messages logged, xml disabled,",
        "    Monitor logging: level debugging, 0 messages logged, xml disabled,",
        "    Buffer logging:  level debugging, 0 messages logged, xml disabled,",
        "    Trap logging: level informational, 0 message lines logged",
        *[f"        Logging to {ln.split()[1]}" for ln in buf if re.fullmatch(r"logging (host )?\d+\.\d+\.\d+\.\d+", ln)],
        "", "Log Buffer (4096 bytes):", "",
    ]) + "\n"


def ios_inventory(s: CliSession) -> str:
    d = s.device
    return (f'NAME: "Chassis", DESCR: "{model_name(s)} (NetGeo simulated chassis)"\n'
            f"PID: {model_name(s).split()[0]:<18}, VID: V01  , SN: NG{__import__('zlib').crc32(d.name.encode()) % 10**8:08d}\n\n")


def ios_users(s: CliSession) -> str:
    return "    Line       User       Host(s)              Idle       Location\n*  0 con 0                idle                 00:00:00   \n\n  Interface    User               Mode         Idle     Peer Address\n\n"


def ios_ntp_status(s: CliSession) -> str:
    if not any(ln.startswith("ntp server") for ln in (s.runcfg.lines if s.runcfg else ())):
        return "%NTP is not enabled.\n"
    return ("Clock is unsynchronized, stratum 16, no reference clock\n"
            "nominal freq is 250.0000 Hz, actual freq is 250.0000 Hz, precision is 2**10\n"
            "(NetGeo: no NTP server is reachable in the simulation)\n")


def ios_snmp(s: CliSession) -> str:
    if not any(ln.startswith("snmp-server") for ln in (s.runcfg.lines if s.runcfg else ())):
        return "%SNMP agent not enabled\n"
    return "Chassis: NG0001\n0 SNMP packets input\n0 SNMP packets output\n"


def ios_processes(s: CliSession) -> str:
    return ("CPU utilization for five seconds: 1%/0%; one minute: 1%; five minutes: 1%\n"
            " PID Runtime(ms)     Invoked      uSecs   5Sec   1Min   5Min TTY Process \n")


def ios_environment(s: CliSession) -> str:
    psus = [p for p in ("PS1", "PS2")]
    return ("Switch  FAN     Speed   State   Airflow direction\n---------------------------------------------------\n"
            "  1       1     5440     OK     Front to Back\n\n"
            + "".join("SW  PID                 Serial#     Status           Sys Pwr  PoE Pwr  Watts\n" if n == 0 else "" for n, _ in enumerate(psus))
            + "1A  PWR-NETGEO          NG0000001   OK               Good     Good     715\n"
            "(NetGeo: environment values are fixed defaults; the simulation has no sensors)\n")


def ios_vtp(s: CliSession) -> str:
    mode = next((ln.split()[2] for ln in (s.runcfg.lines if s.runcfg else ()) if re.fullmatch(r"vtp mode \S+", ln)), "server")
    vlans = 5 + sum(1 for ln in (s.runcfg.lines if s.runcfg else ()) if re.fullmatch(r"vlan \d+", ln))
    return (f"VTP Version capable             : 1 to 3\nVTP version running             : 1\nVTP Domain Name                 : \n"
            f"VTP Pruning Mode                : Disabled\nVTP Traps Generation            : Disabled\n"
            f"Device ID                       : {_cisco_mac(s.device.bridge_mac) if is_switch(s) else '0000.0000.0000'}\n\n"
            f"Feature VLAN:\n--------------\nVTP Operating Mode                : {mode.capitalize()}\n"
            f"Maximum VLANs supported locally   : 1005\nNumber of existing VLANs          : {vlans}\n"
            f"Configuration Revision            : 0\n")


def ios_port_security(s: CliSession) -> str:
    out = ["Secure Port  MaxSecureAddr  CurrentAddr  SecurityViolation  Security Action",
           "                (Count)       (Count)          (Count)", "---------------------------------------------------------------------------"]
    for i in ports(s):
        cfg = iface_cfg(s, i.name)
        if "switchport port-security" in cfg:
            mx = next((c.split()[-1] for c in cfg if c.startswith("switchport port-security maximum ")), "1")
            act = next((c.split()[-1] for c in cfg if c.startswith("switchport port-security violation ")), "shutdown")
            cur = sum(1 for r in (mac_rows(s) or []) if r["port"] == i.name)
            out.append(f"{_short(i.name):>11} {mx:>14} {cur:>12} {0:>18} {act.capitalize():>16}")
    out += ["---------------------------------------------------------------------------",
            "Total Addresses in System (excluding one mac per port)     : 0",
            "Max Addresses limit in System (excluding one mac per port) : 4096"]
    return "\n".join(out) + "\n"


def ios_power_inline(s: CliSession) -> str:
    if not is_switch(s):
        return ""
    out = ["Module   Available     Used     Remaining", "          (Watts)     (Watts)    (Watts) ",
           "------   ---------   --------   ---------", "1           715.0        0.0       715.0",
           "Interface Admin  Oper       Power   Device              Class Max", "                           (Watts)                            ",
           "--------- ------ ---------- ------- ------------------- ----- ----"]
    for i in ports(s):
        if speed_mbps(i) <= 1000 and not i.name.lower().startswith(("te", "tw", "fo", "hu")):
            out.append(f"{_short(i.name):<9} {'auto':<6} {'off':<10} {0.0:<7} {'n/a':<19} {'n/a':<5} 30.0")
    return "\n".join(out) + "\n"


def ios_if_counters(s: CliSession) -> str:
    out = ["", "Port            InOctets    InUcastPkts    InMcastPkts    InBcastPkts "]
    for i in ports(s):
        out.append(f"{_short(i.name):<15} {i.counters.rx_bytes:>11} {i.counters.rx_frames:>14} {0:>14} {0:>14}")
    out += ["", "Port           OutOctets   OutUcastPkts   OutMcastPkts   OutBcastPkts "]
    for i in ports(s):
        out.append(f"{_short(i.name):<15} {i.counters.tx_bytes:>11} {i.counters.tx_frames:>14} {0:>14} {0:>14}")
    return "\n".join(out) + "\n"


def ios_if_desc(s: CliSession) -> str:
    out = ["Interface                      Status         Protocol Description"]
    for i in s.device.interfaces.values():
        if i.name.endswith("-sfp") and i.name[:-4] in s.device.interfaces and i.attachment is None:
            continue
        up = i.is_up
        st = "up" if up else ("admin down" if not i.enabled else "down")
        out.append(f"{_short(i.name):<30} {st:<14} {'up' if up else 'down':<8} {iface_desc(s, i.name)}")
    return "\n".join(out) + "\n"


def clear_counters(s: CliSession) -> None:
    from engine.netstack.iface import IfaceCounters

    for i in s.device.interfaces.values():
        i.counters = IfaceCounters()


def clear_bgp(s: CliSession, soft: bool) -> str:
    """``clear ip bgp *``: hard reset drops the sessions (they re-establish by themselves); soft only re-advertises."""
    p = proc(s, "bgp")
    if p is None:
        return ""
    if soft:
        for peer in p.peers.values():
            peer.adj_out = None
            p.refresh_in(s.net, peer)  # route refresh: a changed inbound route-map/prefix-list applies now (N-71)
        p._advertise_all(s.net)
    else:  # Cease to every peer, then reconnect: the sessions come back by themselves like on the device
        for peer in list(p.peers.values()):
            if not peer.admin_down:
                p.shutdown_neighbor(s.net, peer.ip)
                p.no_shutdown_neighbor(s.net, peer.ip)
    return ""


def policy_as_ios(nos: str, lines: list[str]) -> list[str]:
    """VRP ``ip ip-prefix`` / ``route-policy`` / ``peer X route-policy|ip-prefix N import|export`` as the IOS policy lines below."""
    if nos != "vrp":
        return lines
    out: list[str] = []
    way = {"import": "in", "export": "out"}
    for raw in lines:
        w = raw.split()
        if w[:2] == ["ip", "ip-prefix"] and len(w) >= 6:
            t = w[2:3] + (w[5:] if w[3] == "index" else w[3:])
            n = f"seq {w[4]} " if w[3] == "index" else ""
            ge = f" ge {t[t.index('greater-equal') + 1]}" if "greater-equal" in t[:-1] else ""
            le = f" le {t[t.index('less-equal') + 1]}" if "less-equal" in t[:-1] else ""
            if len(t) >= 4:
                out.append(f"ip prefix-list {t[0]} {n}{t[1]} {t[2]}/{t[3]}{ge}{le}")
        elif w[:1] == ["route-policy"] and len(w) == 5 and not raw.startswith(" "):
            out.append(f"route-map {w[1]} {w[2]} {w[4]}")
        elif w[:2] == ["if-match", "ip-prefix"] and len(w) == 3:
            out.append(f" match ip address prefix-list {w[2]}")
        elif w[:1] == ["if-match"]:
            out.append(f" match {' '.join(w[1:])}")
        elif w[:2] == ["apply", "local-preference"] and len(w) == 3:
            out.append(f" set local-preference {w[2]}")
        elif w[:2] == ["apply", "cost"] and len(w) == 3:
            out.append(f" set metric {w[2]}")
        elif w[:2] == ["apply", "as-path"] and w[-1] == "additive":
            out.append(f" set as-path prepend {' '.join(w[2:-1])}")
        elif w[:2] == ["apply", "community"] and len(w) >= 3:
            out.append(f" set community {' '.join(w[2:])}")
        elif w[:1] == ["peer"] and len(w) == 5 and w[2] in ("route-policy", "ip-prefix") and w[4] in way:
            out.append(f" neighbor {w[1]} {'route-map' if w[2] == 'route-policy' else 'prefix-list'} {w[3]} {way[w[4]]}")
        elif not raw.startswith(" "):
            out.append(raw)  # closes the block above it
    return out


def _match_rules(lines: list[str], w: list[str], lists: dict, paths: dict, comms: dict) -> dict | None:
    """One route-map ``match`` line as RouteMapEntry fields; None when the simulation has no such condition."""
    from engine.netstack.cli import cfgsim
    from engine.netstack.protocols.bgp import PrefixRule

    if w[1:4] == ["ip", "address", "prefix-list"] and len(w) == 5:
        return {"plist": w[4]}
    if w[1:3] == ["ip", "address"] and len(w) == 4:  # a standard ACL on the network address
        nets = cfgsim.acl_sources(lines, w[3])
        return {} if nets is None else {"match_prefix_list": tuple(PrefixRule("permit", n, n.prefixlen, 32) for n in nets)}
    if w[1] == "as-path" and len(w) == 3 and w[2] in paths:
        return {"match_as_path": "|".join(paths[w[2]])}
    if w[1] == "community" and len(w) == 3 and w[2] in comms:
        return {"match_community": tuple(comms[w[2]])}
    return None


def set_policies(s: CliSession, p, want: dict, auto_in: bool) -> None:
    """``{(peer ip, "in"|"out"): RouteMap | None}`` onto the live peers. Outbound applies at once; inbound with it only on a
    vendor that re-runs its import policy by itself (``auto_in``)."""
    changed, redo = False, []
    for peer in p.peers.values():
        for d in ("in", "out"):
            rm = want.get((str(peer.ip), d))
            if getattr(peer, f"route_map_{d}") != rm:
                setattr(peer, f"route_map_{d}", rm)
                changed |= d == "out"
                if d == "in" and auto_in:
                    redo.append(peer)
    if p._started:
        for peer in redo:
            p.refresh_in(s.net, peer)
        if changed:
            _readvertise(s, p)


def _readvertise(s: CliSession, p) -> None:
    for peer in p.peers.values():
        peer.adj_out = None
    p._decide_and_install(s.net)
    p._advertise_all(s.net)


def sync_plists(s: CliSession) -> None:
    """``ip prefix-list`` + ``neighbor X prefix-list NAME in|out`` and IOS-style ``route-map`` (match ip address
    prefix-list, set local-preference / metric / as-path prepend / community) + ``neighbor X route-map NAME in|out`` from
    the running config onto the live BGP peers (N-71). Like IOS, a changed inbound policy applies at ``clear ip bgp ...
    soft [in]`` (or a session reset); outbound applies at once."""
    rc = s.runcfg
    p = proc(s, "bgp")
    if rc is None or p is None or s.device.nos == "junos":
        return
    lines = policy_as_ios(s.device.nos, rc.lines)
    if not any("prefix-list" in ln or "route-map" in ln for ln in lines) and not getattr(p, "cli_policy", False):
        return  # policies set in the inspector stay
    p.cli_policy = True
    from engine.netstack.protocols.bgp import (
        PrefixRule,
        RouteMap,
        RouteMapEntry,
        check_community,
    )

    paths: dict[str, list[str]] = {}
    comms: dict[str, list[str]] = {}
    for ln in lines:
        if m := re.fullmatch(r"ip as-path access-list (\S+) permit (\S+)(?: any)?", ln):
            paths.setdefault(m[1], []).append(m[2])
        elif m := re.fullmatch(r"ip community-list (?:standard )?(\S+) (?:seq \d+ )?permit (.+)", ln):
            comms.setdefault(m[1], []).extend(m[2].split())
    lists: dict[str, list] = {}
    binds: dict[tuple[str, str], str] = {}
    rmaps: dict[str, list[dict]] = {}
    rbinds: dict[tuple[str, str], str] = {}
    entry: dict | None = None
    ctx: list[str] = []
    for raw in lines:
        depth = (len(raw) - len(raw.lstrip())) // max(1, getattr(s.dialect, "step", 1))
        st = raw.strip()
        ctx = ctx[:depth] + [st]
        m = re.fullmatch(r"ip prefix-list (\S+) (?:seq (\d+) )?(permit|deny) (\S+)(?: ge (\d+))?(?: le (\d+))?", st)
        if m and depth == 0:
            try:
                lists.setdefault(m[1], []).append((int(m[2] or 0), PrefixRule(m[3], IPv4Network(m[4]), int(m[5]) if m[5] else None,
                                                                              int(m[6]) if m[6] else None)))
            except ValueError:
                pass
            continue
        if depth == 0:
            m = re.fullmatch(r"route-map (\S+) (permit|deny)(?: (\d+))?", st)
            entry = {"action": m[2], "seq": int(m[3] or 10), "set": {}, "plist": None, "match": {}, "never": False} if m else None
            if m:
                rmaps.setdefault(m[1], []).append(entry)
        elif entry is not None:
            w = st.split()
            try:
                if w[:2] == ["set", "local-preference"] and len(w) == 3:
                    entry["set"]["local_pref"] = int(w[2])
                elif w[:2] == ["set", "metric"] and len(w) == 3:
                    entry["set"]["med"] = int(w[2])
                elif w[:3] == ["set", "as-path", "prepend"] and len(w) > 3:
                    entry["set"]["as_path_prepend"] = [int(a) for a in w[3:]]
                elif w[:2] == ["set", "community"] and len(w) > 2:
                    tags = [c for c in w[2:] if c != "additive"]
                    entry["set"]["community"] = tuple(check_community(c) for c in tags) if tags != ["none"] else ("none",)
                    entry["set"]["additive"] = "additive" in w
                elif w[:1] == ["match"] and len(w) > 2:
                    rule = _match_rules(lines, w, lists, paths, comms)
                    entry["never"] |= rule is None  # a condition the simulation lacks matches nothing, never everything
                    entry["plist"] = (rule or {}).pop("plist", entry["plist"])
                    entry["match"].update(rule or {})
            except ValueError:
                pass
        nbr = next((c.split()[1] for c in reversed(ctx[:-1]) if re.fullmatch(r"neighbor \S+", c)), None)
        m = re.fullmatch(r"neighbor (\S+) route-map (\S+) (in|out)", st if nbr is None else f"neighbor {nbr} {st}")  # NX-OS nests it
        if m:
            rbinds[(m[1], m[3])] = m[2]
            continue
        m = re.fullmatch(r"neighbor (\S+) prefix-list (\S+) (in|out)", st) or (
            (n := next((c for c in reversed(ctx[:-1]) if c.startswith("neighbor ")), None))
            and re.fullmatch(r"prefix-list (\S+) (in|out)", st) and re.fullmatch(r"(\S+) (\S+) (in|out)", f"{n.split()[1]} {st.split()[1]} {st.split()[2]}"))
        if m:
            binds[(m[1], m[3])] = m[2]
    def rmap(name: str) -> RouteMap | None:  # IOS: a route-map that does not exist denies everything; VRP: permits
        if name not in rmaps and s.device.nos == "vrp":
            return None
        return RouteMap(tuple(RouteMapEntry(
            action=e["action"], seq=e["seq"], set_local_pref=e["set"].get("local_pref"), set_med=e["set"].get("med"),
            set_as_path_prepend=tuple(e["set"].get("as_path_prepend", ())),
            set_community=e["set"].get("community"), community_additive=e["set"].get("additive", False),
            **({"match_prefix_list": tuple(r for _, r in sorted(lists.get(e["plist"], []), key=lambda x: x[0]))} if e["plist"] else {}),
            **e["match"]) for e in rmaps.get(name, []) if not e["never"]))

    changed = False
    for peer in p.peers.values():
        for d in ("in", "out"):
            name = binds.get((str(peer.ip), d))
            want = tuple(r for _, r in sorted(lists.get(name, []), key=lambda x: x[0])) if name else ()
            if name and name not in lists:
                want = ()   # IOS: a missing list permits everything
            attr = f"plist_{d}"
            if getattr(peer, attr) != want:
                setattr(peer, attr, want)
                changed = True
    # inbound waits for `clear ip bgp ... soft in` on IOS; VRP tells BGP about a changed route-policy by itself
    set_policies(s, p, {k: rmap(name) for k, name in rbinds.items()}, auto_in=s.device.nos == "vrp")
    if changed and p._started:
        _readvertise(s, p)


def eos_bgp_table(s: CliSession, rows: list[dict] | None = None) -> str:
    p, all_rows = bgp_paths(s)
    if p is None:
        return "% BGP inactive\n"
    rows = all_rows if rows is None else rows
    out = ["BGP routing table information for VRF default", f"Router identifier {p.router_id}, local AS number {p.asn}",
           "Route status codes: s - suppressed contributor, * - valid, > - active, E - ECMP head, e - ECMP",
           "                    S - Stale, c - Contributing to ECMP, b - backup, L - labeled-unicast",
           "Origin codes: i - IGP, e - EGP, ? - incomplete", "",
           "          Network                Next Hop              Metric  AIGP       LocPref Weight  Path"]
    for r in rows:
        nh = "-" if r["local"] else r["nh"]
        path = " ".join(str(a) for a in r["path"])
        out.append(f" {'*' if True else ' '} {'>' if r['best'] else ' '}      {r['prefix']!s:<22} {nh:<21} {r['med'] if not r['local'] else '-':<7} "
                   f"{'-':<10} {(r['lp'] or 100) if not r['local'] else '-':<7} {r['weight'] if not r['local'] else 0:<7} {path + ' ' if path else ''}{origin_code(r['origin'])}")
    return "\n".join(out) + "\n"


def nxos_bgp_table(s: CliSession, rows: list[dict] | None = None) -> str:
    p, all_rows = bgp_paths(s)
    if p is None:
        return ""
    rows = all_rows if rows is None else rows
    out = ["BGP routing table information for VRF default, address family IPv4 Unicast",
           f"BGP table version is {len(all_rows) + 1}, Local Router ID is {p.router_id}",
           "Status: s-suppressed, x-deleted, S-stale, d-dampened, h-history, *-valid, >-best",
           "Path type: i-internal, e-external, c-confed, l-local, a-aggregate, r-redist, I-injected",
           "Origin: i - IGP, e - EGP, ? - incomplete, | - multipath, & - backup, 2 - best2", "",
           "   Network            Next Hop            Metric     LocPrf     Weight Path"]
    for r in rows:
        t = "l" if r["local"] else "i" if r["ibgp"] else "e"
        path = " ".join(str(a) for a in r["path"])
        out.append(f"*{'>' if r['best'] else ' '}{t}{r['prefix']!s:<18} {r['nh']:<18} {'' if r['local'] else r['med']:>8} "
                   f"{100 if r['local'] or r['ibgp'] else '':>10} {r['weight']:>10} {path + ' ' if path else ''}{origin_code(r['origin'])}")
    return "\n".join(out) + "\n"


def eos_portchannel(s: CliSession, now: float) -> str:
    ls = lags(s)
    out = ["                 Flags", "------------------------ ---------------------------- -------------------------",
           "  a - LACP Active          p - LACP Passive           * - static fallback", "  U - In Use               D - Down",
           "  + - In-Sync              - - Out-of-Sync            i - incompatible with agg", "  P - bundled in Po        s - suspended              G - Aggregable",
           "  I - Individual           S - ShortTimeout           w - wait for agg", "  E - Inactive. The number of configured port channels exceeds the config limit",
           "  M - Exceeds maximum weight", "", f"Number of channels in use: {len(ls)}", f"Number of aggregators: {len(ls)}", "",
           "   Port-Channel       Protocol    Ports", "------------------ -------------- ------------------"]
    for lag in ls:
        r = lag.status_row(now)
        proto = {"lacp": "LACP(a)", "passive": "LACP(p)", "static": "Static"}[lag.mode]
        mem = " ".join(f"{_eos_short(m['name'])}({'PG+' if m['bundled'] else 'D'})" for m in r["members"])
        out.append(f"   {_eos_short(lag.name)}({'U' if lag.is_up else 'D'}){'':<8} {proto:<14} {mem}")
    return "\n".join(out) + "\n"


def nxos_portchannel(s: CliSession, now: float) -> str:
    ls = lags(s)
    out = ["Flags:  D - Down        P - Up in port-channel (members)", "        I - Individual  H - Hot-standby (LACP only)",
           "        s - Suspended   r - Module-removed", "        b - BFD Session Wait", "        S - Switched    R - Routed",
           "        U - Up (port-channel)", "        p - Up in delay-lacp mode (member)", "        M - Not in use. Min-links not met",
           "--------------------------------------------------------------------------------",
           "Group Port-       Type     Protocol  Member Ports", "      Channel",
           "--------------------------------------------------------------------------------"]
    for lag in ls:
        r = lag.status_row(now)
        grp = re.sub(r"\D", "", lag.name) or "0"
        mem = " ".join(f"{_short(m['name'])}({'P' if m['bundled'] else 'D'})" for m in r["members"])
        out.append(f"{grp:<5} Po{grp}({'SU' if lag.is_up else 'SD'}){'':<4} Eth      {'LACP' if lag.mode != 'static' else 'NONE':<9} {mem}")
    return "\n".join(out) + "\n"


def _eos_short(name: str) -> str:
    return name.replace("Ethernet", "Et").replace("Port-Channel", "Po").replace("port-channel", "Po")


def macflap_notices(s: CliSession) -> str:
    """IOS-family switches log MAC flapping (a bridged loop) to the console: ``%SW_MATM-4-MACFLAP_NOTIF`` (RC23 N-19)."""
    errdis = [e for e in getattr(s.device, "err_disabled", ()) if e[0] > getattr(s, "_errdis_t", -1.0)]
    out = ""
    if errdis and s.device.nos in ("ios", "eos", "nxos"):  # BPDU guard tripped (N-41)
        s._errdis_t = errdis[-1][0]
        out = "".join(f"%SPANTREE-2-BLOCK_BPDUGUARD: Received BPDU on port {_short(n)} with BPDU Guard enabled. Disabling port.\n"
                      f"%PM-4-ERR_DISABLE: bpduguard error detected on {_short(n)}, putting {_short(n)} in err-disable state\n"
                      for _t, n in errdis)
    flaps = getattr(s.device, "mac_flaps", None)
    if not flaps or s.device.nos not in ("ios", "eos", "nxos"):
        return out
    new = [f for f in flaps if f[0] > getattr(s, "_flap_t", -1.0)]
    s._flap_t = flaps[-1][0]
    return out + "".join(f"%SW_MATM-4-MACFLAP_NOTIF: Host {_cisco_mac(mac)} in vlan {vlan} is flapping between port "
                   f"{_short(old)} and port {_short(new_)}\n" for _t, vlan, mac, old, new_ in new[-3:])


def dupaddr_notices(s: CliSession) -> str:
    """A device sharing one of its addresses on the same LAN logs it once (IOS ``%IP-4-DUPADDR``; RC23 N-18)."""
    dups = s.net.duplicate_ips(s.device)
    new = [d for d in dups if (d["ip"], d["iface"], d["other_mac"]) not in getattr(s, "_dup_seen", set())]
    s._dup_seen = {(d["ip"], d["iface"], d["other_mac"]) for d in dups}
    nos = s.device.nos
    out = []
    for d in new:
        if nos in ("ios", "eos", "nxos", "iosxr"):
            out.append(f"%IP-4-DUPADDR: Duplicate address {d['ip']} on {d['iface']}, sourced by {_cisco_mac(d['other_mac'])}")
        elif nos == "junos":
            out.append(f"KERNEL_ARP_DUPLICATE_ADDR: duplicate IP address {d['ip']}! sent from address: {d['other_mac']} "
                       f"(error count = 1)")
        else:
            out.append(f"NetGeo: duplicate address {d['ip']} on {d['iface']}, also used by {d['other_device']} {d['other_iface']} "
                       f"({d['other_mac']})")
    return "".join(x + "\n" for x in out)
