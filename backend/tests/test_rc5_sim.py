"""RC5 QA sim fixes (R06-R11)."""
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


async def _pair(client, nos, kind="router"):
    pid = (await client.post("/api/projects", json={"name": f"p-{nos}"})).json()["id"]
    a = (await client.post("/api/nodes", json={"project_id": pid, "name": "R1", "kind": kind, "nos": nos})).json()
    b = (await client.post("/api/nodes", json={"project_id": pid, "name": "R2", "kind": kind, "nos": nos})).json()
    await client.post("/api/links", json={"project_id": pid, "a_iface": a["id"], "b_iface": b["id"]})
    return pid


def _restart():
    get_lab_manager()._labs.clear()  # the app restarts: the lab is rebuilt from the stored topology


_PERSIST = {  # nos -> (config lines, show-running command, a line that must survive)
    "ios": (["enable", "configure terminal", "ip routing", "route-map RM permit 10", "end", "write memory"],
            "show running-config", "route-map RM permit 10"),
    "frr": (["enable", "configure terminal", "router bgp 65001", "bgp router-id 1.1.1.1", "end", "write memory"],
            "show running-config", "bgp router-id 1.1.1.1"),
    "junos": (["configure", "set system domain-name lab.test", "commit", "exit"],
              "show configuration | display set", "set system domain-name lab.test"),
}


@pytest.mark.parametrize("nos", list(_PERSIST))
async def test_console_config_survives_restart(client, nos):
    lines, show, keep = _PERSIST[nos]
    pid = await _pair(client, nos)
    for line in lines:
        out = await _cli(client, pid, "R1", line)
        assert "nvalid" not in out and "syntax error" not in out, (line, out)
    pre = ["enable"] if nos == "ios" else []  # IOS show running-config needs privileged EXEC; a restart opens a fresh session
    assert keep in await _cli(client, pid, "R1", *pre, show)
    _restart()
    assert keep in await _cli(client, pid, "R1", *pre, show)


async def test_junos_uncommitted_candidate_is_not_persisted(client):
    pid = await _pair(client, "junos")
    await _cli(client, pid, "R1", "configure", "set system domain-name lab.test", "exit")
    _restart()
    assert "domain-name" not in await _cli(client, pid, "R1", "show configuration | display set")


async def _wire(client, nos):
    """Two routers on a /30; returns the project id."""
    pid = await _pair(client, nos)
    return pid


_OSPF = {
    "ios": ("eth0", lambda n, ip: [
        "enable", "configure terminal", "interface eth0", f"ip address {ip} 255.255.255.252", "no shutdown", "exit",
        "router ospf 1", f"router-id {n}.{n}.{n}.{n}", "network 10.0.0.0 0.0.0.3 area 0", "end"]),
    "frr": ("eth0", lambda n, ip: [
        "enable", "configure terminal", "interface eth0", f"ip address {ip}/30", "no shutdown", "exit",
        "router ospf", f"ospf router-id {n}.{n}.{n}.{n}", "network 10.0.0.0/30 area 0", "end"]),
}


@pytest.mark.parametrize("nos", list(_OSPF))
async def test_ospf_config_forms_an_adjacency_and_survives_restart(client, nos):
    _, lines = _OSPF[nos]
    pid = await _pair(client, nos)
    for n, ip in ((1, "10.0.0.1"), (2, "10.0.0.2")):
        for line in lines(n, ip):
            out = await _cli(client, pid, f"R{n}", line)
            assert "nvalid" not in out, (nos, line, out)
    assert (await client.post(f"/api/lab/{pid}/step", json={"duration": 60})).status_code == 200
    show = "show ip ospf neighbor" if nos == "ios" else "show ip ospf neighbor"
    out = await _cli(client, pid, "R1", show)
    assert "2.2.2.2" in out and "full" in out.lower(), out
    assert "1.1.1.1" in await _cli(client, pid, "R1", "show ip ospf")
    _restart()
    assert (await client.post(f"/api/lab/{pid}/step", json={"duration": 60})).status_code == 200
    assert "full" in (await _cli(client, pid, "R1", show)).lower()


async def test_routeros_ospf_reconfig_converges_and_stop_play_resets_the_clock(client):
    pid = await _pair(client, "routeros")
    for n, ip in ((1, "10.0.0.1/30"), (2, "10.0.0.2/30")):
        await _cli(client, pid, f"R{n}", f"/ip address add address={ip} interface=eth0", "/ip address add address=192.168.9.1/24 interface=eth0" if n == 1 else "",
                   f"/routing ospf instance add name=default router-id={n}.{n}.{n}.{n}", "/routing ospf area add name=backbone area-id=0.0.0.0 instance=default",
                   "/routing ospf interface-template add area=backbone networks=10.0.0.0/30")
    await client.post(f"/api/lab/{pid}/step", json={"duration": 60})
    # a reconfigured router re-originates with a continuing LSA sequence: the peer must learn the new stub
    await _cli(client, pid, "R1", "/routing ospf interface-template add area=backbone networks=192.168.9.0/24")
    await client.post(f"/api/lab/{pid}/step", json={"duration": 100})
    out = await _cli(client, pid, "R2", "/ip route print")
    assert "192.168.9.0/24" in out, out
    await client.post(f"/api/lab/{pid}/run")
    assert (await client.post(f"/api/lab/{pid}/run/stop")).json()["sim_time"] == 0.0
    assert get_lab_manager().peek(pid) is None


