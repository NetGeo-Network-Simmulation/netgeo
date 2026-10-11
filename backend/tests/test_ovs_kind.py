"""N-4: the ``ovs`` kind — registry, quota, per-link add-port, missing-image path.

No podman: a recording fake client is injected into the real PodmanAdaptor. The
real two-FRR-plus-switch ping lives in test_ovs_e2e.py.
"""
from __future__ import annotations

import pytest

from app.services.emul_lab import EmulLabManager
from engine.emulation.ip_alloc import link_subnet
from engine.emulation.kinds import KINDS
from engine.emulation.podman_adaptor import LocalImageMissing, QuotaExceeded
from engine.model import InterfaceModel, LinkModel
from engine.netstack.device import Device
from tests.test_emul_quota import FakeClient, FakeContainer, adaptor_with, owned


def ovs_device(n=1):
    return Device(name=f"sw{n}", node_id=f"s{n}", nos="ovs", mode="emul")


class ExecContainer(FakeContainer):
    """Records every exec; answers `ip -4 addr show` with one eth1 holding `address`."""

    def __init__(self, name, kind, address=None, bridge_ready=True, project="p"):
        super().__init__(name, {"netgeo.managed": "true", "netgeo.project": project,
                                "netgeo.lab": "l", "netgeo.kind": kind})
        self.execs: list[list[str]] = []
        self.address, self.bridge_ready = address, bridge_ready

    def exec_run(self, argv, demux=False):
        self.execs.append(list(argv))
        if argv[:2] == ["ip", "-4"]:
            out = f"2: eth1@if9: <UP> mtu 1500\n    inet {self.address}/29 scope global eth1\n"
            return 0, (out.encode(), None)
        if "br-exists" in argv:
            return (0 if self.bridge_ready else 2), (b"", None)
        return 0, (b"", None)


class FakeNetwork:
    def connect(self, container, ipv4_address):
        container.address = ipv4_address


class WiringClient(FakeClient):
    def __init__(self, containers):
        super().__init__(containers)
        self.networks = type("N", (), {"create": staticmethod(lambda *a, **k: FakeNetwork())})()


def wire(adaptor, link_id, a_node, b_node):
    return adaptor.wire_link(
        LinkModel(id=link_id, a_iface="ia", b_iface="ib"),
        InterfaceModel(id="ia", node_id=a_node, name="eth1"),
        InterfaceModel(id="ib", node_id=b_node, name="eth1"),
    )


def test_ovs_kind_registered_local_free_minimal_caps():
    spec = KINDS["ovs"]
    assert spec.image.startswith("localhost/netgeo/ovs:")
    assert spec.license_class == "free" and not spec.bundlable  # never pulled
    assert spec.caps == ["NET_ADMIN", "NET_RAW"]  # no SYS_ADMIN, no privileged
    assert 0 < spec.mem_limit_mb <= 256


async def test_ovs_nodes_count_toward_node_cap():
    client = FakeClient([owned("netgeo-sw", kind="ovs")])
    with pytest.raises(QuotaExceeded, match="MAX_EMUL_NODES_PER_PROJECT"):
        await adaptor_with(client, max_nodes_per_project=1).spawn(ovs_device())


async def test_ovs_nodes_count_toward_ram_budget():
    # running ovs reserves 128 MB; + new frr 96 = 224 > 200. A stopped ovs holds no RAM.
    busy = FakeClient([owned("netgeo-sw", "x", kind="ovs")])
    adaptor = adaptor_with(busy, ram_budget_mb=200)
    with pytest.raises(QuotaExceeded, match="EMUL_RAM_BUDGET_MB"):
        await adaptor.spawn(Device(name="r", node_id="n", nos="frr", mode="emul"))
    idle = FakeClient([owned("netgeo-sw", "x", kind="ovs", status="exited")])
    await adaptor_with(idle, ram_budget_mb=200).spawn(Device(name="r", node_id="n", nos="frr", mode="emul"))


