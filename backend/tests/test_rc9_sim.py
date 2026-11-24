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
