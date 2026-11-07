"""PythonKernel: thin wrapper over the existing Scheduler + EventQueue + Ledger (behaviour unchanged)."""
from __future__ import annotations

from engine.ledger import Ledger
from engine.scheduler import Scheduler

from .contract import (
    EventSpec,
    KernelSnapshot,
    ReplayUnsupported,
    ScenarioSpec,
    StepResult,
)


class PythonKernel:
    name = "python"

    def __init__(self) -> None:
        self._sched: Scheduler | None = None
        self._ledger: Ledger | None = None
        self._scenario: ScenarioSpec | None = None
        self._seed = 0
        self._injected: list[tuple[int, EventSpec]] = []

    def initialize(self, scenario: ScenarioSpec, *, seed: int = 0) -> None:
        self._scenario, self._seed, self._injected = scenario, seed, []
        self._sched = scenario(seed)
        # own Ledger: same observer feed as the world's, so hash == the world's Ledger hash
        self._ledger = Ledger().attach(self._sched)

    @property
    def _s(self) -> Scheduler:
        if self._sched is None:
            raise RuntimeError("kernel not initialized")
        return self._sched

    @property
    def scheduler(self) -> Scheduler:
        """Public accessor for handler code that schedules follow-ups (``schedule_after``); Python kernel only."""
        return self._s

    @property
    def ledger(self) -> Ledger:
        assert self._ledger is not None
        return self._ledger

    def schedule_event(self, ev: EventSpec) -> int:
        self._injected.append((self._s.dispatched, ev))
        self._s.schedule(ev)
        return ev._seq

    def step(self, until: float | None = None, max_events: int | None = None) -> StepResult:
        s = self._s
        n = s.run(until=until, max_events=max_events)
        if max_events is not None and n >= max_events:
            why = "max_events"
        elif s.dispatch_cap is not None and s.dispatched >= s.dispatch_cap:
            why = "cap"
        elif not s.queue:
            why = "empty"
        elif until is not None and s.queue.peek_time() > until:  # type: ignore[operator]
            why = "horizon"
        else:
            why = "stop"
        return StepResult(n, s.now, why)  # type: ignore[arg-type]

    @property
    def now(self) -> float:
        return self._s.now

    @property
    def dispatched(self) -> int:
        return self._s.dispatched

    @property
    def pending(self) -> int:
        return len(self._s.queue)

    @property
    def trace_hash(self) -> str:
        assert self._ledger is not None
        return self._ledger.hash()

    def collect_metrics(self) -> dict[str, float]:
        return {"now": self.now, "pending_events": float(self.pending),
                "events_dispatched": float(self.dispatched)}

    def checkpoint(self) -> KernelSnapshot:
        return KernelSnapshot(self._seed, self.dispatched, self.now, self.trace_hash, tuple(self._injected))

    def replay(self, snap: KernelSnapshot, *, until_seq: int | None = None) -> None:
        """Rebuild from the scenario, re-inject journaled events at their original positions, run to the snapshot."""
        if self._scenario is None:
            raise ReplayUnsupported("no scenario to replay")
        target = snap.dispatched if until_seq is None else min(until_seq, snap.dispatched)
        self.initialize(self._scenario, seed=snap.seed)
        for at, ev in snap.injected:
            if at > target:
                break
            if at > self.dispatched:
                self.step(max_events=at - self.dispatched)
            ev._seq = -1
            self.schedule_event(ev)
        if target > self.dispatched:
            self.step(max_events=target - self.dispatched)
        if until_seq is None and self.trace_hash != snap.trace_hash:
            raise ReplayUnsupported("replay diverged from snapshot (non-deterministic or emulated node)")

    def tail(self, from_seq: int = 0, limit: int = 500, type_prefix: str | None = None,
             node: str | None = None) -> list[dict]:
        assert self._ledger is not None
        return self._ledger.tail(from_seq, limit, type_prefix, node)

    def set_dispatch_cap(self, n: int | None) -> None:
        self._s.dispatch_cap = n
