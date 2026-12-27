"""Module install validation + interface materialisation (app/services/modules.py, app/api/modules.py)."""
from __future__ import annotations

import pytest

from app.api import device_types as dt
from app.api.device_types import DeviceType
from app.models import Interface, Node
from app.services.modules import (
    ModuleError,
    ModuleType,
    cage_family,
    compatible_modules,
    install_module,
    install_transceiver,
    node_state,
    remove_module,
    remove_transceiver,
)

PROV = {"ports": {"status": "V", "source": "https://example.test"}}


def slot(sid, stype, accepts, **kw):
    return {"id": sid, "slot_type": stype, "accepts": accepts, **kw}


DEVICE = DeviceType(
    id="lab:rtr", name="Lab Router", vendor="Acme",
    ports=[{"pattern": "xe{n}", "count": 2, "type": "sfp", "speed_mbps": 10000, "cage": "sfp+"},
           {"pattern": "ge{n}", "count": 2, "type": "eth", "speed_mbps": 1000},
           {"pattern": "old{n}", "count": 1, "type": "sfp", "speed_mbps": 1000}],     # legacy: cage derived
    slots=[slot("nim0", "nim", ["nim"], form_factor="NIM", name_prefix="0/1", group="nim"),
           slot("nim1", "nim", ["nim"], form_factor="NIM", name_prefix="0/2", group="nim"),
           slot("nim2", "nim", ["nim"], form_factor="NIM", name_prefix="0/3", group="nim"),
           slot("sm0", "sm", ["sm"], group="sm"), slot("sm1", "sm", ["sm"], group="sm"),
           slot("half", "line-card", ["linecard"], width="half"),
           slot("pcie1", "pcie", ["nic-pcie"], form_factor="pcie", lanes=8, name_prefix="1"),
           slot("psu1", "psu", ["psu", "blank"], group="power"), slot("psu2", "psu", ["psu", "blank"], group="power"),
           slot("nm", "network-module", ["netmodule", "blank"], form_factor="C9300-NM", name_prefix="1/1",
                must_be_filled=True, blank_part="BLANK", default_module="NM-2"),
           slot("fan1", "fan", ["fan"])],
)


def mod(part, category, **kw):
    base = {"part": part, "category": category, "field_provenance": PROV, "vendor": "Acme", "display_name": part}
    return ModuleType.model_validate({**base, **kw})


def eth_ports(n, pattern="GigabitEthernet{slot}/{n}", **kw):
    return [{"pattern": pattern, "count": n, "type": "eth", "speed_mbps": 1000, **kw}]


