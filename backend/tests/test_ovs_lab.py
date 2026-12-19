"""OVS switch nodes end to end through the API and EmulLabManager, no podman.

A recording fake client stands in for the Podman socket: it is injected into the
real PodmanAdaptor, so spawn, wire_link, add-port and ping take their real code paths.
"""
from __future__ import annotations

import ipaddress

import pytest

from app.exceptions.base import SimulationError
from app.models import Nos
from app.services.emul_lab import OVS_UNSUPPORTED, EmulLabManager, get_emul_lab_manager
from app.store import get_repo
from engine.emulation.ip_alloc import link_subnet, segment_plan
from engine.emulation.kinds import KINDS
from tests.test_emul_quota import FakeClient, FakeContainer, adaptor_with

PING_OK = b"2 packets transmitted, 2 packets received, 0% packet loss\n64 bytes from x: time=0.5 ms\n"


class LabContainer(FakeContainer):
    def __init__(self, name, labels):
        super().__init__(name, labels)
        self.execs: list[list[str]] = []
        self.attrs = {"NetworkSettings": {"Networks": {}}}

    def exec_run(self, argv, demux=False):
        if argv == ["vtysh", "-c", "show daemons"]:  # spawn's readiness wait, not part of the lab's own work
            return 0, (b"mgmtd zebra staticd", None)
        self.execs.append(list(argv))
        if argv[:2] == ["ip", "-4"]:
            nets = self.attrs["NetworkSettings"]["Networks"].values()
            out = "".join(f"{i + 2}: eth{i}@if9: <UP> mtu 1500\n    inet {n['IPAddress']}/29 scope global eth{i}\n"
                          for i, n in enumerate(nets))
            return 0, (out.encode(), None)
        if argv[0] == "ping":
            return 0, (PING_OK, None)
        return 0, (b"", None)


class LabNetwork:
    def __init__(self, name, labels):
        self.name, self.attrs = name, {"Labels": labels}

    def connect(self, container, ipv4_address):
        container.attrs["NetworkSettings"]["Networks"][self.name] = {"IPAddress": ipv4_address}


class LabClient(FakeClient):
    """Containers via FakeClient (self.containers); networks as a separate registry."""

    def __init__(self):
        super().__init__()
        self.nets: dict[str, LabNetwork] = {}
        self.networks = type("N", (), {"create": self._net_create, "get": self.nets.__getitem__,
                                       "list": staticmethod(list)})()

    def _net_create(self, name, driver, labels, ipam, **_):
        self.nets[name] = LabNetwork(name, labels)
        return self.nets[name]

    def create(self, image, name, labels, **_):
        self.store[name] = LabContainer(name, labels)
        return self.store[name]


@pytest.fixture
def lab(monkeypatch):
    manager = get_emul_lab_manager()
    monkeypatch.setattr(manager, "_holds_lease", lambda: True)
    monkeypatch.setattr(manager, "acquire_lease", lambda: None)
    monkeypatch.setattr(manager, "_labs", {})
    fake = LabClient()
    monkeypatch.setattr("app.services.emul_lab.PodmanAdaptor",
                        lambda **kw: adaptor_with(fake, lease_guard=lambda: True))
    return fake


