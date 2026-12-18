"""RC9 QA sim/console/config fixes. Quit+relaunch = the store is rebuilt from state.json and every lab is dropped."""
from __future__ import annotations

import pytest

from app.services.netlab import get_lab_manager
from app.store import get_repo
from tests.test_rc5_sim import _cli


@pytest.fixture
def relaunch(tmp_path):
    """Back the singleton repo with a state file; calling the fixture quits and relaunches the app."""
    repo, path = get_repo(), tmp_path / "state.json"
    repo.__init__(state_path=path)
    get_lab_manager()._labs.clear()

    def _relaunch():
        repo.flush()
        repo.__init__(state_path=path)  # every module keeps its reference to the singleton
        get_lab_manager()._labs.clear()

    yield _relaunch
    repo.__init__(state_path="")
    get_lab_manager()._labs.clear()


async def _nodes(client, *specs):
    """``specs``: (name, nos, kind); links chain them in order. Returns the project id."""
    pid = (await client.post("/api/projects", json={"name": "p-rc9"})).json()["id"]
    ids = [(await client.post("/api/nodes", json={"project_id": pid, "name": n, "kind": k, "nos": nos})).json()["id"]
           for n, nos, k in specs]
    return pid, ids


async def _link(client, pid, a, b):
    r = await client.post("/api/links", json={"project_id": pid, "a_iface": a, "b_iface": b})  # node id = next free port
    assert r.status_code in (200, 201), r.text


_ROS = ["/ip address add address=10.0.0.1/30 interface=eth0", "/interface bridge add name=lo0",
        "/ip address add address=1.1.1.1/32 interface=lo0"]
_FRR = ["enable", "configure terminal", "interface eth0", "ip address 10.0.0.2/30", "exit", "interface lo",
        "ip address 2.2.2.2/32", "exit", "router bgp 65002", "neighbor 10.0.0.1 remote-as 65001",
        "address-family ipv4 unicast", "network 2.2.2.2/32", "end"]


async def _ok(client, pid, node, *lines):
    for line in lines:
        out = await _cli(client, pid, node, line)
        assert "nvalid" not in out and "error" not in out and "expected" not in out, (line, out)


async def _step(client, pid, secs=60):
    assert (await client.post(f"/api/lab/{pid}/step", json={"duration": secs})).status_code == 200


async def test_r02_frr_ros_bgp_comes_back_after_relaunch_and_a_removed_connection_leaves_no_ghost(client, relaunch):
    pid, (ros, frr, frr2) = await _nodes(client, ("CCR", "routeros", "router"), ("FRR", "frr", "router"),
                                         ("FRR2", "frr", "router"))
    await _link(client, pid, ros, frr)
    await _link(client, pid, ros, frr2)
    await _ok(client, pid, "CCR", *_ROS, "/routing bgp connection add name=tofrr as=65001 remote.address=10.0.0.2 "
              "remote.as=65002 local.role=ebgp output.redistribute=connected")
    await _ok(client, pid, "FRR", *_FRR)
    await _step(client, pid)
    assert "2.2.2.2/32" in await _cli(client, pid, "CCR", "/ip route print")
    relaunch()  # a relaunch builds the speaker from the stored intent; the console still owns it
    await _step(client, pid)
    assert "2.2.2.2/32" in await _cli(client, pid, "CCR", "/ip route print")
    # QA: replace the connection with one to another peer; the removed session must go from the lab and the store
    await _ok(client, pid, "FRR2", "enable", "configure terminal", "interface eth0", "ip address 10.0.1.2/30", "exit",
              "router bgp 65003", "neighbor 10.0.1.1 remote-as 65001", "address-family ipv4 unicast",
              "redistribute connected", "end")
    await _ok(client, pid, "CCR", "/ip address add address=10.0.1.1/30 interface=eth1", "/routing bgp connection remove tofrr",
              "/routing bgp connection add name=tofrr2 as=65001 remote.address=10.0.1.2 remote.as=65003 "
              "local.role=ebgp output.redistribute=connected")
    await _step(client, pid, 30)
    assert "10.0.0.2" not in await _cli(client, pid, "CCR", "/routing bgp session print")
    relaunch()
    await _step(client, pid, 90)
    sess = await _cli(client, pid, "CCR", "/routing bgp session print")
    assert "10.0.0.2" not in sess and "10.0.1.2" in sess and "established" in sess, sess
    assert "1.1.1.1/32" in await _cli(client, pid, "FRR2", "show ip route")
    await _ok(client, pid, "CCR", "/routing bgp connection remove tofrr2")
    await _step(client, pid, 5)
    assert "10.0.1.2" not in await _cli(client, pid, "CCR", "/routing bgp session print")
    relaunch()
    await _step(client, pid, 30)
    assert "10.0.1.2" not in await _cli(client, pid, "CCR", "/routing bgp session print")
    node = next(n for n in (await client.get(f"/api/projects/{pid}/topology")).json()["nodes"] if n["name"] == "CCR")
    assert not (node["intent"].get("bgp") or {}).get("neighbors"), node["intent"].get("bgp")


