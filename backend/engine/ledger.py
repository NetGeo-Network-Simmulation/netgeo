"""Event ledger — deterministic record of every dispatched event.

Foundation for NG-SIM-01 (simulation-mode event list) and NG-NFR-01 (replay
determinism): attached as a plain scheduler observer, it keeps a ring buffer
of recent records for UIs and an *incremental* SHA-256 over the full event
stream so two runs can be compared byte-for-byte no matter how long they ran.
"""
from __future__ import annotations

import hashlib
from collections import deque
from typing import Any

from engine.events import SimEvent
from engine.scheduler import Scheduler


def _payload_fields(payload: Any) -> dict:
    """Rich per-frame fields when the event carries a FrameContext
    (duck-typed via ``ledger_fields`` to avoid importing the netstack)."""
    fields = getattr(payload, "ledger_fields", None)
    if callable(fields):
        return fields()
    return {"info": "" if payload is None else type(payload).__name__}


class Ledger:
    """Ring-buffered event records + incremental replay hash."""

    __slots__ = ("_hash", "records", "seq")

    def __init__(self, maxlen: int = 100_000) -> None:
        self.records: deque[dict] = deque(maxlen=maxlen)
        self.seq = 0
        self._hash = hashlib.sha256()

    def attach(self, scheduler: Scheduler) -> Ledger:
        scheduler.add_observer(self._on_event)
        return self

    def _on_event(self, now: float, event: SimEvent) -> None:
        # Hot path (one call per dispatched event): payload fields -- and with
        # them the one frame.summary() per event -- are computed once and
        # reused for both the record and the digest line.
        self.seq = seq = self.seq + 1
        t = round(now, 9)
        kind = event.type.name
        node = event.node_id or ""
        fields = _payload_fields(event.payload)
        record = {"seq": seq, "t": t, "type": kind, "node": node, **fields}
        self.records.append(record)
        self._hash.update(
            f'{seq}|{t:.9f}|{kind}|{node}|{fields.get("link", "")}|{fields.get("info", "")}\n'.encode()
        )

    def hash(self) -> str:
        """Hex digest over every event recorded so far (not just the ring)."""
        return self._hash.copy().hexdigest()

    def tail(
        self,
        from_seq: int = 0,
        limit: int = 500,
        type_prefix: str | None = None,
        node: str | None = None,
    ) -> list[dict]:
        """Records after ``from_seq``, oldest first, optionally filtered. A negative ``from_seq`` is the newest
        ``limit`` records (a live ledger view follows the run, R03)."""
        out: list[dict] = []
        for r in reversed(self.records) if from_seq < 0 else self.records:
            if r["seq"] <= from_seq:
                continue
            if type_prefix and not r["type"].startswith(type_prefix):
                continue
            if node and r["node"] != node:
                continue
            out.append(r)
            if len(out) >= limit:
                break
        return out[::-1] if from_seq < 0 else out
