"""K1: Kernel contract on PythonKernel; golden fixtures are the ground truth."""
from __future__ import annotations

import json

import pytest

from engine.events import EventType, SimEvent
from engine.kernel import PythonKernel, ReplayUnsupported, get_kernel_factory
from engine.scheduler import Scheduler
from tests.test_kernel_golden import FIXTURE, LAB


def _scenario(name):
    until = LAB[name]()[1]

    def build(seed):  # start() only schedules; nothing dispatches before the kernel attaches
        net = LAB[name]()[0]
        net.start()
        return net.scheduler
    return build, until


@pytest.mark.parametrize("name", ["lab_ospf_pair", "lab_ospf_lan_dr", "lab_bgp_pair"])
def test_run_matches_golden_and_checkpoint_replay_roundtrip(name):
    golden = json.loads(FIXTURE.read_text())[name]
    scen, until = _scenario(name)
    k = PythonKernel()
    k.initialize(scen)
    assert k.step(until=until, max_events=500_000).stopped_reason in {"horizon", "empty"}
    assert (k.dispatched, k.trace_hash) == (golden["events"], golden["ledger_hash"])
    snap = k.checkpoint()
    k.replay(snap)
    assert (k.dispatched, k.trace_hash) == (golden["events"], golden["ledger_hash"])
    k.replay(snap, until_seq=snap.dispatched // 2)  # partial replay stops exactly at the cut
    assert k.dispatched == snap.dispatched // 2


def test_step_ordering_time_type_seq_and_reasons():
    def build(seed):
        return Scheduler()
    k = PythonKernel()
    k.initialize(build)
    seen: list[tuple[float, str]] = []
    for t, ty in [(1.0, EventType.TIMER), (1.0, EventType.LINK_UP), (0.5, EventType.TIMER), (1.0, EventType.TIMER)]:
        ids = k.schedule_event(SimEvent(t, ty, handler=lambda c, e: seen.append((e.time, e.type.name, e._seq))))
    assert ids == 3
    assert k.step(max_events=1).stopped_reason == "max_events"
    assert k.step(until=0.9).stopped_reason == "horizon"
    r = k.step()
    assert r.stopped_reason == "empty" and r.dispatched == 3
    # same time: lower type first (LINK_UP before TIMER), then FIFO by seq
    assert seen == [(0.5, "TIMER", 2), (1.0, "LINK_UP", 1), (1.0, "TIMER", 0), (1.0, "TIMER", 3)]
    assert k.collect_metrics() == {"now": 1.0, "pending_events": 0.0, "events_dispatched": 4.0}


def test_injected_event_replays_and_cap():
    k = PythonKernel()
    k.initialize(lambda seed: Scheduler())
    hits = []
    k.schedule_event(SimEvent(1.0, EventType.TIMER, handler=lambda c, e: hits.append(1)))
    k.step()
    k.schedule_event(SimEvent(2.0, EventType.TIMER, handler=lambda c, e: hits.append(2)))
    k.step()
    snap = k.checkpoint()
    hits.clear()
    k.replay(snap)
    assert hits == [1, 2] and k.trace_hash == snap.trace_hash
    k.set_dispatch_cap(1)
    k.replay(snap, until_seq=0)
    assert k.dispatched == 0


def test_registry_and_errors():
    assert isinstance(get_kernel_factory()(), PythonKernel)
    assert isinstance(get_kernel_factory("python")(), PythonKernel)
    with pytest.raises(ValueError):
        get_kernel_factory("rust")
    with pytest.raises(RuntimeError):
        PythonKernel().step()
    with pytest.raises(ReplayUnsupported):
        PythonKernel().replay(PythonKernel_snap())


def PythonKernel_snap():
    from engine.kernel import KernelSnapshot
    return KernelSnapshot(0, 0, 0.0, "", ())
