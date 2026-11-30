"""Audit must-fix #5: Play is paced to wall time, stops with its lab/project, idle labs are evicted."""
from __future__ import annotations

import asyncio
import time

import pytest

from app.services import netlab
from app.services.netlab import get_lab_manager, get_lab_run_manager
from tests.test_lab_api import _iface, _mk_link, _mk_node, _mk_project


@pytest.fixture(autouse=True)
def _fresh():
    get_lab_manager()._labs.clear()
    get_lab_run_manager()._runs.clear()
    yield
    get_lab_manager()._labs.clear()
    get_lab_run_manager()._runs.clear()


async def _ospf_triangle_line(client) -> str:
    """r1 - r2 - r3 running OSPF: timers keep the queue non-empty forever."""
    pid = await _mk_project(client)

    def ospf(rid, areas):
        return {"ospf": {"enabled": True, "router_id": rid, "hello": 10, "areas": areas}}

    r1 = await _mk_node(client, pid, "r1", "router", [_iface("eth0", ["10.0.12.1/30"])], ospf("1.1.1.1", {"eth0": 0}))
    r2 = await _mk_node(client, pid, "r2", "router",
                        [_iface("eth0", ["10.0.12.2/30"]), _iface("eth1", ["10.0.23.1/30"])],
                        ospf("2.2.2.2", {"eth0": 0, "eth1": 0}))
    r3 = await _mk_node(client, pid, "r3", "router", [_iface("eth0", ["10.0.23.2/30"])], ospf("3.3.3.3", {"eth0": 0}))
    ifc = lambda n, name: next(i["id"] for i in n["interfaces"] if i["name"] == name)
    await _mk_link(client, pid, ifc(r1, "eth0"), ifc(r2, "eth0"))
    await _mk_link(client, pid, ifc(r2, "eth1"), ifc(r3, "eth0"))
    return pid


async def test_play_is_paced_and_stops_with_the_project(client):
    pid = await _ospf_triangle_line(client)
    resp = await client.post(f"/api/lab/{pid}/run?speed=2")
    assert resp.status_code == 200, resp.text
    t0, w0 = resp.json()["sim_time"], time.monotonic()
    await asyncio.sleep(3)
    status = (await client.get(f"/api/lab/{pid}/run/status")).json()
    advanced, wall = status["sim_time"] - t0, time.monotonic() - w0
    assert status["state"] == "running"
    assert 2.0 < advanced <= wall * 2 + 0.5  # was ~8000 sim-s in 3 s

    assert (await client.delete(f"/api/projects/{pid}")).status_code == 204
    assert pid not in get_lab_run_manager()._runs
    assert get_lab_run_manager().status(pid)["state"] == "idle"


async def test_topology_edit_keeps_play_running_over_http(client):
    """M02 (RC8): Play, then POST a node and a link the way the UI does; the footer clock must keep advancing."""
    pid = await _ospf_triangle_line(client)
    assert (await client.post(f"/api/lab/{pid}/run?speed=10")).status_code == 200  # hellos every 10 s: the clock moves per event
    await asyncio.sleep(1.0)
    s0 = (await client.get(f"/api/lab/{pid}/run/status")).json()
    r4 = await _mk_node(client, pid, "r4", "router", [_iface("eth0", ["10.0.34.1/30"])])
    r3 = next(n for n in (await client.get(f"/api/projects/{pid}/topology")).json()["nodes"] if n["name"] == "r3")
    r3e1 = await client.patch(f"/api/nodes/{r3['id']}", json={"interfaces": [*r3["interfaces"], _iface("eth1", ["10.0.34.2/30"])]})
    assert r3e1.status_code == 200, r3e1.text
    e1 = next(i["id"] for i in r3e1.json()["interfaces"] if i["name"] == "eth1")
    await _mk_link(client, pid, r4["interfaces"][0]["id"], e1)
    s1 = (await client.get(f"/api/lab/{pid}/run/status")).json()
    seen = [s0["sim_time"], s1["sim_time"]]
    for _ in range(25):
        await asyncio.sleep(0.1)
        seen.append((await client.get(f"/api/lab/{pid}/run/status")).json()["sim_time"])
    assert seen == sorted(seen), seen  # the rebuilt lab's clock never jumps back to its settle time
    s2 = (await client.get(f"/api/lab/{pid}/run/status")).json()
    assert s2["state"] == "running", s2
    assert s2["sim_time"] > s1["sim_time"] + 5, (s1, s2)
    assert get_lab_run_manager()._runs[pid].lab is get_lab_manager().peek(pid)


async def test_idle_labs_are_evicted(client, monkeypatch):
    p1, p2 = await _ospf_triangle_line(client), await _ospf_triangle_line(client)
    from app.api.lab import _topo
    from app.store import get_repo

    mgr = get_lab_manager()
    mgr.get(await _topo(get_repo(), p1))
    mgr._last_used[p1] -= netlab._LAB_IDLE_TTL_S + 1
    mgr.get(await _topo(get_repo(), p2))
    assert mgr.peek(p1) is None and mgr.peek(p2) is not None


async def test_stop_then_play_in_quick_succession_keeps_the_clock_moving(client):
    """RC22 F-03: a Play queued behind a slow Stop must not be discarded by that Stop (UI running, clock frozen)."""
    from app.api.lab import _topo
    from app.store import get_repo

    pid = await _ospf_triangle_line(client)
    mgr = get_lab_run_manager()
    topo = await _topo(get_repo(), pid)
    await mgr.start(topo, 10)
    await asyncio.sleep(0.3)

    async def slow_teardown():
        await asyncio.sleep(0.3)  # emulation / telnet teardown still running when Play arrives

    stop = asyncio.ensure_future(mgr.stop(pid, before=slow_teardown))
    await asyncio.sleep(0.05)
    await mgr.start(topo, 10)
    await stop
    await asyncio.sleep(1.0)
    status = mgr.status(pid)
    assert status["state"] == "running" and status["sim_time"] > 1.0, status
    assert mgr._runs[pid].lab is get_lab_manager().peek(pid)