CAT = {m.part: m for m in [
    mod("NIM-4G", "nim", form_factor="NIM", ports=eth_ports(4)),
    mod("NIM-LIC", "nim", form_factor="NIM", ports=[{"pattern": "Te{slot}/{n}", "count": 2, "type": "sfp", "speed_mbps": 10000,
                                                    "cage": "sfp+", "license": "FLEX"}]),
    mod("NIM-SFP", "nim", form_factor="NIM", ports=[{"pattern": "Sfp{slot}/{n}", "count": 2, "type": "sfp", "speed_mbps": 10000,
                                                    "cage": "sfp+"}]),
    mod("NIM-OLD", "nim", form_factor="C9300-NM", ports=eth_ports(1, "X{n}")),
    mod("SM-X-72FXS", "sm", consumes=2, ports=eth_ports(2, "Voice{slot}/{n}")),
    mod("SM-X-1", "sm", ports=eth_ports(1, "Sm{slot}/{n}")),
    mod("LC-FULL", "linecard", width="full", ports=eth_ports(1, "Lc/{n}")),
    mod("LC-HALF", "linecard", width="half", ports=eth_ports(1, "Lh/{n}")),
    mod("NIC-X16", "nic-pcie", form_factor="pcie", lanes=16, ports=eth_ports(2, "ens{slot}f{n}")),
    mod("NIC-X8", "nic-pcie", form_factor="pcie", lanes=8, ports=eth_ports(2, "ens{slot}f{n}")),
    mod("NIM-ONLY-OTHER", "nim", form_factor="NIM", ports=eth_ports(1, "O{n}"), incompatible_hosts=["device:rtr"]),
    mod("NIM-LISTED", "nim", form_factor="NIM", ports=eth_ports(1, "L{n}"), compatible_hosts=["device:other-box"]),
    mod("NIM-VENDOR", "nim", form_factor="NIM", ports=eth_ports(1, "V{n}"), compatible_hosts=["vendor:Acme"]),
    mod("NIM-CLASH", "nim", form_factor="NIM", ports=eth_ports(1, "ge{n}", base=0)),
    mod("PSU-700", "psu", power={"rated_w": 700}),
    mod("BLANK", "blank"),
    mod("NM-2", "netmodule", form_factor="C9300-NM", ports=[{"pattern": "Te{slot}/{n}", "base": 1, "count": 2, "type": "sfp+",
                                                            "cage": "sfp+", "speed_mbps": 10000}]),
    mod("NM-4G", "netmodule", form_factor="C9300-NM", ports=[{"pattern": "Gi{slot}/{n}", "base": 1, "count": 4, "type": "sfp",
                                                             "cage": "sfp", "speed_mbps": 1000}]),
    mod("FAN-1", "fan", airflow="front-to-back"),
    # cage modules
    mod("SFPP-SR", "transceiver", form_factor="sfp+", speed_mbps=10000),
    mod("SFP-SX", "transceiver", form_factor="sfp", speed_mbps=1000),
    mod("QSFP-SR4", "transceiver", form_factor="qsfp28", speed_mbps=100000),
    mod("SFP28-SR", "transceiver", form_factor="sfp28", speed_mbps=25000),
    mod("SFPP-FAST", "transceiver", form_factor="sfp+", speed_mbps=25000),
    mod("SFPP-CISCO", "transceiver", form_factor="sfp+", speed_mbps=10000, compatible_hosts=["vendor:Cisco"]),
    mod("DAC-1M", "dac", form_factor="sfp+", speed_mbps=10000),
]}


def new_node(device=DEVICE, **kw) -> Node:
    ifaces = [Interface(id=f"i{i}", node_id="n1", name=name, type=t, speed=s)
              for i, (name, t, s) in enumerate([("xe0", "sfp", 10000), ("xe1", "sfp", 10000),
                                                ("ge0", "eth", 1000), ("ge1", "eth", 1000), ("old0", "sfp", 1000)])]
    return Node(id="n1", project_id="p", name="r1", device_type_id=device.id, interfaces=ifaces, **kw)


def code(fn, *a, **kw):
    with pytest.raises(ModuleError) as exc:
        fn(*a, **kw)
    return exc.value.code


def install(node, part, slot_id=None, **kw):
    return install_module(node, DEVICE, CAT, part, slot_id, **kw)


def names(node):
    return [i.name for i in node.interfaces]


# --- materialisation -----------------------------------------------------------
def test_nim_install_adds_real_interfaces():
    node = install(new_node(), "NIM-4G", "nim0")
    added = [i for i in node.interfaces if i.module_ref == "nim0"]
    assert [i.name for i in added] == [f"GigabitEthernet0/1/{n}" for n in range(4)]
    assert all(i.node_id == "n1" and i.type == "eth" and i.speed == 1000 and i.admin_enabled for i in added)
    assert len({i.id for i in node.interfaces}) == len(node.interfaces)
    rec = next(r for r in node.installed_modules if r.slot_id == "nim0")
    assert (rec.part, rec.occupies) == ("NIM-4G", ["nim0"])
    assert len(new_node().interfaces) == 5            # input node untouched


def test_pcie_nic_uses_slot_prefix_and_default_to_slot_id():
    node = install(new_node(), "NIC-X8", "pcie1")
    assert names(node)[-2:] == ["ens1f0", "ens1f1"]
    no_prefix = DeviceType(id="lab:x", name="X", slots=[slot("riser-a", "pcie", ["nic-pcie"], form_factor="pcie")])
    out = install_module(new_node(no_prefix), no_prefix, CAT, "NIC-X8", None)
    assert names(out)[-2:] == ["ensriser-af0", "ensriser-af1"]


