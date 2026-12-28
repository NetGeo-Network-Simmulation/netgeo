"""Rack power / heat budget (app/services/rack_power.py, GET /api/racks/{id}/power)."""
from __future__ import annotations

from app.api import device_types as dt
from app.api.device_types import DeviceType
from app.models import InstalledModule, Node, Rack
from app.services.modules import ModuleType
from app.services.rack_power import rack_power

RACK = Rack(id="r1", project_id="p", name="R1")
PROV = {"power": {"status": "V", "source": "https://example.test"}}


def device(did, typical=None, max_w=None, prov=None, psu_slots=0):
    slots = [{"id": f"psu{i + 1}", "slot_type": "psu", "accepts": ["psu"]} for i in range(psu_slots)]
    return DeviceType(id=did, name=did, power_watts_idle=typical, power_watts_max=max_w,
                      power_provenance=prov, slots=slots or None)


def mod(part, category="nic-pcie", power=None, status="V", **extra):
    return ModuleType.model_validate({"part": part, "category": category, "power": power,
                                      **extra,
                                      "field_provenance": {"power": {"status": status, "source": "x"}}})


def node(nid, did, installed=None, rack="r1", ru=1):
    return Node(id=nid, project_id="p", name=nid, device_type_id=did, rack_id=rack, ru_start=ru,
                installed_modules=installed)


def psus(*slots):
    return [InstalledModule(part="PSU-700" if i % 2 == 0 else "PSU-1000", slot_id=s, occupies=[s]) for i, s in enumerate(slots)]


CAT = {m.part: m for m in [
    mod("PSU-700", "psu", {"rated_w": 700}), mod("PSU-1000", "psu", {"rated_w": 1000}), mod("PSU-700-U", "psu", {"rated_w": 700}, "UNVERIFIED"),
    mod("NIC-10", power={"typical_w": 8, "max_w": 12}), mod("NIC-NOW", power={"typical_w": None, "max_w": None}),
    mod("NIC-UNV", power={"typical_w": 99, "max_w": 99}, status="UNVERIFIED"),
    mod("SFP-SR", "transceiver", {"max_w": 1.0}),
]}


def run(nodes, devices):
    return rack_power(RACK, nodes, {d.id: d for d in devices}, CAT)


def test_totals_btu_and_module_power():
    d = device("a:sw", typical=100, max_w=200)
    out = run([node("n1", "a:sw", [InstalledModule(part="NIC-10", slot_id="s1"),
                                   InstalledModule(part="SFP-SR", port="xe0"),
                                   InstalledModule(part="SFP-SR", port="xe1")])], [d])
    t = out["totals"]
    assert (t["typical_w"], t["max_w"]) == (108.0, 214.0)            # device + NIC; transceivers add max only
    assert (t["typical_btu_h"], t["max_btu_h"]) == (round(108 * 3.412, 1), round(214 * 3.412, 1))
    assert out["unknown"] == [{"node_id": "n1", "node": "n1", "item": "SFP-SR", "field": "typical_w", "reason": "not-published"},
                              {"node_id": "n1", "node": "n1", "item": "SFP-SR", "field": "typical_w", "reason": "not-published"}]


def test_unpublished_unverified_and_unknown_devices_are_reported_not_guessed():
    devs = [device("a:none"), device("a:unv", 500, 900, {"typical_w": "UNVERIFIED", "max_w": "V"}), device("a:ok", 10, 20)]
    out = run([node("n1", "a:none"), node("n2", "a:unv"), node("n3", "a:ok"), node("n4", "builtin-router"), node("n5", None),
               node("n6", "a:ok", [InstalledModule(part="NIC-NOW", slot_id="s"), InstalledModule(part="NIC-UNV", slot_id="t"),
                                   InstalledModule(part="GONE", slot_id="u")])], devs)
    assert (out["totals"]["typical_w"], out["totals"]["max_w"]) == (10 + 10, 900 + 20 + 20)     # n2 max V counted, typical not
    by = {(u["node_id"], u["item"], u["field"]): u for u in out["unknown"]}
    assert by[("n1", "a:none", "typical_w")]["reason"] == "not-published"
    assert by[("n2", "a:unv", "typical_w")] == {"node_id": "n2", "node": "n2", "item": "a:unv", "field": "typical_w",
                                                "reason": "unverified", "claimed_w": 500}
    assert by[("n4", "builtin-router", "typical_w/max_w")]["reason"] == "no-pack-device"      # class estimate, not vendor data
    assert by[("n5", "device", "typical_w/max_w")]["reason"] == "no-pack-device"
    assert by[("n6", "NIC-UNV", "typical_w")]["claimed_w"] == 99
    assert by[("n6", "GONE", "typical_w/max_w")]["reason"] == "part-not-in-catalog"
    assert out["unknown_count"] == len(out["unknown"])


