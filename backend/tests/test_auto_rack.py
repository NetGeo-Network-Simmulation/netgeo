"""Auto-rack preview/confirm, rack power+heat ceilings (UX-BE item 4)."""
from __future__ import annotations

import pytest

from app.api import device_types as dt
from app.api.device_types import DeviceType
from app.models import Node, Rack
from app.services.auto_rack import plan, revision
from app.store import get_repo

REAL_DEVICES = dt._load_enabled_pack_devices  # before the fixture below swaps the catalog
PROV = {"typical_w": "V", "max_w": "V"}


def device(did, ru, watts, kind="switch"):
    return DeviceType(id=did, name=did, physical={"ru": ru}, power_watts_idle=watts, power_watts_max=watts,
                      power_provenance=PROV, icon=kind)


DEVICES = {d.id: d for d in (device("t:sw1", 1, 60), device("t:sw2", 2, 100), device("t:rtr", 1, 40, "router"),
                             device("t:ap", 0, 10, "ap"), device("t:unk", 1, None),
                             DeviceType(id="t:ups", name="UPS", category="power", physical={"ru": 2},
                                        power_watts_idle=80, power_watts_max=100, power_provenance=PROV,
                                        power_source={"kind": "ups"}, icon="switch"),
                             DeviceType(id="t:preview", name="Preview", physical={"ru": 1},
                                        power_watts_idle=45, power_watts_max=90, icon="switch",
                                        power_provenance={"typical_w": "UNVERIFIED", "max_w": "UNVERIFIED"}))}


@pytest.fixture(autouse=True)
def packs(monkeypatch):
    monkeypatch.setattr(dt, "_load_enabled_pack_devices", lambda: list(DEVICES.values()))


def n(nid, kind="switch", dev=None, **kw):
    return Node(id=nid, project_id="p", name=nid, kind=kind, device_type_id=dev, **kw)


def rk(rid, h=42, **kw):
    return Rack(id=rid, project_id="p", name=rid, ru_height=h, **kw)


def run(nodes, racks, **kw):
    return plan(nodes, racks, DEVICES, {}, **kw)


# --- planner (pure) ------------------------------------------------------------
def test_order_is_role_then_ru_then_id_and_deterministic():
    nodes = [n("z-sw", dev="t:sw1"), n("a-sw2", dev="t:sw2"), n("m-rtr", "router", "t:rtr"), n("b-sw", dev="t:sw1"),
             n("srv", "server")]
    out = run(nodes, [rk("r1")])
    assert [p["node_id"] for p in out["placements"]] == ["m-rtr", "b-sw", "z-sw", "a-sw2", "srv"]
    assert [(p["rack_id"], p["ru_start"], p["ru_span"]) for p in out["placements"]] == [
        ("r1", 1, 1), ("r1", 2, 1), ("r1", 3, 1), ("r1", 4, 2), ("r1", 6, 1)]
    assert run(list(reversed(nodes)), [rk("r1")]) == out          # input order never matters


def test_rejections_carry_a_reason():
    nodes = [n("ap", "ap", "t:ap"), n("pole", "switch", "t:sw1", mount={"type": "pole"}), n("big", dev="t:sw2"),
             n("host", "host")]
    out = run(nodes, [rk("tiny", h=1)])
    assert {r["node_id"]: r["reason"] for r in out["rejected"]} == {
        "ap": "not_rackmountable", "pole": "not_rackmountable", "host": "not_rackmountable", "big": "no_free_ru"}
    assert out["placements"] == []
    assert {r["reason"] for r in run([n("x", dev="t:sw1")], [])["rejected"]} == {"no_rack"}


def test_tower_rejection_says_tower_not_ap():
    msg = run([n("twr", "ap", intent={"map_role": "tower"})], [rk("r1")])["rejected"][0]["message"]
    assert "tower" in msg and "kind ap" not in msg


