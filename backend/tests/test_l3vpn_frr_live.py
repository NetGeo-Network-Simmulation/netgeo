"""MPLS L3VPN between two FRR PEs and two FRR CEs, every config rendered by ``configgen.render``.

    ce1 --- pe1 === pe2 --- ce2        (CE LANs 192.168.1.1/32 and 192.168.2.1/32, one VRF CUST-A)

PE <-> PE: OSPF for the loopbacks, LDP for the label transport (``mpls ldp``, only on the IGP-facing,
non-VRF port), iBGP with the ``ipv4 vpn`` address family. PE <-> CE: the CE port sits in the VRF and the
PE holds a static route to the CE LAN, which the VRF exports (``redistribute static``).

What is proved WHERE:
- control plane (always, rootless podman + FRR image): OSPF/LDP/VPNv4 sessions up, the VPNv4 table
  carries the remote CE prefix with its RD, RT and a real label, and the local VRF RIB imported it with
  the remote PE as next hop and that label. Needs the kernel VRF driver only.
- data plane (CE1 pings CE2 across the VPN): needs the host kernel to have MPLS forwarding
  (``mpls_router``, ``mpls_iptunnel``; ``/proc/sys/net/mpls``). The WSL2 kernel (6.6.114.1-microsoft)
  has ``# CONFIG_MPLS_ROUTING is not set`` and no loadable module, nor ``LWTUNNEL``/``SEG6``, so neither
  MPLS nor SRv6 can carry the VPN there: that test SKIPs with the reason. UNVERIFIED live: it has
  never run; ``.github/workflows/l3vpn-live.yml`` runs it on a runner where ``sudo modprobe mpls_router
  mpls_iptunnel`` works, with NETGEO_REQUIRE_MPLS=1 (a missing kernel module or podman then FAILS the
  tests instead of skipping them).

The lab is configured through ``PodmanAdaptor.push_config`` (the product path): the FRR push creates the
kernel VRF device (``ip link add CUST-A type vrf table 101``) and enslaves the ``interface X vrf CUST-A``
ports itself, so this test does no ``ip link`` of its own. ``net.mpls.*`` is per network namespace (a new
netns starts at ``platform_labels = 0`` whatever the host says) and a rootless container's /proc/sys is
read-only, so the data-plane sysctls are written from outside with ``podman unshare nsenter``.

Marked oracle (heavy, not in the `-m podman` smoke gate). Skips cleanly without podman or the FRR image.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from app.models import Interface, Node
from app.services import configgen
from engine.emulation.ip_alloc import link_subnet
from engine.emulation.kinds import KINDS
from engine.emulation.podman_adaptor import (
    CONTAINER_PREFIX,
    LINK_NETWORK_PREFIX,
    PodmanAdaptor,
    socket_reachable,
)
from engine.model import InterfaceModel, LinkModel
from engine.netstack.device import Device
from tests.test_oracle_ospf import _iface_for_ip, _put_text


def _frr_image_present() -> bool:
    return socket_reachable() and PodmanAdaptor()._get_client().images.exists(KINDS["frr"].image)


# CI sets NETGEO_REQUIRE_MPLS=1 on the runner that has the MPLS modules: every precondition then fails loudly.
REQUIRE_MPLS = os.environ.get("NETGEO_REQUIRE_MPLS") == "1"
skip_no_frr = pytest.mark.skipif(
    not REQUIRE_MPLS and not _frr_image_present(),
    reason="no rootless podman, or the FRR image is not in its local store")

HOST_HAS_MPLS = Path("/proc/sys/net/mpls").is_dir()
skip_no_mpls = pytest.mark.skipif(
    not HOST_HAS_MPLS and not REQUIRE_MPLS,
    reason="host kernel has no MPLS forwarding (/proc/sys/net/mpls; needs mpls_router + mpls_iptunnel)",
)

_DAEMONS_PE = (
    "bgpd=yes\nospfd=yes\nospf6d=no\nripd=no\nripngd=no\nisisd=no\npimd=no\n"
    "pim6d=no\nldpd=yes\nnhrpd=no\neigrpd=no\nbabeld=no\nsharpd=no\npbrd=no\n"
    "bfdd=no\nfabricd=no\nvrrpd=no\npathd=no\nvtysh_enable=yes\n"
)
ASN, RD, RT, VRF = 65000, "65000:100", "65000:100", "CUST-A"
LO = {"pe1": "10.255.255.1", "pe2": "10.255.255.2"}
CE_LAN = {"ce1": "192.168.1.1", "ce2": "192.168.2.1"}
# (link id, node a, node b); a takes the first address of the link /29, b the second.
LINKS = [("l3v-ce1-pe1", "ce1", "pe1"), ("l3v-pe1-pe2", "pe1", "pe2"), ("l3v-pe2-ce2", "pe2", "ce2")]
NODES = ("ce1", "pe1", "pe2", "ce2")
PEER = {"ce1": "pe1", "ce2": "pe2"}  # the PE a CE hangs off
CE_OF = {"pe1": "ce1", "pe2": "ce2"}


def _ends(link_id: str) -> tuple[str, str]:
    return next((a, b) for l, a, b in LINKS if l == link_id)


def _addr(link_id: str, node: str) -> str:
    _, _gw, ip_a, ip_b = link_subnet(link_id)
    return ip_a if node == _ends(link_id)[0] else ip_b


def _node(name: str, ports: dict[str, str]) -> Node:
    """The node as the topology would hold it. ``ports``: link id -> the Linux interface carrying that link."""
    is_pe = name in LO
    loopback = LO[name] if is_pe else CE_LAN[name]
    ifaces = [("lo", f"{loopback}/32")] + [(port, f"{_addr(link, name)}/29") for link, port in ports.items()]
    if not is_pe:
        (link,) = ports
        peer = PEER[name]
        return Node(id=name, project_id="p", name=name, kind="router", nos="frr",
                    interfaces=[Interface(id=f"{name}:{n}", node_id=name, name=n, ip=[ip]) for n, ip in ifaces],
                    intent={"static_routes": [{"prefix": "0.0.0.0/0", "next_hop": _addr(link, peer)}]})
    ce_link, core_link = (next(l for l in ports if "ce" in l), next(l for l in ports if "pe1-pe2" in l))
    other = "pe2" if name == "pe1" else "pe1"
    ce = CE_OF[name]
    intent = {
        "ospf": {"router_id": loopback, "networks": [{"prefix": f"{loopback}/32", "area": 0},
                                                      {"prefix": link_subnet(core_link)[0], "area": 0}]},
        "bgp": {"asn": ASN, "router_id": loopback, "neighbors": [{"ip": LO[other], "remote_as": ASN}]},
        "vrfs": [{"name": VRF, "rd": RD, "import": [RT], "export": [RT], "interfaces": [ports[ce_link]]}],
        "static_routes": [{"prefix": f"{CE_LAN[ce]}/32", "next_hop": _addr(ce_link, ce), "vrf": VRF}],
    }
    return Node(id=name, project_id="p", name=name, kind="router", nos="frr",
                interfaces=[Interface(id=f"{name}:{n}", node_id=name, name=n, ip=[ip]) for n, ip in ifaces],
                intent=intent)


def _sh(container, script: str) -> tuple[int, str]:
    code, (out, err) = container.exec_run(["sh", "-c", script], demux=True)
    return code, ((out or b"") + (err or b"")).decode()


def _vt(container, command: str):
    """``vtysh -c '<command> json'`` parsed, {} when FRR has nothing to say yet."""
    _, (out, _err) = container.exec_run(["vtysh", "-c", f"{command} json"], demux=True)
    text = (out or b"").decode()
    return json.loads(text[text.index("{"):]) if "{" in text else {}


def _until(check, what: str, timeout: float = 150.0):
    deadline = time.monotonic() + timeout
    while True:
        if result := check():
            return result
        assert time.monotonic() < deadline, f"{what} not reached in {timeout:.0f} s"
        time.sleep(2)


def _mpls_on(name: str, ifaces: list[str]) -> None:
    """Switch MPLS forwarding on in ``name``'s own netns (platform_labels, then input on ``ifaces``).

    UNVERIFIED live: needs a kernel with mpls_router; the nsenter route itself is proved with another sysctl.
    """
    pid = subprocess.run(["podman", "inspect", "-f", "{{.State.Pid}}", f"{CONTAINER_PREFIX}{name}"],
                         capture_output=True, text=True, check=True).stdout.strip()
    script = "echo 1048575 > /proc/sys/net/mpls/platform_labels; " + "; ".join(
        f"echo 1 > /proc/sys/net/mpls/conf/{i}/input" for i in ifaces)
    run = subprocess.run(["podman", "unshare", "nsenter", "-t", pid, "-n", "sh", "-c", script], capture_output=True, text=True, check=False)
    assert run.returncode == 0, f"{name}: MPLS sysctls: {run.stderr}"


def _remove_lab() -> None:
    for name in NODES:
        subprocess.run(["podman", "rm", "-f", f"{CONTAINER_PREFIX}{name}"], capture_output=True, check=False)
    for link_id, *_ in LINKS:
        subprocess.run(["podman", "network", "rm", "-f", f"{LINK_NETWORK_PREFIX}{link_id}"], capture_output=True, check=False)


async def _build(adaptor: PodmanAdaptor):
    client = adaptor._get_client()
    for name in NODES:
        await adaptor.spawn(Device(name=name, node_id=name, nos="frr", mode="emul"))
    boxes = {n: client.containers.get(f"{CONTAINER_PREFIX}{n}") for n in NODES}
    for pe in LO:  # bgpd/ospfd/ldpd are off in the image: restart the daemons in place (no container restart)
        _put_text(boxes[pe], "/etc/frr", "daemons", _DAEMONS_PE)
        PodmanAdaptor._restart_ready(boxes[pe])
    for link_id, a, b in LINKS:
        await adaptor.wire_link(LinkModel(id=link_id, a_iface=f"{link_id}-a", b_iface=f"{link_id}-b"),
                                InterfaceModel(id=f"{link_id}-a", node_id=a, name="ethX"),
                                InterfaceModel(id=f"{link_id}-b", node_id=b, name="ethX"))
    configs = {}
    for name in NODES:
        ports = {link: _iface_for_ip(boxes[name], _addr(link, name)) for link, *_ in LINKS if name in _ends(link)}
        configs[name] = configgen.render(_node(name, ports), "frr")
        await adaptor.push_config(name, configs[name])  # the product path: it also builds the kernel VRF + enslaves the port
        if name in LO and HOST_HAS_MPLS:  # after the push, which builds the VRF device
            _mpls_on(name, [VRF] + [p for l, p in ports.items() if "pe1-pe2" in l])
    return boxes, configs


@pytest.fixture(scope="module")
def lab():
    """(containers, configs): four FRR containers wired as above, configured from config-gen output."""
    _remove_lab()
    adaptor = PodmanAdaptor(project_id="l3vpn-live", lab_id="a", lease_guard=lambda: True)
    try:
        yield asyncio.run(_build(adaptor))
    finally:
        _remove_lab()


def test_config_gen_writes_a_complete_pe():
    """Offline (no podman): the PE config carries every piece an L3VPN needs."""
    pe1 = configgen.render(_node("pe1", {"l3v-ce1-pe1": "eth1", "l3v-pe1-pe2": "eth2"}), "frr")
    for line in ("mpls ldp", " address-family ipv4 vpn", "  neighbor 10.255.255.2 activate", f"router bgp {ASN} vrf {VRF}",
                 "  redistribute static", f"  rd vpn export {RD}", f"  rt vpn import {RT}", f"  rt vpn export {RT}",
                 f"ip route 192.168.1.1/32 {_addr('l3v-ce1-pe1', 'ce1')} vrf {VRF}"):
        assert line in pe1.splitlines(), line
    assert re.search(rf"^interface eth1 vrf {VRF}$", pe1, re.MULTILINE)
    assert re.search(r"^mpls ldp$[\s\S]*?^  interface eth2$", pe1, re.MULTILINE)  # LDP on the core port, not the VRF port
    assert "  interface eth1" not in pe1.split("router ospf")[0]


@pytest.mark.oracle
@skip_no_frr
def test_the_underlay_is_up(lab):
    boxes, _ = lab
    pe1 = boxes["pe1"]
    # OSPF carries the loopbacks; LDP and the VPNv4 session ride on them.
    _until(lambda: _vt(pe1, f"show ip route {LO['pe2']}/32").get(f"{LO['pe2']}/32"), "pe2 loopback in pe1's RIB")
    _until(lambda: any(n.get("state") == "OPERATIONAL" for n in _vt(pe1, "show mpls ldp neighbor").get("neighbors", [])),
           "LDP neighbor OPERATIONAL")
    peers = _until(lambda: (p := _vt(pe1, "show bgp ipv4 vpn summary").get("peers", {})) and
                   p.get(LO["pe2"], {}).get("state") == "Established" and p, "VPNv4 session Established")
    assert peers[LO["pe2"]]["remoteAs"] == ASN


def _first_path(box, command: str) -> dict:
    """The one path FRR reports for a single-prefix query, waiting for it to exist."""
    def paths():
        data = _vt(box, command)
        data = data.get(RD, data)  # `show bgp ipv4 vpn rd ..` nests under the RD, the VRF query does not
        return (data.get("paths") or [None])[0]

    return _until(paths, command)


@pytest.mark.oracle
@skip_no_frr
def test_vpnv4_carries_the_remote_ce_prefix_with_rd_rt_and_label(lab):
    boxes, _ = lab
    for local, remote in (("pe1", "pe2"), ("pe2", "pe1")):
        path = _first_path(boxes[local], f"show bgp ipv4 vpn rd {RD} {CE_LAN[CE_OF[remote]]}/32")
        assert path["nexthops"][0]["ip"] == LO[remote], "next hop must be the remote PE's loopback"
        assert path["extendedCommunity"]["string"] == f"RT:{RT}"
        assert path["remoteLabel"] >= 16, "a real VPN label, not a reserved one"
        assert path["peer"]["type"] == "internal"


@pytest.mark.oracle
@skip_no_frr
def test_the_vrf_rib_imported_the_remote_ce_prefix_with_its_label(lab):
    """The prefix is IN the VRF's BGP table, imported from the VPN RD, with the remote PE as next hop and the
    VPN label. Whether it is *valid* (usable for forwarding) needs kernel MPLS: without it zebra reports
    "MPLS support enabled: no (mpls kernel extensions not detected)" and bgpd keeps the VPN next hop invalid,
    which test_ce_to_ce_ping_crosses_the_vpn covers on a host that has it."""
    boxes, _ = lab
    for local, remote in (("pe1", "pe2"), ("pe2", "pe1")):
        path = _first_path(boxes[local], f"show bgp vrf {VRF} ipv4 unicast {CE_LAN[CE_OF[remote]]}/32")
        assert path["importedFrom"] == RD
        assert path["nexthops"][0]["ip"] == LO[remote]
        assert path["remoteLabel"] >= 16
        assert path["extendedCommunity"]["string"] == f"RT:{RT}"
    own = _first_path(boxes["pe1"], f"show bgp vrf {VRF} ipv4 unicast {CE_LAN['ce1']}/32")  # the local CE route stays usable
    assert own["valid"] is True and own["nexthops"][0]["ip"] == _addr("l3v-ce1-pe1", "ce1")


@pytest.mark.oracle
@skip_no_frr
@skip_no_mpls
def test_ce_to_ce_ping_crosses_the_vpn(lab):
    """UNVERIFIED live: needs host MPLS forwarding, which the WSL2 kernel does not have (see the module docstring)."""
    assert HOST_HAS_MPLS, "NETGEO_REQUIRE_MPLS is set but the host has no /proc/sys/net/mpls (modprobe mpls_router mpls_iptunnel)"
    boxes, _ = lab
    try:
        _until(lambda: _sh(boxes["ce1"], f"ping -c 2 -W 2 -I {CE_LAN['ce1']} {CE_LAN['ce2']}")[0] == 0, "ce1 -> ce2 ping", timeout=60)
    except AssertionError as exc:  # the data plane has never passed: leave the forwarding state in the CI log
        dump = "; ".join(f"echo '## {c}'; {c} 2>&1" for c in (
            "ip -br addr", "ip -M route", f"ip route show vrf {VRF}", "ip -d link show type vrf",
            "grep -H . /proc/sys/net/mpls/platform_labels /proc/sys/net/mpls/conf/*/input",
            "cat /proc/sys/net/ipv4/ip_forward", "vtysh -c 'show mpls table'",
            "ip route", "grep -H . /proc/sys/net/ipv4/conf/*/rp_filter", "grep -A1 '^Ip:' /proc/net/snmp",
            "cat /proc/net/dev"))
        raise AssertionError(f"{exc}\n" + "\n".join(f"==== {n}\n{_sh(boxes[n], dump)[1]}" for n in NODES)) from None
