"""Small API builders shared by the UX-BE tests (wiring, re-port, auto-rack, hot-swap)."""
from __future__ import annotations

from app.utils.ids import new_id


async def project(client) -> str:
    r = await client.post("/api/projects", json={"name": "ux"})
    assert r.status_code == 201
    return r.json()["id"]


async def node(client, pid: str, name: str, ports=("eth0",), kind="switch", speed=1000, **extra) -> dict:
    """Create a node with named interfaces (``name`` or ``(name, type)`` entries)."""
    nid = new_id()
    ifaces = []
    for p in ports:
        pname, ptype = (p, "eth") if isinstance(p, str) else p
        ifaces.append({"id": new_id(), "node_id": nid, "name": pname, "type": ptype, "speed": speed})
    r = await client.post("/api/nodes", json={"project_id": pid, "name": name, "kind": kind, "interfaces": ifaces, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def iface(n: dict, name: str) -> str:
    return next(i["id"] for i in n["interfaces"] if i["name"] == name)


async def link(client, pid: str, a: dict, an: str, b: dict, bn: str, **extra) -> dict:
    r = await client.post("/api/links", json={"project_id": pid, "a_iface": iface(a, an), "b_iface": iface(b, bn), **extra})
    assert r.status_code == 201, r.text
    return r.json()
