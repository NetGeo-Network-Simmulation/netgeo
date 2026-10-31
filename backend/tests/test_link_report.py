"""Atomic re-port: PATCH /links/{id} with a_iface/b_iface (UX-BE item 3)."""
from __future__ import annotations

import pytest

from app.exceptions.base import Conflict
from app.store import get_repo
from tests.ux_support import iface, link, node, project

TX = {"vendor": "x", "sku": "y", "connector": "lc-duplex", "head_family": "sfp-lc"}


async def _setup(client, with_cable=True):
    pid = await project(client)
    a = await node(client, pid, "sw-a", ports=["ge0", "ge1", ("xe0", "sfp"), ("qe0", "qsfp")])
    b = await node(client, pid, "sw-b", ports=["ge0", "ge1"])
    lk = await link(client, pid, a, "ge0", b, "ge0")
    cable = None
    if with_cable:
        r = await client.post("/api/cables", json={
            "project_id": pid, "link_id": lk["id"], "media": "cat6a", "length_m": 7.5, "label": "uplink",
            "cable_profile": "blue", "wiring": "straight"})
        cable = r.json()
    return pid, a, b, lk, cable


async def _marks(client, nid):
    return {i["name"]: i["peer_link_id"] for i in (await client.get(f"/api/nodes/{nid}")).json()["interfaces"]}


@pytest.mark.asyncio
async def test_report_keeps_link_id_and_cable(client):
    pid, a, b, lk, cable = await _setup(client)
    r = await client.patch(f"/api/links/{lk['id']}", json={"a_iface": iface(a, "ge1"), "mtu": 9000})
    assert r.status_code == 200
    out = r.json()
    assert (out["id"], out["a_iface"], out["b_iface"], out["mtu"]) == (lk["id"], iface(a, "ge1"), lk["b_iface"], 9000)
    kept = (await client.get(f"/api/cables/{cable['id']}")).json()
    assert (kept["link_id"], kept["media"], kept["length_m"], kept["label"], kept["cable_profile"], kept["wiring"]) == \
           (lk["id"], "cat6a", 7.5, "uplink", "blue", "straight")
    marks = await _marks(client, a["id"])
    assert (marks["ge0"], marks["ge1"]) == (None, lk["id"])
    assert (await _marks(client, b["id"]))["ge0"] == lk["id"]
    # the freed port can be used by a new link straight away
    assert (await client.post("/api/links", json={"project_id": pid, "a_iface": iface(a, "ge0"), "b_iface": iface(b, "ge1")})).status_code == 201


@pytest.mark.asyncio
async def test_reported_link_survives_a_topology_read(client):
    pid, _a, b, lk, cable = await _setup(client)
    await client.patch(f"/api/links/{lk['id']}", json={"b_iface": iface(b, "ge1")})
    topo = (await client.get(f"/api/projects/{pid}/topology")).json()
    assert [(x["id"], x["b_iface"]) for x in topo["links"]] == [(lk["id"], iface(b, "ge1"))]
    assert [c["id"] for c in topo["cables"]] == [cable["id"]]


@pytest.mark.asyncio
async def test_occupied_port_is_refused_and_nothing_changes(client):
    pid, a, b, lk, _ = await _setup(client)
    other = await link(client, pid, a, "ge1", b, "ge1")
    r = await client.patch(f"/api/links/{lk['id']}", json={"a_iface": iface(a, "ge1")})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "port_occupied")
    assert (await client.get(f"/api/links/{lk['id']}")).json()["a_iface"] == iface(a, "ge0")
    assert (await _marks(client, a["id"])) == {"ge0": lk["id"], "ge1": other["id"], "xe0": None, "qe0": None}


@pytest.mark.asyncio
async def test_store_relink_rechecks_under_the_lock(client):
    pid, a, b, lk, _ = await _setup(client)
    await link(client, pid, a, "ge1", b, "ge1")
    with pytest.raises(Conflict) as exc:
        await get_repo().relink(lk["id"], iface(a, "ge1"), lk["b_iface"])
    assert exc.value.code == "port_occupied"
    assert (await get_repo().get_link(lk["id"])).a_iface == iface(a, "ge0")