def test_existing_occupancy_and_sites_are_respected():
    racked = n("old", dev="t:sw2", rack_id="r1", ru_start=1, ru_span=2)
    out = run([racked, n("new", dev="t:sw1")], [rk("r1")])
    assert out["placements"][0]["ru_start"] == 3
    sited = run([n("s", dev="t:sw1", site_id="A")], [rk("r1", site_id="B"), rk("r2", site_id="A")])
    assert sited["placements"][0]["rack_id"] == "r2"


def test_power_and_heat_ceilings_decide_the_rack():
    nodes = [n("a", dev="t:sw1"), n("b", dev="t:sw1")]
    out = run(nodes, [rk("r1", power_capacity_w=100), rk("r2")])
    assert [(p["node_id"], p["rack_id"]) for p in out["placements"]] == [("a", "r1"), ("b", "r2")]
    out = run(nodes, [rk("r1", heat_capacity_w=100)])
    assert [r["reason"] for r in out["rejected"]] == ["heat_capacity"]
    assert out["capacity_violations"] == [{"rack_id": "r1", "rack": "r1", "kind": "heat", "capacity_w": 100,
                                           "projected_w": 120.0, "node_id": "b"}]
    assert [r["power_w"] for r in out["racks"]] == [60.0]


def test_unknown_power_is_reported_not_counted():
    out = run([n("u", dev="t:unk"), n("nodev", "server")], [rk("r1", power_capacity_w=1)])
    assert [p["node_id"] for p in out["placements"]] == ["u", "nodev"] and out["racks"][0]["power_w"] == 0.0
    assert out["unknown_power"] == ["nodev", "u"]


def test_power_gear_is_placed_at_the_bottom_and_claim_is_available_for_display():
    out = run([n("rt", "router", "t:rtr"), n("ups", "switch", "t:ups"), n("preview", dev="t:preview")], [rk("r1")])
    assert [(p["node_id"], p["ru_start"], p["ru_span"]) for p in out["placements"]] == [
        ("ups", 1, 2), ("rt", 3, 1), ("preview", 4, 1),
    ]
    preview = next(p for p in out["placements"] if p["node_id"] == "preview")
    assert (preview["watts"], preview["power_w"], preview["power_status"]) == (0.0, 90.0, "unverified")
    assert out["order"] == ["power", "role", "ru", "id"]


def test_rack_already_over_its_ceiling_is_a_violation():
    out = run([n("old", dev="t:sw2", rack_id="r1", ru_start=1, ru_span=2)], [rk("r1", power_capacity_w=50)])
    assert out["capacity_violations"] == [{"rack_id": "r1", "rack": "r1", "kind": "power", "capacity_w": 50,
                                           "projected_w": 100.0}]


def test_node_and_rack_filters():
    out = run([n("a", dev="t:sw1"), n("b", dev="t:sw1")], [rk("r1"), rk("r2")], node_ids={"b"}, rack_ids={"r2"})
    assert [(p["node_id"], p["rack_id"]) for p in out["placements"]] == [("b", "r2")]


def test_revision_tracks_exactly_what_the_plan_reads():
    nodes, racks = [n("a", dev="t:sw1")], [rk("r1")]
    base = revision(nodes, racks, DEVICES, {})
    assert base == revision(list(nodes), list(racks), DEVICES, {})
    assert base != revision([n("a", dev="t:sw1", rack_id="r1", ru_start=1)], racks, DEVICES, {})
    assert base != revision(nodes, [rk("r1", power_capacity_w=500)], DEVICES, {})
    assert base != revision(nodes + [n("b", "router")], racks, DEVICES, {})
    assert base == revision([nodes[0].model_copy(update={"name": "renamed"})], racks, DEVICES, {})   # names are not read