def test_license_gated_ports_start_disabled_until_licensed():
    off = install(new_node(), "NIM-LIC", "nim0")
    gated = [i for i in off.interfaces if i.module_ref == "nim0"]
    assert all(not i.admin_enabled and i.license_gate == "FLEX" for i in gated)
    on = install(new_node(), "NIM-LIC", "nim0", licenses=["FLEX"])
    assert all(i.admin_enabled and i.license_gate == "FLEX" for i in on.interfaces if i.module_ref == "nim0")


def test_remove_deletes_exactly_the_module_ports():
    node = install(install(new_node(), "NIM-4G", "nim0"), "NIM-4G", "nim1")
    out = remove_module(node, DEVICE, CAT, "nim0", set())
    assert [i.module_ref for i in out.interfaces if i.module_ref] == ["nim1"] * 4
    assert [r.slot_id for r in out.installed_modules if r.slot_id in ("nim0", "nim1")] == ["nim1"]
    assert code(remove_module, out, DEVICE, CAT, "nim0", set()) == "not_installed"


def test_remove_refused_while_cabled():
    node = install(new_node(), "NIM-4G", "nim0")
    first = next(i for i in node.interfaces if i.module_ref == "nim0")
    assert code(remove_module, node, DEVICE, CAT, "nim0", {first.id}) == "ports_in_use"
    wired = node.model_copy(update={"interfaces": [i.model_copy(update={"peer_link_id": "L1"}) if i is first else i
                                                   for i in node.interfaces]})
    assert code(remove_module, wired, DEVICE, CAT, "nim0", set()) == "ports_in_use"


# --- slot rules ----------------------------------------------------------------
def test_slot_must_exist_and_be_free():
    assert code(install, new_node(), "NIM-4G", "nope") == "unknown_slot"
    assert code(install, new_node(), "NOPE", "nim0") == "unknown_module"
    node = install(new_node(), "NIM-4G", "nim0")
    assert code(install, node, "NIM-4G", "nim0") == "slot_occupied"


def test_category_form_factor_width_and_lanes():
    assert code(install, new_node(), "PSU-700", "nim0") == "wrong_category"
    assert code(install, new_node(), "NIM-OLD", "nim0") == "form_factor_mismatch"
    assert code(install, new_node(), "LC-FULL", "half") == "width_mismatch"
    assert install(new_node(), "LC-HALF", "half").installed_modules[-1].part == "LC-HALF"
    assert code(install, new_node(), "NIC-X16", "pcie1") == "lanes_exceeded"
    assert install(new_node(), "NIC-X8", "pcie1").installed_modules[-1].slot_id == "pcie1"


def test_host_compatibility():
    assert code(install, new_node(), "NIM-ONLY-OTHER", "nim0") == "host_incompatible"     # incompatible_hosts
    assert code(install, new_node(), "NIM-LISTED", "nim0") == "host_incompatible"         # not in compatible_hosts
    assert install(new_node(), "NIM-VENDOR", "nim0").installed_modules[-1].part == "NIM-VENDOR"


def test_service_module_consumes_two_slots():
    node = install(new_node(), "SM-X-72FXS", "sm0")
    rec = node.installed_modules[-1]
    assert rec.occupies == ["sm0", "sm1"]
    assert code(install, node, "SM-X-1", "sm1") == "slot_occupied"                         # consumed slot
    assert code(install, new_node(), "SM-X-72FXS", "sm1") == "consumes_unavailable"        # no neighbour
    assert install(install(new_node(), "SM-X-1", "sm1"), "SM-X-1", "sm0").installed_modules[-1].slot_id == "sm0"
    assert code(install, install(new_node(), "SM-X-1", "sm1"), "SM-X-72FXS", "sm0") == "slot_occupied"
    freed = remove_module(node, DEVICE, CAT, "sm1", set())                                  # remove via consumed slot
    assert not [r for r in freed.installed_modules if r.part == "SM-X-72FXS"]
    assert install(freed, "SM-X-72FXS", "sm0").installed_modules[-1].occupies == ["sm0", "sm1"]


