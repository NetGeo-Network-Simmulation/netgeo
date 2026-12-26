"""NG-TW-04: pushed interface state compared with the simulated twin."""
from __future__ import annotations


async def _pair(client):
    pid = (await client.post("/api/projects", json={"name": "tm"})).json()["id"]
    nodes = []
    for name in ("A", "B"):
        body = {"project_id": pid, "name": name, "kind": "router", "interfaces": [{"id": f"{pid}-{name}", "node_id": name, "name": "eth0"}]}
        nodes.append((await client.post("/api/nodes", json=body)).json())
    a, b = (n["interfaces"][0] for n in nodes)
    link = await client.post("/api/links", json={"project_id": pid, "a_iface": a["id"], "b_iface": b["id"]})
    assert link.status_code == 201, link.text
    return pid, nodes, (a, b)


async def test_ingest_overlay_mismatch_stale_and_latest_wins(client):
    pid, (na, nb), (a, b) = await _pair(client)
    url = f"/api/projects/{pid}/telemetry"
    down = {"node": "A", "interface": a["name"], "oper_status": "down", "in_bps": 5}
    old = {"node": nb["id"], "interface": b["name"], "oper_status": "down", "ts": "2020-01-01T00:00:00"}
    before = (await client.get(f"/api/projects/{pid}/topology")).json()["links"]
    assert (await client.post(url, json=[down, old])).json() == {"accepted": 2}
    [row] = (await client.get(url)).json()["links"]
    assert (row["simulated"], row["reported"], row["mismatch"]) == ("up", "down", True)
    assert [e["stale"] for e in row["ends"]] == [False, True]
    # an older reading never replaces a newer one
    await client.post(url, json=[{**down, "oper_status": "up", "ts": "2020-01-01T00:00:00Z"}])
    assert (await client.get(url)).json()["links"][0]["reported"] == "down"
    assert (await client.get(f"/api/projects/{pid}/topology")).json()["links"] == before
    assert (await client.delete(f"/api/nodes/{na['id']}")).status_code < 300
    assert (await client.get(url)).json()["links"] == []


async def test_ingest_is_validated_and_authenticated(client, anon_client):
    pid, _, (a, _b) = await _pair(client)
    url = f"/api/projects/{pid}/telemetry"
    ok = {"node": "A", "interface": a["name"], "oper_status": "up"}
    for bad in ([], [ok] * 1001, [{**ok, "node": "ghost"}], [{**ok, "interface": "x"}], [{**ok, "node": "n" * 201}],
                [{**ok, "oper_status": "maybe"}], [{**ok, "in_bps": -1}], [ok, {**ok, "node": "ghost"}]):
        assert (await client.post(url, json=bad)).status_code == 422
    assert (await client.get(url)).json()["links"] == []  # nothing half-stored
    assert (await client.post("/api/projects/nope/telemetry", json=[ok])).status_code == 404
    assert (await anon_client.post(url, json=[ok])).status_code == 401
    assert (await anon_client.get(url)).status_code == 401
