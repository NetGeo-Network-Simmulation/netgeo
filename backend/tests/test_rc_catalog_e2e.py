"""RC 1.2.126 QA (T1-T3, T6-T8, T12): a lab built the way the UI builds it (catalog nodes -> port links -> console
config -> sim) keeps its console config in the stored node, in config-gen output and across a store reload."""
from __future__ import annotations

import pytest

from app.services.netlab import get_lab_manager
from app.store import get_repo
from app.store.memory import MemoryRepository

CCR2116, CCR2004 = "routers:mikrotik-ccr2116-12g-4splus", "routers:mikrotik-ccr2004-1g-12s-2xs"
C9300, SERVER = "switches:cisco-c9300-48p-access", "lenovo:lenovo-sr650-v4"


@pytest.fixture(autouse=True)
def _fresh_labs():
    get_lab_manager()._labs.clear()
    yield
    get_lab_manager()._labs.clear()


async def test_catalog_lab_end_to_end(client, tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    monkeypatch.setattr(get_repo(), "_state_path", state)
    pid = (await client.post("/api/projects", json={"name": "rc"})).json()["id"]

    async def add(did, name):
        resp = await client.post("/api/nodes", json={"project_id": pid, "name": name, "device_type_id": did})
        assert resp.status_code == 201, resp.text
        return resp.json()

    r1, r2, r3 = await add(CCR2116, "R1"), await add(CCR2116, "R2"), await add(CCR2004, "R3")
    sw, host = await add(C9300, "SW1"), await add(SERVER, "H1")
    port = lambda n, name: next(i["id"] for i in n["interfaces"] if i["name"] == name)  # noqa: E731
    assert [i["name"] for i in r1["interfaces"]][:2] == ["ether1", "ether2"] and "ether0" not in str(r1["interfaces"])
    assert (r1["kind"], r1["nos"], sw["kind"]) == ("router", "routeros", "switch")

    for a, b in [(port(host, "mgmt-eth0"), port(sw, "GigabitEthernet1/0/1")),
                 (port(sw, "GigabitEthernet1/0/2"), port(r1, "ether1")),
                 (port(r1, "ether2"), port(r2, "ether1")), (port(r2, "ether2"), port(r3, "ether1"))]:
        resp = await client.post("/api/links", json={"project_id": pid, "a_iface": a, "b_iface": b})
        assert resp.status_code == 201, resp.text
    bad = await client.post("/api/links", json={"project_id": pid, "a_iface": port(r3, "ether1"), "b_iface": port(r3, "sfp-sfpplus1")})
    assert bad.status_code == 422, "copper port must not wire to an SFP cage"

    async def cli(node, *lines):
        out = ""
        for line in lines:
            resp = await client.post(f"/api/lab/{pid}/cli", json={"node": node, "command": line})
            assert resp.status_code == 200, resp.text
            out += resp.json()["output"]
        return out

    def ospf(rid, *nets):
        return ["/routing ospf instance add name=default version=2 router-id=" + rid,
                "/routing ospf area add name=backbone area-id=0.0.0.0 instance=default",
                "/routing ospf interface-template add area=backbone networks=" + ",".join(nets)]

    await cli("R1", "/ip address add address=192.168.1.1/24 interface=ether1",
              "/ip address add address=10.0.12.1/24 interface=ether2", *ospf("1.1.1.1", "192.168.1.0/24", "10.0.12.0/24"))
    await cli("R2", "/ip address add address=10.0.12.2/24 interface=ether1",
              "/ip address add address=10.0.23.2/24 interface=ether2", *ospf("2.2.2.2", "10.0.12.0/24", "10.0.23.0/24"))
    await cli("R3", "/ip address add address=10.0.23.3/24 interface=ether1", *ospf("3.3.3.3", "10.0.23.0/24"))
    assert "% error" not in await cli("H1", "enable", "configure terminal", "interface mgmt-eth0",
                                       "ip address 192.168.1.10 255.255.255.0", "exit", "ip route 0.0.0.0 0.0.0.0 192.168.1.1")

    # persisted into the stored nodes ...
    stored = {n["name"]: n for n in (await client.get(f"/api/projects/{pid}/topology")).json()["nodes"]}
    assert stored["R1"]["interfaces"][0]["ip"] == ["192.168.1.1/24"]
    assert stored["R1"]["intent"]["ospf"]["router_id"] == "1.1.1.1" and stored["H1"]["intent"]["gateway"] == "192.168.1.1"

    # ... and the sim converges: OSPF routes on R1, host reaches the far subnet through its gateway
    await client.post(f"/api/lab/{pid}/step", json={"duration": 120})
    tables = (await client.get(f"/api/lab/{pid}/tables/R1")).json()
    assert any(r.get("source") == "ospf" and r["prefix"] == "10.0.23.0/24" for r in tables["routes"]), tables
    ping = await client.post(f"/api/lab/{pid}/ping", json={"src": "H1", "dst": "10.0.23.3", "count": 2})
    assert ping.json()["received"] >= 1, ping.text

    # store reload keeps it; Generate config shows address + OSPF
    get_repo().flush()
    reloaded = {n.name: n for n in (await MemoryRepository(state_path=state).topology(pid)).nodes}
    assert reloaded["R2"].interfaces[0].ip == ["10.0.12.2/24"] and reloaded["R2"].intent["ospf"]["enabled"]
    cfg = (await client.post("/api/configs/generate", json={"node_id": stored["R1"]["id"]})).json()["content"]
    assert "address=192.168.1.1/24 interface=ether1" in cfg and "/routing ospf" in cfg, cfg
