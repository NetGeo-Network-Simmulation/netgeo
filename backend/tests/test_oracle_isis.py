"""Oracle: IS-IS (ISO/IEC 10589:2002, level-2) sim vs real FRR, per ORACLE_HARNESS.md.

Compared outcomes only (never CLI text layout or timing):
- LAN DIS = highest LAN priority (ISO 10589 §8.4.5) — priorities kept distinct,
  because the sim breaks a priority tie by system-id instead of SNPA (documented
  deviation in ``protocols/isis.py``);
- DIS election is preemptive: a live priority raise moves the DIS (unlike OSPF's
  DR, see test_oracle_ospf.py);
- SPF (ISO 10589 §C.2): with metrics r1-r2 10, r2-r3 10, r1-r3 30, r1 reaches
  r3's loopback (prefix metric 10) through r2 at total metric 30.

FRR's own state comes from ``show isis interface detail json`` (``lan.is-dis``)
and ``show ip route <pfx> json``.
"""
from __future__ import annotations

import json
import subprocess
import time

import pytest

from engine.emulation.ip_alloc import link_subnet
from engine.emulation.podman_adaptor import CONTAINER_PREFIX, PodmanAdaptor
from engine.model import InterfaceModel, LinkModel
from engine.netstack import Network
from engine.netstack.device import Device as EmulatedDevice
from engine.netstack.protocols.isis import IsisProcess
from engine.netstack.routing import Router
from engine.netstack.switching import Switch
from tests.test_oracle_ospf import _iface_for_ip, _put_text, skip_no_podman

pytestmark = pytest.mark.oracle

_DAEMONS_ISIS_ON = (
    "bgpd=no\nospfd=no\nospf6d=no\nripd=no\nripngd=no\nisisd=yes\npimd=no\n"
    "pim6d=no\nldpd=no\nnhrpd=no\neigrpd=no\nbabeld=no\nsharpd=no\npbrd=no\n"
    "bfdd=no\nfabricd=no\nvrrpd=no\npathd=no\nvtysh_enable=yes\n"
)
LAN_NET, LAN_SUBNET = "netgeo-oracle-isis-lan", "10.201.98.0/29"
LAN_NODES = ("oracle-isis-r1", "oracle-isis-r2", "oracle-isis-r3")
LAN_IPS = {"oracle-isis-r1": "10.201.98.2", "oracle-isis-r2": "10.201.98.3", "oracle-isis-r3": "10.201.98.4"}
SYS = {"oracle-isis-r1": "0000.0000.0001", "oracle-isis-r2": "0000.0000.0002",
       "oracle-isis-r3": "0000.0000.0003"}
SPF_NODES = ("oracle-isis-s1", "oracle-isis-s2", "oracle-isis-s3")
SPF_LINKS = (("oracle-isis-s12", "oracle-isis-s1", "oracle-isis-s2", 10),
             ("oracle-isis-s23", "oracle-isis-s2", "oracle-isis-s3", 10),
             ("oracle-isis-s13", "oracle-isis-s1", "oracle-isis-s3", 30))
LOOP3 = "10.255.98.3/32"


@pytest.fixture
def isis_cluster():
    a = PodmanAdaptor()
    client = a._get_client()
    try:
        yield a, client
    finally:
        for node in (*LAN_NODES, *SPF_NODES):
            subprocess.run(["podman", "rm", "-f", f"{CONTAINER_PREFIX}{node}"], capture_output=True, check=False)
        for net in (LAN_NET, *(f"netgeo-link-{lid}" for lid, *_ in SPF_LINKS)):
            subprocess.run(["podman", "network", "rm", "-f", net], capture_output=True, check=False)


async def _spawn(a, client, nodes) -> dict:
    for n in nodes:
        await a.spawn(EmulatedDevice(name=n, node_id=n, nos="frr", mode="emul"))
    cs = {n: client.containers.get(f"{CONTAINER_PREFIX}{n}") for n in nodes}
    for c in cs.values():                       # the one restart, before any link (ORACLE_HARNESS step 4)
        _put_text(c, "/etc/frr", "daemons", _DAEMONS_ISIS_ON)
        c.restart(timeout=5)
    return cs


