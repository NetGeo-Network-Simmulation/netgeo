"""Nokia SR Linux, one real node: boot, readiness, the generated config through the real push strategy.

Needs rootless podman and the user's own SR Linux image in the local store (see srl_live_support);
skipped otherwise. Measured live (WSL2 Fedora 44, podman 5.8.7, 26.7.2): ready ~30 s after start,
~0.7 GB steady state (1.5 GB while booting), against the kind's 2 GiB limit.
"""
from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import pytest

from engine.emulation.kinds import KINDS
from engine.emulation.podman_adaptor import PodmanAdaptor
from engine.netstack.device import Device
from tests.srl_live_support import memory_mb, remove_lab, skip_no_srl, srl_image_id

pytestmark = [pytest.mark.podman, skip_no_srl]

NODE = "srl-live-a"
GOLDEN = Path(__file__).parent / "golden" / "srl" / "pe1.cfg"  # no VPN lines: the default chassis has no ipvpn
GOLDEN_IPVPN = Path(__file__).parent / "golden" / "srl" / "pe1-ixr-6e.cfg"  # the same PE with its VPN lines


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
    assert await adaptor.push_config(NODE, GOLDEN.read_text(encoding="utf-8")) == {"applied": True, "validated": True}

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
        await adaptor.push_config(NODE, GOLDEN_IPVPN.read_text(encoding="utf-8"))


async def test_a_rejected_config_changes_nothing_and_the_next_push_still_works(srl):
    adaptor, _ = srl
    with pytest.raises(RuntimeError, match=r"rejected configuration: At line 2: Error: Failed to parse value 'notanumber'"):
        await adaptor.push_config(NODE, "set / system name host-name PE9\n"
                                  "set / network-instance default protocols bgp autonomous-system notanumber")
    assert "host-name PE1" in await adaptor.command(NODE, "info flat system name")  # PE9 never landed
    assert await adaptor.push_config(NODE, "set / system name host-name PE2") == {"applied": True, "validated": True}
    assert "host-name PE2" in await adaptor.command(NODE, "info flat system name")


@pytest.fixture
def boot():
    """boot(nos_type, license=None) -> (adaptor, node id) of a freshly started node of that chassis."""
    nodes = []

    def _boot(nos_type, license=None):
        node = f"srl-live-{nos_type}"
        nodes.append(node)
        adaptor = PodmanAdaptor(project_id="srl-live", lab_id=nos_type, lease_guard=lambda: True, ram_budget_mb=4096,
                                image_overrides={"srl": srl_image_id()}, srl_license=license)
        asyncio.run(adaptor.spawn(Device(name=nos_type, node_id=node, nos="srl", mode="emul", nos_type=nos_type)))
        adaptor._srl_wait_ready(adaptor._owned_container(node, kind="srl"))
        return adaptor, node

    yield _boot
    remove_lab(nodes, [])


@pytest.mark.parametrize(("nos_type", "platform"), [("ixr-d2l", "7220 IXR-D2L"), ("ixr-d5", "7220 IXR-D5")])
async def test_a_chosen_chassis_is_the_platform_the_node_reports_and_takes_the_golden(boot, nos_type, platform):
    adaptor, node = await asyncio.to_thread(boot, nos_type)
    assert platform in await adaptor.command(node, "info from state platform chassis type")
    assert await adaptor.push_config(node, GOLDEN.read_text(encoding="utf-8")) == {"applied": True, "validated": True}


@pytest.mark.skipif(not os.environ.get("NETGEO_SRL_LICENSE_FILE"),
                    reason="IP-VPN chassis need a Nokia licence: set NETGEO_SRL_LICENSE_FILE to your own licence file")
async def test_an_ipvpn_chassis_commits_the_golden_with_its_vpn_lines(boot):
    adaptor, node = await asyncio.to_thread(boot, "ixr-6e", os.environ["NETGEO_SRL_LICENSE_FILE"])
    assert await adaptor.push_config(node, GOLDEN_IPVPN.read_text(encoding="utf-8")) == {"applied": True, "validated": True}
    vrf = await adaptor.command(node, "info flat network-instance CUST-A protocols bgp-vpn")
    assert "route-distinguisher rd 65000:100" in vrf


async def test_a_node_whose_first_commit_failed_is_restarted_and_comes_back_ready(boot):
    """The failure (seen with three nodes booting on a busy VM) is forced by planting the management server's
    own log line; the node must be restarted once, boot again, and then take a push."""
    adaptor, node = await asyncio.to_thread(boot, "ixr-d3l")
    container = adaptor._owned_container(node, kind="srl")
    started = container.attrs["State"]["StartedAt"]
    code, _ = adaptor._exec(container, ["bash", "-c", ("echo 'Finish  Commit of initial factory configuration failed in "
                                                       "33016 milliseconds' >> /var/log/srlinux/debug/sr_mgmt_server.log")])
    assert code == 0
    adaptor._srl_ready.clear()
    began = time.monotonic()
    await asyncio.to_thread(adaptor._srl_wait_ready, container)
    print(f"RESULT srl restart_recovery_s={time.monotonic() - began:.1f}")
    container.reload()
    assert container.attrs["State"]["StartedAt"] != started
    assert await adaptor.push_config(node, GOLDEN.read_text(encoding="utf-8")) == {"applied": True, "validated": True}
