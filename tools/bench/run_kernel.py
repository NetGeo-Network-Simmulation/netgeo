"""B1: run a generated topology on the kernel; print one JSON line (events/s, wall, peak RSS, queue, time split).

usage (from backend/): python ../tools/bench/run_kernel.py N [--sim-seconds 5] [--max-events 400000] [--profile]
Peak RSS is ru_maxrss of this process: run one size per process (the driver does).
"""
from __future__ import annotations

import argparse
import cProfile
import json
import pstats
import resource
import sys
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).resolve().parents[2] / "backend")]
from topology import build  # noqa: E402


def bucket(f: tuple) -> str:
    fn, _, name = f
    if fn.endswith(("engine/scheduler.py", "engine/events.py")) or "_heapq" in name:
        return "scheduler"
    return "ledger" if fn.endswith("engine/ledger.py") else "handlers"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("n", type=int)
    ap.add_argument("--sim-seconds", type=float, default=5.0)
    ap.add_argument("--max-events", type=int, default=150_000)
    ap.add_argument("--profile", action="store_true")
    a = ap.parse_args()
    t0 = time.perf_counter()
    net = build(a.n)
    build_s = time.perf_counter() - t0
    pr = cProfile.Profile() if a.profile else None
    t0 = time.perf_counter()
    if pr:
        pr.enable()
    done = net.run_for(a.sim_seconds, max_events=a.max_events)
    if pr:
        pr.disable()
    wall = time.perf_counter() - t0
    out = {"nodes": a.n, "profiled": a.profile, "build_s": round(build_s, 2), "events": done, "wall_s": round(wall, 3),
           "events_per_s": round(done / wall) if wall else 0, "sim_now": round(net.now, 3),
           "queue_pending": net.kernel.pending, "queue_stats": net.scheduler.queue.stats,
           "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)}
    if pr:
        st = pstats.Stats(pr).stats
        tot = sum(v[2] for v in st.values()) or 1.0
        share: dict[str, float] = {}
        for k, v in st.items():
            share[bucket(k)] = share.get(bucket(k), 0.0) + v[2]
        out["time_share_pct"] = {k: round(100 * v / tot, 1) for k, v in sorted(share.items())}
        top = sorted(st.items(), key=lambda kv: -kv[1][2])[:10]
        out["top10"] = [{"fn": f"{Path(k[0]).name}:{k[1]}({k[2]})", "calls": v[1], "tottime_pct": round(100 * v[2] / tot, 1)}
                        for k, v in top]
    print(json.dumps(out))


main()
