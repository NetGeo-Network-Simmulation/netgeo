"""RouteTable (prefix-indexed v4 RIB) must answer exactly like the linear ``_lpm`` scan."""
from __future__ import annotations

import random
from ipaddress import IPv4Address, IPv4Network

from engine.netstack.routing import Route, Router, _lpm


def test_indexed_lookup_matches_linear_scan_under_mutation():
    rng = random.Random(5)
    r = Router("r")
    nets = [IPv4Network((rng.getrandbits(32), n), strict=False) for n in (0, 8, 16, 24, 24, 30, 32) for _ in range(6)]
    nhs = [IPv4Address(f"192.0.2.{i}") for i in range(1, 5)]
    for step in range(400):
        op = rng.random()
        route = Route(rng.choice(nets), rng.choice(nhs), None, rng.choice(("static", "ospf", "ebgp")),
                      rng.choice((0, 0, 10)))
        if op < 0.5:
            r.install_route(route)
        elif op < 0.7:
            r.routes.append(route)            # external in-place mutation
        elif op < 0.8:
            r.withdraw_routes(rng.choice(("static", "ospf", "ebgp")))
        elif op < 0.9 and r.routes:
            del r.routes[rng.randrange(len(r.routes))]
        else:
            r.routes = [x for x in r.routes if rng.random() < 0.9]   # reassignment
        for _ in range(10):
            base = rng.choice(nets)
            dst = IPv4Address(int(base.network_address) | rng.getrandbits(32 - base.prefixlen))
            key = rng.randbytes(13) if rng.random() < 0.5 else None
            assert r.lookup(dst, key) is _lpm(list(r.routes), dst, key), step
