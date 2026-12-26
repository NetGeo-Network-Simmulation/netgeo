"""Reported telemetry for the digital twin (NG-TW-04): resolve pushed readings to interfaces and
compare them with the simulated link state. Pure functions; nothing here changes the topology.
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.models import TelemetrySample, TelemetrySampleIn, Topology

STALE_AFTER_S = 300


def resolve(topo: Topology, samples: list[TelemetrySampleIn]) -> list[TelemetrySample]:
    """Raise ValueError on the first node or interface that is not (unambiguously) in the project."""
    now = datetime.now(timezone.utc)
    by_id = {n.id: n for n in topo.nodes}
    out = []
    for s in samples:
        nodes = [by_id[s.node]] if s.node in by_id else [n for n in topo.nodes if n.name == s.node]
        if len(nodes) != 1:
            raise ValueError(f"{'no such' if not nodes else 'more than one'} node '{s.node}'")
        iface = next((i for i in nodes[0].interfaces if i.name == s.interface), None)
        if iface is None:
            raise ValueError(f"node '{nodes[0].name}' has no interface '{s.interface}'")
        ts = s.ts or now
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        out.append(TelemetrySample(
            iface_id=iface.id, project_id=topo.project.id, node_id=nodes[0].id, oper_status=s.oper_status,
            in_bps=s.in_bps, out_bps=s.out_bps, ts=min(ts, now),  # a fast clock must not look fresh for ever
        ))
    return out


def overlay(topo: Topology, samples: list[TelemetrySample]) -> dict:
    """Per link with a reading: simulated state, reported state (up/down/stale) and whether they differ."""
    now = datetime.now(timezone.utc)
    latest = {s.iface_id: s for s in samples}
    ports = {i.id: (n, i) for n in topo.nodes for i in n.interfaces}
    links = []
    for link in topo.links:
        ends, fresh, powered = [], set(), True
        for iface_id in (link.a_iface, link.b_iface):
            node, iface = ports.get(iface_id, (None, None))
            if iface is None:
                powered = False
                continue
            powered = powered and iface.admin_enabled and node.power_state != "off"
            s = latest.get(iface_id)
            if s is None:
                continue
            stale = (now - s.ts).total_seconds() > STALE_AFTER_S
            if not stale:
                fresh.add(s.oper_status)
            ends.append({"node_id": node.id, "node": node.name, "interface": iface.name, "oper_status": s.oper_status,
                         "in_bps": s.in_bps, "out_bps": s.out_bps, "ts": s.ts.isoformat(), "stale": stale})
        if not ends:
            continue
        if not powered or link.status in ("down", "admin_down", "errored"):
            simulated = "down"
        else:
            simulated = "up" if link.status == "up" else "unknown"
        reported = "down" if "down" in fresh else "up" if fresh else "stale"  # either end down = link down
        links.append({"link_id": link.id, "simulated": simulated, "reported": reported,
                      "mismatch": reported != "stale" and simulated != "unknown" and reported != simulated,
                      "ends": ends})
    return {"stale_after_s": STALE_AFTER_S, "links": links}