_IOS = ["enable", "configure terminal", "ip routing", "interface eth0", "ip address 10.0.56.1 255.255.255.252", "no shutdown",
        "exit", "interface Loopback0", "ip address 5.5.5.5 255.255.255.255", "exit", "router ospf 1", "router-id 5.5.5.5",
        "network 5.5.5.5 0.0.0.0 area 0", "exit", "router bgp 65051", "neighbor 10.0.56.2 remote-as 65056", "end"]


async def test_r01_dock_config_tab_is_config_center_and_remote_as_is_never_empty(client, relaunch):
    pid, (cat, _peer) = await _nodes(client, ("Cat1", "ios", "router"), ("Cat2", "ios", "router"))
    await _link(client, pid, cat, _peer)
    await _ok(client, pid, "Cat1", *_IOS)
    for _ in range(2):  # before and after a relaunch
        dock = (await client.post("/api/configs/generate", json={"node_id": cat})).json()["content"]  # dock Config tab
        center = (await client.get(f"/api/projects/{pid}/configs/export")).json()["configs"]["Cat1"]  # Config Center
        assert dock == center, (dock, center)
        for line in ("ip routing", "interface Loopback0", "neighbor 10.0.56.2 remote-as 65056"):
            assert line in dock, (line, dock)
        relaunch()
    # the intent render (cross-vendor export) carries the AS the console stored
    for vendor in ("ios", "frr", "routeros"):
        out = (await client.get(f"/api/projects/{pid}/configs/export", params={"vendor": vendor})).json()["configs"]["Cat1"]
        assert "65056" in out and "remote-as \n" not in out and "remote.as= " not in out, (vendor, out)


async def test_r03_ledger_view_follows_the_run(client, relaunch):
    pid, (a, b) = await _nodes(client, ("R1", "frr", "router"), ("R2", "frr", "router"))
    await _link(client, pid, a, b)
    for n in (1, 2):
        await _ok(client, pid, f"R{n}", "enable", "configure terminal", "interface eth0", f"ip address 10.0.0.{n}/30", "exit",
                  "router ospf", "network 10.0.0.0/30 area 0", "end")
    for secs in (100, 300):
        await _step(client, pid, secs)
        led = (await client.get(f"/api/lab/{pid}/ledger", params={"from_seq": -1, "limit": 20})).json()  # the panel's query
        assert led["total"] > 20 and len(led["records"]) == 20, (led["total"], len(led["records"]))
        assert led["records"][-1]["seq"] == led["total"] and led["records"][-1]["t"] > led["sim_time"] - 15, led["records"][-1]
    assert (await client.get(f"/api/lab/{pid}/ledger", params={"from_seq": 0, "limit": 5})).json()["records"][0]["seq"] == 1


async def test_r05_frr_network_and_redistribute_directly_under_router_bgp(client, relaunch):
    pid, (a, b) = await _nodes(client, ("R1", "frr", "router"), ("R2", "frr", "router"))
    await _link(client, pid, a, b)
    for n in (1, 2):  # pasted from a real FRR: ipv4 unicast is implicit under router bgp
        await _ok(client, pid, f"R{n}", "enable", "configure terminal", "interface eth0", f"ip address 10.0.0.{n}/30", "exit",
                  "interface lo", f"ip address {n}.{n}.{n}.{n}/32", "exit", f"router bgp 6500{n}",
                  f"neighbor 10.0.0.{3 - n} remote-as 6500{3 - n}", f"network {n}.{n}.{n}.{n}/32", "redistribute connected", "end")
    await _step(client, pid)
    assert "2.2.2.2/32" in await _cli(client, pid, "R1", "show ip route")
    relaunch()
    await _step(client, pid)
    routes = await _cli(client, pid, "R1", "show ip route")
    assert "2.2.2.2/32" in routes, routes
    assert "network 1.1.1.1/32" in await _cli(client, pid, "R1", "show running-config")


