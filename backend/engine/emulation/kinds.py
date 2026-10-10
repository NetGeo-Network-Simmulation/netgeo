"""Registry of NOS kinds emulation is allowed to spawn.

A kind not listed here does not exist as far as NetGeo is concerned — that is
the license guard, not a runtime blocklist (see test_kinds.py). EULA-gated
images (vJunos, SR Linux, cEOS-lab, cRPD, RouterOS CHR, VyOS rolling) get
added later with ``bundlable=False``: NetGeo validates they're already present
locally but never pulls them itself.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True, slots=True)
class KindSpec:
    image: str
    license_class: Literal["free", "eula"]
    bundlable: bool
    mem_limit_mb: int
    caps: list[str] = field(default_factory=list)


KINDS: dict[str, KindSpec] = {
    "frr": KindSpec(
        image="quay.io/frrouting/frr:10.7.0",
        license_class="free",
        bundlable=True,
        mem_limit_mb=96,
        caps=["NET_ADMIN", "NET_RAW", "SYS_ADMIN"],
    ),
    # Built locally from packaging/nos/ovs/Containerfile (userspace netdev datapath,
    # so no kernel module). bundlable=False: NetGeo never pulls it. NET_ADMIN +
    # NET_RAW cover AF_PACKET ports; no SYS_ADMIN, no tun device.
    "ovs": KindSpec(
        image="localhost/netgeo/ovs:2.17.12",
        license_class="free",
        bundlable=False,
        mem_limit_mb=128,
        caps=["NET_ADMIN", "NET_RAW"],
    ),
    # Built locally from packaging/nos/bird/Containerfile (BIRD 3.1.4, GPLv2+).
    # NET_ADMIN syncs routes to the kernel, NET_RAW covers OSPF's raw sockets.
    "bird": KindSpec(
        image="localhost/netgeo/bird:3.1.4",
        license_class="free",
        bundlable=False,
        mem_limit_mb=64,
        caps=["NET_ADMIN", "NET_RAW"],
    ),
}

# Kinds that are L3 routers with an in-container shell: they take pings, config
# pushes and a console. Anything else (ovs) is a switch with no IP of its own.
ROUTING_KINDS = ("frr", "bird")


def is_routing(nos) -> bool:
    return str(nos) in ROUTING_KINDS

# Built locally from packaging/nos/frr-capture/Containerfile. Never pulled by NetGeo.
FRR_CAPTURE_IMAGE = "localhost/netgeo/frr-capture:10.7.0"
