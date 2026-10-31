"""Audit must-fix #4: dragging a node on the canvas must not reset a live lab."""
from __future__ import annotations

from app.models import Interface, Link, Node, Project, Topology
from app.services import netlab, notify
from app.services.emul_lab import EmulLabManager
from app.store import NotFound


_PROJECT = Project(id="p", name="P", mode="pure-emul")  # fixed created_at


def _topo(**node_a):
    return Topology(
        project=_PROJECT,
        nodes=[
            Node(id="a", project_id="p", name="a", kind="router", nos="frr", mode="emul",
                 interfaces=[Interface(id="ia", node_id="a", name="eth1")], **node_a),
            Node(id="b", project_id="p", name="b", kind="router", nos="frr", mode="emul",
                 interfaces=[Interface(id="ib", node_id="b", name="eth1")]),
        ],
        links=[Link(id="l", project_id="p", a_iface="ia", b_iface="ib")],
    )


def test_fingerprints_ignore_position_but_not_behaviour():
    for fp in (netlab._fingerprint, lambda t: EmulLabManager._fingerprint(t, {})):
        base = fp(_topo())
        assert fp(_topo(x=120.0, y=80.0, lat=1.0, lon=2.0)) == base
        assert fp(_topo(nos_type="x")) != base
    renamed = _topo()
    renamed.nodes[0].name = "other"
    assert netlab._fingerprint(renamed) != netlab._fingerprint(_topo())


async def test_node_changed_destroys_only_for_behaviour_fields(monkeypatch):
    destroyed = []

    class Mgr:
        async def destroy(self, pid):
            destroyed.append(pid)

    monkeypatch.setattr("app.services.emul_lab.get_emul_lab_manager", lambda: Mgr())
    class Repo:
        async def topology(self, pid):
            raise NotFound(pid)

    node = _topo().nodes[0]
    await notify.node_changed(Repo(), node, fields={"x", "y"})
    assert destroyed == []
    await notify.node_changed(Repo(), node, fields={"x", "nos"})
    assert destroyed == ["p"]