def test_psu_count_vs_bays_and_auto_placement():
    node = install(install(new_node(), "PSU-700"), "PSU-700")
    assert [r.slot_id for r in node.installed_modules if r.part == "PSU-700"] == ["psu1", "psu2"]
    assert code(install, node, "PSU-700") == "psu_bays_full"
    assert code(install, node, "PSU-700", "psu1") == "slot_occupied"
    assert install(install(new_node(), "PSU-700"), "BLANK").installed_modules[-1].slot_id == "psu2"   # filler panel
    only = DeviceType(id="lab:nofan", name="NoFan", slots=[slot("s", "nim", ["nim"])])
    assert code(install_module, new_node(only), only, CAT, "FAN-1", None) == "wrong_category"


def test_interface_name_conflict():
    assert code(install, new_node(), "NIM-CLASH", "nim0") == "interface_name_conflict"


def test_default_module_is_adopted_and_swappable():
    node = new_node().model_copy(update={"interfaces": new_node().interfaces + [
        Interface(id="u1", node_id="n1", name="Te1/1/1", type="sfp", speed=10000),
        Interface(id="u2", node_id="n1", name="Te1/1/2", type="sfp", speed=10000)]})
    state = node_state(node, DEVICE, CAT)
    nm = next(s for s in state["slots"] if s["id"] == "nm")
    assert (nm["state"], nm["part"]) == ("installed", "NM-2")                              # default counts, node untouched
    assert node.installed_modules is None
    assert code(install, node, "NM-4G", "nm") == "slot_occupied"
    swapped = remove_module(node, DEVICE, CAT, "nm", set())
    assert [i.name for i in swapped.interfaces] == names(new_node())                       # default ports gone
    assert swapped.installed_modules == []
    both = install(swapped, "NM-4G", "nm")
    assert [i.name for i in both.interfaces][-4:] == [f"Gi1/1/{n}" for n in range(1, 5)]


def test_empty_must_be_filled_slot_warns():
    node = remove_module(new_node(), DEVICE, CAT, "nm", set())
    assert any("'nm' must be filled" in w and "BLANK" in w for w in node_state(node, DEVICE, CAT)["warnings"])
    assert not [w for w in node_state(new_node(), DEVICE, CAT)["warnings"] if "must be filled" in w]


# --- transceivers ----------------------------------------------------------------
def xcvr(node, part, port):
    return install_transceiver(node, DEVICE, CAT, part, port)


def test_cage_family_rules():
    assert cage_family({"type": "sfp", "speed_mbps": 1000}) == "sfp"
    assert cage_family({"type": "sfp", "speed_mbps": 10000}) == "sfp+"
    assert cage_family({"type": "sfp", "speed_mbps": 10000, "cage": "sfp28"}) == "sfp28"
    assert [cage_family({"type": "qsfp", "speed_mbps": s}) for s in (40000, 100000, 400000)] == ["qsfp+", "qsfp28", "qsfp-dd"]
    assert cage_family({"type": "eth", "speed_mbps": 1000}) is None


def test_transceiver_steps_speed_down_and_back():
    node = xcvr(new_node(), "SFPP-SR", "xe0")
    rec = node.installed_modules[-1]
    assert (rec.port, rec.part, rec.prev_speed) == ("xe0", "SFPP-SR", 10000)
    step = xcvr(new_node(), "SFP-SX", "xe0")                                               # 1G SFP in an SFP+ cage
    assert next(i for i in step.interfaces if i.name == "xe0").speed == 1000
    back = remove_transceiver(step, DEVICE, CAT, "xe0")
    assert next(i for i in back.interfaces if i.name == "xe0").speed == 10000
    assert code(remove_transceiver, back, DEVICE, CAT, "xe0") == "not_installed"
    assert xcvr(new_node(), "DAC-1M", "xe1").installed_modules[-1].part == "DAC-1M"


