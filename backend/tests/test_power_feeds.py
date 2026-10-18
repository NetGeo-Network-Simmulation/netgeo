"""Power feed edges (PWR-2a): connector compatibility, outlet / inlet / PSU counts, cycles, and the CRUD API."""
from __future__ import annotations

import pytest

from app.api import device_types as dt
from app.exceptions.base import AppException
from app.models import PowerFeed
from app.services.power_graph import connector_compat, validate_feed

from tests.power_graph_support import PROJECT, devices, feed, node, pdu, server, ups

DEVS = devices(ups(), ups("p:ups2"), pdu(), server(), server("p:one", psus=1))


def nodes(*ns):
    return {n.id: n for n in ns}


def check(f, ns, others=()):
    return validate_feed(f, ns, DEVS, list(others))


def refused(f, ns, others=()):
    with pytest.raises(AppException) as exc:
        check(f, ns, others)
    return exc.value.code


@pytest.mark.parametrize("outlet,inlet,verdict", [
    ("iec-c13", "iec-c14", True), ("iec-c13-locking", "iec-c14", True), ("iec-c13-c15", "iec-c14", True),
    ("iec-c19", "iec-c20", True), ("iec-c19-c21", "iec-c20", True), ("iec-c19", "iec-c14", True), ("iec-cx-locking", "iec-c20", True),
    ("iec-c13", "iec-c20", False), ("iec-c13", "nema-l5-30p", False), ("iec-c19", "nema-5-15p", False),
    ("nema-5-20r", "nema-5-20p", True), ("nema-5-20r", "nema-5-15p", True), ("nema-l5-30r", "nema-l5-30p", True),
    ("nema-l5-30r", "nema-5-20p", False), ("iec-60309-2p+e-6h", "iec-60309-2p+e-6h", True),
    ("iec-60309-2p+e-6h", "iec-60309-3p+e-6h", False), ("iec-c13", "dc-48v", False), ("dc-breaker-load", "dc-48v", True),
    ("iec-c13", "iec", None), ("iec-c13", "hardwire-3w", None),
])
def test_connector_compat(outlet, inlet, verdict):
    assert connector_compat(outlet, inlet) is verdict


def test_c13_into_c20_is_refused_and_the_mating_pair_is_accepted():
    ns = nodes(node("u", "p:ups"), node("pd", "p:pdu", ru=3), node("s", "p:srv", ru=5, psus=2))
    assert refused(feed("f", "u", "pd", from_outlet="iec-c13"), ns) == "connector_mismatch"      # C13 cord into a C20 inlet
    assert check(feed("f", "u", "pd", from_outlet="iec-c19"), ns) == {"compat": "ok", "outlet": "iec-c19", "inlet": "iec-c20"}
    # the pack lists no connector for a server PSU: a stated C14 inlet is checked, an omitted one is "unverified"
    assert check(feed("f", "pd", "s", from_outlet="iec-c13", to_inlet="iec-c14"), ns)["compat"] == "ok"
    assert check(feed("f", "pd", "s"), ns) == {"compat": "unverified", "outlet": "iec-c13", "inlet": None}


def test_unknown_ends_outlets_groups_and_inlets():
    ns = nodes(node("u", "p:ups"), node("pd", "p:pdu", ru=3), node("s", "p:srv", ru=5, psus=2))
    assert refused(feed("f", "s", "u"), ns) == "not_a_power_source"
    assert refused(feed("f", "ghost", "u"), ns) == "unknown_node"
    assert refused(feed("f", "u", "pd", from_outlet="nema-5-20r"), ns) == "unknown_outlet"
    assert refused(feed("f", "u", "pd", from_outlet="iec-c19", from_outlet_group="b1"), ns) == "outlets_exceeded"   # b1 holds only C13
    assert refused(feed("f", "u", "pd", from_outlet_group="b9"), ns) == "unknown_outlet_group"
    assert refused(feed("f", "u", "pd", to_inlet="iec-c14"), ns) == "unknown_inlet"
    assert refused(feed("f", "u", "pd", to_psu="psu1"), ns) == "unknown_psu"
    assert refused(feed("f", "u", "s", to_psu="psu9"), ns) == "unknown_psu"
    assert check(feed("f", "utility:PLN", "u"), ns)["compat"] == "unverified"


def test_cross_project_node_is_unknown():
    ns = nodes(node("u", "p:ups"), node("s", "p:srv", psus=2))
    other = PowerFeed(id="f", project_id="elsewhere", from_node_id="u", to_node_id="s")
    assert refused(other, ns) == "unknown_node"


def test_outlet_counts_are_not_exceeded():
    ns = nodes(node("u", "p:ups"), *[node(f"s{i}", "p:one", ru=5 + i, psus=1) for i in range(3)])
    c19 = [feed(f"a{i}", "u", f"s{i}", from_outlet="iec-c19") for i in range(2)]      # the UPS has 2 C19 outlets
    assert check(c19[1], ns, c19[:1])
    assert refused(feed("a2", "u", "s2", from_outlet="iec-c19"), ns, c19) == "outlets_exceeded"
    assert check(feed("a2", "u", "s2", from_outlet="iec-c13"), ns, c19)               # C13 outlets are still free
    assert refused(feed("x", "u", "s2", from_outlet="iec-c19", from_outlet_group="b2"), ns, c19) == "outlets_exceeded"


