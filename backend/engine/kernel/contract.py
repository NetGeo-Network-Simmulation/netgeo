"""Kernel contract (K1): the narrow seam between the product and the DES core.

Ordering is TODAY's ``(time, int(EventType), seq)`` with ``event_id == seq`` (design risk #1): ``type``
participates in tie-breaking, so no implementation may "fix" it to ``(time, seq)`` -- that would shift
every Ledger/trace hash frozen by the K0 golden tests. A future Rust kernel must replicate it exactly.

Event classes: today every event is ``opaque`` (carries a Python handler, so only a Python kernel can run
it). A ``declarative`` kind (pure data: frame forward, timer, link delay -- the portable candidates) is
DEFERRED until benchmark B3 decides; K1 only records the need here and marks nothing.

``ScenarioSpec`` is a deterministic builder ``seed -> Scheduler`` that schedules the initial events and
dispatches none; it is what makes checkpoint/replay possible (handlers are closures, not data).
Emulated (podman) nodes cannot be replayed; implementations must raise ``ReplayUnsupported``.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from engine.events import SimEvent
from engine.ledger import Ledger
from engine.scheduler import Scheduler

ScenarioSpec = Callable[[int], Scheduler]
EventSpec = SimEvent


class ReplayUnsupported(RuntimeError):
    """The scenario cannot be replayed (e.g. contains emulated nodes)."""


@dataclass(frozen=True, slots=True)
class StepResult:
    dispatched: int
    now: float
    stopped_reason: Literal["empty", "horizon", "max_events", "cap", "stop"]


@dataclass(frozen=True, slots=True)
class KernelSnapshot:
    """Journal-based (pickle-free): seed + events injected after build + the position reached."""

    seed: int
    dispatched: int
    now: float
    trace_hash: str
    injected: tuple[tuple[int, SimEvent], ...]  # (dispatched count at injection, event)


class Kernel(Protocol):
    now: float
    dispatched: int
    pending: int
    trace_hash: str
    scheduler: Scheduler  # handlers schedule follow-ups through it; a non-Python kernel must supply an equivalent
    ledger: Ledger

    def initialize(self, scenario: ScenarioSpec, *, seed: int = 0) -> None: ...
    def schedule_event(self, ev: EventSpec) -> int: ...
    def step(self, until: float | None = None, max_events: int | None = None) -> StepResult: ...
    def collect_metrics(self) -> dict[str, float]: ...
    def checkpoint(self) -> KernelSnapshot: ...
    def replay(self, snap: KernelSnapshot, *, until_seq: int | None = None) -> None: ...
    def tail(self, from_seq: int = 0, limit: int = 500, type_prefix: str | None = None,
             node: str | None = None) -> list[dict]: ...
    def set_dispatch_cap(self, n: int | None) -> None: ...