def test_psu_redundancy_levels():
    d = device("a:sw", 100, 500, psu_slots=2)
    two = run([node("n", "a:sw", psus("psu1", "psu2"))], [d])["nodes"][0]["psu"]
    assert (two["status"], two["n_plus_1"], two["two_n"], two["capacity_w"], two["load_w"]) == ("redundant", True, True, 1700.0, 500.0)
    one = run([node("n", "a:sw", psus("psu1"))], [d])["nodes"][0]["psu"]
    assert (one["status"], one["n_plus_1"], one["psu_slots_empty"]) == ("non-redundant", False, 1)
    big = device("a:big", 100, 800, psu_slots=2)                      # 700 + 1000 W, 800 W load: loses the 1000 W unit
    assert run([node("n", "a:big", psus("psu1", "psu2"))], [big])["nodes"][0]["psu"]["status"] == "non-redundant"
    hungry = device("a:h", 100, 2000, psu_slots=2)
    assert run([node("n", "a:h", psus("psu1", "psu2"))], [hungry])["nodes"][0]["psu"]["status"] == "insufficient"
    four = device("a:q", 100, 600, psu_slots=4)
    q = run([node("n", "a:q", psus("psu1", "psu2", "psu3", "psu4"))], [four])["nodes"][0]["psu"]
    assert (q["two_n"], q["n_plus_1"]) == (True, True)                # the two smallest units (1400 W) still carry 600 W
    nothing = run([node("n", "a:sw", [])], [d])["nodes"][0]["psu"]
    assert nothing["status"] == "unknown" and nothing["psu_slots_empty"] == 2
    assert run([node("n", "a:sw2")], [device("a:sw2", 1, 2)])["nodes"][0]["psu"]["status"] == "unmodeled"


def test_unverified_psu_rating_is_not_counted_and_load_basis_is_max_then_typical():
    d = device("a:sw", 100, None, psu_slots=2)
    inst = [InstalledModule(part="PSU-700", slot_id="psu1"), InstalledModule(part="PSU-700-U", slot_id="psu2")]
    out = run([node("n", "a:sw", inst)], [d])
    assert out["nodes"][0]["psu"]["capacity_w"] == 700.0
    assert out["nodes"][0]["psu"]["load_w"] == 100.0                  # typical, because max_w is not published
    assert any(u["item"] == "PSU-700-U" and u["field"] == "rated_w" and u["reason"] == "unverified" for u in out["unknown"])


def test_only_nodes_in_the_rack_count_and_summary():
    d = device("a:sw", 10, 20, psu_slots=2)
    out = run([node("in", "a:sw", psus("psu1", "psu2")), node("out", "a:sw", rack="other"), node("loose", "a:sw", rack=None)], [d])
    assert out["node_count"] == 1 and out["totals"]["max_w"] == 20.0
    assert out["redundancy"]["redundant"] == 1 and out["totals"]["psu_capacity_w"] == 1700.0


def test_rack_domain_defaults_ac_and_rectifier_plant_selects_dc():
    sw = device("a:sw", 10, 20, psu_slots=2)
    assert rack_power(RACK, [node("n", "a:sw")], {"a:sw": sw}, CAT)["power_domain"] == "ac"
    plant = DeviceType(id="a:plant", name="plant", power_source={"kind": "rectifier-plant", "rated_w": 3000})
    dc = Rack(id="r1", project_id="p", name="R1")
    out = rack_power(dc, [node("rt", "a:plant"), node("n", "a:sw")], {"a:sw": sw, "a:plant": plant}, CAT)
    assert out["power_domain"] == "dc" and out["power_domain_source"] == "rectifier-in-rack"
    explicit = Rack(id="r1", project_id="p", name="R1", power_domain="dc")
    assert rack_power(explicit, [node("n", "a:sw")], {"a:sw": sw}, CAT)["power_domain"] == "dc"


def test_dc_psu_in_ac_rack_is_reported_not_silently_connected():
    sw = device("a:sw", 10, 20, psu_slots=1)
    cat = {**CAT, "PSU-DC": mod("PSU-DC", "psu", {"rated_w": 800}, input="dc", inlet_type="dc-ring-lug")}
    n = node("n", "a:sw", [InstalledModule(part="PSU-DC", slot_id="psu1", occupies=["psu1"])])
    out = rack_power(RACK, [n], {"a:sw": sw}, cat)
    assert out["power_domain"] == "ac"
    assert out["power_domain_mismatches"] == [{
        "node_id": "n", "node": "n", "psu_slot": "psu1", "part": "PSU-DC",
        "psu_domain": "dc", "rack_domain": "ac",
        "message": "n's PSU bay 'psu1' is DC-only but R1 is an AC rack",
    }]
    assert out["warnings"] == [{"code": "power_domain_mismatch", **out["power_domain_mismatches"][0]}]


def test_default_modules_count_while_installed_is_untouched():
    d = DeviceType(id="a:sw", name="sw", power_watts_idle=10, power_watts_max=20,
                   slots=[{"id": "psu1", "slot_type": "psu", "accepts": ["psu"], "default_module": "PSU-700"},
                          {"id": "psu2", "slot_type": "psu", "accepts": ["psu"], "default_module": "PSU-1000"}])
    p = run([node("n", "a:sw", None)], [d])["nodes"][0]["psu"]
    assert (p["psu_count"], p["capacity_w"], p["status"]) == (2, 1700.0, "redundant")
    assert run([node("n", "a:sw", [])], [d])["nodes"][0]["psu"]["status"] == "unknown"      # explicitly emptied


