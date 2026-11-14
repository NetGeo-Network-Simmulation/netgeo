"""B2 container path: N FRR nodes through NetGeo's own EmulLabManager (serial spawn+wire), OSPF chain, teardown.

usage (from backend/): python ../tools/bench/containers.py 2 10 25 50      one JSON line per size
Needs rootless podman, the pinned FRR image already local (never pulled) and a podman REST socket; starts an
ephemeral `podman system service` itself when the socket is absent (stopped again at exit).
Aborts a size when MemAvailable < 2 GiB. Verifies containers/networks are back to the pre-run state.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
os.environ.setdefault("MAX_EMUL_NODES_PER_PROJECT", "100")
os.environ.setdefault("EMUL_RAM_BUDGET_MB", "100000")  # bench raises the product quotas (10 nodes / 1536 MB)

from app.models import Interface, Link, Node, NodeMode, Project, Topology  # noqa: E402
from app.services.emul_lab import EmulLabManager  # noqa: E402
from engine.emulation.ip_alloc import link_subnet  # noqa: E402
from engine.emulation.kinds import KINDS  # noqa: E402
from engine.emulation.podman_adaptor import SOCKET_PATH, socket_reachable  # noqa: E402


def podman(*a: str) -> str:
    return subprocess.run(["podman", *a], capture_output=True, text=True).stdout


def state() -> tuple[list[str], list[str]]:
    f = lambda out: sorted(x for x in out.split() if x.startswith("netgeo-"))  # others belong to the user
    return f(podman("ps", "-a", "--format", "{{.Names}}")), f(podman("network", "ls", "--format", "{{.Name}}"))


def netgeo_conmon() -> list[int]:
    out = []
    for d in Path("/proc").glob("[0-9]*"):
        try:
            c = (d / "cmdline").read_bytes()
        except OSError:
            continue
        if c.startswith(b"/usr/bin/conmon") and b"\0-n\0netgeo-" in c:
            out.append(int(d.name))
    return out


def mem_avail_gb() -> float:
    return int(next(l for l in open("/proc/meminfo") if l.startswith("MemAvailable")).split()[1]) / 2**20


def cpu_s(pid: int) -> float:
    f = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")


def topo(n: int) -> Topology:
    ids, used = [], set()
    for i in range(n - 1):  # hash-mod /29 allocation can collide: pick link ids with a free subnet
        k = 0
        while (c := link_subnet(f"b{i}-{k}")[0]) in used:
            k += 1
        used.add(c)
        ids.append(f"b{i}-{k}")
    nodes = [Node(id=f"n{i}", project_id="bench", name=f"n{i}", nos="frr", mode=NodeMode.emul,
                  interfaces=[Interface(id=f"n{i}-e{k}", node_id=f"n{i}", name=f"eth{k}") for k in (0, 1)])
             for i in range(n)]
    links = [Link(id=ids[i], project_id="bench", a_iface=f"n{i}-e1", b_iface=f"n{i + 1}-e0") for i in range(n - 1)]
    return Topology(project=Project(id="bench", name="bench", mode="pure-emul"), nodes=nodes, links=links)


def frr_conf(i: int, ifaces: dict[str, str]) -> str:
    s = f"frr defaults traditional\nhostname n{i}\n!\n"
    s += "".join(f"interface {n}\n ip ospf hello-interval 1\n ip ospf dead-interval 4\n!\n" for n in ifaces)
    s += f"router ospf\n ospf router-id 10.255.0.{i + 1}\n"
    s += "".join(f" network {c} area 0\n" for c in ifaces.values()) + "!\nline vty\n!\n"
    return s


def iface_for(container, ip: str) -> str:
    for _ in range(20):
        _, (out, _e) = container.exec_run(["sh", "-c", f"ip -o -4 addr show | grep ' {ip}/'"], demux=True)
        if (out or b"").strip():
            return out.decode().split()[1]
        time.sleep(0.3)
    raise RuntimeError(f"no iface for {ip}")


def full_count(container) -> int:
    _, (out, _e) = container.exec_run(["vtysh", "-c", "show ip ospf neighbor"], demux=True)
    return sum("Full/" in l for l in (out or b"").decode().splitlines())


def manual_apply(c, conf: str) -> None:
    import io
    import tarfile
    c.restart()
    for _ in range(40):
        if "ospfd" in (c.exec_run(["vtysh", "-c", "show daemons"], demux=True)[1][0] or b"").decode():
            break
        time.sleep(0.5)
    time.sleep(2)
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as tar:
        d = conf.encode()
        ti = tarfile.TarInfo("frr.conf")
        ti.size = len(d)
        tar.addfile(ti, io.BytesIO(d))
    c.put_archive("/etc/frr", b.getvalue())
    c.exec_run(["sh", "-c", "chown frr:frr /etc/frr/frr.conf; touch /etc/frr/vtysh.conf"])
    c.exec_run(["vtysh", "-b"])


async def one(n: int, svc_pid: int) -> dict:
    if mem_avail_gb() < 2:
        return {"nodes": n, "aborted": f"MemAvailable {mem_avail_gb():.1f} GiB < 2"}
    mgr, t = EmulLabManager(), topo(n)
    out: dict = {"nodes": n}
    c0, s0, w0 = time.process_time(), cpu_s(svc_pid), time.perf_counter()
    try:
        adaptor = await mgr._get(t)  # product path: serial spawn of every node, then one network per link
        out["cold_start_s"] = round(time.perf_counter() - w0, 2)
        out["per_node_s"] = round(out["cold_start_s"] / n, 2)
        out["python_cpu_s_startup"] = round(time.process_time() - c0, 2)
        out["podman_service_cpu_s_startup"] = round(cpu_s(svc_pid) - s0, 2)
        if os.environ.get("BENCH_STARTUP_ONLY"):
            stats = json.loads(podman("stats", "--no-stream", "--format", "json") or "[]")
            mem = [x for x in stats if x.get("name", "").startswith("netgeo-")]
            out["rss_mb_per_container"] = round(sum(_mb(x["mem_usage"]) for x in mem) / max(len(mem), 1), 1)
            out["startup_only"] = True
            return out
        # configure: enable ospfd (daemons file) then the product push_config (restart + vtysh -b), in parallel
        t1 = time.perf_counter()
        confs = {}
        for i in range(n):
            c = adaptor._owned_container(f"n{i}")
            c.exec_run(["sed", "-i", "s/^ospfd=no/ospfd=yes/", "/etc/frr/daemons"])
            ifaces = {}
            for link in t.links:
                if link.a_iface == f"n{i}-e1":
                    ifaces[iface_for(c, link_subnet(link.id)[2])] = link_subnet(link.id)[0]
                if link.b_iface == f"n{i}-e0":
                    ifaces[iface_for(c, link_subnet(link.id)[3])] = link_subnet(link.id)[0]
            confs[i] = frr_conf(i, ifaces)
        res = await asyncio.gather(*(adaptor.push_config(f"n{i}", confs[i]) for i in range(n)), return_exceptions=True)
        bad = [i for i, r in enumerate(res) if isinstance(r, Exception)]
        out["product_push_failed"] = f"{len(bad)}/{n}: {res[bad[0]]!r}"[:160] if bad else "0"
        # fallback (as tests/test_oracle_ospf.py): restart, let every daemon (ospfd included) come up, `vtysh -b`
        await asyncio.gather(*(asyncio.to_thread(manual_apply, adaptor._get_client().containers.get(f"netgeo-n{i}"), confs[i]) for i in bad))
        out["configure_s"] = round(time.perf_counter() - t1, 2)
        t2, want = time.perf_counter(), 2 * (n - 1)
        cs = [adaptor._get_client().containers.get(f"netgeo-n{i}") for i in range(n)]
        while time.perf_counter() - t2 < 120:
            got = sum(await asyncio.gather(*(asyncio.to_thread(full_count, c) for c in cs)))
            if got >= want:
                break
            await asyncio.sleep(2)
        out["ospf_full_s"] = round(time.perf_counter() - t2, 1) if got >= want else None
        out["adjacencies_full"] = f"{got}/{want}"
        stats = json.loads(podman("stats", "--no-stream", "--format", "json") or "[]")
        mem = [s for s in stats if s.get("name", "").startswith("netgeo-")]
        out["rss_mb_per_container"] = round(sum(_mb(s["mem_usage"]) for s in mem) / max(len(mem), 1), 1)
        out["container_cpu_s_total"] = round(sum(_dur(s.get("cpu_time", "0s")) for s in mem), 2)
        out["python_cpu_s_total"] = round(time.process_time() - c0, 2)
        out["podman_service_cpu_s_total"] = round(cpu_s(svc_pid) - s0, 2)
        out["wall_s_total"] = round(time.perf_counter() - w0, 1)
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"[:300]
    finally:
        t3 = time.perf_counter()
        await mgr.destroy("bench")
        mgr.release_lease()
        out["teardown_s"] = round(time.perf_counter() - t3, 2)
        time.sleep(2)
        left = netgeo_conmon()  # exec-session conmon processes that outlive their container (observed leak)
        out["leaked_conmon_after_teardown"] = len(left)
        for pid in left:
            os.kill(pid, 15)
    return out


def _mb(s: str) -> float:
    v, u = s.split("/")[0].strip(), 1.0
    for suf, m in (("GiB", 1024), ("MiB", 1), ("KiB", 1 / 1024), ("MB", 1), ("kB", 1 / 1024), ("B", 1 / 2**20)):
        if v.endswith(suf):
            return float(v[: -len(suf)]) * m
    return 0.0


def _dur(s: str) -> float:  # "1.234s" / "12ms" / "1m2.3s"
    s = s.strip()
    tot, num = 0.0, ""
    for ch in s:
        if ch.isdigit() or ch == ".":
            num += ch
        elif num:
            pass
    import re
    for v, u in re.findall(r"([\d.]+)(ms|us|µs|s|m|h)", s):
        tot += float(v) * {"ms": 1e-3, "us": 1e-6, "µs": 1e-6, "s": 1, "m": 60, "h": 3600}[u]
    return tot


def main() -> None:
    if not os.path.exists("/run/user/%d/podman" % os.getuid()) and "podman" not in podman("--version"):
        raise SystemExit("no podman")
    if not podman("image", "exists", KINDS["frr"].image) and subprocess.run(
            ["podman", "image", "exists", KINDS["frr"].image]).returncode:
        raise SystemExit("FRR image not local; not pulling")
    svc = None
    if not socket_reachable():
        Path(SOCKET_PATH).parent.mkdir(parents=True, exist_ok=True)
        svc = subprocess.Popen(["podman", "system", "service", "--time=0", f"unix://{SOCKET_PATH}"])
        for _ in range(50):
            if socket_reachable():
                break
            time.sleep(0.2)
    pre = state()
    pid = svc.pid if svc else int(podman("info", "--format", "{{.Host.ConmonPath}}") and os.getpid())
    try:
        for n in map(int, sys.argv[1:] or ["2", "10"]):
            print(json.dumps(asyncio.run(one(n, pid))), flush=True)
    finally:
        post = state()
        print(json.dumps({"state_restored": post == pre, "pre": pre, "post": post}))
        if svc:
            svc.terminate()
            svc.wait(10)
            Path(SOCKET_PATH).unlink(missing_ok=True)


main()
