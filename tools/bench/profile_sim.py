"""Phase-2 hot-path profile of the SIM kernel (no product code touched).

usage (from backend/): python ../tools/bench/profile_sim.py {ospf|ping|flap} N [--budget 100000] [--profile] [--out f.json]
One scenario x one size per process. Prints one JSON line; with --profile it embeds ranked rows + group totals.
Warm-up (not profiled): ping/flap run to convergence (N<=100: 8 sim-s) or a 40k-event storm (N>=1000, OSPF
cannot converge inside the event cap, so ping/flap there measure the loaded start-up storm, see report).
"""
from __future__ import annotations

import argparse, cProfile, json, pstats, random, resource, sys, time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).resolve().parents[2] / "backend")]
from topology import build, edges  # noqa: E402
from engine.events import EventType, SimEvent  # noqa: E402

GROUPS = (  # first match wins; path fragment -> group
    ("engine/scheduler.py", "scheduler"), ("engine/events.py", "scheduler"), ("_heapq", "scheduler"),
    ("engine/ledger.py", "ledger hashing"), ("_hashlib", "ledger hashing"), ("hashlib", "ledger hashing"),
    ("netstack/routing.py", "routing table / SPF"),
    ("netstack/frames.py", "packet build/parse"), ("netstack/pcapng.py", "packet build/parse"),
    ("engine/packet.py", "packet build/parse"), ("netstack/addr.py", "packet build/parse"),
    ("ipaddress.py", "packet build/parse"), ("struct", "packet build/parse"),
    ("protocols/", "protocol handlers"), ("netstack/", "protocol handlers"),
    ("json", "serialization/WS"), ("app/", "serialization/WS"),
)


def group(k: tuple) -> str:
    fn, _, name = k
    low = name.lower().replace("ospf", "")
    if "spf" in low or "dijkstra" in low:
        return "routing table / SPF"
    for frag, g in GROUPS:
        if frag in fn or (fn == "~" and frag in name):
            return g
    return "builtins/stdlib other" if fn == "~" or "/lib/python" in fn else "other"


def ev(net, node, fn):
    net.scheduler.schedule_after(fn[0], SimEvent(time=0.0, type=EventType.TIMER, handler=fn[1], node_id=node))


def workload(net, kind: str, n: int) -> None:
    rng = random.Random(7)
    rs = [net.devices[f"r{i}"] for i in range(n)]
    es = edges(n, 1)

    def ip_of(r):
        return str(next(iter(r.interfaces.values())).ip.ip)
    if kind == "ping":
        pairs = [(rng.randrange(n), rng.randrange(n)) for _ in range(min(n, 200))] if n <= 100 else \
                [es[rng.randrange(len(es))] for _ in range(200)]  # adjacent pairs: no routing needed
        for a, b in pairs:
            if a != b:
                net.ping(rs[a].name, ip_of(rs[b]), count=50, interval=0.02, run_after=False)
        for _ in range(20):
            a, b = rng.randrange(n), rng.randrange(n)
            if a != b:
                net.traceroute(rs[a].name, ip_of(rs[b]), max_hops=16, run_after=False)
    elif kind == "flap":
        links = rng.sample(sorted(net.attachments), max(5, n // 20))
        for cyc in range(4):
            for lid in links:  # down 4.5 s (> OSPF dead interval 4 s), up 2 s, 4 cycles
                t0 = cyc * 6.5 + rng.random() * 0.5
                ev(net, "", (t0, lambda _c, _e, l=lid: net.set_link_state(l, False)))
                ev(net, "", (t0 + 4.5, lambda _c, _e, l=lid: net.set_link_state(l, True)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=("ospf", "ping", "flap"))
    ap.add_argument("n", type=int)
    ap.add_argument("--budget", type=int, default=100_000)
    ap.add_argument("--profile", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    net = build(a.n)
    if a.kind != "ospf":
        net.run_for(8.0, max_events=40_000) if a.n <= 100 else net.run(max_events=40_000)
        workload(net, a.kind, a.n)
    pr = cProfile.Profile() if a.profile else None
    e0, t0 = net.scheduler.dispatched, time.perf_counter()
    if pr:
        pr.enable()
    net.run_for(30.0 if a.kind == "flap" else 12.0, max_events=a.budget)
    if pr:
        pr.disable()
    wall = time.perf_counter() - t0
    done = net.scheduler.dispatched - e0
    out = {"kind": a.kind, "nodes": a.n, "profiled": a.profile, "events": done, "wall_s": round(wall, 2),
           "ev_per_s": round(done / wall), "sim_now": round(net.now, 2), "ledger_hash": net.ledger.hash(),
           "ledger_seq": net.ledger.seq, "rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)}
    if pr:
        st = pstats.Stats(pr).stats
        tot = sum(v[2] for v in st.values())
        g_self: dict[str, float] = {}
        for k, v in st.items():
            g_self[group(k)] = g_self.get(group(k), 0) + v[2]
        out["total_self_s"] = round(tot, 2)
        out["group_self_pct"] = {k: round(100 * v / tot, 1) for k, v in sorted(g_self.items(), key=lambda x: -x[1])}
        row = lambda k, v: {"fn": f"{Path(k[0]).name}:{k[1]}({k[2]})", "group": group(k), "calls": v[1],
                            "self_pct": round(100 * v[2] / tot, 2), "cum_pct": round(100 * v[3] / tot, 2)}
        out["top_self"] = [row(k, v) for k, v in sorted(st.items(), key=lambda kv: -kv[1][2])[:25]]
        out["top_cum"] = [row(k, v) for k, v in sorted(st.items(), key=lambda kv: -kv[1][3])[:40]]
    s = json.dumps(out)
    if a.out:
        Path(a.out).write_text(s)
    print(s[:300])


main()
