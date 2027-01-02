"""Node.power_state + slot hot_swappable (C7-A, UX-BE item 6)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.api import device_types as dt
from app.api import modules as modules_api
from app.api.device_types import DeviceType
from app.models import Node
from app.services import device_pack_archive as pack
from app.services.modules import (
    ModuleError,
    ModuleType,
    install_module,
    node_state,
    remove_module,
    slot_hot_swap,
)

C9300 = "switches:cisco-c9300-48p-access"
EVIDENCE_DEVICES = {"nvidia-dgx-h100", "cisco-n9k-c9364d-gx2a-spine",   # every V=true row of memory-vault/research/hot-swap-evidence-2026-10-17.md that has modelled slots
    "cisco-c9300-48p-access", "arista-7050sx3-48yc8c-leaf", "arista-7050cx3-32c-spine", "juniper-qfx5120-48y",
    "edgecore-as7726-32x", "fs-s5860-48sc", "ruckus-icx7850-32q", "netberg-aurora-830", "juniper-mx204-edge",
    "lenovo-sr650-v4", "dell-r760-server", "netapp-aff-a90", "smartoptics-dcp-m-mux", "moxa-mds-g4028-l3-4xgs",
    # ZTE datasheet (sdnfv.zte.com.cn 574bd90c-...pdf) states 9900 Series IMB/MPU/PSU/fan modules are hot pluggable; vault register has no ZTE rows
    "zte-zxr10-9908",
    # Celestica DS5000 installation guide v1 page 6 (3D batch 1, 25 Nov): PSU1-4 and fan modules are hot-swap FRUs
    "celestica-ds5000", "celestica-es1500-48",
    # IEIT NF5280G7 white paper (en.ieisystem.com 1737615292677ff8...pdf) Table 2-2: "Features 2 hot-swap PSUs with 1+1 redundancy."
    "inspur-nf5280g7",
    # NETGEAR PSU installation guide (APS1000W/PSU_IG_EN.pdf) lists M4300-52G-POE+: "In models with more than one PSU, the PSUs are hot-pluggable."
    # Juniper EX4400 hardware guide: PSUs, fans and extension modules are hot-removable/hot-insertable FRUs;
    # an extension module must be taken offline first, but the switch itself stays powered.
    "netgear-m4300-52g-poe-plus", "juniper-ex4400-48p",
    # Cisco hardware overview: "Replace one fan module or one power supply module during operations"; Nokia 7220 IXR-D data sheet Table 1:
    # hot-swappable power supplies and fan modules "Yes".
    "cisco-n9k-c93180yc-fx3-leaf", "nokia-7220-ixr-d3l-leaf",
    # Cisco ASR 9006 V2 power modules and fan trays; Huawei MA5800 control,
    # service, power and fan boards are all listed as hot-swappable.
    "cisco-asr9006-core", "cisco-c9500-distribution", "huawei-ma5800-x7-chassis", "huawei-ma5800-x2"}


def slot(sid, **kw):
    return {"id": sid, "slot_type": "psu", "accepts": ["psu"], **kw}


DEVICE = DeviceType(id="lab:box", name="Box", slots=[slot("fixed", hot_swappable=False), slot("hot", hot_swappable=True),
                                                     slot("mystery")])
CAT = {"PSU": ModuleType.model_validate({"part": "PSU", "category": "psu", "power": {"rated_w": 100},
                                         "field_provenance": {"power": {"status": "V", "source": "x"}}})}


def box(state="on"):
    return Node(id="n", project_id="p", name="box", device_type_id=DEVICE.id, installed_modules=[], power_state=state)


def test_power_state_defaults_to_on_and_old_nodes_load():
    assert Node.model_validate({"id": "n", "project_id": "p", "name": "x"}).power_state == "on"


def test_non_hot_swap_slot_is_refused_while_on_allowed_when_off():
    with pytest.raises(ModuleError) as exc:
        install_module(box(), DEVICE, CAT, "PSU", "fixed")
    assert (exc.value.code, exc.value.status_code) == ("not_hot_swappable", 409)
    installed = install_module(box("off"), DEVICE, CAT, "PSU", "fixed")
    assert installed.installed_modules[0].slot_id == "fixed"
    with pytest.raises(ModuleError) as exc:
        remove_module(installed.model_copy(update={"power_state": "on"}), DEVICE, CAT, "fixed", set())
    assert exc.value.code == "not_hot_swappable"
    assert remove_module(installed.model_copy(update={"power_state": "off"}), DEVICE, CAT, "fixed", set()).installed_modules == []


def test_hot_and_unknown_slots_install_while_on():
    assert install_module(box(), DEVICE, CAT, "PSU", "hot").installed_modules
    assert install_module(box(), DEVICE, CAT, "PSU", "mystery").installed_modules   # unknown: allowed


def test_slot_state_is_true_false_or_unknown_and_listed_in_node_state():
    assert [slot_hot_swap(DEVICE, s) for s in ("fixed", "hot", "mystery", "ghost")] == [False, True, "unknown", "unknown"]
    rows = {s["id"]: s["hot_swappable"] for s in node_state(box(), DEVICE, CAT)["slots"]}
    assert rows == {"fixed": False, "hot": True, "mystery": "unknown"}


def test_validator_accepts_only_bool_or_unknown():
    base = {"id": "d", "display_name": "d", "vendor": "v", "kind": "switch"}
    for value, ok in ((True, True), (False, True), ("unknown", True), ("yes", False), (1, False), (None, False)):
        findings: list[str] = []
        pack.check_device("p", "f.json", {**base, "slots": [slot("s1", hot_swappable=value)]}, findings)
        assert (not findings) is ok, value


def test_pack_data_comes_only_from_the_v_rows():
    root = Path(pack.__file__).resolve().parents[3] / "network" / "devices" / "packs"
    marked: dict[str, dict[str, bool]] = {}
    for f in root.glob("*/devices/*.json"):
        for d in json.loads(f.read_text(encoding="utf-8"))["devices"]:
            for s in d.get("slots") if isinstance(d.get("slots"), list) else []:
                if "hot_swappable" in s:
                    marked.setdefault(d["id"], {})[s["id"]] = s["hot_swappable"]
                    assert (d["field_provenance"]["hot_swappable"]["status"], s["hot_swappable"]) == ("V", True)
    assert set(marked) == EVIDENCE_DEVICES
    assert marked["cisco-c9300-48p-access"] == {"psu1": True, "psu2": True, "fan1": True, "fan2": True, "fan3": True}
    assert marked["netberg-aurora-830"] == {"psu1": True, "psu2": True}        # its fans are UNVERIFIED -> untouched
    assert "r1s1" not in marked["lenovo-sr650-v4"] and "ocp1" not in marked["lenovo-sr650-v4"]
    assert "nm" not in marked["cisco-c9300-48p-access"]
    assert marked["juniper-ex4400-48p"] == {"psu1": True, "psu2": True, "fan1": True, "fan2": True, "em": True}
    assert sum(len(v) for v in marked.values()) == 168  # DGX H100 (6) and Nexus 9364D (6); batch 4 adds ASR 9006 (6), C9500 (3) and MA5800-X7/X2 board, PSU and fan slots (19)


# --- API -----------------------------------------------------------------------
async def _node(client, device_type_id):
    pid = (await client.post("/api/projects", json={"name": "hs"})).json()["id"]
    return (await client.post("/api/nodes", json={"project_id": pid, "name": "sw", "kind": "switch",
                                                  "device_type_id": device_type_id})).json()


@pytest.mark.asyncio
async def test_power_endpoint_toggles_and_validates(client):
    n = await _node(client, C9300)
    assert n["power_state"] == "on"
    off = await client.post(f"/api/nodes/{n['id']}/power", json={"state": "off"})
    assert off.status_code == 200 and off.json()["power_state"] == "off"
    assert (await client.get(f"/api/nodes/{n['id']}")).json()["power_state"] == "off"
    assert (await client.post(f"/api/nodes/{n['id']}/power", json={"state": "off"})).status_code == 200   # idempotent
    assert (await client.post(f"/api/nodes/{n['id']}/power", json={"state": "standby"})).status_code == 422
    assert (await client.post("/api/nodes/nope/power", json={"state": "on"})).status_code == 404


@pytest.mark.asyncio
async def test_api_known_hot_unknown_and_refused(client):
    n = await _node(client, C9300)
    url = f"/api/nodes/{n['id']}/modules"
    # psu2 is a verified hot-swap bay: installs while on, no warning
    ok = await client.post(url, json={"part": "PWR-C1-715WAC-P", "slot_id": "psu2"})
    assert ok.status_code == 201 and ok.json()["warnings"] == []
    # nm (network module) hot-swap is not verified: allowed with a warning
    gone = await client.delete(url, params={"slot_id": "nm"})
    assert gone.status_code == 200 and "not verified" in gone.json()["warnings"][0]
    state = {s["id"]: s["hot_swappable"] for s in gone.json()["modules"]["slots"]}
    assert (state["psu1"], state["nm"]) == (True, "unknown")


@pytest.mark.asyncio
async def test_api_refuses_a_non_hot_swap_slot_while_on(client, monkeypatch):
    monkeypatch.setattr(dt, "_load_enabled_pack_devices", lambda: [DEVICE])
    monkeypatch.setattr(modules_api, "load_catalog", lambda: dict(CAT))
    n = await _node(client, DEVICE.id)
    url = f"/api/nodes/{n['id']}/modules"
    bad = await client.post(url, json={"part": "PSU", "slot_id": "fixed"})
    assert (bad.status_code, bad.json()["error"]["code"]) == (409, "not_hot_swappable")
    await client.post(f"/api/nodes/{n['id']}/power", json={"state": "off"})
    assert (await client.post(url, json={"part": "PSU", "slot_id": "fixed"})).status_code == 201
    await client.post(f"/api/nodes/{n['id']}/power", json={"state": "on"})
    again = await client.delete(url, params={"slot_id": "fixed"})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "not_hot_swappable")


@pytest.mark.asyncio
async def test_pulling_every_psu_downs_node_and_links_everywhere_and_reinsert_restores(client):
    ccr = "routers:mikrotik-ccr2116-12g-4splus"
    pid = (await client.post("/api/projects", json={"name": "hs"})).json()["id"]
    a, b = [(await client.post("/api/nodes", json={"project_id": pid, "name": n, "device_type_id": ccr})).json() for n in "AB"]
    link = (await client.post("/api/links", json={"project_id": pid, "a_iface": a["interfaces"][0]["id"],
                                                  "b_iface": b["interfaces"][0]["id"]})).json()

    async def topo():
        t = (await client.get(f"/api/projects/{pid}/topology")).json()
        return {n["id"]: n["status"] for n in t["nodes"]}, next(l["status"] for l in t["links"] if l["id"] == link["id"])

    for slot in ("psu1", "psu2"):
        assert (await client.delete(f"/api/nodes/{a['id']}/modules", params={"slot_id": slot})).status_code == 200
    nodes, status = await topo()
    assert (nodes[a["id"]], status) == ("stopped", "down")
    ports = (await client.get(f"/api/projects/{pid}/panel-state", params={"nodes": a["id"]})).json()["nodes"][a["id"]]
    assert ports["power"] == "off"
    assert (await client.post(f"/api/nodes/{a['id']}/modules", json={"part": "UP1302C-12", "slot_id": "psu1"})).status_code == 201
    assert (await topo())[1] == "up"
