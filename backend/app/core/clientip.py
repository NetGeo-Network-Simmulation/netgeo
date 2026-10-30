"""Real client address for rate limiting and audit logs.

The TCP peer is the only trustworthy address, so proxy headers count ONLY when the
peer is in ``NETGEO_TRUSTED_PROXIES`` (comma-separated IPs/CIDRs, default empty =
never). Behind the docker/nginx gateway the peer is always the gateway, so without
this every client would share one rate-limit key.
"""
from __future__ import annotations

import ipaddress
import os
from collections.abc import Mapping
from functools import lru_cache

from app.core.config import get_settings


@lru_cache(maxsize=8)
def _networks(raw: str) -> tuple:
    nets = []
    for part in raw.split(","):
        if part.strip():
            try:
                nets.append(ipaddress.ip_network(part.strip(), strict=False))
            except ValueError:
                continue  # a typo must not trust more than intended
    return tuple(nets)


def _trusted(addr: str, nets: tuple) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    return any(ip in n for n in nets if n.version == ip.version)


def client_ip(peer: str | None, headers: Mapping[str, str]) -> str:
    """Peer address, or the right-most untrusted ``X-Forwarded-For`` hop when the
    peer is a trusted proxy (``X-Real-IP`` if there is no XFF)."""
    peer = peer or "unknown"
    raw = os.environ.get("NETGEO_TRUSTED_PROXIES")
    if raw is None:
        raw = get_settings().NETGEO_TRUSTED_PROXIES
    nets = _networks(raw)
    if not nets or not _trusted(peer, nets):
        return peer
    hops = [h.strip() for h in headers.get("x-forwarded-for", "").split(",") if h.strip()]
    if not hops and headers.get("x-real-ip", "").strip():
        hops = [headers["x-real-ip"].strip()]
    for hop in reversed(hops):
        try:
            ipaddress.ip_address(hop.split("%")[0])
        except ValueError:
            return peer  # garbage in the chain: do not let it pick the key
        if not _trusted(hop, nets):
            return hop
    return peer


def request_ip(request) -> str:
    return client_ip(request.client.host if request.client else None, request.headers)