def _push(c, conf: str) -> None:
    _put_text(c, "/etc/frr", "frr.conf", conf)
    c.exec_run(["chown", "frr:frr", "/etc/frr/frr.conf"])
    c.exec_run(["chmod", "640", "/etc/frr/frr.conf"])
    c.exec_run(["vtysh", "-b"])


def _isis_iface(iface: str, extra: str = "") -> str:
    return (f"interface {iface}\n ip router isis 1\n isis circuit-type level-2-only\n"
            f" isis hello-interval 1\n isis hello-multiplier 3\n{extra}!\n")


def _router_isis(sysid: str) -> str:
    return f"router isis 1\n net 49.0001.{sysid}.00\n is-type level-2-only\n!\n"


def _frr_is_dis(c, iface: str) -> bool:
    _ec, (out, _e) = c.exec_run(["vtysh", "-c", "show isis interface detail json"], demux=True)
    data = json.loads((out or b"").decode() or "{}")
    return any(lv.get("lan", {}).get("is-dis") == "yes"
               for area in data.get("areas", []) for circ in area.get("circuits", [])
               if circ.get("interface", {}).get("name") == iface
               for lv in circ["interface"].get("levels", []) if lv.get("level") == "L2")


def _wait_dis(cs, ifaces, want: str, timeout: float = 40.0) -> dict[str, bool]:
    deadline, got = time.monotonic() + timeout, {}
    while time.monotonic() < deadline:
        got = {n: _frr_is_dis(cs[n], ifaces[n]) for n in cs}
        if [n for n, d in got.items() if d] == [want]:
            break
        time.sleep(1)
    return got


def _sim_lan(prios: dict[str, int]) -> tuple[Network, dict[str, IsisProcess]]:
    net = Network(seed=98)
    sw = net.add_device(Switch("sw", stp_enabled=False))
    procs = {}
    for i, (n, p) in enumerate(prios.items()):
        r = net.add_device(Router(n))
        net.connect(f"l{i}", net.add_iface(r, "eth0", [f"{LAN_IPS[n]}/29"]), net.add_iface(sw, f"p{i}"))
        procs[n] = IsisProcess(r, system_id=SYS[n], hello_interval=1.0, priorities={"eth0": p})
    net.run(until=15.0)
    return net, procs


def _sim_dis(procs) -> set[str]:
    by_sys = {v: k for k, v in SYS.items()}
    return {by_sys.get(p._iface_dis.get("eth0", ""), "?") for p in procs.values()}


async def _lan(a, client, prios: dict[str, int]):
    cs = await _spawn(a, client, list(prios))
    network = client.networks.create(LAN_NET, driver="bridge", labels={"netgeo.managed": "true"},
                                     ipam={"Config": [{"Subnet": LAN_SUBNET}]})
    for n, c in cs.items():
        network.connect(c, ipv4_address=LAN_IPS[n])
    ifaces = {n: _iface_for_ip(cs[n], LAN_IPS[n]) for n in cs}
    for n, p in prios.items():
        _push(cs[n], "frr version 10.7\nfrr defaults traditional\n"
              + _isis_iface(ifaces[n], f" isis priority {p} level-2\n") + _router_isis(SYS[n]))
    return cs, ifaces


@skip_no_podman
async def test_oracle_isis_dis_is_highest_priority(isis_cluster):
    prios = {"oracle-isis-r1": 64, "oracle-isis-r2": 100, "oracle-isis-r3": 80}
    cs, ifaces = await _lan(*isis_cluster, prios)
    frr = _wait_dis(cs, ifaces, "oracle-isis-r2")
    _net, procs = _sim_lan(prios)
    assert [n for n, d in frr.items() if d] == ["oracle-isis-r2"], frr
    assert _sim_dis(procs) == {"oracle-isis-r2"}


@skip_no_podman
async def test_oracle_isis_dis_election_is_preemptive(isis_cluster):
    prios = {"oracle-isis-r1": 80, "oracle-isis-r2": 64}
    cs, ifaces = await _lan(*isis_cluster, prios)
    assert [n for n, d in _wait_dis(cs, ifaces, "oracle-isis-r1").items() if d] == ["oracle-isis-r1"]
    cs["oracle-isis-r2"].exec_run(["vtysh", "-c", "configure terminal", "-c", f"interface {ifaces['oracle-isis-r2']}",
                                   "-c", "isis priority 100 level-2"])
    frr = _wait_dis(cs, ifaces, "oracle-isis-r2")
    net, procs = _sim_lan(prios)
    assert _sim_dis(procs) == {"oracle-isis-r1"}
    procs["oracle-isis-r2"].priorities["eth0"] = 100
    net.run_for(6.0)
    assert [n for n, d in frr.items() if d] == ["oracle-isis-r2"], "FRR kept its DIS: preemption claim is false"
    assert _sim_dis(procs) == {"oracle-isis-r2"}