_TIMERS = {  # nos -> (lines for router n, show-neighbor command)
    "ios": lambda n, hello: ["enable", "configure terminal", "interface eth0", f"ip address 10.0.0.{n} 255.255.255.252", "no shutdown",
                             f"ip ospf hello-interval {hello}", f"ip ospf dead-interval {hello * 4}", "exit", "router ospf 1",
                             f"router-id {n}.{n}.{n}.{n}", "network 10.0.0.0 0.0.0.3 area 0", "end"],
    "frr": lambda n, hello: ["enable", "configure terminal", "interface eth0", f"ip address 10.0.0.{n}/30", f"ip ospf hello-interval {hello}",
                             f"ip ospf dead-interval {hello * 4}", "exit", "router ospf", f"ospf router-id {n}.{n}.{n}.{n}",
                             "network 10.0.0.0/30 area 0", "end"],
    "junos": lambda n, hello: ["configure", f"set interfaces ge-0/0/0 unit 0 family inet address 10.0.0.{n}/30", f"set routing-options router-id {n}.{n}.{n}.{n}",
                               "set protocols ospf area 0.0.0.0 interface ge-0/0/0.0" + (f" hello-interval {hello}" if hello != 10 else ""),
                               *([f"set protocols ospf area 0.0.0.0 interface ge-0/0/0.0 dead-interval {hello * 4}"] if hello != 10 else []),
                               "commit", "exit"],
    "routeros": lambda n, hello: [f"/ip address add address=10.0.0.{n}/30 interface=eth0", f"/routing ospf instance add name=default router-id={n}.{n}.{n}.{n}",
                                  "/routing ospf area add name=backbone area-id=0.0.0.0 instance=default",
                                  f"/routing ospf interface-template add area=backbone networks=10.0.0.0/30 hello-interval={hello}s dead-interval={hello * 4}s"],
}
_NBR = {"ios": "show ip ospf neighbor", "frr": "show ip ospf neighbor", "junos": "show ospf neighbor", "routeros": "/routing ospf neighbor print"}


@pytest.mark.parametrize("nos", list(_TIMERS))
async def test_ospf_hello_dead_timers_are_settable_and_mismatch_blocks_the_adjacency(client, nos):
    pid = await _pair(client, nos)
    for n, hello in ((1, 5), (2, 5)):
        for line in _TIMERS[nos](n, hello):
            out = await _cli(client, pid, f"R{n}", line)
            assert "nvalid" not in out and "syntax error" not in out and "bad command" not in out and "expected end" not in out, (nos, line, out)
    await client.post(f"/api/lab/{pid}/step", json={"duration": 60})
    assert "1.1.1.1" in await _cli(client, pid, "R2", _NBR[nos])  # matching timers: adjacent
    # R2 keeps its timers, R1 goes back to the default 10/40: Hello/Dead mismatch, no neighbor
    pid2 = await _pair(client, nos)
    for n, hello in ((1, 10), (2, 5)):
        for line in _TIMERS[nos](n, hello):
            await _cli(client, pid2, f"R{n}", line)
    await client.post(f"/api/lab/{pid2}/step", json={"duration": 60})
    assert "1.1.1.1" not in await _cli(client, pid2, "R2", _NBR[nos])


async def test_routeros_export_keeps_ospf_timers(client):
    pid = await _pair(client, "routeros")
    out = await _cli(client, pid, "R1", *_TIMERS["routeros"](1, 5), "/routing ospf interface-template export")
    assert "hello-interval=5s" in out and "dead-interval=20s" in out, out


async def test_frr_accepts_prefix_list_and_route_map_and_keeps_them(client):
    pid = await _pair(client, "frr")
    lines = ["enable", "configure terminal", "ip prefix-list PL seq 5 permit 10.0.0.0/8 le 24", "route-map RM permit 10",
             "match ip address prefix-list PL", "set local-preference 200", "exit", "router bgp 65001",
             "neighbor 10.0.0.2 remote-as 65002", "address-family ipv4 unicast", "neighbor 10.0.0.2 route-map RM in", "end"]
    for line in lines:
        out = await _cli(client, pid, "R1", line)
        assert "nvalid" not in out, (line, out)
    assert "seq 5 permit 10.0.0.0/8 le 24" in await _cli(client, pid, "R1", "show ip prefix-list")
    assert "route-map: RM permit, sequence 10" in await _cli(client, pid, "R1", "show route-map RM")
    _restart()
    assert "local-preference 200" in await _cli(client, pid, "R1", "show running-config")
    assert "PL" in await _cli(client, pid, "R1", "show ip prefix-list PL")


