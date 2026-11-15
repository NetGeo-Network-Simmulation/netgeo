"""Oracle: IPv6 static routing + Neighbor Discovery, sim vs real FRR/Linux.

The sim has no OSPFv3, so per ORACLE_HARNESS.md the IPv6 cases use what both
sides implement (RFC 8200, RFC 4861 with its updates, RFC 4443):

- address resolution (RFC 4861 §7.2): after a ping the neighbor cache maps the
  peer's address to the peer interface's own MAC; an unassigned on-link address
  never resolves (Linux FAILED, sim no entry);
- static routing across a router (RFC 8200 §3 Hop Limit; RFC 4443 §3.3 Time
  Exceeded): a traceroute from a to b lists r's address on the a-side link
  first, then b — i.e. r forwards and decrements the Hop Limit, and answers a
  probe that expires there.

FRR side: addresses and routes come from zebra (``ipv6 address`` /
``ipv6 route`` / ``ipv6 forwarding`` in frr.conf), neighbor state from the
kernel (``ip -6 neigh``), traceroute from the image's ``traceroute -6``.
"""
from __future__ import annotations

import asyncio
import subprocess
import time
from dataclasses import replace
from ipaddress import IPv6Address

import pytest

from engine.emulation.kinds import KINDS
from engine.emulation.podman_adaptor import CONTAINER_PREFIX, PodmanAdaptor
from engine.model import InterfaceModel, LinkModel
from engine.netstack import Network
from engine.netstack.device import Device as EmulatedDevice
from engine.netstack.device import Host
from engine.netstack.routing import Router
from tests.test_oracle_ospf import _iface_for_ip, _put_text, skip_no_podman

pytestmark = pytest.mark.oracle

_DAEMONS = (  # zebra + staticd only
    "bgpd=no\nospfd=no\nospf6d=no\nripd=no\nripngd=no\nisisd=no\npimd=no\n"
    "pim6d=no\nldpd=no\nnhrpd=no\neigrpd=no\nbabeld=no\nsharpd=no\npbrd=no\n"
    "bfdd=no\nfabricd=no\nvrrpd=no\npathd=no\nvtysh_enable=yes\n"
)
NODES = ("oracle-v6-a", "oracle-v6-r", "oracle-v6-b")
LINKS = (("oracle-v6-ar", "oracle-v6-a", "oracle-v6-r"), ("oracle-v6-rb", "oracle-v6-r", "oracle-v6-b"))
A, R_A, R_B, B = "2001:db8:12::1", "2001:db8:12::2", "2001:db8:23::1", "2001:db8:23::2"


@pytest.fixture
def v6_cluster():
    a = PodmanAdaptor()
    client = a._get_client()
    try:
        yield a, client
    finally:
        for n in NODES:
            subprocess.run(["podman", "rm", "-f", f"{CONTAINER_PREFIX}{n}"], capture_output=True, check=False)
        for lid, *_ in LINKS:
            subprocess.run(["podman", "network", "rm", "-f", f"netgeo-link-{lid}"], capture_output=True, check=False)


def _sh(c, cmd: str) -> str:
    _ec, (out, err) = c.exec_run(["sh", "-c", cmd], demux=True)
    return (out or b"").decode() + (err or b"").decode()


async def _frr_lab(a, client, monkeypatch) -> tuple[dict, dict]:
    # /proc/sys is read-only in a rootless container, and the frr kind sets no
    # IPv6 forwarding sysctl, so r could never route; enable it at create time,
    # for this test only (the product kind is left unchanged).
    monkeypatch.setitem(KINDS, "frr", replace(KINDS["frr"], sysctls={
        **KINDS["frr"].sysctls, "net.ipv6.conf.all.forwarding": "1"}))
    for n in NODES:
        await a.spawn(EmulatedDevice(name=n, node_id=n, nos="frr", mode="emul"))
    cs = {n: client.containers.get(f"{CONTAINER_PREFIX}{n}") for n in NODES}
    for c in cs.values():
        _put_text(c, "/etc/frr", "daemons", _DAEMONS)
        c.restart(timeout=5)
    from engine.emulation.ip_alloc import link_subnet
    ifs: dict[tuple[str, str], str] = {}
    for lid, na, nb in LINKS:
        _cidr, _gw, ip_a, ip_b = link_subnet(lid)
        await a.wire_link(LinkModel(id=lid, a_iface=f"{lid}-a", b_iface=f"{lid}-b"),
                          InterfaceModel(id=f"{lid}-a", node_id=na, name="ethX"),
                          InterfaceModel(id=f"{lid}-b", node_id=nb, name="ethX"))
        ifs[(lid, na)], ifs[(lid, nb)] = _iface_for_ip(cs[na], ip_a), _iface_for_ip(cs[nb], ip_b)
    head = "frr version 10.7\nfrr defaults traditional\n"
    confs = {
        "oracle-v6-a": f"interface {ifs[('oracle-v6-ar', 'oracle-v6-a')]}\n ipv6 address {A}/64\n!\n"
                       f"ipv6 route 2001:db8:23::/64 {R_A}\n",
        "oracle-v6-r": f"ipv6 forwarding\ninterface {ifs[('oracle-v6-ar', 'oracle-v6-r')]}\n ipv6 address {R_A}/64\n!\n"
                       f"interface {ifs[('oracle-v6-rb', 'oracle-v6-r')]}\n ipv6 address {R_B}/64\n!\n",
        "oracle-v6-b": f"interface {ifs[('oracle-v6-rb', 'oracle-v6-b')]}\n ipv6 address {B}/64\n!\n"
                       f"ipv6 route 2001:db8:12::/64 {R_B}\n",
    }
    for n, conf in confs.items():
        _put_text(cs[n], "/etc/frr", "frr.conf", head + conf + "line vty\n!\n")
        cs[n].exec_run(["chown", "frr:frr", "/etc/frr/frr.conf"])
        cs[n].exec_run(["vtysh", "-b"])
    return cs, ifs


