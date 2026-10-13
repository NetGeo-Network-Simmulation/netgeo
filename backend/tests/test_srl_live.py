"""Nokia SR Linux, one real node: boot, readiness, the generated config through the real push strategy.

Needs rootless podman and the user's own SR Linux image in the local store (see srl_live_support);
skipped otherwise. Measured live (WSL2 Fedora 44, podman 5.8.7, 26.7.2): ready ~30 s after start,
~0.7 GB steady state (1.5 GB while booting), against the kind's 2 GiB limit.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from engine.emulation.kinds import KINDS
from engine.emulation.podman_adaptor import PodmanAdaptor
from engine.netstack.device import Device
from tests.srl_live_support import memory_mb, remove_lab, skip_no_srl, srl_image_id

pytestmark = [pytest.mark.podman, skip_no_srl]

NODE = "srl-live-a"
GOLDEN = Path(__file__).parent / "golden" / "srl" / "pe1.cfg"
# The default chassis (7220 IXR-D3L) does not have the `ipvpn` feature, so it refuses these.
IPVPN = ("l3vpn-ipv4-unicast", "bgp-ipvpn", "bgp-vpn")


def _golden(with_ipvpn: bool) -> str:
    lines = GOLDEN.read_text(encoding="utf-8").splitlines()
    return "\n".join(ln for ln in lines if with_ipvpn or not any(k in ln for k in IPVPN))


@pytest.fixture(scope="module")
def srl():
    started = time.monotonic()
    adaptor = PodmanAdaptor(project_id="srl-live", lab_id="a", lease_guard=lambda: True,
                            ram_budget_mb=4096, image_overrides={"srl": srl_image_id()})
    try:
        asyncio.run(adaptor.spawn(Device(name="srl-a", node_id=NODE, nos="srl", mode="emul")))
        adaptor._srl_wait_ready(adaptor._owned_container(NODE, kind="srl"))
        yield adaptor, time.monotonic() - started
    finally:
        remove_lab([NODE], [])


def test_boots_to_ready_inside_its_budget(srl):
    _, ready_s = srl
    used = memory_mb(NODE)
    print(f"RESULT srl ready_s={ready_s:.1f} mem_mb={used:.0f} limit_mb={KINDS['srl'].mem_limit_mb}")
    assert ready_s < KINDS["srl"].boot_timeout_s
    assert used < KINDS["srl"].mem_limit_mb


async def test_the_generated_golden_commits_and_shows_in_info_flat(srl):
    adaptor, _ = srl
    assert await adaptor.push_config(NODE, _golden(with_ipvpn=False)) == {"applied": True, "validated": True}

    assert "set / system name host-name PE1" in await adaptor.command(NODE, "info flat system name")
    port = await adaptor.command(NODE, "info flat interface ethernet-1/1")
    assert "set / interface ethernet-1/1 subinterface 0 ipv4 address 10.0.12.1/30" in port
    bgp = await adaptor.command(NODE, "info flat network-instance default protocols bgp")
    assert "set / network-instance default protocols bgp autonomous-system 65000" in bgp
    assert "neighbor 10.255.255.2 peer-group IBGP" in bgp


def test_commit_now_answers_with_the_success_line(srl):
    adaptor, _ = srl
    container = adaptor._owned_container(NODE, kind="srl")
    code, out = adaptor._srl_session(container, ["set / system name host-name PE1", "commit now"])
    print(f"RESULT srl commit_output={out.strip()!r}")
    assert code == 0 and "All changes have been committed" in out


async def test_l3vpn_needs_an_ipvpn_capable_chassis_and_the_default_one_says_so(srl):
    adaptor, _ = srl
    with pytest.raises(RuntimeError, match=r"rejected configuration: .*l3vpn-ipv4-unicast"):
        await adaptor.push_config(NODE, _golden(with_ipvpn=True))


async def test_a_rejected_config_changes_nothing_and_the_next_push_still_works(srl):
    adaptor, _ = srl
    with pytest.raises(RuntimeError, match=r"rejected configuration: At line 2: Error: Failed to parse value 'notanumber'"):
        await adaptor.push_config(NODE, "set / system name host-name PE9\n"
                                  "set / network-instance default protocols bgp autonomous-system notanumber")
    assert "host-name PE1" in await adaptor.command(NODE, "info flat system name")  # PE9 never landed
    assert await adaptor.push_config(NODE, "set / system name host-name PE2") == {"applied": True, "validated": True}
    assert "host-name PE2" in await adaptor.command(NODE, "info flat system name")
