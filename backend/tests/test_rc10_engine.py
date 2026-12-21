"""RC10 engine QA regressions, exercised through the public HTTP API."""
from __future__ import annotations

import asyncio
import re
from ipaddress import IPv4Address

import pytest

from app.services.netlab import get_lab_manager, get_lab_run_manager
from app.store import get_repo
from engine.netstack.device import Host
from tests.test_rc5_sim import _cli


@pytest.fixture(autouse=True)
def _fresh_labs():
    get_lab_manager()._labs.clear()
    get_lab_run_manager()._runs.clear()
    yield
    get_lab_manager()._labs.clear()
    get_lab_run_manager()._runs.clear()


@pytest.fixture
def relaunch(tmp_path):
    repo, path = get_repo(), tmp_path / "state.json"
    repo.__init__(state_path=path)

    def _relaunch():
        repo.flush()
        repo.__init__(state_path=path)
        get_lab_manager()._labs.clear()

    yield _relaunch
    repo.__init__(state_path="")
    get_lab_manager()._labs.clear()


async def _project(client, name: str, specs: list[tuple[str, str, list[str]]]):
    response = await client.post("/api/projects", json={"name": name})
    pid = response.json()["id"]
    nodes = {}
    for node_name, nos, ifaces in specs:
        body = {
            "project_id": pid,
            "name": node_name,
            "kind": "router",
            "nos": nos,
            "interfaces": [
                {"id": "", "node_id": "", "name": ifname, "ip": []}
                for ifname in ifaces
            ],
        }
        response = await client.post("/api/nodes", json=body)
        assert response.status_code in (200, 201), response.text
        nodes[node_name] = response.json()
    return pid, nodes


async def _link(client, pid: str, a: dict, a_if: str, b: dict, b_if: str):
    a_id = next(i["id"] for i in a["interfaces"] if i["name"] == a_if)
    b_id = next(i["id"] for i in b["interfaces"] if i["name"] == b_if)
    response = await client.post(
        "/api/links", json={"project_id": pid, "a_iface": a_id, "b_iface": b_id}
    )
    assert response.status_code in (200, 201), response.text


async def _ok(client, pid: str, node: str, *lines: str) -> str:
    out = ""
    for line in lines:
        response = await client.post(
            f"/api/lab/{pid}/cli", json={"node": node, "command": line}
        )
        assert response.status_code == 200, response.text
        out += response.json()["output"]
    assert not re.search(r"(?:% Invalid|error:|syntax error|expected end)", out, re.IGNORECASE), out
    return out


async def _step(client, pid: str, seconds: float):
    response = await client.post(f"/api/lab/{pid}/step", json={"duration": seconds})
    assert response.status_code == 200, response.text
    return response.json()


async def _stop_run(client, pid: str):
    assert (await client.post(f"/api/lab/{pid}/run/stop")).status_code == 200