def _sim_lab() -> tuple[Network, Host, Router, Host]:
    net = Network(seed=121)
    a, b = net.add_device(Host("a")), net.add_device(Host("b"))
    r = net.add_device(Router("r"))
    net.connect("ar", net.add_iface(a, "eth0", [f"{A}/64"]), net.add_iface(r, "eth0", [f"{R_A}/64"]))
    net.connect("rb", net.add_iface(r, "eth1", [f"{R_B}/64"]), net.add_iface(b, "eth0", [f"{B}/64"]))
    a.default_gateway6, b.default_gateway6 = IPv6Address(R_A), IPv6Address(R_B)
    return net, a, r, b


def _frr_traceroute_hops(c, dst: str, timeout: float = 30.0) -> list[str]:
    """First answering address per hop, cut at ``dst``; retried while a hop is
    still silent (a lost probe while ND or ICMPv6 rate limiting settles)."""
    deadline, hops = time.monotonic() + timeout, []
    while time.monotonic() < deadline:
        out = _sh(c, f"traceroute -6 -n -q 3 -w 1 -m 4 {dst}")
        hops = [next((t for t in ln.split()[1:] if ":" in t), "*") for ln in out.splitlines()[1:] if ln.strip()]
        hops = hops[:hops.index(dst) + 1] if dst in hops else hops
        if hops and hops[-1] == dst and "*" not in hops:
            return hops
        time.sleep(1)
    return hops


@skip_no_podman
async def test_oracle_ipv6_nd_address_resolution(v6_cluster, monkeypatch):
    cs, ifs = await _frr_lab(*v6_cluster, monkeypatch)
    ca, ifa = cs["oracle-v6-a"], ifs[("oracle-v6-ar", "oracle-v6-a")]
    r_mac = _sh(cs["oracle-v6-r"], f"cat /sys/class/net/{ifs[('oracle-v6-ar', 'oracle-v6-r')]}/address").strip()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and "bytes from" not in _sh(ca, f"ping -6 -c 1 -W 1 {R_A}"):
        await asyncio.sleep(1)
    _sh(ca, "ping -6 -c 1 -W 1 2001:db8:12::99")
    await asyncio.sleep(4)                                  # RFC 4861 §10 MAX_MULTICAST_SOLICIT x RETRANS_TIMER = 3 s
    neigh = _sh(ca, f"ip -6 neigh show dev {ifa}")
    frr_r = next((ln for ln in neigh.splitlines() if ln.startswith(R_A + " ")), "")
    frr_bad = next((ln for ln in neigh.splitlines() if ln.startswith("2001:db8:12::99 ")), "")

    net, a, r, _b = _sim_lab()
    net.ping("a", R_A, count=1)
    net.ping("a", "2001:db8:12::99", count=1)
    sim_mac = a.nd_cache.get(IPv6Address(R_A), (None,))[0]

    assert f"lladdr {r_mac}" in frr_r, neigh
    assert str(sim_mac) == str(r.interfaces["eth0"].mac)
    assert "lladdr" not in frr_bad and ("FAILED" in frr_bad or "INCOMPLETE" in frr_bad or not frr_bad), neigh
    assert IPv6Address("2001:db8:12::99") not in a.nd_cache


@skip_no_podman
async def test_oracle_ipv6_static_route_hop_limit_traceroute(v6_cluster, monkeypatch):
    cs, _ifs = await _frr_lab(*v6_cluster, monkeypatch)
    frr_hops = _frr_traceroute_hops(cs["oracle-v6-a"], B)
    net, _a, _r, _b = _sim_lab()
    tr = net.traceroute("a", B, max_hops=4)
    sim_hops = [tr.hops[t][0] for t in sorted(tr.hops)]
    assert frr_hops == [R_A, B], frr_hops
    assert sim_hops == [R_A, B], sim_hops
