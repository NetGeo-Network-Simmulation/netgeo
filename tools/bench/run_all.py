"""B1/B3 driver: one subprocess per size (clean peak RSS). 10k only if 1k finished < 120 s.
usage (from backend/): python ../tools/bench/run_all.py OUT.jsonl"""
import json
import subprocess
import sys
from pathlib import Path

K = str(Path(__file__).with_name("run_kernel.py"))


def run(n: int, *extra: str) -> dict:
    r = subprocess.run([sys.executable, K, str(n), *extra], capture_output=True, text=True, check=True)
    row = json.loads(r.stdout.splitlines()[-1])
    print(json.dumps(row), flush=True)
    return row


out = open(sys.argv[1], "w")
for n in (10, 100, 1000, 10000):
    if n == 10000 and wall_1k >= 120:
        print("skip 10000: 1k took", wall_1k, flush=True)
        break
    row = run(n)
    out.write(json.dumps(row) + "\n")
    wall_1k = row["wall_s"] if n == 1000 else 0
for n in (100, 1000):  # profiled runs on a smaller cap (cProfile ~2x overhead)
    out.write(json.dumps(run(n, "--profile", "--max-events", "60000")) + "\n")
    out.flush()