async def test_rack_power_endpoint(client, monkeypatch):
    d = device("lab:sw", 100, 300, {"typical_w": "V", "max_w": "V"}, psu_slots=2)
    monkeypatch.setattr(dt, "_load_enabled_pack_devices", lambda: [d])
    monkeypatch.setattr(dt, "_load_enabled_pack_modules", lambda: [{**m.model_dump(), "pack_id": "t"} for m in CAT.values()])
    pid = (await client.post("/api/projects", json={"name": "m"})).json()["id"]
    rack = (await client.post("/api/racks", json={"project_id": pid, "name": "R1"})).json()
    assert rack["power_domain"] == "ac"
    dc = await client.patch(f"/api/racks/{rack['id']}", json={"power_domain": "dc"})
    assert dc.status_code == 200 and dc.json()["power_domain"] == "dc"
    nid = (await client.post("/api/nodes", json={"project_id": pid, "name": "sw1", "device_type_id": "lab:sw"})).json()["id"]
    placed = await client.patch(f"/api/nodes/{nid}", json={"rack_id": rack["id"], "ru_start": 1, "ru_span": 1})
    assert placed.status_code == 200, placed.text
    for _ in range(2):
        r = await client.post(f"/api/nodes/{nid}/modules", json={"part": "PSU-700"})
        assert r.status_code == 201, r.text
    out = (await client.get(f"/api/racks/{rack['id']}/power")).json()
    assert (out["power_domain"], out["power_domain_source"]) == ("dc", "configured")
    assert out["totals"]["typical_w"] == 100.0 and out["totals"]["max_btu_h"] == round(300 * 3.412, 1)
    assert out["nodes"][0]["psu"]["status"] == "redundant" and out["nodes"][0]["psu"]["capacity_w"] == 1400.0
    third = await client.post(f"/api/nodes/{nid}/modules", json={"part": "PSU-700"})
    assert third.json()["error"]["code"] == "psu_bays_full"
    assert (await client.get("/api/racks/nope/power")).status_code == 404


def test_a_switched_off_node_draws_nothing_and_is_counted_off():
    dev = device("d", typical=100, max_w=165, psu_slots=2)
    on = node("a", "d", psus("psu1", "psu2"))
    off = on.model_copy(update={"power_state": "off", "installed_modules": []})
    got = rack_power(RACK, [off], {"d": dev}, CAT)
    assert (got["totals"]["typical_w"], got["totals"]["max_w"], got["redundancy"]["off"]) == (0.0, 0.0, 1)
    assert rack_power(RACK, [on], {"d": dev}, CAT)["totals"]["max_w"] == 165


def test_unpublished_chassis_max_is_bounded_by_the_installed_psu_rating():
    """RC4 QA F29: a C9300-48P with a verified 715 W PSU but no published chassis draw read as 'power unknown'."""
    d = device("a:c9300", psu_slots=2)
    out = run([node("n1", "a:c9300", psus("psu1"))], [d])
    row = out["nodes"][0]
    assert (row["max_w"], row["max_basis"]) == (700.0, "psu_rated")
    assert out["totals"]["max_w"] == 700.0
    assert not [u for u in out["unknown"] if u["field"] == "max_w"]
    assert [u["field"] for u in out["unknown"]] == ["typical_w"]       # typical stays honestly unknown
    published = run([node("n1", "a:sw", psus("psu1"))], [device("a:sw", 100, 200, psu_slots=2)])["nodes"][0]
    assert (published["max_w"], published["max_basis"]) == (200.0, "published")
    bare = run([node("n1", "a:c9300", [])], [d])["nodes"][0]              # no PSU rating to bound it: still unknown
    assert bare["max_w"] == 0.0


def test_external_adapter_dc_device_is_ac_side_no_mismatch():
    hexd = DeviceType(id="a:hex", name="hex", power_supply={"kind": "external-adapter", "count": 1, "input": "dc"})
    out = rack_power(RACK, [node("h", "a:hex")], {"a:hex": hexd}, CAT)
    assert out["power_domain_mismatches"] == []
    bare = DeviceType(id="a:dc", name="dc", power_supply={"kind": "fixed", "count": 1, "input": "dc"})
    assert len(rack_power(RACK, [node("d", "a:dc")], {"a:dc": bare}, CAT)["power_domain_mismatches"]) == 1


def test_a_total_that_misses_figures_says_so():
    weighed = device("a:ok", 10, 20).model_copy(update={"physical": {"weight_kg": 5}})
    known = run([node("n1", "a:ok")], [weighed])
    assert (known["lower_bound"], known["mass_unpublished"]) == ({"typical_w": False, "max_w": False}, 0)
    out = run([node("n1", "a:ok"), node("n2", "a:none"), node("n3", None)], [weighed, device("a:none")])
    assert (out["lower_bound"], out["mass_unpublished"]) == ({"typical_w": True, "max_w": True}, 2)
