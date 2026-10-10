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
from engine.emulation.ip_alloc import link_subnet
from engine.emulation.kinds import KINDS
from tests.test_emul_quota import FakeClient, FakeContainer, adaptor_with

PING_OK = b"2 packets transmitted, 2 packets received, 0% packet loss\n64 bytes from x: time=0.5 ms\n"


class LabContainer(FakeContainer):
    def __init__(self, name, labels):
        super().__init__(name, labels)
        self.execs: list[list[str]] = []
        self.attrs = {"NetworkSettings": {"Networks": {}}}

    def exec_run(self, argv, demux=False):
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

    def _net_create(self, name, driver, labels, ipam):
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
    pid, r1, r2, sw, _l1, l2 = await _star(client)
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

    # r1 got an address inside r2's link /29, so the ping is on-link through br0
    r1_box, r2_box = (lab.store[f"netgeo-{n['id']}"] for n in (r1, r2))
    added = [e for e in r1_box.execs if e[:3] == ["ip", "addr", "replace"]]
    assert len(added) == 1
    address, prefix = added[0][3].split("/")
    assert prefix == "29" and ipaddress.ip_address(address) in ipaddress.ip_network(link_subnet(l2["id"])[0])
    ping = next(e for e in r1_box.execs if e[0] == "ping")
    r2_address = r2_box.attrs["NetworkSettings"]["Networks"][f"netgeo-link-{l2['id']}"]["IPAddress"]
    assert ping[-1] == r2_address != address
    assert not any(e[0] == "ovs-vsctl" for e in r1_box.execs + r2_box.execs)  # FRR nodes untouched


async def test_ping_endpoint_must_be_frr(client, lab):
    pid, *_ = await _star(client)
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r1", "dst": "sw", "count": 1})
    assert resp.status_code == 422 and "must be FRR" in resp.text
    assert not lab.store  # rejected before any container is built


async def test_ping_without_switched_path_still_rejected(client, lab):
    pid, *_ = await _star(client)
    await _node(client, pid, "r3", "router", "frr")
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r1", "dst": "r3", "count": 1})
    assert resp.status_code == 422 and "multi-hop" in resp.text


async def test_ping_through_two_chained_ovs(client, lab):
    pid = (await client.post("/api/projects", json={"name": "OvsChain"})).json()["id"]
    r1 = await _node(client, pid, "r1", "router", "frr")
    r2 = await _node(client, pid, "r2", "router", "frr")
    s1 = await _node(client, pid, "s1", "switch", "ovs", ports=("p1", "p2"))
    s2 = await _node(client, pid, "s2", "switch", "ovs", ports=("p1", "p2"))
    await _link(client, pid, r1["interfaces"][0]["id"], s1["interfaces"][0]["id"])
    await _link(client, pid, s1["interfaces"][1]["id"], s2["interfaces"][0]["id"])
    await _link(client, pid, s2["interfaces"][1]["id"], r2["interfaces"][0]["id"])
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r1", "dst": "r2", "count": 1})
    assert resp.status_code == 200, resp.text
    assert len(lab.store) == 4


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
