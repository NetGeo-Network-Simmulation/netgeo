"""Deterministic OSPF topology generator for the kernel bench (B1): n routers, seeded random tree + ~n/10 chords."""
from __future__ import annotations

import hashlib
import random
from ipaddress import IPv4Address

from engine.netstack import Network
from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.routing import Router

SIZES = (10, 100, 1000, 10000)


def edges(n: int, seed: int) -> list[tuple[int, int]]:
    rng = random.Random(seed)
    es = [(rng.randrange(i), i) for i in range(1, n)]
    seen = set(es)
    for _ in range(n // 10):
        a, b = sorted(rng.sample(range(n), 2)) if n > 1 else (0, 0)
        if a != b and (a, b) not in seen:
            seen.add((a, b))
            es.append((a, b))
    return es


def fingerprint(n: int, seed: int) -> str:
    return hashlib.sha256(repr(edges(n, seed)).encode()).hexdigest()


def build(n: int, seed: int = 1, hello: float = 1.0) -> Network:
    """Routers r0..r{n-1}, one /30 per edge (10.0.0.0/8 holds 2M links), OSPF area 0 on every port."""
    net = Network(seed=seed)
    rs = [net.add_device(Router(f"r{i}")) for i in range(n)]
    ports: list[dict[str, int]] = [{} for _ in range(n)]
    for k, (a, b) in enumerate(edges(n, seed)):
        base = int(IPv4Address("10.0.0.0")) + 4 * k
        ifs = []
        for off, r, i in ((1, rs[a], a), (2, rs[b], b)):
            name = f"eth{len(ports[i])}"
            ports[i][name] = 0
            ifs.append(net.add_iface(r, name, [f"{IPv4Address(base + off)}/30"]))
        net.connect(f"l{k}", *ifs)
    for i, r in enumerate(rs):
        OspfProcess(r, router_id=str(IPv4Address(i + 1)), hello_interval=hello, areas=ports[i])
    return net
