"""F-07 undo/redo: a deleted node/link is recreated under its old id; a live id is refused."""
from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_node_and_link_recreated_with_same_id(client):
    pid = (await client.post("/api/projects", json={"name": "undo"})).json()["id"]
    a = (await client.post("/api/nodes", json={"project_id": pid, "name": "a", "kind": "switch"})).json()
    b = (await client.post("/api/nodes", json={"project_id": pid, "name": "b", "kind": "switch"})).json()
    link = (await client.post("/api/links", json={"project_id": pid, "a_iface": a["id"], "b_iface": b["id"]})).json()
    a = (await client.get(f"/api/nodes/{a['id']}")).json()

    assert (await client.delete(f"/api/nodes/{a['id']}")).status_code == 200
    body = {k: a[k] for k in ("id", "project_id", "name", "kind", "nos", "x", "y")}
    body["interfaces"] = [{**i, "peer_link_id": None} for i in a["interfaces"]]
    r = await client.post("/api/nodes", json=body)
    assert r.status_code == 201 and r.json()["id"] == a["id"]
    assert [i["id"] for i in r.json()["interfaces"]] == [i["id"] for i in a["interfaces"]]
    r = await client.post("/api/links", json={"id": link["id"], "project_id": pid, "a_iface": link["a_iface"], "b_iface": link["b_iface"]})
    assert r.status_code == 201 and r.json()["id"] == link["id"]

    assert (await client.post("/api/nodes", json=body)).status_code == 409
    other = {"id": link["id"], "project_id": pid, "a_iface": b["id"], "b_iface": a["id"]}
    assert (await client.post("/api/links", json=other)).status_code == 409
    assert (await client.post("/api/nodes", json={**body, "id": "not-a-uuid"})).status_code == 422