def test_transceiver_errors():
    assert code(xcvr, new_node(), "SFPP-SR", "nope") == "unknown_port"
    assert code(xcvr, new_node(), "SFPP-SR", "ge0") == "not_a_cage"
    assert code(xcvr, new_node(), "QSFP-SR4", "xe0") == "cage_mismatch"                    # wrong cage type
    assert code(xcvr, new_node(), "SFP28-SR", "xe0") == "cage_mismatch"                    # sfp28 part in sfp+ cage
    assert code(xcvr, new_node(), "SFPP-FAST", "xe0") == "speed_exceeds_cage"
    assert code(xcvr, new_node(), "SFPP-SR", "old0") == "cage_mismatch"                    # legacy 1G sfp cage
    assert code(xcvr, new_node(), "SFPP-CISCO", "xe0") == "host_incompatible"
    assert code(xcvr, new_node(), "NIM-4G", "xe0") == "wrong_category"
    assert code(install, new_node(), "SFPP-SR", "nim0") == "wrong_category"
    assert code(xcvr, new_node(), "NOPE", "xe0") == "unknown_module"
    node = xcvr(new_node(), "SFPP-SR", "xe0")
    assert code(xcvr, node, "SFPP-SR", "xe0") == "port_occupied"


def test_transceiver_in_module_cage_goes_with_the_module():
    node = install(new_node(), "NIM-SFP", "nim0")
    cage = "Sfp0/1/0"
    node = xcvr(node, "SFPP-SR", cage)
    assert next(c for c in node_state(node, DEVICE, CAT)["cages"] if c["port"] == cage)["part"] == "SFPP-SR"
    gone = remove_module(node, DEVICE, CAT, "nim0", set())
    assert not [r for r in gone.installed_modules if r.port]


def test_compatible_modules_lists():
    node = new_node()
    nims = {r["module"].part for r in compatible_modules(node, DEVICE, CAT, slot_id="nim0")}
    assert {"NIM-4G", "NIM-SFP", "NIM-VENDOR"} <= nims
    assert not nims & {"PSU-700", "NIM-ONLY-OTHER", "NIM-LISTED", "NIM-OLD", "SFPP-SR"}
    with_bad = {r["module"].part: r for r in compatible_modules(node, DEVICE, CAT, slot_id="nim0", include_incompatible=True)}
    assert with_bad["NIM-OLD"]["code"] == "form_factor_mismatch" and with_bad["NIM-4G"]["ok"] is True
    assert "PSU-700" not in with_bad                                                       # wrong category is noise
    cage = {r["module"].part for r in compatible_modules(node, DEVICE, CAT, port="xe0")}
    assert cage == {"SFPP-SR", "SFP-SX", "DAC-1M"}          # not FAST (speed), SFP28/QSFP (cage), CISCO (host)
    with pytest.raises(ModuleError):
        compatible_modules(node, DEVICE, CAT, port="nope")


# --- API + persistence ---------------------------------------------------------
@pytest.fixture
def packs(monkeypatch):
    monkeypatch.setattr(dt, "_load_enabled_pack_devices", lambda: [DEVICE])
    monkeypatch.setattr(dt, "_load_enabled_pack_modules",
                        lambda: [{**m.model_dump(), "pack_id": "t"} for m in CAT.values()])


async def make_node(client, pid=None):
    pid = pid or (await client.post("/api/projects", json={"name": "m"})).json()["id"]
    body = {"project_id": pid, "name": "r1", "device_type_id": DEVICE.id,
            "interfaces": [{"id": "", "node_id": "", "name": "xe0", "type": "sfp", "speed": 10000}]}
    return pid, (await client.post("/api/nodes", json=body)).json()