async def test_e01_ios_and_routeros_ping_use_the_requested_source(client, monkeypatch):
    pid, nodes = await _project(
        client,
        "e01",
        [
            ("IOS1", "ios", ["eth0"]),
            ("IOS2", "ios", ["eth0", "eth1"]),
            ("ROS", "routeros", ["eth0"]),
        ],
    )
    await _link(client, pid, nodes["IOS1"], "eth0", nodes["IOS2"], "eth0")
    await _link(client, pid, nodes["IOS2"], "eth1", nodes["ROS"], "eth0")
    await _ok(
        client, pid, "IOS1",
        "enable", "configure terminal", "interface eth0",
        "ip address 10.1.12.1 255.255.255.252", "exit",
        "interface Loopback0", "ip address 1.1.1.1 255.255.255.255", "exit",
        "router ospf 1", "router-id 1.1.1.1",
        "network 10.1.0.0 0.0.255.255 area 0",
        "network 1.1.1.1 0.0.0.0 area 0", "end",
    )
    await _ok(
        client, pid, "IOS2",
        "enable", "configure terminal", "interface eth0",
        "ip address 10.1.12.2 255.255.255.252", "exit",
        "interface eth1", "ip address 10.1.13.2 255.255.255.252", "exit",
        "router ospf 1", "router-id 2.2.2.2",
        "network 10.1.0.0 0.0.255.255 area 0", "end",
    )
    await _ok(
        client, pid, "ROS",
        "/ip address add address=10.1.13.1/30 interface=eth0",
        "/interface bridge add name=lo0",
        "/ip address add address=3.3.3.3/32 interface=lo0",
        "/routing ospf instance add name=o1 router-id=3.3.3.3",
        "/routing ospf area add name=backbone area-id=0.0.0.0 instance=o1",
        "/routing ospf interface-template add area=backbone networks=10.1.13.0/30,3.3.3.3/32",
    )
    await _step(client, pid, 90)

    original = Host._send_echo
    sources = []

    def record_source(self, net, dst, ident, seq, size, ttl, source, *rest):  # rest: df (RC23 N-29)
        sources.append(source)
        return original(self, net, dst, ident, seq, size, ttl, source, *rest)

    monkeypatch.setattr(Host, "_send_echo", record_source)
    ios_ip = await _ok(
        client, pid, "IOS1", "ping 3.3.3.3 source 1.1.1.1 repeat 2"
    )
    ios_name = await _ok(
        client, pid, "IOS1", "ping 3.3.3.3 source Loopback0 repeat 2"
    )
    ros = await _ok(
        client, pid, "ROS", "/ping 1.1.1.1 src-address=3.3.3.3 count=2"
    )
    assert "Success rate is 100 percent (2/2)" in ios_ip
    assert "Success rate is 100 percent (2/2)" in ios_name
    assert "sent=2 received=2" in ros
    assert sources.count(IPv4Address("1.1.1.1")) == 4
    assert sources.count(IPv4Address("3.3.3.3")) == 2


async def test_e02_junos_loopback_is_connected_and_ospf_advertised(client):
    pid, nodes = await _project(
        client,
        "e02",
        [("JUN", "junos", ["ge-0/0/0"]), ("FRR", "frr", ["eth0"])],
    )
    await _link(client, pid, nodes["JUN"], "ge-0/0/0", nodes["FRR"], "eth0")
    await _ok(
        client, pid, "FRR",
        "enable", "configure terminal", "interface eth0",
        "ip address 10.0.2.2/30", "exit",
        "router ospf", "network 10.0.2.0/30 area 0", "end",
    )
    await _ok(
        client, pid, "JUN",
        "configure",
        "set interfaces ge-0/0/0 unit 0 family inet address 10.0.2.1/30",
        "set interfaces lo0 unit 0 family inet address 8.8.8.8/32",
        "set routing-options router-id 8.8.8.8",
        "set protocols ospf area 0.0.0.0 interface ge-0/0/0.0",
        "set protocols ospf area 0.0.0.0 interface lo0.0 passive",
        "commit", "exit",
    )
    await _step(client, pid, 90)
    direct = await _ok(client, pid, "JUN", "show route")
    remote = await _ok(client, pid, "FRR", "show ip route")
    self_ping = await _ok(client, pid, "JUN", "ping 8.8.8.8 count 2 rapid")
    assert "8.8.8.8/32" in direct
    assert "8.8.8.8/32" in remote
    assert self_ping.count("!") >= 2