async def _node(client, pid, name, kind, nos, mode="emul", ports=("eth1",), ip=None):
    body = {"project_id": pid, "name": name, "kind": kind, "nos": nos, "mode": mode,
            "interfaces": [{"id": "", "node_id": "", "name": p, "ip": [ip] if ip else []} for p in ports]}
    resp = await client.post("/api/nodes", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _link(client, pid, a, b):
    resp = await client.post("/api/links", json={"project_id": pid, "a_iface": a, "b_iface": b})
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _star(client):
    """r1 -- sw -- r2, all emulated."""
    pid = (await client.post("/api/projects", json={"name": "OvsLab"})).json()["id"]
    r1 = await _node(client, pid, "r1", "router", "frr")
    r2 = await _node(client, pid, "r2", "router", "frr")
    sw = await _node(client, pid, "sw", "switch", "ovs", ports=("p1", "p2"))
    l1 = await _link(client, pid, r1["interfaces"][0]["id"], sw["interfaces"][0]["id"])
    l2 = await _link(client, pid, r2["interfaces"][0]["id"], sw["interfaces"][1]["id"])
    return pid, r1, r2, sw, l1, l2


def test_ovs_is_a_valid_nos():
    assert Nos("ovs") is Nos.ovs and "ovs" in KINDS  # every emulated Nos maps to a kind


async def test_ovs_node_accepted_by_api_in_both_modes(client):
    pid = (await client.post("/api/projects", json={"name": "OvsNode"})).json()["id"]
    for mode in ("emul", "sim"):
        node = await _node(client, pid, f"sw-{mode}", "switch", "ovs", mode=mode)
        assert node["nos"] == "ovs"
    patched = await client.patch(f"/api/nodes/{node['id']}", json={"nos": "frr"})
    assert patched.json()["nos"] == "frr"
    assert (await client.post("/api/nodes", json={"project_id": pid, "name": "x", "nos": "nope"})).status_code == 422


async def test_pure_sim_ovs_switch_is_just_a_sim_switch(client):
    """Pure-sim treats nos as a label (frr/ios/... behave the same way), so an ovs
    switch builds and forwards as the ordinary sim Switch; no emulation is touched."""
    pid = (await client.post("/api/projects", json={"name": "OvsSim"})).json()["id"]
    h1 = await _node(client, pid, "h1", "host", "forgeos", mode="sim", ip="10.0.0.1/24")
    h2 = await _node(client, pid, "h2", "host", "forgeos", mode="sim", ip="10.0.0.2/24")
    sw = await _node(client, pid, "sw", "switch", "ovs", mode="sim", ports=("p1", "p2"))
    await _link(client, pid, h1["interfaces"][0]["id"], sw["interfaces"][0]["id"])
    await _link(client, pid, h2["interfaces"][0]["id"], sw["interfaces"][1]["id"])
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "h1", "dst": "10.0.0.2", "count": 1})
    assert resp.status_code == 200, resp.text
    assert "path" not in resp.json() and resp.json()["received"] == 1


async def test_lab_with_two_frr_one_ovs_spawns_three_and_adds_both_ports(client, lab):
    pid, r1, r2, sw, _l1, _l2 = await _star(client)
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r1", "dst": "r2", "count": 2})
    assert resp.status_code == 200, resp.text
    assert resp.json()["path"] == "emulation" and resp.json()["received"] == 2

    kinds = {c.name: c.labels["netgeo.kind"] for c in lab.store.values()}
    assert kinds == {f"netgeo-{r1['id']}": "frr", f"netgeo-{r2['id']}": "frr", f"netgeo-{sw['id']}": "ovs"}
    switch = lab.store[f"netgeo-{sw['id']}"]
    assert [e for e in switch.execs if "add-port" in e] == [
        ["ovs-vsctl", "--timeout=10", "--may-exist", "add-port", "br0", "eth0"],
        ["ovs-vsctl", "--timeout=10", "--may-exist", "add-port", "br0", "eth1"],
    ]

    # Both FRR ends took an address in ONE shared subnet at wire time; the ping
    # simply targets r2's segment address. Nothing is configured at ping time.
    r1_box, r2_box = (lab.store[f"netgeo-{n['id']}"] for n in (r1, r2))
    seg = {n["id"]: _segment_cidrs(lab, n["id"]) for n in (r1, r2)}
    (a1,), (a2,) = seg[r1["id"]], seg[r2["id"]]
    assert a1.network == a2.network and a1.network.prefixlen == 30 and a1 != a2
    assert not any(e[:3] == ["ip", "addr", "replace"] for e in r1_box.execs + r2_box.execs)
    ping = next(e for e in r1_box.execs if e[0] == "ping")
    assert ping[-1] == str(a2.ip)
    assert not any(e[0] == "ovs-vsctl" for e in r1_box.execs + r2_box.execs)  # FRR nodes untouched