def _frr_route(c, pfx: str, timeout: float = 60.0, stable: int = 6) -> dict:
    """FRR's selected IS-IS route once it has stayed the same for ``stable`` polls
    (the first SPF may run before every LSP has arrived)."""
    deadline, last, same = time.monotonic() + timeout, None, 0
    while time.monotonic() < deadline:
        _ec, (out, _e) = c.exec_run(["vtysh", "-c", f"show ip route {pfx} json"], demux=True)
        data = json.loads((out or b"").decode() or "{}").get(pfx) or []
        sel = next((r for r in data if r.get("protocol") == "isis" and r.get("selected")), None)
        key = sel and (sel.get("metric"), tuple(n.get("ip") for n in sel.get("nexthops", [])))
        same = same + 1 if sel and key == last else 0
        last = key
        if same >= stable:
            return sel
        time.sleep(1)
    return sel or {}


@skip_no_podman
async def test_oracle_isis_spf_prefers_lower_total_metric(isis_cluster):
    a, client = isis_cluster
    cs = await _spawn(a, client, SPF_NODES)
    conf = {n: "frr version 10.7\nfrr defaults traditional\n" for n in SPF_NODES}
    ips: dict[tuple[str, str], str] = {}
    for lid, na, nb, metric in SPF_LINKS:
        _cidr, _gw, ip_a, ip_b = link_subnet(lid)
        await a.wire_link(LinkModel(id=lid, a_iface=f"{lid}-a", b_iface=f"{lid}-b"),
                          InterfaceModel(id=f"{lid}-a", node_id=na, name="ethX"),
                          InterfaceModel(id=f"{lid}-b", node_id=nb, name="ethX"))
        for n, ip in ((na, ip_a), (nb, ip_b)):
            ips[(lid, n)] = ip
            conf[n] += _isis_iface(_iface_for_ip(cs[n], ip),
                                   f" isis network point-to-point\n isis metric {metric}\n")
    cs["oracle-isis-s3"].exec_run(["ip", "addr", "add", LOOP3, "dev", "lo"])
    conf["oracle-isis-s3"] += "interface lo\n ip router isis 1\n isis passive\n isis metric 10\n!\n"
    for i, n in enumerate(SPF_NODES, 1):
        _push(cs[n], conf[n] + _router_isis(f"0000.0000.010{i}"))
    frr = _frr_route(cs["oracle-isis-s1"], LOOP3)
    frr_nh = (frr.get("nexthops") or [{}])[0].get("ip")

    net = Network(seed=99)
    rs = {n: net.add_device(Router(n)) for n in SPF_NODES}
    metrics: dict[str, dict[str, int]] = {n: {} for n in SPF_NODES}
    for lid, na, nb, metric in SPF_LINKS:
        net.connect(lid, net.add_iface(rs[na], lid, [f"{ips[(lid, na)]}/29"]),
                    net.add_iface(rs[nb], lid, [f"{ips[(lid, nb)]}/29"]))
        metrics[na][lid] = metrics[nb][lid] = metric
    net.add_iface(rs["oracle-isis-s3"], "lo", [LOOP3])
    for i, n in enumerate(SPF_NODES, 1):
        IsisProcess(rs[n], system_id=f"0000.0000.010{i}", hello_interval=1.0,
                    metrics={**metrics[n], "lo": 10})
    net.run(until=20.0)
    sim = next(r for r in rs["oracle-isis-s1"].routes if str(r.prefix) == LOOP3)

    via_s2 = ips[("oracle-isis-s12", "oracle-isis-s2")]
    assert frr_nh == via_s2 and frr.get("metric") == 30, (frr_nh, frr.get("metric"), ips)  # 10+10+prefix 10
    assert str(sim.next_hop) == via_s2 and sim.metric == 30, sim
