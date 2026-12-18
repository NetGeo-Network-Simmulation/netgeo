"""N-7: per-project node cap, RAM budget, orphan reconciler and manual prune.

Everything but the last test runs without podman, against a minimal fake
client injected into the real PodmanAdaptor / EmulLabManager.
"""
from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.services.emul_lab import (
    EmulLabManager,
    get_emul_lab_manager,
)
from engine.emulation.adaptor import EmulationStatus
from engine.emulation.podman_adaptor import (
    PodmanAdaptor,
    QuotaExceeded,
    socket_reachable,
)
from engine.netstack.device import Device


class FakeContainer:
    def __init__(self, name, labels, status="running"):
        self.name, self.labels, self.status, self.id = name, labels, status, name
        self.attrs: dict = {}

    def start(self): ...
    def reload(self): ...
    def stop(self): ...

    def exec_run(self, argv, demux=False):  # an FRR whose daemons are up (spawn waits for them)
        return (0, (b"mgmtd zebra staticd", None)) if argv[:1] == ["vtysh"] else (1, (b"", None))

    def remove(self, force=False):
        self.removed = True


class _SparseContainer:
    """What podman-py hands back from list() without sparse=False."""

    def __init__(self, inner):
        self._inner = inner

    status = property(lambda self: "running"["State"])  # noqa: RUF016  # deliberate TypeError, as in podman-py

    def __getattr__(self, name):
        return getattr(self._inner, name)


class FakeClient:
    def __init__(self, containers=()):
        self.store = {c.name: c for c in containers}
        self.images = type("I", (), {"exists": staticmethod(lambda _: True)})()
        self.networks = type("N", (), {"list": staticmethod(list)})()
        self.containers = self

    def list(self, all=False, filters=None, sparse=True, **_):
        # podman-py >=5.8 lists sparsely by default; a sparse Container.status
        # raises TypeError because attrs["State"] is a plain string there.
        if sparse:
            return [_SparseContainer(c) for c in self.store.values()]
        return list(self.store.values())

    def create(self, image, name, labels, **_):
        self.store[name] = FakeContainer(name, labels)
        return self.store[name]

    def get(self, name):
        from podman.errors import NotFound

        if name not in self.store:
            raise NotFound(name)
        return self.store[name]


def owned(name, project="p", kind="frr", status="running"):
    return FakeContainer(
        name, {"netgeo.managed": "true", "netgeo.project": project, "netgeo.lab": "l",
               "netgeo.kind": kind}, status)


def adaptor_with(client, **kw):
    a = PodmanAdaptor(project_id="p", lab_id="l", **kw)
    a._client = client
    return a


def device(n):
    return Device(name=f"r{n}", node_id=f"n{n}", nos="frr", mode="emul")


async def test_destroy_removes_a_container_that_already_exited():
    """podman 5.8 answers stop on an exited container with an empty body, which podman-py
    raises as a JSON ValueError; a crashed node must still be removable (live: bird entrypoint failed)."""

    class Exited(FakeContainer):
        def stop(self):
            raise ValueError("Expecting value: line 1 column 1 (char 0)")

    gone = Exited("netgeo-x", {})
    await adaptor_with(FakeClient([gone])).destroy("x")
    assert gone.removed


async def test_spawn_refused_at_project_node_cap():
    client = FakeClient([owned("netgeo-a")])
    adaptor = adaptor_with(client, max_nodes_per_project=1)
    with pytest.raises(QuotaExceeded, match="MAX_EMUL_NODES_PER_PROJECT"):
        await adaptor.spawn(device(1))
    assert list(client.store) == ["netgeo-a"]  # refused before create


async def test_cap_counts_only_this_project():
    client = FakeClient([owned("netgeo-x", project="other")])
    handle = await adaptor_with(client, max_nodes_per_project=1).spawn(device(1))
    assert handle.node_id == "n1"


async def test_spawn_refused_over_ram_budget_but_stopped_containers_are_free():
    # frr = 96 MB; two running + the new one = 288 MB > 250 MB
    busy = FakeClient([owned("netgeo-a", "x"), owned("netgeo-b", "y")])
    with pytest.raises(QuotaExceeded, match="EMUL_RAM_BUDGET_MB"):
        await adaptor_with(busy, ram_budget_mb=250).spawn(device(1))
    idle = FakeClient([owned("netgeo-a", "x", status="exited"), owned("netgeo-b", "y")])
    await adaptor_with(idle, ram_budget_mb=250).spawn(device(1))


