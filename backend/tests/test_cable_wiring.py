"""Cable.wiring + media (C7-D, UX-BE item 1)."""
from __future__ import annotations

import pytest

from app.models import Cable, CableMedia
from app.services.physical import CABLE_SPECS
from tests.ux_support import link, node, project


async def _cable(client, pid, lk, **kw):
    return await client.post("/api/cables", json={"project_id": pid, "link_id": lk["id"], **kw})


@pytest.mark.asyncio
async def test_wiring_and_new_media_round_trip(client):
    pid = await project(client)
    a, b = await node(client, pid, "sw-a"), await node(client, pid, "sw-b")
    lk = await link(client, pid, a, "eth0", b, "eth0")
    r = await _cable(client, pid, lk, media="aoc", wiring="straight", length_m=20)
    assert r.status_code == 201 and (r.json()["media"], r.json()["wiring"]) == ("aoc", "straight")
    cid = r.json()["id"]
    patched = await client.patch(f"/api/cables/{cid}", json={"wiring": "crossover", "media": "serial"})
    assert (patched.json()["wiring"], patched.json()["media"]) == ("crossover", "serial")
    assert (await client.get(f"/api/cables/{cid}")).json()["wiring"] == "crossover"


@pytest.mark.asyncio
async def test_old_cable_without_wiring_loads_as_none(client):
    pid = await project(client)
    a, b = await node(client, pid, "sw-a"), await node(client, pid, "sw-b")
    lk = await link(client, pid, a, "eth0", b, "eth0")
    r = await _cable(client, pid, lk)
    assert r.json()["wiring"] is None
    assert Cable.model_validate({"id": "c", "project_id": "p", "link_id": "l"}).wiring is None


@pytest.mark.asyncio
async def test_bad_wiring_value_is_422(client):
    pid = await project(client)
    a, b = await node(client, pid, "sw-a"), await node(client, pid, "sw-b")
    lk = await link(client, pid, a, "eth0", b, "eth0")
    assert (await _cable(client, pid, lk, wiring="diagonal")).status_code == 422


@pytest.mark.asyncio
async def test_rollover_needs_a_console_end(client):
    pid = await project(client)
    sw, rtr = await node(client, pid, "sw", ports=["Gi0/1"]), await node(client, pid, "rtr", ports=["console0", "Gi0/0"], kind="router")
    plain = await link(client, pid, sw, "Gi0/1", rtr, "Gi0/0")
    bad = await _cable(client, pid, plain, wiring="rollover")
    assert (bad.status_code, bad.json()["error"]["code"]) == (422, "rollover_requires_console")
    pc = await node(client, pid, "pc", ports=["COM1"], kind="host")
    con = await link(client, pid, pc, "COM1", rtr, "console0")
    ok = await _cable(client, pid, con, wiring="rollover", media="serial")
    assert ok.status_code == 201
    # PATCH path enforces it too
    c2 = (await _cable(client, pid, plain, wiring="straight")).json()
    upd = await client.patch(f"/api/cables/{c2['id']}", json={"wiring": "rollover"})
    assert (upd.status_code, upd.json()["error"]["code"]) == (422, "rollover_requires_console")


def test_new_media_have_specs():
    assert CABLE_SPECS[CableMedia.aoc].max_length_m == 100.0 and CABLE_SPECS[CableMedia.serial].max_length_m == 15.0
