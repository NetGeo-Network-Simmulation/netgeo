"""Deterministic /29 subnet allocation for point-to-point emulation links.

One link = one podman network = one /29 out of a private range. The subnet is
derived from a hash of the link id so the same link always gets the same
addresses on every call. This exists because netavark's own IPAM reassigns
addresses across container restarts (proven in the N-2/N-3 spike) — the
adaptor must hand podman an explicit subnet + IP per endpoint, never let it
pick.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable

_BASE = (10 << 24) | (201 << 16)  # 10.201.0.0
_NUM_SUBNETS = 1 << 13  # 13 bits of subnet index leave 3 bits for the /29 host part


def link_subnet(link_id: str) -> tuple[str, str, str, str]:
    """Return ``(cidr, gateway, ip_a, ip_b)`` for ``link_id``'s dedicated /29.

    A /30 only has 2 usable host addresses (offset 0 = network, offset 3 =
    broadcast) — not enough for a bridge gateway plus two container IPs, so
    this needs a /29 (6 usable, offsets 1-6) instead.

    ponytail: hash-mod allocation, not a collision-proof registry — a clash
    across 2**13 slots is not worth guarding against at lab scale. Replace
    with a real allocation table if link counts ever get there.
    """
    idx = int.from_bytes(hashlib.sha256(link_id.encode()).digest()[:2], "big") % _NUM_SUBNETS
    base = _BASE + idx * 8

    def _ip(offset: int) -> str:
        n = base + offset
        return f"{(n >> 24) & 0xFF}.{(n >> 16) & 0xFF}.{(n >> 8) & 0xFF}.{n & 0xFF}"

    return f"{_ip(0)}/29", _ip(1), _ip(2), _ip(3)


_SEG_BASE = (10 << 24) | (202 << 16)  # 10.202.0.0/16, disjoint from the per-link range
_SEG_END = _SEG_BASE + (1 << 16)


def _dotted(n: int) -> str:
    return f"{(n >> 24) & 0xFF}.{(n >> 16) & 0xFF}.{(n >> 8) & 0xFF}.{n & 0xFF}"


def segment_plan(ovs_ids: Iterable[str], links: Iterable[tuple[str, str, str]]) -> dict[tuple[str, str], str]:
    """Shared-subnet plan for OVS L2 domains.

    ``links`` is ``(link_id, node_a, node_b)``. OVS nodes joined to each other are
    one broadcast segment; every non-OVS endpoint hanging off it is one segment
    member. Returns ``{(node_id, link_id): "ip/prefix"}`` for those members.

    Each segment gets one subnet sized for its member count (smallest block with
    that many hosts, min /30) from 10.202.0.0/16, allocated in sorted-segment
    order; members take hosts in (node_id, link_id) order. No hashing, and
    nothing depends on set/dict iteration order, so a topology always yields the
    same plan. Links with no OVS end are not in the plan: they keep their /29.
    """
    ovs = set(ovs_ids)
    links = list(links)
    adj: dict[str, list[str]] = defaultdict(list)
    for _, a, b in links:
        if a in ovs and b in ovs:
            adj[a].append(b)
            adj[b].append(a)
    segment: dict[str, str] = {}  # ovs node -> smallest ovs id in its chain
    for root in sorted(ovs):
        if root in segment:
            continue
        segment[root] = root
        stack = [root]
        while stack:
            for m in adj[stack.pop()]:
                if m not in segment:
                    segment[m] = root
                    stack.append(m)
    members: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for link_id, a, b in links:
        if (a in ovs) != (b in ovs):
            switch, other = (a, b) if a in ovs else (b, a)
            members[segment[switch]].append((other, link_id))
    plan: dict[tuple[str, str], str] = {}
    cursor = _SEG_BASE
    for root in sorted(members):
        ends = sorted(members[root])
        size = 4
        while size - 2 < len(ends):
            size *= 2
        cursor = -(-cursor // size) * size  # align up to the block size
        if cursor + size > _SEG_END:
            raise ValueError("too many OVS segment endpoints for the 10.202.0.0/16 pool")
        for host, end in enumerate(ends, 1):
            plan[end] = f"{_dotted(cursor + host)}/{33 - size.bit_length()}"
        cursor += size
    return plan


if __name__ == "__main__":
    a = link_subnet("link-1")
    b = link_subnet("link-2")
    assert a != b
    assert link_subnet("link-1") == a  # deterministic
    print("ok", a, b)