async def test_e03_console_pings_reanchor_play_without_stalling(client):
    pid, nodes = await _project(
        client, "e03", [("R1", "frr", ["eth0"]), ("R2", "frr", ["eth0"])]
    )
    await _link(client, pid, nodes["R1"], "eth0", nodes["R2"], "eth0")
    for n, priority in ((1, 120), (2, 100)):
        node = nodes[f"R{n}"]
        patched = await client.patch(
            f"/api/nodes/{node['id']}",
            json={
                "interfaces": [
                    {**iface, "ip": [f"10.3.0.{n}/30"]}
                    for iface in node["interfaces"]
                ],
                # Adverts every second keep the pacing queue alive.
                "intent": {
                    "vrrp": [{
                        "iface": "eth0",
                        "vrid": 10,
                        "vip": "10.3.0.254",
                        "priority": priority,
                        "adv_interval": 1.0,
                    }]
                },
            },
        )
        assert patched.status_code == 200, patched.text

    started = await client.post(f"/api/lab/{pid}/run", params={"speed": 1.0})
    assert started.status_code == 200, started.text
    await asyncio.sleep(0.3)

    seen = []
    for _ in range(9):
        pong = await _ok(client, pid, "R1", "ping 10.3.0.2 repeat 2")
        assert "100% (2/2)" in pong
        seen.append((await client.get(f"/api/lab/{pid}/run/status")).json()["sim_time"])
    assert seen == sorted(seen), seen
    assert seen[-1] > seen[0], seen

    status = (await client.get(f"/api/lab/{pid}/run/status")).json()
    ledger = (
        await client.get(f"/api/lab/{pid}/ledger", params={"from_seq": -1, "limit": 20})
    ).json()
    tail = ledger["records"][-1]
    assert abs(status["sim_time"] - ledger["sim_time"]) <= 1
    assert abs(status["sim_time"] - tail["t"]) <= 1

    before_total = ledger["total"]
    await asyncio.sleep(1.5)
    newer = (
        await client.get(f"/api/lab/{pid}/ledger", params={"from_seq": -1, "limit": 20})
    ).json()
    newer_status = (await client.get(f"/api/lab/{pid}/run/status")).json()
    await _stop_run(client, pid)
    assert newer["total"] > before_total
    assert abs(newer_status["sim_time"] - newer["records"][-1]["t"]) <= 1


async def test_e04_rebuild_keeps_ledger_clock_and_bgp_uptime(client):
    from tests.test_rc8_sim import _BGP

    pid, nodes = await _project(
        client, "e04", [("R1", "frr", ["eth0"]), ("R2", "frr", ["eth0"])]
    )
    await _link(client, pid, nodes["R1"], "eth0", nodes["R2"], "eth0")
    for n in (1, 2):
        await _ok(client, pid, f"R{n}", *_BGP["frr"][0](n))
    await _step(client, pid, 90)
    started = await client.post(f"/api/lab/{pid}/run", params={"speed": 0.1})
    assert started.status_code == 200, started.text
    assert (await client.post(f"/api/lab/{pid}/run/pause")).status_code == 200
    before = (await client.get(f"/api/lab/{pid}/run/status")).json()["sim_time"]
    summary_before = await _ok(client, pid, "R1", "show ip bgp summary")

    extra = await client.post(
        "/api/nodes",
        json={
            "project_id": pid,
            "name": "R3",
            "kind": "router",
            "nos": "frr",
            "interfaces": [{"id": "", "node_id": "", "name": "eth0", "ip": []}],
        },
    )
    assert extra.status_code in (200, 201), extra.text
    ledger = (await client.get(f"/api/lab/{pid}/ledger")).json()
    summary_after = await _ok(client, pid, "R1", "show ip bgp summary")
    await _stop_run(client, pid)

    def uptime(text: str) -> int:
        row = next(r for r in text.splitlines() if "10.0.0.2" in r)
        hms = next(x for x in row.split() if x.count(":") == 2)
        h, m, s = map(int, hms.split(":"))
        return h * 3600 + m * 60 + s

    assert ledger["sim_time"] >= before
    assert ledger["records"][-1]["t"] >= before - 15
    assert uptime(summary_after) >= uptime(summary_before)


async def test_e05_frr_and_junos_reject_unknown_physical_interfaces(client):
    pid, _nodes = await _project(
        client, "e05", [("FRR", "frr", ["eth0"]), ("JUN", "junos", ["ge-0/0/0"])]
    )
    frr_bad = await _cli(
        client, pid, "FRR",
        "enable", "configure terminal", "interface eth99",
    )
    frr_lo = await _cli(
        client, pid, "FRR", "interface lo", "ip address 5.5.5.5/32", "end"
    )
    jun_bad = await _cli(
        client, pid, "JUN", "configure",
        "set interfaces xe-9/9/9 unit 0 family inet address 9.9.9.9/30",
        "commit",
    )
    jun_lo = await _cli(
        client, pid, "JUN", "configure",
        "set interfaces lo0 unit 0 family inet address 6.6.6.6/32",
        "commit",
    )
    exported = (await client.get(f"/api/projects/{pid}/configs/export")).json()["configs"]
    assert "% Invalid input" in frr_bad
    assert "invalid value." in jun_bad
    assert "Invalid" not in frr_lo and "error:" not in jun_lo
    assert "interface eth99" not in exported["FRR"]
    assert "xe-9/9/9" not in exported["JUN"]


