"""Test API end-to-end via httpx (ASGI) — alur penuh §4.

Skenario: buat project -> dua node + interface -> link -> generate config ->
jalankan simulasi. Membuktikan request HTTP nyata mengalir ke service -> store
-> engine / config-gen, memakai store in-memory (tanpa Postgres).
"""
from __future__ import annotations


async def _make_project(client, name="campus") -> str:
    resp = await client.post("/api/projects", json={"name": name, "description": "t"})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _make_node(client, project_id, name, iface_id, ip) -> dict:
    body = {
        "project_id": project_id,
        "name": name,
        "kind": "router",
        "nos": "ios",
        "interfaces": [
            {"id": iface_id, "node_id": "", "name": "eth0", "ip": [ip]}
        ],
    }
    resp = await client.post("/api/nodes", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_health(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


async def test_create_project_and_topology(client):
    pid = await _make_project(client)
    resp = await client.get(f"/api/projects/{pid}/topology")
    assert resp.status_code == 200
    topo = resp.json()
    assert topo["project"]["id"] == pid
    assert topo["nodes"] == []
    assert topo["links"] == []


async def test_missing_project_returns_404_envelope(client):
    resp = await client.get("/api/projects/does-not-exist")
    assert resp.status_code == 404
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "NOT_FOUND"


async def test_full_flow_node_link_config_simulate(client):
    pid = await _make_project(client, "spine-leaf")

    n1 = await _make_node(client, pid, "r1", "r1-e0", "10.0.0.1/24")
    await _make_node(client, pid, "r2", "r2-e0", "10.0.0.2/24")

    # link kedua interface
    link_resp = await client.post(
        "/api/links",
        json={
            "project_id": pid,
            "a_iface": "r1-e0",
            "b_iface": "r2-e0",
            "type": "fiber",
            "bandwidth": 10000,
            "delay": 1.0,
        },
    )
    assert link_resp.status_code == 201, link_resp.text

    # topology kini punya 2 node + 1 link
    topo = (await client.get(f"/api/projects/{pid}/topology")).json()
    assert len(topo["nodes"]) == 2
    assert len(topo["links"]) == 1

    # generate config untuk r1 (vendor diturunkan dari nos=ios)
    cfg_resp = await client.post("/api/configs/generate", json={"node_id": n1["id"]})
    assert cfg_resp.status_code == 201, cfg_resp.text
    artifact = cfg_resp.json()
    assert artifact["vendor"] == "ios"
    assert "r1" in artifact["content"]

    # config muncul di riwayat node
    listed = await client.get("/api/configs", params={"node_id": n1["id"]})
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    # jalankan simulasi -> kernel memproses topology
    sim_resp = await client.post("/api/simulate", json={"project_id": pid, "seed": 7})
    assert sim_resp.status_code == 200, sim_resp.text
    sim = sim_resp.json()
    assert sim["state"] == "completed"
    assert sim["result"]["topology"]["nodes"] == 2
    assert sim["result"]["topology"]["links"] == 1


async def test_config_generate_multi_vendor_via_api(client):
    """Satu node, beberapa permintaan vendor berbeda -> beberapa artifact."""
    pid = await _make_project(client, "multi")
    node = await _make_node(client, pid, "pe1", "pe1-e0", "10.1.1.1/24")

    for vendor in ("ios", "junos", "frr"):
        resp = await client.post(
            "/api/configs/generate",
            json={"node_id": node["id"], "vendor": vendor},
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["vendor"] == vendor

    history = (await client.get("/api/configs", params={"node_id": node["id"]})).json()
    assert len(history) == 3


async def test_node_names_auto_increment_per_type(client):
    """Dropping the same device type repeatedly must yield unique, incrementing
    names — the store rewrites colliding auto-names (EdgeRouter1, EdgeRouter2…)."""
    pid = await _make_project(client, "naming")

    async def _create(name: str) -> str:
        resp = await client.post(
            "/api/nodes",
            json={"project_id": pid, "name": name, "kind": "router", "nos": "ios"},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["name"]

    # Client naively suggests the same name three times; store must dedupe.
    assert await _create("EdgeRouter1") == "EdgeRouter1"
    assert await _create("EdgeRouter1") == "EdgeRouter2"
    assert await _create("EdgeRouter1") == "EdgeRouter3"

    # A different base name is tracked independently.
    assert await _create("AccessSwitch1") == "AccessSwitch1"
    assert await _create("AccessSwitch1") == "AccessSwitch2"

    # All names in the project are distinct.
    topo = (await client.get(f"/api/projects/{pid}/topology")).json()
    names = [n["name"] for n in topo["nodes"]]
    assert len(names) == len(set(names)) == 5


async def test_node_name_collision_isolated_per_project(client):
    """Identical names in different projects do not collide."""
    p1 = await _make_project(client, "p1")
    p2 = await _make_project(client, "p2")
    for pid in (p1, p2):
        resp = await client.post(
            "/api/nodes",
            json={"project_id": pid, "name": "Core1", "kind": "router", "nos": "ios"},
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["name"] == "Core1"


async def test_simulate_unknown_project_404(client):
    resp = await client.post("/api/simulate", json={"project_id": "nope", "seed": 0})
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


async def test_create_node_with_device_type_gets_pack_ports(client):
    from app.api.device_types import device_index

    did = next(i for i, d in device_index().items() if d.ports and d.nos)
    pid = await _make_project(client, "ports")
    resp = await client.post("/api/nodes", json={"project_id": pid, "name": "x", "kind": "switch", "device_type_id": did})
    assert resp.status_code == 201, resp.text
    ifaces = resp.json()["interfaces"]
    assert ifaces and len({i["id"] for i in ifaces}) == len(ifaces)
    assert all(i["node_id"] == resp.json()["id"] for i in ifaces)


async def test_pack_node_matches_legacy_palette_node(client):
    """Catalog node: 1-based vendor port names, no console iface, kind/NOS from the device, clean hostname."""
    pid = await _make_project(client, "pack")

    async def mk(did, name):
        resp = await client.post("/api/nodes", json={"project_id": pid, "name": name, "device_type_id": did})
        assert resp.status_code == 201, resp.text
        return resp.json()

    ccr = await mk("routers:mikrotik-ccr2116-12g-4splus", "CCR2116-12G-4S+ (x)")
    names = [i["name"] for i in ccr["interfaces"]]
    assert (ccr["kind"], ccr["nos"], ccr["name"]) == ("router", "routeros", "CCR2116-12G-4Sx")
    assert names == [f"ether{n}" for n in range(1, 14)] + [f"sfp-sfpplus{n}" for n in range(1, 5)]
    c9k = await mk("switches:cisco-c9300-48p-access", "C9300")
    names = [i["name"] for i in c9k["interfaces"]]
    assert (c9k["kind"], c9k["nos"]) == ("switch", "ios")
    assert names[0] == "GigabitEthernet1/0/1" and "GigabitEthernet1/0/48" in names and "GigabitEthernet1/0/0" not in names
    assert names[-1] == "TenGigabitEthernet1/1/8"
    assert len(names) == 56 and c9k["interfaces"][-1]["module_ref"] in (None, "nm")  # chassis pack lists 48; the nm slot's default module adds Te1/1/1-8


async def test_link_refuses_copper_to_sfp_and_node_endpoint_wires_first_free_port(client):
    pid = await _make_project(client, "media")
    ccr = (await client.post("/api/nodes", json={"project_id": pid, "name": "R", "device_type_id": "routers:mikrotik-ccr2004-1g-12s-2xs"})).json()
    host = (await client.post("/api/nodes", json={"project_id": pid, "name": "H", "kind": "host", "interfaces": [
        {"id": "", "node_id": "", "name": "eth0", "type": "eth"}]})).json()
    sfp = next(i for i in ccr["interfaces"] if i["name"] == "sfp-sfpplus1")
    bad = await client.post("/api/links", json={"project_id": pid, "a_iface": host["interfaces"][0]["id"], "b_iface": sfp["id"]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "media_port_mismatch", bad.text
    ok = await client.post("/api/links", json={"project_id": pid, "a_iface": host["interfaces"][0]["id"], "b_iface": ccr["id"]})
    assert ok.status_code == 201, ok.text
    ccr = (await client.get(f"/api/nodes/{ccr['id']}")).json()
    assert [i["name"] for i in ccr["interfaces"] if i["peer_link_id"]] == ["ether1"]


async def test_project_name_length_is_bounded(client):
    assert (await client.post("/api/projects", json={"name": "x" * 300_000})).status_code == 422


async def test_name_rejects_control_characters(client):
    assert (await client.post("/api/projects", json={"name": "R1\n/system reset-configuration"})).status_code == 422
    assert (await client.post("/api/projects", json={"name": "R1 <b>ok</b>"})).status_code == 201


def test_stored_bad_name_heals_on_load_but_api_input_is_strict():
    # Pre-RC19 state may hold control chars / >200 chars: load heals, API rejects (R19-18).
    import pydantic

    from app.models.schemas import IGNORE_UNKNOWN_FIELDS, Project

    token = IGNORE_UNKNOWN_FIELDS.set(True)
    try:
        p = Project.model_validate({"id": "p1", "name": "R1\n/system reset\t" + "x" * 300})
    finally:
        IGNORE_UNKNOWN_FIELDS.reset(token)
    assert "\n" not in p.name and len(p.name) == 200
    try:
        Project.model_validate({"id": "p1", "name": "R1\nboom"})
    except pydantic.ValidationError:
        pass
    else:
        raise AssertionError("control char accepted on input")