def _segment_cidrs(lab, node_id):
    """Segment addresses wired onto a node, in wire order."""
    box = lab.store[f"netgeo-{node_id}"]
    return [ipaddress.ip_interface(e[3]) for e in box.execs if e[:3] == ["ip", "addr", "add"]]


async def test_three_frr_on_one_switch_get_unique_ordered_addresses(client, lab):
    pid = (await client.post("/api/projects", json={"name": "OvsThree"})).json()["id"]
    sw = await _node(client, pid, "sw", "switch", "ovs", ports=("p1", "p2", "p3"))
    routers = [await _node(client, pid, f"r{i}", "router", "frr") for i in range(3)]
    links = [await _link(client, pid, r["interfaces"][0]["id"], sw["interfaces"][i]["id"])
             for i, r in enumerate(routers)]
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r0", "dst": "r2", "count": 1})
    assert resp.status_code == 200, resp.text

    addrs = {r["id"]: _segment_cidrs(lab, r["id"]) for r in routers}
    assert all(len(v) == 1 for v in addrs.values())
    ips = [v[0] for v in addrs.values()]
    assert len({i.ip for i in ips}) == 3 and len({i.network for i in ips}) == 1
    assert ips[0].network.prefixlen == 29  # 3 members: smallest block with 3 hosts
    # hosts are handed out in (node id, link id) order, starting at .1
    order = sorted((r["id"], link["id"]) for r, link in zip(routers, links, strict=True))
    by_node = {r["id"]: addrs[r["id"]][0].ip for r in routers}
    assert [by_node[n] for n, _ in order] == sorted(by_node.values())
    assert min(by_node.values()) == ips[0].network.network_address + 1
    # and the same lab plans identically again
    topo = await get_repo().topology(pid)
    assert EmulLabManager._segment_plan(topo) == EmulLabManager._segment_plan(topo)


async def test_ping_endpoint_must_be_frr(client, lab):
    pid, *_ = await _star(client)
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r1", "dst": "sw", "count": 1})
    assert resp.status_code == 422 and "must be routing nodes" in resp.text
    assert not lab.store  # rejected before any container is built


async def test_ping_without_switched_path_still_rejected(client, lab):
    pid, *_ = await _star(client)
    await _node(client, pid, "r3", "router", "frr")
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r1", "dst": "r3", "count": 1})
    assert resp.status_code == 422 and "multi-hop" in resp.text


async def test_two_switch_chain_is_one_segment(client, lab):
    pid = (await client.post("/api/projects", json={"name": "OvsChain"})).json()["id"]
    r1 = await _node(client, pid, "r1", "router", "frr")
    r2 = await _node(client, pid, "r2", "router", "frr")
    r3 = await _node(client, pid, "r3", "router", "frr")
    s1 = await _node(client, pid, "s1", "switch", "ovs", ports=("p1", "p2", "p3"))
    s2 = await _node(client, pid, "s2", "switch", "ovs", ports=("p1", "p2"))
    await _link(client, pid, r1["interfaces"][0]["id"], s1["interfaces"][0]["id"])
    await _link(client, pid, r3["interfaces"][0]["id"], s1["interfaces"][2]["id"])
    await _link(client, pid, s1["interfaces"][1]["id"], s2["interfaces"][0]["id"])
    await _link(client, pid, s2["interfaces"][1]["id"], r2["interfaces"][0]["id"])
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r1", "dst": "r2", "count": 1})
    assert resp.status_code == 200, resp.text
    assert len(lab.store) == 5
    ips = [_segment_cidrs(lab, r["id"])[0] for r in (r1, r2, r3)]
    assert len({i.network for i in ips}) == 1 and len({i.ip for i in ips}) == 3  # one subnet, no clash
    assert ips[0].network.prefixlen == 29  # 3 members -> smallest block with 3 hosts
    ping = next(e for e in lab.store[f"netgeo-{r1['id']}"].execs if e[0] == "ping")
    assert ping[-1] == str(ips[1].ip)


