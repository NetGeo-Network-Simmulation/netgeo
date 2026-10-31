"""Shared bits of the SR Linux live tests (test_srl_live.py, test_srl_ebgp_live.py).

The image is the user's own, already in the local rootless podman store (BYOI): these tests
never pull it and never touch the BYOI registry. They hand the adaptor its image ID directly,
the way ``EmulLabManager`` does after the acknowledgement; the acknowledgement itself is the
user's to give in the app and is not part of what is tested here.
"""
from __future__ import annotations

import os
import re
import subprocess

import pytest

from engine.emulation.podman_adaptor import (
    CONTAINER_PREFIX,
    LINK_NETWORK_PREFIX,
    PodmanAdaptor,
    socket_reachable,
)

SRL_REF = os.environ.get("NETGEO_SRL_IMAGE", "ghcr.io/nokia/srlinux:26.7.2")


def srl_image_id() -> str | None:
    """The local image ID of ``SRL_REF``, or None when podman or the image is absent."""
    if not socket_reachable():
        return None
    client = PodmanAdaptor()._get_client()
    return client.images.get(SRL_REF).id.removeprefix("sha256:") if client.images.exists(SRL_REF) else None


skip_no_srl = pytest.mark.skipif(
    srl_image_id() is None,
    reason=f"SR Linux image {SRL_REF} is not in the local podman store (bring-your-own, never pulled)",
)


def remove_lab(node_ids: list[str], link_ids: list[str]) -> None:
    """Best-effort teardown, run from fixture finalizers so a failed test leaves nothing behind."""
    for node_id in node_ids:
        subprocess.run(["podman", "rm", "-f", f"{CONTAINER_PREFIX}{node_id}"], capture_output=True, check=False)
    for link_id in link_ids:
        subprocess.run(["podman", "network", "rm", "-f", f"{LINK_NETWORK_PREFIX}{link_id}"],
                       capture_output=True, check=False)


def memory_mb(node_id: str) -> float:
    """What ``podman stats`` says the container uses right now, in MB."""
    out = subprocess.run(
        ["podman", "stats", "--no-stream", "--format", "{{.MemUsage}}", f"{CONTAINER_PREFIX}{node_id}"],
        capture_output=True, text=True, check=True,
    ).stdout
    value, unit = re.match(r"([\d.]+)\s*([kKMG]i?B)", out).groups()
    return float(value) * {"kB": 0.001, "kiB": 1 / 1024, "MB": 1.0, "MiB": 1.048576,
                           "GB": 1000.0, "GiB": 1073.741824}[unit.replace("KB", "kB")]
