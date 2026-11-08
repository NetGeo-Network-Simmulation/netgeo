"""RC3 T2/T3: config typed in the native console (/ws/console) is stored, survives a store reload and feeds config-gen."""
from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from app.main import app
from app.services.netlab import get_lab_manager
from app.store import get_repo
from app.store.memory import MemoryRepository
from tests.conftest import make_auth_headers, make_test_token

CCR2116 = "routers:mikrotik-ccr2116-12g-4splus"


def test_ws_console_config_persists_and_feeds_configgen(tmp_path, monkeypatch):
    get_lab_manager()._labs.clear()
    state = tmp_path / "state.json"
    monkeypatch.setattr(get_repo(), "_state_path", state)
    c, h = TestClient(app), make_auth_headers()
    pid = c.post("/api/projects", json={"name": "ws"}, headers=h).json()["id"]
    r1 = c.post("/api/nodes", json={"project_id": pid, "name": "R1", "device_type_id": CCR2116}, headers=h).json()
    host = c.post("/api/nodes", json={"project_id": pid, "name": "PC1", "kind": "host",
                                      "interfaces": [{"id": "", "node_id": "", "name": "eth0", "type": "eth"}]}, headers=h).json()

    def console(node, *lines):
        with c.websocket_connect(f"/ws/console/{node['id']}?token={make_test_token()}") as ws:
            ws.receive_json()
            for line in lines:
                ws.send_json({"type": "input", "data": line})
                ws.receive_json()

    console(r1, "/ip address add address=192.168.1.1/24 interface=ether1",
            "/ip address add address=10.0.0.2/30 interface=ether1",
            "/routing ospf instance add name=o1 version=2 router-id=1.1.1.1",
            "/routing ospf area add name=backbone area-id=0.0.0.0 instance=o1",
            "/routing ospf interface-template add area=backbone networks=192.168.1.0/24 passive")  # bare flag == passive=yes
    console(host, "enable", "configure terminal", "ip default-gateway 192.168.1.1")

    get_repo().flush()
    nodes = {n.name: n for n in asyncio.run(MemoryRepository(state_path=state).topology(pid)).nodes}
    assert nodes["R1"].interfaces[0].ip == ["192.168.1.1/24", "10.0.0.2/30"] and nodes["R1"].intent["ospf"]["enabled"]
    assert nodes["PC1"].intent["gateway"] == "192.168.1.1"
    cfg = c.post("/api/configs/generate", json={"node_id": r1["id"]}, headers=h).json()["content"]
    assert "address=192.168.1.1/24 interface=ether1" in cfg and "/routing ospf" in cfg, cfg
    assert "networks=192.168.1.0/24 passive=yes" in cfg, cfg  # N3
    assert "address=10.0.0.2/30 interface=ether1" in cfg and "/routing ospf instance add name=o1 " in cfg, cfg  # RC3 R7
    gen = lambda n, **kw: c.post("/api/configs/generate", json={"node_id": n["id"], **kw}, headers=h).json()["content"]  # noqa: E731
    assert "gateway: 192.168.1.1" in gen(host), "N4 forgeos"


def test_create_node_from_bundle_alias_stores_listed_id():
    c, h = TestClient(app), make_auth_headers()
    pid = c.post("/api/projects", json={"name": "alias"}, headers=h).json()["id"]
    n = c.post("/api/nodes", json={"project_id": pid, "name": "PA", "device_type_id": "palo-alto-networks:paloalto-pa3410-ngfw"}, headers=h).json()
    assert n["device_type_id"] == "firewalls:paloalto-pa3410-ngfw" and n["kind"] == "firewall"


def test_fresh_c9300_ships_nm8x_and_one_psu():
    c, h = TestClient(app), make_auth_headers()
    pid = c.post("/api/projects", json={"name": "c93"}, headers=h).json()["id"]
    n = c.post("/api/nodes", json={"project_id": pid, "name": "S", "device_type_id": "switches:cisco-c9300-48p-access"}, headers=h).json()
    slots = {s["id"]: s for s in c.get(f"/api/nodes/{n['id']}/modules", headers=h).json()["slots"]}
    assert len(n["interfaces"]) == 56 and slots["nm"]["part"] == "C9300-NM-8X"
    assert slots["psu1"]["state"] == "installed" and slots["psu2"]["state"] == "empty"