# --- API ----------------------------------------------------------------------
async def _seed(client):
    pid = (await client.post("/api/projects", json={"name": "ar"})).json()["id"]
    repo = get_repo()
    for node in (Node(id="n-sw", project_id=pid, name="sw", kind="switch", device_type_id="t:sw1"),
                 Node(id="n-rt", project_id=pid, name="rt", kind="router", device_type_id="t:rtr"),
                 Node(id="n-ap", project_id=pid, name="ap", kind="ap", device_type_id="t:ap")):
        await repo.add_node(node)
    rack = (await client.post("/api/racks", json={"project_id": pid, "name": "R1", "ru_height": 4,
                                                  "power_capacity_w": 500, "heat_capacity_w": 400})).json()
    return pid, rack


@pytest.mark.asyncio
async def test_rack_capacity_fields_round_trip_and_default_to_none(client):
    pid, rack = await _seed(client)
    assert (rack["power_capacity_w"], rack["heat_capacity_w"]) == (500, 400)
    upd = await client.patch(f"/api/racks/{rack['id']}", json={"power_capacity_w": 900})
    assert (upd.json()["power_capacity_w"], upd.json()["heat_capacity_w"]) == (900, 400)
    plain = (await client.post("/api/racks", json={"project_id": pid, "name": "R2"})).json()
    assert (plain["power_capacity_w"], plain["heat_capacity_w"]) == (None, None)
    assert (await client.post("/api/racks", json={"project_id": pid, "name": "R3", "power_capacity_w": 0})).status_code == 422
    assert Rack.model_validate({"id": "r", "project_id": "p", "name": "old"}).power_capacity_w is None


@pytest.mark.asyncio
async def test_preview_is_deterministic_and_confirm_applies(client):
    pid, rack = await _seed(client)
    first = (await client.post(f"/api/projects/{pid}/auto-rack/preview")).json()
    again = (await client.post(f"/api/projects/{pid}/auto-rack/preview", json={})).json()
    assert first == again
    assert [(p["node_id"], p["ru_start"]) for p in first["placements"]] == [("n-rt", 1), ("n-sw", 2)]
    assert [(r["node_id"], r["reason"]) for r in first["rejected"]] == [("n-ap", "not_rackmountable")]
    assert (await client.get("/api/nodes/n-sw")).json()["rack_id"] is None          # a preview writes nothing
    ok = await client.post(f"/api/projects/{pid}/auto-rack/confirm", json={
        "revision": first["revision"], "placements": [{k: p[k] for k in ("node_id", "rack_id", "ru_start", "ru_span")}
                                                      for p in first["placements"]]})
    assert ok.status_code == 200 and len(ok.json()["applied"]) == 2
    sw = (await client.get("/api/nodes/n-sw")).json()
    assert (sw["rack_id"], sw["ru_start"], sw["ru_span"]) == (rack["id"], 2, 1)
    assert ok.json()["revision"] != first["revision"]


@pytest.mark.asyncio
async def test_stale_revision_is_409_and_applies_nothing(client):
    pid, rack = await _seed(client)
    pre = (await client.post(f"/api/projects/{pid}/auto-rack/preview")).json()
    await client.patch(f"/api/racks/{rack['id']}", json={"power_capacity_w": 777})     # something moved meanwhile
    r = await client.post(f"/api/projects/{pid}/auto-rack/confirm", json={
        "revision": pre["revision"], "placements": [{"node_id": "n-sw", "rack_id": rack["id"], "ru_start": 1}]})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "stale_revision")
    assert (await client.get("/api/nodes/n-sw")).json()["rack_id"] is None
    assert (await client.post(f"/api/projects/{pid}/auto-rack/confirm", json={
        "revision": "bogus", "placements": []})).status_code == 409