async def test_ovs_node_must_be_kind_switch(client, lab):
    pid = (await client.post("/api/projects", json={"name": "OvsKind"})).json()["id"]
    r1 = await _node(client, pid, "r1", "router", "frr")
    bad = await _node(client, pid, "bad", "router", "ovs")
    await _link(client, pid, r1["interfaces"][0]["id"], bad["interfaces"][0]["id"])
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r1", "dst": "bad", "count": 1})
    assert resp.status_code == 422  # ping endpoint must be FRR
    topo = await get_repo().topology(pid)
    with pytest.raises(SimulationError, match="kind must be 'switch'"):
        await get_emul_lab_manager()._get(topo)
    assert not lab.store


async def test_console_and_capture_on_ovs_are_clear_4xx(client, lab):
    pid, _r1, _r2, sw, *_ = await _star(client)
    resp = await client.post(f"/api/lab/{pid}/emul-captures", json={
        "node_id": sw["id"], "interface_id": sw["interfaces"][0]["id"]})
    assert resp.status_code == 422 and OVS_UNSUPPORTED in resp.text
    topo = await get_repo().topology(pid)
    manager = EmulLabManager()
    for call in (manager.command(topo, sw["id"], "show version"), manager.open_pty(topo, sw["id"])):
        with pytest.raises(SimulationError, match="not supported for ovs nodes yet"):
            await call
    assert not manager.pty_supported(topo, sw["id"])
    assert not lab.store  # refused without building a lab


# --- pure plan: determinism and collision freedom ----------------------------
def test_segment_plan_is_order_independent_and_collision_free():
    links = [("l1", "r1", "s1"), ("l2", "r2", "s1"), ("l3", "s1", "s2"), ("l4", "r3", "s2"),
             ("l5", "r4", "s3"), ("l6", "r5", "s3"), ("l7", "r1", "r6"),  # s3: its own segment; l7 direct
             ("l8", "r7", "s4")]
    plan = segment_plan({"s1", "s2", "s3", "s4"}, links)
    assert plan == segment_plan(["s4", "s3", "s2", "s1"], list(reversed(links)))
    assert set(plan) == {("r1", "l1"), ("r2", "l2"), ("r3", "l4"), ("r4", "l5"), ("r5", "l6"), ("r7", "l8")}
    ips = {k: ipaddress.ip_interface(v) for k, v in plan.items()}
    assert len({i.ip for i in ips.values()}) == len(ips)  # no duplicate address anywhere
    assert ips[("r1", "l1")].network == ips[("r2", "l2")].network == ips[("r3", "l4")].network  # s1+s2 chain
    assert ips[("r4", "l5")].network == ips[("r5", "l6")].network != ips[("r1", "l1")].network
    nets = sorted({i.network for i in ips.values()})
    assert all(not a.overlaps(b) for a in nets for b in nets if a != b)  # segments never overlap
    assert not any(n.overlaps(ipaddress.ip_network(link_subnet("l7")[0])) for n in nets)  # nor the /29 pool
    # members take hosts in (node id, link id) order from .1
    assert [str(ips[k].ip) for k in sorted(k for k in ips if ips[k].network == ips[("r1", "l1")].network)] == [
        str(ips[("r1", "l1")].network.network_address + h) for h in (1, 2, 3)]


def test_segment_plan_sizes_blocks_and_rejects_exhaustion():
    members = [(f"l{i}", f"r{i:02}", "s") for i in range(5)]
    plan = segment_plan(["s"], members)
    assert {ipaddress.ip_interface(v).network.prefixlen for v in plan.values()} == {29}  # 5 hosts -> /29
    assert segment_plan(["s"], []) == {}
    with pytest.raises(ValueError, match="too many"):
        segment_plan(["s"], [(f"l{i}", f"r{i}", "s") for i in range(70000)])
