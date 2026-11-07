"""K0 golden traces: freeze today's deterministic event order ``(time, type, seq)`` and the Ledger hash.

Later kernel slices (K1..K6) must keep every hash here byte-identical ("no behaviour change").
Regenerate ONLY for an intended behaviour change: ``K0_REGEN=1 pytest tests/test_kernel_golden.py``.
Fixture ``fixtures/kernel_golden.json`` keeps per scenario: event count, Ledger sha256, sha256 of the
full ``(time,type,seq)`` trace, and the first 40 trace lines (readable diff when a hash breaks).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from app.models import Interface, Link, Node, Project, Topology
from app.services.sim import build_simulation
from engine.ledger import Ledger
from engine.netstack import Network
from engine.netstack.protocols.bgp import BgpProcess
from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.routing import Router
from engine.netstack.switching import Switch

FIXTURE = Path(__file__).parent / "fixtures" / "kernel_golden.json"


def _capture(sched) -> list[str]:
    """Observer on a scheduler: one ``time|type|seq`` line per dispatched event (same order the queue pops)."""
    lines: list[str] = []
    sched.add_observer(lambda now, ev: lines.append(f"{now:.9f}|{ev.type.name}|{ev._seq}"))
    return lines


def _summary(trace: list[str], ledger: Ledger) -> dict:
    return {"events": len(trace), "ledger_hash": ledger.hash(), "ledger_seq": ledger.seq,
            "trace_sha256": hashlib.sha256("\n".join(trace).encode()).hexdigest(), "head": trace[:40]}


def _link(net, a, an, aip, b, bn, bip):
    net.connect(f"{a.name}-{b.name}", net.add_iface(a, an, [aip]), net.add_iface(b, bn, [bip]))


def _lab_ospf_pair():
    net = Network(seed=7)
    a, b = (net.add_device(Router(n)) for n in ("a", "b"))
    _link(net, a, "eth0", "10.0.0.1/30", b, "eth0", "10.0.0.2/30")
    OspfProcess(a, router_id="1.1.1.1", hello_interval=1.0, areas={"eth0": 0})
    OspfProcess(b, router_id="2.2.2.2", hello_interval=1.0, areas={"eth0": 0})
    return net, 10.0


def _lab_ospf_lan():
    net = Network(seed=41)
    rs = {n: net.add_device(Router(n)) for n in ("r1", "r2", "r3")}
    sw = net.add_device(Switch("sw"))
    for i, (n, r) in enumerate(rs.items(), 1):
        net.connect(f"l{i}", net.add_iface(r, "eth0", [f"10.0.0.{i}/24"]), net.add_iface(sw, f"gi0/{i}"))
        OspfProcess(r, router_id=f"{i}.{i}.{i}.{i}", hello_interval=1.0, areas={"eth0": 0},
                    priorities={"eth0": 10 * i})
    return net, 10.0


def _lab_bgp_pair():
    net = Network(seed=23)
    a, b = (net.add_device(Router(n)) for n in ("a", "b"))
    _link(net, a, "eth0", "10.0.0.1/30", b, "eth0", "10.0.0.2/30")
    pa = BgpProcess(a, asn=65001, router_id="1.1.1.1", keepalive_interval=1.0)
    pb = BgpProcess(b, asn=65002, router_id="2.2.2.2", keepalive_interval=1.0)
    pa.add_neighbor("10.0.0.2", 65002)
    pb.add_neighbor("10.0.0.1", 65001)
    return net, 15.0


def _lab_ping_via_router():
    from engine.netstack.device import Host
    net = Network(seed=3)
    h1, h2 = (net.add_device(Host(n)) for n in ("h1", "h2"))
    r = net.add_device(Router("r"))
    _link(net, h1, "eth0", "10.0.1.10/24", r, "eth0", "10.0.1.1/24")
    _link(net, h2, "eth0", "10.0.2.10/24", r, "eth1", "10.0.2.1/24")
    h1.default_gateway = h1.interfaces["eth0"].ips[0].network[1]
    h2.default_gateway = h2.interfaces["eth0"].ips[0].network[1]
    return net, None


LAB = {"lab_ospf_pair": _lab_ospf_pair, "lab_ospf_lan_dr": _lab_ospf_lan,
       "lab_bgp_pair": _lab_bgp_pair, "lab_ping_via_router": _lab_ping_via_router}


def _run_lab(name: str) -> dict:
    net, until = LAB[name]()
    trace = _capture(net.scheduler)
    if until is None:  # the ping scenario drives events through the convenience API
        net.ping("h1", "10.0.2.10", count=3)
    else:
        net.run(until=until)
    return _summary(trace, net.ledger)


def _topo(n: int, ring: bool) -> Topology:
    nodes = [Node(id=f"n{i}", project_id="p", name=f"n{i}",
                  interfaces=[Interface(id=f"n{i}-e{k}", node_id=f"n{i}", name=f"e{k}") for k in (0, 1)])
             for i in range(n)]
    pairs = [(i, i + 1) for i in range(n - 1)] + ([(n - 1, 0)] if ring else [])
    links = [Link(id=f"l{i}", project_id="p", a_iface=f"n{a}-e1", b_iface=f"n{b}-e0", bandwidth=100, delay=2.0 + i)
             for i, (a, b) in enumerate(pairs)]
    return Topology(project=Project(id="p", name="p"), nodes=nodes, links=links)


SIM = {"sim_line5_seed0": (_topo(5, False), 0), "sim_ring6_seed9": (_topo(6, True), 9)}


def _run_sim(name: str) -> dict:
    topo, seed = SIM[name]
    sim, _ = build_simulation(topo, seed=seed)
    trace = _capture(sim.scheduler)
    ledger = Ledger().attach(sim.scheduler)
    sim.run()
    return _summary(trace, ledger)


SCENARIOS = {**{k: (lambda k=k: _run_lab(k)) for k in LAB}, **{k: (lambda k=k: _run_sim(k)) for k in SIM}}


def test_regen_or_fixture_present():
    if os.environ.get("K0_REGEN"):
        FIXTURE.write_text(json.dumps({k: f() for k, f in sorted(SCENARIOS.items())}, indent=1, sort_keys=True) + "\n")
    assert FIXTURE.exists()


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_golden_trace(name):
    golden = json.loads(FIXTURE.read_text())[name]
    got = SCENARIOS[name]()
    assert got["events"] > 10, "scenario must exercise real traffic"
    assert got["head"] == golden["head"]
    assert got["trace_sha256"] == golden["trace_sha256"]
    assert got["ledger_hash"] == golden["ledger_hash"] and got["events"] == golden["events"]


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_in_process_repeat_identical(name):
    assert SCENARIOS[name]() == SCENARIOS[name]()
