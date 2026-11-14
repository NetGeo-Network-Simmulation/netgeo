"""RC4 QA: multilayer switch routes, RouterOS area names, JunOS port names, pack licences, vendor-bundle provenance."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.netlab import get_lab_manager

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _fresh_labs():
    get_lab_manager()._labs.clear()
    yield
    get_lab_manager()._labs.clear()


async def _cli(client, pid, node, *lines):
    out = ""
    for line in lines:
        resp = await client.post(f"/api/lab/{pid}/cli", json={"node": node, "command": line})
        assert resp.status_code == 200, resp.text
        out += resp.json()["output"]
    return out


async def test_l3_switch_with_a_routed_port_answers_ping(client):
    pid = (await client.post("/api/projects", json={"name": "l3"})).json()["id"]
    sw = (await client.post("/api/nodes", json={"project_id": pid, "name": "SW1", "device_type_id": "switches:cisco-c9300-48p-access"})).json()
    r1 = (await client.post("/api/nodes", json={"project_id": pid, "name": "R1", "kind": "router", "nos": "ios"})).json()
    link = await client.post("/api/links", json={"project_id": pid, "a_iface": sw["id"], "b_iface": r1["id"]})
    assert link.status_code == 201, link.text
    port = next(i["name"] for i in (await client.get(f"/api/nodes/{sw['id']}")).json()["interfaces"] if i["peer_link_id"])
    await _cli(client, pid, "SW1", "enable", "configure terminal", "ip routing", f"interface {port}", "no switchport",
               "ip address 10.0.12.1 255.255.255.252", "no shutdown", "end")
    await _cli(client, pid, "R1", "enable", "configure terminal", "interface eth0", "ip address 10.0.12.2 255.255.255.252", "no shutdown", "end")
    out = await _cli(client, pid, "R1", "ping 10.0.12.1")
    assert "Success rate is 100 percent" in out
    assert "not simulated" not in await _cli(client, pid, "SW1", "ping 10.0.12.2 | include Success")


async def test_junos_auto_provisioned_port_uses_the_vendor_name(client):
    pid = (await client.post("/api/projects", json={"name": "j"})).json()["id"]
    a = (await client.post("/api/nodes", json={"project_id": pid, "name": "J1", "kind": "router", "nos": "junos"})).json()
    b = (await client.post("/api/nodes", json={"project_id": pid, "name": "J2", "kind": "router", "nos": "junos"})).json()
    await client.post("/api/links", json={"project_id": pid, "a_iface": a["id"], "b_iface": b["id"]})
    assert [i["name"] for i in (await client.get(f"/api/nodes/{a['id']}")).json()["interfaces"]] == ["ge-0/0/0"]


def test_ospf_area_name_survives_writeback():
    from app.services.cliwriteback import _ospf
    from engine.netstack import Network
    from engine.netstack.protocols.ospf import OspfProcess
    from engine.netstack.routing import Router

    net = Network(seed=1)
    r = net.add_device(Router("R", nos="routeros"))
    net.add_iface(r, "ether1", ["10.0.0.1/30"])
    proc = OspfProcess(r, router_id="1.1.1.1", ifaces=["ether1"], areas={"ether1": 0})
    proc.area_names = {0: "a0"}
    r.processes.append(proc)
    assert _ospf(r, {})["networks"][0]["area_name"] == "a0"


def test_every_bundled_pack_states_its_licence():
    for manifest in (ROOT / "network/devices/packs").glob("*/manifest.json"):
        data = json.loads(manifest.read_text())
        if data.get("device_count"):
            assert data.get("licenses"), f"{manifest.parent.name}: license unspecified"


def test_public_vendor_bundle_provenance_mentions_no_logo_art():
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from build_vendor_pack import _no_logo_text

    note = ("Geometry authored for NetGeo; no vendor mesh. The Ubiquiti mark is a generated re-drawing on a separate logo mesh "
            "(trademark_pending); port offsets are UNVERIFIED.")
    out = _no_logo_text({"note": note})["note"]
    assert "logo" not in out and "re-drawing" not in out and "UNVERIFIED" in out
