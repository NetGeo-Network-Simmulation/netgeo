"""A rack can be renamed, made higher or lower, and taken away; what hangs in the room follows its project on import."""
from __future__ import annotations

from collections import defaultdict

import pytest

SWITCH = "switches:cisco-c9300-48p-access"


async def _plant(client):
    pid = (await client.post("/api/projects", json={"name": "p"})).json()["id"]
    site = (await client.post("/api/sites", json={"project_id": pid, "name": "S"})).json()
    rack = (await client.post("/api/racks", json={"project_id": pid, "site_id": site["id"], "name": "R"})).json()
    node = (await client.post("/api/nodes", json={"project_id": pid, "name": "sw", "kind": "switch", "device_type_id": SWITCH})).json()
    assert (await client.patch(f"/api/nodes/{node['id']}", json={"rack_id": rack["id"], "ru_start": 30, "ru_span": 1})).status_code == 200
    return pid, site, rack, node


@pytest.mark.parametrize("height", [0, -3, 3, 61, 1_000_000])
async def test_a_rack_has_a_height_that_exists(client, height):
    pid = (await client.post("/api/projects", json={"name": "p"})).json()["id"]
    assert (await client.post("/api/racks", json={"project_id": pid, "name": "r", "ru_height": height})).status_code == 422


async def test_rename_and_resize(client):
    _, _, rack, _ = await _plant(client)
    url = f"/api/racks/{rack['id']}"
    low = await client.patch(url, json={"ru_height": 24})
    assert low.status_code == 422 and low.json()["error"]["code"] == "rack_too_low" and "sw" in low.json()["error"]["message"]
    done = (await client.patch(url, json={"ru_height": 30, "name": "Core"})).json()
    assert (done["ru_height"], done["name"]) == (30, "Core")


async def test_delete_leaves_the_devices_in_the_topology(client):
    pid, _, rack, node = await _plant(client)
    assert (await client.delete(f"/api/racks/{rack['id']}")).json() == {"deleted": rack["id"], "unracked": 1}
    topo = (await client.get(f"/api/projects/{pid}/topology")).json()
    assert topo["racks"] == []
    assert [(n["id"], n["rack_id"], n["ru_start"]) for n in topo["nodes"]] == [(node["id"], None, None)]
    assert (await client.delete(f"/api/racks/{rack['id']}")).status_code == 404


def test_a_mounted_device_keeps_its_place_in_an_imported_copy():
    from app.models import Node, NodeKind, Site
    from app.models.schemas import RoomMount, SiteRoom
    from app.services.archive import remap

    room = SiteRoom(width_m=6, depth_m=5.4, mounts=[RoomMount(id="ap", on="ceiling", x=1, z=1), RoomMount(id="gone", on="wall", x=-3, z=0, turn=90)])
    parsed = defaultdict(list, {"nodes": [Node(id="ap", project_id="old", name="ap", kind=NodeKind.ap)], "sites": [Site(id="s", project_id="old", name="S", room=room)]})
    out = remap(parsed, "new")
    assert [m.id for m in out["sites"][0].room.mounts] == [out["nodes"][0].id]


async def test_nothing_reaches_into_another_project(client):
    pid, site, _rack, node = await _plant(client)
    other = (await client.post("/api/projects", json={"name": "other"})).json()["id"]
    far_rack = (await client.post("/api/racks", json={"project_id": other, "name": "far"})).json()
    for call in (client.patch(f"/api/nodes/{node['id']}", json={"rack_id": far_rack["id"], "ru_start": 5}),
                 client.post("/api/racks", json={"project_id": other, "name": "x", "site_id": site["id"]})):
        r = await call
        assert (r.status_code, r.json()["error"]["code"]) == (422, "other_project")
    assert (await client.post("/api/racks", json={"project_id": pid, "name": "x", "site_id": "nope"})).status_code == 404
    assert (await client.post("/api/racks", json={"project_id": "nope", "name": "x"})).status_code == 404
    assert (await client.post("/api/sites", json={"project_id": "nope", "name": "x"})).status_code == 404


async def test_a_link_has_one_cable(client):
    pid, _, _, node = await _plant(client)
    peer = (await client.post("/api/nodes", json={"project_id": pid, "name": "b", "kind": "switch", "device_type_id": SWITCH})).json()
    link = (await client.post("/api/links", json={"project_id": pid, "a_iface": node["interfaces"][0]["id"], "b_iface": peer["interfaces"][0]["id"], "type": "copper"})).json()
    cable = {"project_id": pid, "link_id": link["id"], "media": "cat6"}
    assert (await client.post("/api/cables", json=cable)).status_code == 201
    assert (await client.post("/api/cables", json=cable)).status_code == 409