async def test_e06_routeros_ospf_instance_survives_relaunch(client, relaunch):
    pid, nodes = await _project(
        client, "e06", [("ROS1", "routeros", ["eth0"]), ("ROS2", "routeros", ["eth0"])]
    )
    await _link(client, pid, nodes["ROS1"], "eth0", nodes["ROS2"], "eth0")
    for n in (1, 2):
        await _ok(
            client, pid, f"ROS{n}",
            f"/ip address add address=10.6.0.{n}/30 interface=eth0",
            f"/routing ospf instance add name=o1 router-id={n}.{n}.{n}.{n}",
            "/routing ospf area add name=backbone area-id=0.0.0.0 instance=o1",
            "/routing ospf interface-template add area=backbone networks=10.6.0.0/30",
        )
    await _step(client, pid, 90)
    before = await _ok(client, pid, "ROS1", "/routing ospf neighbor print")
    relaunch()
    await _step(client, pid, 90)
    after = await _ok(client, pid, "ROS1", "/routing ospf neighbor print")
    assert " o1 " in before
    assert " o1 " in after
    assert " default " not in after


async def test_e07_ios_route_queries_show_the_longest_match(client):
    pid, _nodes = await _project(client, "e07", [("IOS", "ios", ["eth0"])])
    await _ok(
        client, pid, "IOS",
        "enable", "configure terminal", "ip routing",
        "interface Loopback0", "ip address 10.7.0.1 255.255.255.252", "exit",
        "ip route 10.7.0.0 255.255.255.252 10.7.0.2", "end",
    )
    local = await _ok(client, pid, "IOS", "show ip route 10.7.0.1")
    network = await _ok(
        client, pid, "IOS", "show ip route 10.7.0.0 255.255.255.252"
    )
    assert "10.7.0.1/32" in local
    assert "10.7.0.0/30" in network


async def test_e09_ios_separators_and_frr_interface_order(client):
    pid, _nodes = await _project(
        client, "e09", [("IOS", "ios", ["eth0"]), ("FRR", "frr", ["eth0", "eth1"])]
    )
    await _ok(
        client, pid, "IOS",
        "enable", "configure terminal", "ip routing",
        "interface Loopback0", "ip address 9.9.9.9 255.255.255.255", "end",
    )
    await _ok(
        client, pid, "FRR",
        "enable", "configure terminal",
        "router ospf", "network 10.9.0.0/30 area 0",
        "interface eth1", "ip address 10.9.1.1/30", "end",
    )
    export = (await client.get(f"/api/projects/{pid}/configs/export")).json()["configs"]
    assert "ip routing\n!\ninterface Loopback0" in export["IOS"]
    assert export["FRR"].index("interface eth1") < export["FRR"].index("router ospf")


async def test_e10_spa_mount_rejects_unknown_websocket_path(monkeypatch, tmp_path):
    import importlib.util
    from pathlib import Path

    from app.main import create_app

    path = Path(__file__).resolve().parents[2] / "packaging" / "launcher.py"
    spec = importlib.util.spec_from_file_location("netgeo_launcher_rc10", path)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    (tmp_path / "index.html").write_text("<title>NetGeo</title>", encoding="utf-8")
    monkeypatch.setattr(launcher, "FRONTEND_DIST", tmp_path)
    monkeypatch.setattr(launcher, "_FRONTEND_MOUNTED", False)
    monkeypatch.setenv("NETGEO_ALLOWED_HOSTS", "testserver")
    app = create_app()
    launcher._mount_frontend(app)
    sent = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    await app(
        {
            "type": "websocket",
            "asgi": {"version": "3.0"},
            "scheme": "ws",
            "path": "/api/ws/console/not-a-route",
            "raw_path": b"/api/ws/console/not-a-route",
            "query_string": b"token=bad",
            "root_path": "",
            "headers": [(b"host", b"testserver")],
            "client": ("127.0.0.1", 1),
            "server": ("testserver", 80),
            "subprotocols": [],
        },
        receive,
        send,
    )
    assert sent == [{"type": "websocket.close", "code": 1008}]
