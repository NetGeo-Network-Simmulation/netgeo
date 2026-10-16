"""The lab cache key covers the image each kind runs, so a changed image rebuilds the lab."""
from __future__ import annotations

from dataclasses import replace

import pytest

from app.models import Interface, Link, Node, Project, Topology
from app.services.emul_lab import EmulLabManager
from engine.emulation.kinds import KINDS


class FakeAdaptor:
    built = 0

    def __init__(self, **kwargs):
        type(self).built += 1

    async def spawn(self, device): ...
    async def wire_link(self, link, a, b, **kw): ...
    async def destroy_link(self, link_id): ...
    async def destroy(self, node_id): ...


def _topo(nos_type=None, nos="frr"):
    return Topology(
        project=Project(id="p", name="P", mode="pure-emul"),
        nodes=[
            Node(id="a", project_id="p", name="a", kind="router", nos=nos, nos_type=nos_type, mode="emul",
                 interfaces=[Interface(id="ia", node_id="a", name="eth1")]),
            Node(id="b", project_id="p", name="b", kind="router", nos="frr", mode="emul",
                 interfaces=[Interface(id="ib", node_id="b", name="eth1")]),
        ],
        links=[Link(id="l", project_id="p", a_iface="ia", b_iface="ib")],
    )


@pytest.fixture
def manager(monkeypatch):
    FakeAdaptor.built = 0
    monkeypatch.setattr("app.services.emul_lab.PodmanAdaptor", FakeAdaptor)
    m = EmulLabManager()
    monkeypatch.setattr(m, "_holds_lease", lambda: True)
    monkeypatch.setattr(m, "acquire_lease", lambda: None)  # POSIX flock, absent on the Windows dev host
    monkeypatch.setattr(m, "_byoi_images", lambda topo: {})
    return m


async def test_unchanged_image_reuses_lab(manager):
    await manager._get(_topo())
    await manager._get(_topo())
    assert FakeAdaptor.built == 1


async def test_bumped_pinned_tag_rebuilds(manager, monkeypatch):
    await manager._get(_topo())
    monkeypatch.setitem(KINDS, "frr", replace(KINDS["frr"], image="quay.io/frrouting/frr:10.7.2"))
    await manager._get(_topo())
    assert FakeAdaptor.built == 2


async def test_changed_byoi_image_rebuilds(manager, monkeypatch):
    images = {"frr": "sha256:one"}
    monkeypatch.setattr(manager, "_byoi_images", lambda topo: images)
    await manager._get(_topo())
    await manager._get(_topo())
    assert FakeAdaptor.built == 1
    images["frr"] = "sha256:two"
    await manager._get(_topo())
    assert FakeAdaptor.built == 2


async def test_changed_nos_type_rebuilds(manager):
    await manager._get(_topo())
    await manager._get(_topo(nos_type="ixr-6e"))
    assert FakeAdaptor.built == 2