async def test_quota_refusal_is_http_429(client, monkeypatch):
    manager = get_emul_lab_manager()
    monkeypatch.setattr(manager, "_holds_lease", lambda: True)
    monkeypatch.setattr(manager, "acquire_lease", lambda: None)
    monkeypatch.setattr(manager, "_labs", {})
    settings = get_settings()
    monkeypatch.setattr(settings, "MAX_EMUL_NODES_PER_PROJECT", 1)
    fake = FakeClient()

    def factory(**kw):
        return adaptor_with(fake, **{k: v for k, v in kw.items() if k.startswith(("max_", "ram_"))})

    monkeypatch.setattr("app.services.emul_lab.PodmanAdaptor", factory)

    pid = (await client.post("/api/projects", json={"name": "Quota"})).json()["id"]
    ids = []
    for name in ("r1", "r2"):
        body = {"project_id": pid, "name": name, "kind": "router", "nos": "frr", "mode": "emul",
                "interfaces": [{"id": "", "node_id": "", "name": "eth1", "ip": []}]}
        node = (await client.post("/api/nodes", json=body)).json()
        ids.append(node["interfaces"][0]["id"])
    link = await client.post("/api/links", json={"project_id": pid, "a_iface": ids[0], "b_iface": ids[1]})
    assert link.status_code == 201, link.text

    # Real PodmanAdaptor.spawn, cap 1: the first node fits, the second does not.
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "r1", "dst": "r2", "count": 1})
    assert resp.status_code == 429, resp.text
    assert resp.json()["error"]["code"] == "EMUL_QUOTA_EXCEEDED"
    assert "MAX_EMUL_NODES_PER_PROJECT" in resp.json()["error"]["message"]
    assert not manager._labs  # partial lab torn down
    assert not any(getattr(c, "removed", False) is False for c in fake.store.values()), \
        "the one node that did spawn must have been destroyed"


def reconcile_setup(monkeypatch, client, reachable=True):
    manager = EmulLabManager()
    monkeypatch.setattr(manager, "acquire_lease", lambda: None)
    monkeypatch.setattr("app.services.emul_lab.socket_reachable", lambda: reachable)
    monkeypatch.setattr("app.services.emul_lab.PodmanAdaptor", lambda **_: adaptor_with(client))
    return manager


async def test_reconciler_destroys_only_netgeo_managed(monkeypatch):
    mine = owned("netgeo-mine")
    unlabeled = FakeContainer("netgeo-unlabeled", {})
    foreign = FakeContainer("redis", {"netgeo.managed": "true", "netgeo.project": "p", "netgeo.lab": "l"})
    client = FakeClient([mine, unlabeled, foreign])
    assert await reconcile_setup(monkeypatch, client).reconcile_stale() == 1
    assert getattr(mine, "removed", False)
    assert not hasattr(unlabeled, "removed") and not hasattr(foreign, "removed")


async def test_reconciler_is_noop_when_podman_unreachable(monkeypatch):
    def boom(**_):
        raise AssertionError("must not touch podman")

    manager = reconcile_setup(monkeypatch, None, reachable=False)
    monkeypatch.setattr("app.services.emul_lab.PodmanAdaptor", boom)
    assert await manager.reconcile_stale() == 0


async def test_prune_route_drops_labs_and_reconciles(client, monkeypatch):
    manager = get_emul_lab_manager()
    calls = []

    async def fake_destroy(pid):
        calls.append(pid)

    async def fake_reconcile():
        return 3

    monkeypatch.setattr(manager, "_labs", {"proj": object()})
    monkeypatch.setattr(manager, "destroy", fake_destroy)
    monkeypatch.setattr(manager, "reconcile_stale", fake_reconcile)
    resp = await client.post("/api/admin/emul/prune")
    assert resp.status_code == 200 and resp.json() == {"pruned": 3}
    assert calls == ["proj"]


async def test_prune_route_requires_auth(anon_client):
    assert (await anon_client.post("/api/admin/emul/prune")).status_code == 401


@pytest.mark.podman
@pytest.mark.skipif(not socket_reachable(), reason="podman.socket unreachable")
async def test_real_quota_then_reconcile():
    suffix = uuid4().hex[:10]
    adaptor = PodmanAdaptor(project_id=f"quota-{suffix}", lab_id="q", max_nodes_per_project=1)
    manager = EmulLabManager()
    try:
        await adaptor.spawn(Device(name="a", node_id=f"a-{suffix}", nos="frr", mode="emul"))
        with pytest.raises(QuotaExceeded):
            await adaptor.spawn(Device(name="b", node_id=f"b-{suffix}", nos="frr", mode="emul"))
        assert await manager.reconcile_stale() >= 1
        assert await adaptor.status(f"a-{suffix}") == EmulationStatus.ABSENT
    finally:
        await adaptor.destroy(f"a-{suffix}")
        manager.release_lease()