def test_inlet_counts_and_psu_bays():
    ns = nodes(node("u1", "p:ups"), node("u2", "p:ups2"), node("pd", "p:pdu", ru=3), node("s", "p:srv", ru=5, psus=2),
               node("o", "p:one", ru=7, psus=1))
    taken = feed("a", "u1", "pd", from_outlet="iec-c19")
    assert refused(feed("b", "u2", "pd", from_outlet="iec-c19"), ns, [taken]) == "inlets_exceeded"       # the PDU has one inlet
    f1 = feed("c", "u1", "s", to_psu="psu1")
    assert refused(feed("d", "u2", "s", to_psu="psu1"), ns, [f1]) == "psu_already_fed"
    f2 = feed("d", "u2", "s", to_psu="psu2")
    assert check(f2, ns, [f1])
    assert refused(feed("e", "pd", "s"), ns, [f1, f2]) == "inlets_exceeded"                                # two bays, two feeds
    assert refused(feed("e", "u2", "o"), ns, [feed("x", "u1", "o")]) == "inlets_exceeded"
    assert check(f1, ns, [f2])                  # an update is checked against the other feeds only, not against itself


def test_cycles_are_rejected():
    ns = nodes(node("u", "p:ups"), node("pd", "p:pdu", ru=3), node("u2", "p:ups2", ru=5), node("u3", "p:ups2", ru=7))
    down = [feed("a", "u", "pd", from_outlet="iec-c19"), feed("b", "pd", "u2", to_inlet="iec-c20")]
    assert refused(feed("c", "u2", "u", from_outlet="iec-c19"), ns, down) == "feed_cycle"
    assert check(feed("c", "u", "u3", from_outlet="iec-c19"), ns, down)       # a second branch is not a cycle
    with pytest.raises(ValueError):
        PowerFeed(id="s", project_id=PROJECT, from_node_id="u", to_node_id="u")


def test_exactly_one_source():
    with pytest.raises(ValueError):
        PowerFeed(id="s", project_id=PROJECT, to_node_id="u")
    with pytest.raises(ValueError):
        PowerFeed(id="s", project_id=PROJECT, from_node_id="a", from_utility="PLN", to_node_id="u")


# --- API -------------------------------------------------------------------------------------------------------------
async def _project(client, monkeypatch):
    monkeypatch.setattr(dt, "_load_enabled_pack_devices", lambda: list(DEVS.values()))
    pid = (await client.post("/api/projects", json={"name": "pwr"})).json()["id"]
    ids = {}
    for key, did in (("ups", "p:ups"), ("ups2", "p:ups2"), ("pdu", "p:pdu"), ("srv", "p:srv")):
        r = await client.post("/api/nodes", json={"project_id": pid, "name": key, "device_type_id": did})
        ids[key] = r.json()["id"]
    return pid, ids


async def test_feed_crud_api(client, monkeypatch):
    pid, n = await _project(client, monkeypatch)
    body = {"project_id": pid, "from_node_id": n["ups"], "from_outlet": "iec-c19", "to_node_id": n["pdu"], "side": "A"}
    bad = await client.post("/api/power-feeds", json={**body, "from_outlet": "iec-c13"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "connector_mismatch"
    r = await client.post("/api/power-feeds", json=body)
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert (await client.get(f"/api/power-feeds/{fid}")).json()["from_outlet"] == "iec-c19"
    assert [f["id"] for f in (await client.get("/api/power-feeds", params={"project_id": pid})).json()] == [fid]
    loop = await client.post("/api/power-feeds", json={"project_id": pid, "from_node_id": n["pdu"], "to_node_id": n["ups"]})
    assert loop.json()["error"]["code"] == "feed_cycle"
    patched = await client.patch(f"/api/power-feeds/{fid}", json={"side": "B", "phase": "L2", "label": "feed B"})
    assert patched.status_code == 200 and (patched.json()["side"], patched.json()["phase"]) == ("B", "L2")
    wrong = await client.patch(f"/api/power-feeds/{fid}", json={"from_outlet": "iec-c13"})
    assert wrong.json()["error"]["code"] == "connector_mismatch"
    assert (await client.get(f"/api/power-feeds/{fid}")).json()["from_outlet"] == "iec-c19"      # a refused patch changes nothing
    missing = await client.post("/api/power-feeds", json={**body, "to_node_id": "ghost"})
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "unknown_node"
    assert (await client.delete(f"/api/power-feeds/{fid}")).json() == {"deleted": fid}
    assert (await client.get(f"/api/power-feeds/{fid}")).status_code == 404


async def test_node_delete_drops_its_feeds_and_the_archive_round_trips_them(client, monkeypatch):
    pid, n = await _project(client, monkeypatch)
    f = await client.post("/api/power-feeds", json={"project_id": pid, "from_utility": "PLN", "to_node_id": n["ups"]})
    g = await client.post("/api/power-feeds", json={"project_id": pid, "from_node_id": n["ups"], "from_outlet": "iec-c19",
                                                    "to_node_id": n["pdu"]})
    assert f.status_code == g.status_code == 201
    exported = await client.get(f"/api/projects/{pid}/archive")
    assert exported.status_code == 200, exported.text
    archive = exported.json()
    assert len(archive["power_feeds"]) == 2
    copy = (await client.post("/api/projects/import", json=archive)).json()["id"]
    feeds = (await client.get("/api/power-feeds", params={"project_id": copy})).json()
    assert len(feeds) == 2 and {x["from_utility"] for x in feeds} == {"PLN", None}
    copied = {x["id"] for x in (await client.get(f"/api/projects/{copy}/topology")).json()["nodes"]}
    assert all(x["to_node_id"] in copied for x in feeds)
    await client.delete(f"/api/nodes/{n['ups']}")
    assert (await client.get("/api/power-feeds", params={"project_id": pid})).json() == []