async def test_r06_r07_one_active_route_per_prefix_and_an_uncabled_port_is_not_connected(client, relaunch):
    pid, (ros, frr, ros2) = await _nodes(client, ("CCR", "routeros", "router"), ("FRR", "frr", "router"),
                                         ("CCR2", "routeros", "router"))
    await _link(client, pid, ros, frr)
    link2 = (await client.post("/api/links", json={"project_id": pid, "a_iface": ros, "b_iface": ros2})).json()
    await _ok(client, pid, "CCR", *_ROS, "/ip address add address=10.0.9.1/30 interface=eth1",
              "/routing ospf instance add name=default router-id=1.1.1.1",
              "/routing ospf area add name=backbone area-id=0.0.0.0 instance=default",
              "/routing ospf interface-template add area=backbone networks=10.0.0.0/30",
              "/routing bgp connection add name=tofrr as=65001 remote.address=10.0.0.2 remote.as=65002 "
              "local.role=ebgp output.redistribute=connected")
    await _ok(client, pid, "FRR", *_FRR[:-1], "exit", "exit", "router ospf", "network 10.0.0.0/30 area 0",
              "network 2.2.2.2/32 area 0", "end")
    await _step(client, pid, 90)
    rows = [r for r in (await _cli(client, pid, "CCR", "/ip route print")).splitlines() if "2.2.2.2/32" in r]
    assert len(rows) == 2 and sum("A" in r.split()[1] for r in rows) == 1, rows  # BGP 20 active, OSPF 110 not (R06)
    assert any("DAb" in r for r in rows) and any("Do" in r for r in rows), rows
    assert "10.0.9.0/30" in await _cli(client, pid, "FRR", "show ip route")  # redistributed while cabled
    assert (await client.delete(f"/api/links/{link2['id']}")).status_code in (200, 204)  # pull CCR eth1's cable
    for _ in range(2):  # live, then after a relaunch
        await _step(client, pid, 90)
        assert "10.0.9.0/30" not in await _cli(client, pid, "CCR", "/ip route print")
        assert "10.0.9.0/30" not in await _cli(client, pid, "FRR", "show ip route")
        assert "1.1.1.1/32" in await _cli(client, pid, "FRR", "show ip route")  # the loopback still is
        relaunch()


@pytest.mark.parametrize("nos,show", [("ios", "show ip bgp summary"), ("frr", "show ip bgp summary"),
                                      ("routeros", "/routing bgp session print")])
async def test_r08_bgp_summary_counts_messages_and_uptime(client, nos, show):
    from tests.test_rc5_sim import _pair
    from tests.test_rc8_sim import _BGP
    pid = await _pair(client, nos)
    for n in (1, 2):
        await _ok(client, pid, f"R{n}", *_BGP[nos][0](n))
    await _step(client, pid, 60)
    first = await _cli(client, pid, "R1", *(["enable"] if nos == "ios" else []), show)
    await _step(client, pid, 65)
    row = next(r for r in (await _cli(client, pid, "R1", show)).splitlines() if "10.0.0.2" in r).split()
    up = [w for w in row if w.count(":") == 2]
    assert up and up[0] != "00:00:00" and up[0] not in first, (first, row)  # Up/Down runs
    if nos != "routeros":
        rcvd, sent = (int(row[3]), int(row[4])) if nos == "ios" else (int(row[2]), int(row[3]))
        assert rcvd > 2 and sent > 2, row


async def test_r11_ebgp_is_single_hop_ttl_1_from_an_ephemeral_port(client):
    from tests.test_rc5_sim import _pair
    from tests.test_rc8_sim import _BGP
    pid = await _pair(client, "frr")
    for n in (1, 2):
        await _ok(client, pid, f"R{n}", *_BGP["frr"][0](n))
    await _step(client, pid, 60)
    assert "established" in await _cli(client, pid, "R1", "show ip bgp summary")
    recs = (await client.get(f"/api/lab/{pid}/ledger", params={"from_seq": -1, "limit": 2000})).json()["records"]
    bgp = [r["info"] for r in recs if "BGP" in r.get("info", "")]
    assert bgp and all("ttl=1" in i for i in bgp), bgp[:3]  # RFC 4271 single-hop eBGP
    assert not any("179->179" in i or "179 -> 179" in i for i in bgp), bgp[:3]  # active side: ephemeral source port