async def test_spawn_ovs_creates_container_with_kind_label_and_minimal_caps():
    created = {}

    class Recording(FakeClient):
        def create(self, image, name, labels, **kw):
            created.update(image=image, labels=labels, **kw)
            return super().create(image, name, labels)

    client = Recording()
    handle = await adaptor_with(client).spawn(ovs_device())
    assert created["image"] == KINDS["ovs"].image
    assert created["labels"]["netgeo.kind"] == "ovs"
    assert created["cap_add"] == ["NET_ADMIN", "NET_RAW"]
    assert handle.meta["kind"] == "ovs"


async def test_missing_local_ovs_image_is_reported_unsupported_not_pulled():
    client = FakeClient()
    client.images = type("I", (), {
        "exists": staticmethod(lambda _: False),
        "pull": staticmethod(lambda _: pytest.fail("a local-only image must never be pulled")),
    })()
    with pytest.raises(LocalImageMissing, match="unsupported.*packaging/nos/ovs"):
        await adaptor_with(client).spawn(ovs_device())
    assert not client.store  # refused before create


async def test_wire_link_adds_one_br0_port_per_ovs_endpoint():
    sw = ExecContainer("netgeo-s1", "ovs")
    r1 = ExecContainer("netgeo-r1", "frr")
    r2 = ExecContainer("netgeo-r2", "frr")
    adaptor = adaptor_with(WiringClient([sw, r1, r2]), lease_guard=lambda: True)

    await wire(adaptor, "l1", "r1", "s1")  # ovs as endpoint b
    await wire(adaptor, "l2", "s1", "r2")  # ovs as endpoint a

    _, _, ip_a, _ = link_subnet("l2")
    add_ports = [e for e in sw.execs if "add-port" in e]
    assert add_ports == [["ovs-vsctl", "--timeout=10", "--may-exist", "add-port", "br0", "eth1"]] * 2
    assert sw.execs.count(["ip", "addr", "flush", "dev", "eth1"]) == 2  # port keeps no L3 address
    assert sw.address == ip_a  # fake keeps the last connect (l2, endpoint a)
    assert r1.execs == [] and r2.execs == []  # FRR endpoints are untouched


async def test_ovs_port_attach_refuses_foreign_or_unleased_container():
    foreign = ExecContainer("netgeo-s1", "ovs", project="other")
    adaptor = adaptor_with(WiringClient([foreign, ExecContainer("netgeo-r1", "frr")]),
                           lease_guard=lambda: True)
    with pytest.raises(PermissionError, match="ownership"):
        await wire(adaptor, "l1", "r1", "s1")
    assert not any("add-port" in e for e in foreign.execs)

    unleased = ExecContainer("netgeo-s1", "ovs")
    adaptor = adaptor_with(WiringClient([unleased, ExecContainer("netgeo-r1", "frr")]))
    with pytest.raises(PermissionError, match="lease"):
        await wire(adaptor, "l1", "r1", "s1")


async def test_frr_only_link_runs_no_exec():
    a, b = ExecContainer("netgeo-a", "frr"), ExecContainer("netgeo-b", "frr")
    await wire(adaptor_with(WiringClient([a, b])), "l1", "a", "b")
    assert a.execs == [] and b.execs == []


async def test_reconciler_also_removes_orphaned_ovs(monkeypatch):
    sw = owned("netgeo-sw", kind="ovs")
    manager = EmulLabManager()
    monkeypatch.setattr(manager, "acquire_lease", lambda: None)
    monkeypatch.setattr("app.services.emul_lab.socket_reachable", lambda: True)
    monkeypatch.setattr("app.services.emul_lab.PodmanAdaptor", lambda **_: adaptor_with(FakeClient([sw])))
    assert await manager.reconcile_stale() == 1
    assert sw.removed


def test_ovs_kind_gets_the_tun_device():
    # live-proved: without /dev/net/tun ovs-vswitchd cannot create br0 (internal port is a tap)
    assert KINDS["ovs"].devices == ("/dev/net/tun",)