async def test_api_install_list_remove_roundtrip(client, packs):
    _, node = await make_node(client)
    nid = node["id"]
    assert (await client.get("/api/module-types", params={"category": "psu"})).json()[0]["part"] == "PSU-700"
    state = (await client.get(f"/api/nodes/{nid}/modules")).json()
    assert {s["id"]: s["state"] for s in state["slots"]}["nim0"] == "empty"
    ok = await client.get(f"/api/nodes/{nid}/modules/compatible", params={"slot_id": "nim0"})
    assert "NIM-4G" in [row["module"]["part"] for row in ok.json()]

    done = await client.post(f"/api/nodes/{nid}/modules", json={"part": "NIM-4G", "slot_id": "nim0"})
    assert done.status_code == 201, done.text
    body = done.json()
    assert next(i["name"] for i in body["node"]["interfaces"] if i["module_ref"] == "nim0") == "GigabitEthernet0/1/0"
    assert {s["id"]: s["part"] for s in body["modules"]["slots"]}["nim0"] == "NIM-4G"
    # the new ports are ordinary node interfaces everywhere else
    again = (await client.get(f"/api/nodes/{nid}")).json()
    assert len(again["interfaces"]) == 1 + 4            # xe0 + the four NIM-4G ports
    # transceiver
    t = await client.post(f"/api/nodes/{nid}/modules", json={"part": "SFPP-SR", "port": "xe0"})
    assert t.status_code == 201, t.text
    # error envelope with machine-readable code
    bad = await client.post(f"/api/nodes/{nid}/modules", json={"part": "NIM-4G", "slot_id": "nim0"})
    assert (bad.status_code, bad.json()["error"]["code"]) == (409, "slot_occupied")
    wrong = await client.post(f"/api/nodes/{nid}/modules", json={"part": "PSU-700", "slot_id": "nim0"})
    assert (wrong.status_code, wrong.json()["error"]["code"]) == (422, "wrong_category")
    both = await client.post(f"/api/nodes/{nid}/modules", json={"part": "x", "slot_id": "a", "port": "b"})
    assert both.status_code == 422
    unknown = await client.post(f"/api/nodes/{nid}/modules", json={"part": "NOPE", "slot_id": "nim0"})
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "unknown_module")

    # a cabled module cannot be pulled
    wired = (await client.get(f"/api/nodes/{nid}")).json()["interfaces"]
    nim_if = next(i for i in wired if i["module_ref"] == "nim0")
    other = (await client.post("/api/nodes", json={"project_id": node["project_id"], "name": "peer", "interfaces": [
        {"id": "", "node_id": "", "name": "ge9", "type": "eth", "speed": 1000}]})).json()  # copper peer: the NIM port is eth
    link = await client.post("/api/links", json={"project_id": node["project_id"], "a_iface": nim_if["id"],
                                                 "b_iface": other["interfaces"][0]["id"]})
    assert link.status_code == 201, link.text
    assert (await client.delete(f"/api/nodes/{nid}/modules", params={"slot_id": "nim0"})).json()["error"]["code"] == "ports_in_use"
    await client.delete(f"/api/links/{link.json()['id']}")
    gone = await client.delete(f"/api/nodes/{nid}/modules", params={"slot_id": "nim0"})
    assert gone.status_code == 200 and not [i for i in gone.json()["node"]["interfaces"] if i["module_ref"]]
    assert (await client.delete(f"/api/nodes/{nid}/modules", params={"port": "xe0"})).status_code == 200
    assert (await client.delete(f"/api/nodes/{nid}/modules")).status_code == 422


