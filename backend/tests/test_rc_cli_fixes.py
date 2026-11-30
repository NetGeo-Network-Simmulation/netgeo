"""RC 1.2.126 QA T6/T7: host default gateway from the console; an L2-only switch says what L3 needs."""
from __future__ import annotations

import pytest

from app.services.netlab import get_lab_manager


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


async def test_host_default_gateway_via_console_is_stored(client):
    pid = (await client.post("/api/projects", json={"name": "h"})).json()["id"]
    await client.post("/api/nodes", json={"project_id": pid, "name": "PC1", "kind": "host",
                                          "interfaces": [{"id": "", "node_id": "", "name": "eth0", "type": "eth"}]})
    out = await _cli(client, pid, "PC1", "enable", "configure terminal", "ip default-gateway 10.0.0.1",
                     "ip route 0.0.0.0 0.0.0.0 10.0.0.254", "ip route 10.9.0.0 255.255.0.0 10.0.0.1")
    assert "default route" in out and "does not route" not in out  # only the non-default route is refused
    node = (await client.get(f"/api/projects/{pid}/topology")).json()["nodes"][0]
    assert node["intent"]["gateway"] == "10.0.0.254"


async def test_l2_switch_l3_commands_name_the_missing_ip_routing(client):
    pid = (await client.post("/api/projects", json={"name": "s"})).json()["id"]
    await client.post("/api/nodes", json={"project_id": pid, "name": "SW1", "device_type_id": "switches:cisco-c9300-48p-access"})
    before = await _cli(client, pid, "SW1", "enable", "show ip route")
    assert "ip routing" in before and "does not route" not in before
    await _cli(client, pid, "SW1", "configure terminal", "ip routing", "end")
    after = await _cli(client, pid, "SW1", "show ip route", "ping 10.0.0.1")
    assert "not simulated" not in after and "does not route" not in after and "Gateway of last resort" in after
