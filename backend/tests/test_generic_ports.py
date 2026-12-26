"""RC22 F-15: a palette router/switch (no device type) comes with 1G, SFP+ and QSFP ports, so it can be cabled to such gear."""
from __future__ import annotations


async def _mk(client, **body):
    body = {"seed_ports": True, **body}
    pid = (await client.post("/api/projects", json={"name": "g"})).json()["id"]
    r = await client.post("/api/nodes", json={"project_id": pid, "name": "N1", **body})
    assert r.status_code == 201, r.text
    return r.json()


async def test_generic_ports_by_nos(client):
    frr = await _mk(client, kind="router", nos="frr")
    kinds = [i["type"] for i in frr["interfaces"]]
    assert kinds.count("eth") == 8 and kinds.count("sfp") == 4 and kinds.count("qsfp") == 2
    eos = await _mk(client, kind="switch", nos="eos")
    assert [i["name"] for i in eos["interfaces"]][:2] == ["Ethernet1", "Ethernet2"] and len(eos["interfaces"]) == 14
    host = await _mk(client, kind="host", nos="forgeos")
    assert host["interfaces"] == []  # only routers and switches are seeded
    plain = await _mk(client, kind="router", nos="frr", seed_ports=False)
    assert plain["interfaces"] == []  # opt-in: API clients that cable by node id keep the ethN auto-provisioning


async def test_generic_router_links_to_an_sfp_plus_port(client):
    pid = (await client.post("/api/projects", json={"name": "g"})).json()["id"]
    mk = lambda n, **b: client.post("/api/nodes", json={"project_id": pid, "name": n, "seed_ports": True, **b})
    a = (await mk("A", kind="router", nos="frr")).json()
    b = (await mk("B", kind="switch", nos="eos")).json()
    sfp = lambda n: next(i for i in n["interfaces"] if i["type"] == "sfp")
    r = await client.post("/api/links", json={"project_id": pid, "a_iface": sfp(a)["id"], "b_iface": sfp(b)["id"], "type": "fiber"})
    assert r.status_code == 201, r.text


async def test_node_name_must_be_a_hostname_not_markup(client):
    """RC22 F-24: the name lands in the exported `hostname`, so markup is refused on create and rename."""
    pid = (await client.post("/api/projects", json={"name": "g"})).json()["id"]
    bad = await client.post("/api/nodes", json={"project_id": pid, "name": "<img src=x onerror=alert(1)>"})
    assert bad.status_code == 422
    node = (await client.post("/api/nodes", json={"project_id": pid, "name": "core-sw_1.lab"})).json()
    assert (await client.patch(f"/api/nodes/{node['id']}", json={"name": 'a"b'})).status_code == 422
    assert (await client.patch(f"/api/nodes/{node['id']}", json={"name": "core-sw2"})).status_code == 200


def test_show_ip_interface_brief_hides_the_unused_combo_sfp_twin():
    """RC22 F-18: `GigabitEthernet0/0/1-sfp` is the same physical port as the copper one, not a second interface."""
    from engine.netstack import Network
    from engine.netstack.cli import CliSession
    from engine.netstack.routing import Router

    net = Network(seed=1)
    r = net.add_device(Router("r1", nos="ios"))
    for n in ("GigabitEthernet0/0/1", "GigabitEthernet0/0/1-sfp", "GigabitEthernet0/0/2"):
        net.add_iface(r, n)
    s = CliSession(net, r)
    s.execute("enable")
    brief = s.execute("show ip interface brief")
    assert "GigabitEthernet0/0/1 " in brief and "-sfp" not in brief


async def test_a_fibre_never_goes_into_an_rj45_jack(client):
    pid = (await client.post("/api/projects", json={"name": "fibre"})).json()["id"]
    sw, ro = [(await client.post("/api/nodes", json={"project_id": pid, "name": n, "kind": "switch", "device_type_id": "switches:cisco-c9300-48p-access"})).json() for n in ("s1", "s2")]
    port = lambda node, name: next(i["id"] for i in node["interfaces"] if i["name"] == name)
    wire = lambda a, b: {"project_id": pid, "a_iface": port(sw, a), "b_iface": port(ro, b), "type": "fiber"}
    refused = await client.post("/api/links", json=wire("GigabitEthernet1/0/1", "GigabitEthernet1/0/1"))
    assert refused.status_code == 422 and "takes no fibre" in refused.text
    made = await client.post("/api/links", json=wire("TenGigabitEthernet1/1/1", "TenGigabitEthernet1/1/1"))
    assert made.status_code == 201, made.text