@pytest.mark.asyncio
async def test_confirm_is_all_or_nothing(client):
    pid, rack = await _seed(client)
    rev = (await client.post(f"/api/projects/{pid}/auto-rack/preview")).json()["revision"]
    r = await client.post(f"/api/projects/{pid}/auto-rack/confirm", json={"revision": rev, "placements": [
        {"node_id": "n-sw", "rack_id": rack["id"], "ru_start": 1},
        {"node_id": "n-rt", "rack_id": rack["id"], "ru_start": 1}]})                   # overlaps the first
    assert (r.status_code, r.json()["error"]["code"]) == (422, "invalid_placement")
    assert (await client.get("/api/nodes/n-sw")).json()["rack_id"] is None
    too_high = await client.post(f"/api/projects/{pid}/auto-rack/confirm", json={"revision": rev, "placements": [
        {"node_id": "n-sw", "rack_id": rack["id"], "ru_start": 5}]})
    assert too_high.status_code == 422
    unknown = await client.post(f"/api/projects/{pid}/auto-rack/confirm", json={"revision": rev, "placements": [
        {"node_id": "ghost", "rack_id": rack["id"], "ru_start": 1}]})
    assert unknown.status_code == 422


@pytest.mark.asyncio
async def test_unknown_project_is_404(client):
    assert (await client.post("/api/projects/nope/auto-rack/preview")).status_code == 404


def test_a_device_counted_by_its_maximum_is_not_called_uncounted():
    """MikroTik publishes only a maximum: 25 W was in the total while the dialog said it was not."""
    from app.services.power_graph import psu_inlets

    dev = next(d for d in REAL_DEVICES() if d.id == "routers:mikrotik-rb5009ug-s-in")
    node = n("rb", "router", dev.id)
    out = plan([node], [rk("r1")], {dev.id: dev}, {})
    assert out["racks"][0]["power_w"] == 25.0 and out["unknown_power"] == []
    assert [i["domain"] for i in psu_inlets(node, dev, {})] == ["ac"]  # its 24 V adapter plugs into the rack's AC PDU


PACKS = {d.id: d for d in dt._load_enabled_pack_devices()}  # read before the fixtures swap the catalog


def test_batteries_go_lowest_heaviest_first():
    from app.api.modules import load_catalog
    from app.models import Node, Rack
    from app.services.auto_rack import plan as plan_racks
    ids = {"rect": "power:delta-dps-2900b-48-3", "bat": "power:pylontech-us2000c", "ups": "power:apc-srt5krmxli", "sw": "switches:cisco-c9300-48p-access"}
    nodes = [Node(id=k, project_id="p", name=k, device_type_id=v) for k, v in ids.items()]
    out = plan_racks(nodes, [Rack(id="r", project_id="p", name="R")], PACKS, load_catalog())
    at = {p["node_id"]: p["ru_start"] for p in out["placements"]}
    assert at["ups"] == 1 and at["ups"] < at["bat"] < at["rect"] < at["sw"]


@pytest.mark.asyncio
async def test_a_23_inch_shelf_is_refused_by_a_19_inch_rack(client, monkeypatch):
    pid, rack = await _seed(client)
    monkeypatch.setattr(dt, "device_index", lambda: PACKS)
    wide = "power:vertiv-pss4850-23gv"
    node = (await client.post("/api/nodes", json={"project_id": pid, "name": "shelf", "kind": "router", "device_type_id": wide})).json()
    moved = await client.patch(f"/api/nodes/{node['id']}", json={"rack_id": rack["id"], "ru_start": 5})
    assert moved.status_code == 422 and "23-inch rack" in moved.text
    preview = (await client.post(f"/api/projects/{pid}/auto-rack/preview")).json()
    assert any(r["node_id"] == node["id"] and "23-inch" in r["message"] for r in preview["rejected"])
    forced = await client.post(f"/api/projects/{pid}/auto-rack/confirm", json={
        "revision": preview["revision"], "placements": [{"node_id": node["id"], "rack_id": rack["id"], "ru_start": 5, "ru_span": 3}]})
    assert forced.status_code == 422 and "23-inch rack" in forced.text
    assert (await client.get(f"/api/nodes/{node['id']}")).json()["rack_id"] is None
