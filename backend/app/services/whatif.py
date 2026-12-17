"""Saved what-if scenarios (NG-TW-05): apply link/node up-down changes to a copy of the current
twin, settle it and the unchanged twin in isolated networks, and diff each probe's reachability.

Never touches a live lab or its journal (same isolation as :mod:`app.services.reachability`).
"""
from __future__ import annotations

from app.models import Topology, WhatIfProbeResult, WhatIfRun, WhatIfScenario
from app.services import reachability


def validate(topo: Topology, scenario: WhatIfScenario) -> None:
    """Raise ValueError naming the first mutation target or probe end that is not in the twin."""
    nodes = {n.id for n in topo.nodes}
    links = {l.id for l in topo.links}
    for m in scenario.mutations:
        if m.target_id not in (links if m.kind.startswith("link") else nodes):
            raise ValueError(f"{m.kind}: no such {'link' if m.kind.startswith('link') else 'node'} '{m.target_id}'")
    for p in scenario.probes:
        for end in (p.src, p.dst):
            if end not in nodes:
                raise ValueError(f"probe end '{end}' is not a node of this project")


def apply_mutations(topo: Topology, scenario: WhatIfScenario) -> Topology:
    """A changed copy of ``topo``; the original stays as stored."""
    out = topo.model_copy(deep=True)
    links = {l.id: l for l in out.links}
    nodes = {n.id: n for n in out.nodes}
    for m in scenario.mutations:
        if m.kind == "link_down":
            links[m.target_id].status = "admin_down"
        elif m.kind == "link_up":
            links[m.target_id].status = "up"
        else:
            nodes[m.target_id].power_state = "off" if m.kind == "node_down" else "on"
    return out


def _verdict(before: dict, after: dict) -> str:
    if before["reachable"] and not after["reachable"]:
        return "broken"
    if after["reachable"] and not before["reachable"]:
        return "restored"
    if before["reachable"] and before["path"] != after["path"]:
        return "rerouted"
    return "unchanged"


def _ask(net, src: str, dst: str) -> dict:
    """``src`` reaches node ``dst`` if any of its addresses answers (not just the first: that one may
    sit on the very link the scenario takes down while the node stays reachable another way)."""
    dev = net.find_device(dst)
    ips = [str(i.ip) for i in (dev.all_ips() + dev.all_ips6())] if dev is not None else []
    last = {"reachable": False, "path": []}
    for ip in ips:
        try:
            last = reachability.probe(net, src, ip, count=2)
        except ValueError:  # a powered-off source has no device in the built network
            return {"reachable": False, "path": []}
        if last["reachable"]:
            break
    return last


def run(topo: Topology, scenario: WhatIfScenario) -> WhatIfRun:
    validate(topo, scenario)
    base, changed = reachability.settled(topo), reachability.settled(apply_mutations(topo, scenario))
    results = []
    for p in scenario.probes:
        b, a = _ask(base, p.src, p.dst), _ask(changed, p.src, p.dst)
        results.append(WhatIfProbeResult(src=p.src, dst=p.dst, before=b["reachable"], after=a["reachable"],
                                         verdict=_verdict(b, a), path_before=b["path"], path_after=a["path"]))
    return WhatIfRun(scenario_id=scenario.id, results=results)