async def test_api_node_without_pack_device(client):
    pid = (await client.post("/api/projects", json={"name": "m"})).json()["id"]
    n = (await client.post("/api/nodes", json={"project_id": pid, "name": "plain"})).json()
    assert (await client.get(f"/api/nodes/{n['id']}/modules")).json()["slots"] == []
    r = await client.post(f"/api/nodes/{n['id']}/modules", json={"part": "X", "slot_id": "s"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "unknown_device")
    assert (await client.get("/api/nodes/missing/modules")).status_code == 404


async def test_installed_modules_survive_a_state_file_roundtrip(tmp_path):
    from app.store.memory import MemoryRepository
    path = tmp_path / "state.json"
    repo = MemoryRepository(path)
    node = install(new_node(), "NIM-4G", "nim0")
    await repo.add_node(node)
    await repo.update_node("n1", {"installed_modules": xcvr(node, "SFPP-SR", "xe0").installed_modules})
    reloaded = MemoryRepository(path)
    got = await reloaded.get_node("n1")
    assert [(r.part, r.slot_id, r.port) for r in got.installed_modules] == [("NM-2", "nm", None), ("NIM-4G", "nim0", None),
                                                                                  ("SFPP-SR", None, "xe0")]   # default adopted first
    assert got.interfaces[-1].module_ref == "nim0"
    legacy = (await MemoryRepository(None).add_node(new_node()))
    assert legacy.installed_modules is None


# --- hot-swap power model ------------------------------------------------------
def test_power_health_follows_installed_psus_and_required_fans():
    from app.services.modules import power_health
    dev = DEVICE.model_copy(update={"required_fans": 1})
    node = new_node()
    h = power_health(node, dev, CAT)
    assert h["thermal_warning"] and "fans" in h["warnings"][-1]
    assert (h["psu_state"], h["powered"]) == ("no_power", False)       # bays empty by default
    node = install(node, "PSU-700", "psu1")
    h = power_health(node, DEVICE, CAT)
    assert (h["psu_state"], h["powered"]) == ("not_redundant", True) and "Not redundant" in h["warnings"][0]
    node = install(node, "PSU-700", "psu2")
    assert power_health(node, DEVICE, CAT)["psu_state"] == "ok"
    node = remove_module(remove_module(node, DEVICE, CAT, "psu1", set()), DEVICE, CAT, "psu2", set())
    assert power_health(node, DEVICE, CAT)["powered"] is False


def test_unpowered_node_takes_its_links_down():
    from app.models import Link, Project, Topology
    from app.services.sim import build_model
    a = Node(id="a", project_id="p", name="a", interfaces=[Interface(id="ia", node_id="a", name="e0")], power_state="off")
    b = Node(id="b", project_id="p", name="b", interfaces=[Interface(id="ib", node_id="b", name="e0")])
    topo = Topology(project=Project(id="p", name="p"), nodes=[a, b], links=[Link(id="l", project_id="p", a_iface="ia", b_iface="ib")])
    assert not build_model(topo).links["l"].up
    topo.nodes[0] = a.model_copy(update={"power_state": "on"})
    assert build_model(topo).links["l"].up


async def test_api_replaces_in_one_step_and_keeps_the_old_one_when_refused(client, packs):
    pid, node = await make_node(client)
    url = f"/api/nodes/{node['id']}/modules"
    await client.post(url, json={"part": "NIM-4G", "slot_id": "nim0"})
    held = (await client.post(url, json={"part": "NIM-SFP", "slot_id": "nim0"})).status_code
    assert held >= 400                                                         # full, and not told to take anything out
    fits = (await client.get(f"{url}/compatible", params={"slot_id": "nim0", "replacing": 1})).json()
    assert "NIM-SFP" in str(fits)
    swapped = await client.post(url, json={"part": "NIM-SFP", "slot_id": "nim0", "replace": True})
    assert swapped.status_code == 201
    names_now = {i["name"] for i in (await client.get(f"/api/nodes/{node['id']}")).json()["interfaces"]}
    assert any(n.startswith("Sfp") for n in names_now)
    assert not any(n.startswith("GigabitEthernet0/1/") for n in names_now)
    # refused: the module that was there stays
    assert (await client.post(url, json={"part": "PSU-700", "slot_id": "nim0", "replace": True})).status_code >= 400
    slots = {s["id"]: s for s in (await client.get(url)).json()["slots"]}
    assert "NIM-SFP" in str(slots["nim0"])
    # a port of the module carries a cable: it stays as well
    await client.post(url, json={"part": "NIM-4G", "slot_id": "nim0", "replace": True})
    peer = (await client.post("/api/nodes", json={"project_id": pid, "name": "peer", "interfaces": [
        {"id": "", "node_id": "", "name": "ge9", "type": "eth", "speed": 1000}]})).json()
    port = next(i for i in (await client.get(f"/api/nodes/{node['id']}")).json()["interfaces"] if i["module_ref"] == "nim0")
    link = await client.post("/api/links", json={"project_id": pid, "a_iface": port["id"], "b_iface": peer["interfaces"][0]["id"]})
    assert link.status_code == 201, link.text
    refused = await client.post(url, json={"part": "NIM-SFP", "slot_id": "nim0", "replace": True})
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "ports_in_use")
