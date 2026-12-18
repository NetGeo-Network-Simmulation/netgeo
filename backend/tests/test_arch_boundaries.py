"""K6 architecture boundary lint: product code reaches the DES core only through ``engine.kernel``.

Fails when a file outside the allowlist imports the Scheduler or touches ``.scheduler`` / ``.ledger``
directly. Add to the allowlist only with a reason.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN = ("app", "engine")

# path prefix -> reason it may use the Scheduler directly
ALLOW = {
    "engine/kernel/": "the seam itself wraps Scheduler/Ledger",
    "engine/scheduler.py": "defines it",
    "engine/ledger.py": "Ledger.attach() type-hints Scheduler",
    "engine/__init__.py": "public re-export",
    "engine/netstack/": "event handlers schedule follow-ups via net.scheduler.schedule_after (handlers run inside the kernel)",
    "engine/runtime.py": "flow-sim node handler schedules follow-ups via sim.scheduler.schedule_after",
    "engine/simulation.py": "builds the Scheduler in the kernel scenario lambda; exposes the alias for runtime.py",
}
IMPORT = re.compile(r"^\s*(from engine\.scheduler import|import engine\.scheduler|from engine import .*\bScheduler\b)", re.MULTILINE)
ATTR = re.compile(r"\.(scheduler|ledger)\b(?!\s*\()")


def _violations(pattern: re.Pattern[str]) -> list[str]:
    bad = []
    for top in SCAN:
        for f in (ROOT / top).rglob("*.py"):
            rel = f.relative_to(ROOT).as_posix()
            if any(rel.startswith(p) for p in ALLOW):
                continue
            if pattern.search(f.read_text(encoding="utf-8")):
                bad.append(rel)
    return sorted(bad)


def test_scheduler_not_imported_outside_kernel_seam() -> None:
    assert _violations(IMPORT) == []


def test_scheduler_ledger_not_touched_outside_kernel_seam() -> None:
    assert _violations(ATTR) == []


def test_lint_detects_a_violation() -> None:
    assert IMPORT.search("from engine.scheduler import Scheduler")
    assert ATTR.search("lab.net.scheduler.queue")
    assert not ATTR.search("kernel.pending")