async def test_ios_channel_group_builds_the_lag_and_survives_restart(client):
    pid = (await client.post("/api/projects", json={"name": "lacp"})).json()["id"]
    sw = [(await client.post("/api/nodes", json={"project_id": pid, "name": n, "kind": "router", "nos": "ios"})).json() for n in ("S1", "S2")]
    for _ in range(2):  # two parallel cables
        assert (await client.post("/api/links", json={"project_id": pid, "a_iface": sw[0]["id"], "b_iface": sw[1]["id"]})).status_code == 201
    assert "No port-channels" in await _cli(client, pid, "S1", "show etherchannel summary")
    for n in ("S1", "S2"):
        for line in ("enable", "configure terminal", "interface eth0", "channel-group 1 mode active", "exit", "interface eth1",
                     "channel-group 1 mode active", "end"):
            assert "nvalid" not in await _cli(client, pid, n, line), (n, line)
    await client.post(f"/api/lab/{pid}/step", json={"duration": 30})
    out = await _cli(client, pid, "S1", "show etherchannel summary")
    assert "Po1(SU)" in out and "eth0(P)" in out and "eth1(P)" in out, out
    assert "eth0" in await _cli(client, pid, "S1", "show lacp neighbor")
    _restart()
    await client.post(f"/api/lab/{pid}/step", json={"duration": 30})
    assert "Po1(SU)" in await _cli(client, pid, "S1", "show etherchannel summary")


async def test_routeros_timer_mismatch_drops_the_learned_route(client):
    """RC6 N02: after a live Hello/Dead change the peer lists no neighbor and keeps no OSPF route."""
    pid = await _pair(client, "routeros")
    for n, ip in ((1, "10.0.0.1/30"), (2, "10.0.0.2/30")):
        await _cli(client, pid, f"R{n}", f"/ip address add address={ip} interface=eth0",
                   *(["/ip address add address=192.168.9.1/24 interface=eth0"] if n == 2 else []),
                   f"/routing ospf instance add name=default router-id={n}.{n}.{n}.{n}", "/routing ospf area add name=backbone area-id=0.0.0.0 instance=default",
                   "/routing ospf interface-template add area=backbone networks=10.0.0.0/30,192.168.9.0/24 hello-interval=5s dead-interval=20s")
    await client.post(f"/api/lab/{pid}/step", json={"duration": 30})
    assert "192.168.9.0/24" in await _cli(client, pid, "R1", "/ip route print")
    await _cli(client, pid, "R2", "/routing ospf interface-template set 0 hello-interval=10s dead-interval=40s")
    await client.post(f"/api/lab/{pid}/step", json={"duration": 60})
    assert "2.2.2.2" not in await _cli(client, pid, "R1", "/routing ospf neighbor print")
    assert "192.168.9.0/24" not in await _cli(client, pid, "R1", "/ip route print")
    # removing the OSPF template on R1 later must not leave a stale route either
    await _cli(client, pid, "R2", "/routing ospf interface-template set 0 hello-interval=5s dead-interval=20s")
    await client.post(f"/api/lab/{pid}/step", json={"duration": 30})
    assert "192.168.9.0/24" in await _cli(client, pid, "R1", "/ip route print")
    await _cli(client, pid, "R1", "/routing ospf interface-template remove 0")
    assert "192.168.9.0/24" not in await _cli(client, pid, "R1", "/ip route print")


async def test_topology_reports_running_nodes_while_the_sim_runs(client):
    """RC6 F22: node.status follows the run instead of the stored "stopped"."""
    pid = await _pair(client, "frr")
    status = lambda: client.get(f"/api/projects/{pid}/topology")  # noqa: E731
    assert {n["status"] for n in (await status()).json()["nodes"]} == {"stopped"}
    await client.post(f"/api/lab/{pid}/run")
    assert {n["status"] for n in (await status()).json()["nodes"]} == {"running"}
    await client.post(f"/api/lab/{pid}/run/stop")
    assert {n["status"] for n in (await status()).json()["nodes"]} == {"stopped"}


@pytest.mark.parametrize("nos,show", [("ios", "show ip ospf interface brief"), ("frr", "show ip ospf interface")])
async def test_ospf_interface_show_lists_the_enabled_port(client, nos, show):
    """RC6 N07: the interface view renders from the live process (JunOS ``show ospf interface`` and RouterOS ``lsa print`` skipped)."""
    pid = await _pair(client, nos)
    for line in _OSPF[nos][1](1, "10.0.0.1"):
        await _cli(client, pid, "R1", line)
    await client.post(f"/api/lab/{pid}/step", json={"duration": 5})
    out = await _cli(client, pid, "R1", show)
    assert "eth0" in out and "10.0.0.1/30" in out and "nvalid" not in out and "ncomplete" not in out, out