@pytest.mark.asyncio
async def test_unknown_same_and_foreign_ports(client):
    _pid, _a, _b, lk, _ = await _setup(client)
    url = f"/api/links/{lk['id']}"
    r = await client.patch(url, json={"a_iface": "nope"})
    assert (r.status_code, r.json()["error"]["code"]) == (404, "port_not_found")
    r = await client.patch(url, json={"a_iface": lk["b_iface"]})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "same_port")
    pid2 = await project(client)
    stranger = await node(client, pid2, "far", ports=["ge0"])
    r = await client.patch(url, json={"a_iface": iface(stranger, "ge0")})
    assert (r.status_code, r.json()["error"]["code"]) == (404, "port_not_found")
    assert (await client.patch("/api/links/missing", json={"a_iface": "x"})).status_code == 404


@pytest.mark.asyncio
async def test_media_must_fit_the_new_port(client):
    _pid, a, _b, lk, _ = await _setup(client)
    r = await client.patch(f"/api/links/{lk['id']}", json={"a_iface": iface(a, "xe0")})   # cat6a onto an SFP port
    assert (r.status_code, r.json()["error"]["code"]) == (422, "media_port_mismatch")
    assert (await client.get(f"/api/links/{lk['id']}")).json()["a_iface"] == iface(a, "ge0")


@pytest.mark.asyncio
async def test_cage_head_must_fit_the_new_port(client):
    pid = await project(client)
    a = await node(client, pid, "sw-a", ports=[("xe0", "sfp"), ("qe0", "qsfp")])
    c = await node(client, pid, "sw-c", ports=[("xe0", "sfp"), ("qe0", "qsfp"), ("xe1", "sfp")])
    lk = await link(client, pid, a, "xe0", c, "xe0")
    await client.post("/api/cables", json={"project_id": pid, "link_id": lk["id"], "media": "mmf_om3",
                                           "transceivers": [TX, None]})
    r = await client.patch(f"/api/links/{lk['id']}", json={"a_iface": iface(a, "qe0")})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "cage_mismatch")   # sfp-lc head on a QSFP port
    ok = await client.patch(f"/api/links/{lk['id']}", json={"b_iface": iface(c, "xe1")})
    assert ok.status_code == 200 and ok.json()["id"] == lk["id"]


@pytest.mark.asyncio
async def test_swapping_the_ends_swaps_the_transceiver_pair(client):
    pid = await project(client)
    sfp_b = await node(client, pid, "sw-c", ports=[("xe0", "sfp")])
    sfp_a = await node(client, pid, "sw-d", ports=[("xe0", "sfp")])
    lk = await link(client, pid, sfp_a, "xe0", sfp_b, "xe0")
    far = {**TX, "sku": "far-end", "head_family": "sfp-dac"}
    cab = (await client.post("/api/cables", json={"project_id": pid, "link_id": lk["id"], "media": "dac",
                                                  "transceivers": [TX, far]})).json()
    r = await client.patch(f"/api/links/{lk['id']}", json={"a_iface": lk["b_iface"], "b_iface": lk["a_iface"]})
    assert r.status_code == 200
    swapped = (await client.get(f"/api/cables/{cab['id']}")).json()["transceivers"]
    assert [t["sku"] for t in swapped] == ["far-end", "y"]


@pytest.mark.asyncio
async def test_rollover_cable_keeps_its_console_end(client):
    pid = await project(client)
    pc = await node(client, pid, "pc", ports=["COM1", "COM2"], kind="host")
    rtr = await node(client, pid, "rtr", ports=["console0", "Gi0/0", "console1"], kind="router")
    lk = await link(client, pid, pc, "COM1", rtr, "console0")
    assert (await client.post("/api/cables", json={"project_id": pid, "link_id": lk["id"], "media": "serial",
                                                   "wiring": "rollover"})).status_code == 201
    # serial media does not fit a plain Gi port, and rollover would lose its console end
    r = await client.patch(f"/api/links/{lk['id']}", json={"b_iface": iface(rtr, "Gi0/0")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "media_port_mismatch"
    assert (await client.patch(f"/api/links/{lk['id']}", json={"b_iface": iface(rtr, "console1")})).status_code == 200


@pytest.mark.asyncio
async def test_property_only_patch_is_unchanged(client):
    _pid, _a, _b, lk, _ = await _setup(client)
    r = await client.patch(f"/api/links/{lk['id']}", json={"bandwidth": 10000})
    assert r.status_code == 200 and r.json()["bandwidth"] == 10000 and r.json()["a_iface"] == lk["a_iface"]
