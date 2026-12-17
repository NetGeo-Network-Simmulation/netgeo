"""NG-TW-05: saved what-if scenarios diff reachability before/after link and node changes."""
from __future__ import annotations

import pytest

from app.models import Interface, Link, Node, Project, Topology, WhatIfScenario
from app.services import whatif


def _topo(edges: list[tuple[str, str, int]], off: tuple[str, ...] = ()) -> Topology:
    """Routers running OSPF on every port; edge i gets 10.0.i.0/30 and bandwidth bw (Mbps)."""
    nodes: dict[str, Node] = {}
    links = []
    for i, (a, b, bw) in enumerate(edges):
        for side, name in ((1, a), (2, b)):
            n = nodes.setdefault(name, Node(id=name, project_id="p", name=name.upper(), kind="router",
                                            interfaces=[], intent={"ospf": {"enabled": True}},
                                            power_state="off" if name in off else "on"))
            n.interfaces.append(Interface(id=f"{name}:{i}", node_id=name, name=f"eth{i}", ip=[f"10.0.{i}.{side}/30"]))
        links.append(Link(id=f"{a}-{b}", project_id="p", a_iface=f"{a}:{i}", b_iface=f"{b}:{i}", bandwidth=bw))
    return Topology(project=Project(id="p", name="p"), nodes=list(nodes.values()), links=links)


def _run(topo, mutations, probes=(("r1", "r3"),)):
    s = WhatIfScenario(id="s", project_id="p", name="t", mutations=[{"kind": k, "target_id": t} for k, t in mutations],
                       probes=[{"src": a, "dst": b} for a, b in probes])
    return whatif.run(topo, s).results


CHAIN = [("r1", "r2", 1000), ("r2", "r3", 1000)]


def test_link_down_in_a_chain_breaks_the_probe():
    (res,) = _run(_topo(CHAIN), [("link_down", "r2-r3")])
    assert (res.before, res.after, res.verdict) == (True, False, "broken")
    assert res.path_before == ["10.0.0.2", "10.0.1.2"] and res.path_after == ["10.0.0.2"]  # traceroute stops at r2


def test_redundant_square_reroutes():
    square = [("r1", "r2", 1000), ("r2", "r3", 1000), ("r1", "r4", 10), ("r4", "r3", 10)]
    (res,) = _run(_topo(square), [("link_down", "r1-r2")])
    assert res.verdict == "rerouted" and res.after
    assert res.path_before != res.path_after


def test_probe_counts_any_address_of_the_destination():
    # r2's first address is on r1-r2; with that link down r2 is still reachable via r4 and r3.
    square = [("r1", "r2", 1000), ("r2", "r3", 1000), ("r1", "r4", 10), ("r4", "r3", 10)]
    (res,) = _run(_topo(square), [("link_down", "r1-r2")], probes=(("r1", "r2"),))
    assert res.after and res.verdict == "rerouted"


def test_node_up_restores_and_no_change_is_unchanged():
    (res,) = _run(_topo(CHAIN, off=("r2",)), [("node_up", "r2")])
    assert (res.before, res.after, res.verdict) == (False, True, "restored")
    (same,) = _run(_topo(CHAIN), [])
    assert same.verdict == "unchanged"


def test_unknown_target_or_probe_end_is_refused():
    with pytest.raises(ValueError, match="no such link"):
        _run(_topo(CHAIN), [("link_down", "nope")])
    with pytest.raises(ValueError, match="probe end 'r9'"):
        _run(_topo(CHAIN), [], probes=(("r1", "r9"),))


async def test_api_crud_run_and_validation(client):
    pid = (await client.post("/api/projects", json={"name": "wi"})).json()["id"]
    a = (await client.post("/api/nodes", json={"project_id": pid, "name": "A", "kind": "router"})).json()
    b = (await client.post("/api/nodes", json={"project_id": pid, "name": "B", "kind": "router"})).json()
    body = {"name": "A down", "mutations": [{"kind": "node_down", "target_id": a["id"]}],
            "probes": [{"src": a["id"], "dst": b["id"]}]}
    created = await client.post(f"/api/projects/{pid}/whatif", json=body)
    assert created.status_code == 201, created.text
    sid = created.json()["id"]
    assert [s["id"] for s in (await client.get(f"/api/projects/{pid}/whatif")).json()] == [sid]
    run = await client.post(f"/api/projects/{pid}/whatif/{sid}/run")
    assert run.status_code == 200, run.text
    assert run.json()["results"][0]["after"] is False
    bad = {**body, "mutations": [{"kind": "link_down", "target_id": "ghost"}]}
    assert (await client.post(f"/api/projects/{pid}/whatif", json=bad)).status_code == 422
    assert (await client.post(f"/api/projects/{pid}/whatif", json={**body, "probes": []})).status_code == 422
    assert (await client.post(f"/api/projects/nope/whatif/{sid}/run")).status_code == 404
    assert (await client.delete(f"/api/projects/{pid}/whatif/{sid}")).json() == {"deleted": sid}
    assert (await client.get(f"/api/projects/{pid}/whatif")).json() == []
