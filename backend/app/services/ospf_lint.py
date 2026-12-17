"""Pre-run OSPF lint over stored intent (#24): flags neighbor pairs that will never reach Full.

Mirrors the sim's own rules (``engine/netstack/protocols/ospf.py``): OSPF runs on every L3 port
unless ``ifaces`` narrows it, a port without an ``areas`` entry is in area 0, dead = 4 x hello
unless set. Pure function, no I/O; findings use the Problem Center's shape.

ponytail: reads intent only; console-level per-interface overrides (``ip ospf hello-interval``)
live in runtime config and are not seen here.
"""
from __future__ import annotations

import ipaddress
from collections import defaultdict

from app.models import Topology


def _ospf(node) -> dict | None:
    cfg = (node.intent or {}).get("ospf") or {}
    return cfg if cfg.get("enabled") else None


def _runs_on(cfg: dict, iface: str) -> bool:
    names = cfg.get("ifaces")
    return names is None or iface in names


def _timers(cfg: dict) -> tuple[float, float]:
    hello = float(cfg.get("hello", 10.0))
    return hello, float(cfg["dead"]) if cfg.get("dead") is not None else hello * 4


def _v4_nets(iface) -> set:
    nets = set()
    for cidr in iface.ip:
        try:
            i = ipaddress.ip_interface(cidr)
        except ValueError:
            continue
        if i.version == 4:
            nets.add(i.network)
    return nets


def _finding(fid, severity, title, node, node_id, detail, evidence, actions) -> dict:
    return {"id": fid, "severity": severity, "title": title, "node": node, "nodeId": node_id,
            "detail": detail, "evidence": evidence, "actions": actions}


def ospf_mismatches(topo: Topology) -> list[dict]:
    ends = {i.id: (n, i) for n in topo.nodes for i in n.interfaces}
    out: list[dict] = []
    for link in topo.links:
        if link.a_iface not in ends or link.b_iface not in ends:
            continue
        (na, ia), (nb, ib) = ends[link.a_iface], ends[link.b_iface]
        ca, cb = _ospf(na), _ospf(nb)
        if not ca or not cb or na.id == nb.id:
            continue
        ra, rb = _runs_on(ca, ia.name), _runs_on(cb, ib.name)
        pair = f"{na.name} {ia.name} ↔ {nb.name} {ib.name}"
        fid = f"ospf:{link.id}"
        if ra != rb:
            on, off = ((na, ia), (nb, ib)) if ra else ((nb, ib), (na, ia))
            out.append(_finding(f"{fid}:enabled", "warning", "OSPF enabled on one side only", pair, off[0].id,
                                f"OSPF runs on {on[0].name} {on[1].name} but not on {off[0].name} {off[1].name}; "
                                "no adjacency forms across this link.",
                                [pair, f"{off[0].name} ifaces {(_ospf(off[0]) or {}).get('ifaces')}"],
                                [f"Add {off[1].name} to OSPF on {off[0].name}, or drop it on {on[0].name}."]))
            continue
        if not ra:
            continue
        aa, ab = int((ca.get("areas") or {}).get(ia.name, 0)), int((cb.get("areas") or {}).get(ib.name, 0))
        if aa != ab:
            out.append(_finding(f"{fid}:area", "critical", "OSPF area mismatch", pair, na.id,
                                f"{na.name} puts {ia.name} in area {aa}, {nb.name} puts {ib.name} in area {ab}. "
                                "Hellos are dropped (ospf_area_mismatch); the neighbors never form.",
                                [pair, f"area {aa} vs {ab}"],
                                ["Put both ends of the link in the same area."]))
        ta, tb = _timers(ca), _timers(cb)
        if ta != tb:
            out.append(_finding(f"{fid}:timers", "critical", "OSPF hello/dead interval mismatch", pair, na.id,
                                f"Hello/dead must match on both ends (RFC 2328 §10.5): {na.name} {ta[0]:g}/{ta[1]:g} s, "
                                f"{nb.name} {tb[0]:g}/{tb[1]:g} s.",
                                [pair, f"hello/dead {ta[0]:g}/{ta[1]:g} vs {tb[0]:g}/{tb[1]:g}"],
                                ["Set the same hello and dead interval on both routers."]))
        va, vb = _v4_nets(ia), _v4_nets(ib)
        if va and vb and not va & vb:
            out.append(_finding(f"{fid}:subnet", "critical", "OSPF neighbors on different subnets", pair, na.id,
                                f"{ia.name} and {ib.name} share no IPv4 subnet; OSPF on a broadcast link drops "
                                "Hellos from another subnet.",
                                [pair, f"{', '.join(map(str, va))} vs {', '.join(map(str, vb))}"],
                                ["Re-address one end into the other's subnet."]))
        passive = [n.name for n, i, c in ((na, ia, ca), (nb, ib, cb)) if i.name in set(map(str, c.get("passive") or []))]
        if len(passive) == 1:
            out.append(_finding(f"{fid}:passive", "warning", "OSPF passive on one side", pair, na.id,
                                f"{passive[0]} marks its end passive (no Hellos sent), so the adjacency never forms.",
                                [pair, f"passive on {passive[0]}"],
                                ["Remove passive on transit links; keep it for stub/LAN ports only."]))
    rids: dict[str, list] = defaultdict(list)
    for n in topo.nodes:
        cfg = _ospf(n)
        if cfg and cfg.get("router_id"):
            rids[str(cfg["router_id"])].append(n)
    for rid, nodes in sorted(rids.items()):
        if len(nodes) > 1:
            names = ", ".join(sorted(n.name for n in nodes))
            out.append(_finding(f"ospf:rid:{rid}", "critical", "Duplicate OSPF router-id", names, nodes[0].id,
                                f"Router-id {rid} is configured on {names}; LSAs overwrite each other and SPF breaks.",
                                [f"router-id {rid}", names],
                                ["Give every OSPF router a unique router-id (usually a loopback address)."]))
    return out
