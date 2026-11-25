"""RC12 engine/config regressions (E-A, E-B, E-C), exercised through HTTP."""
from __future__ import annotations

import pytest

from app.services.netlab import get_lab_manager, get_lab_run_manager
from tests.test_rc10_engine import _link, _ok, _project, _step, _stop_run


@pytest.fixture(autouse=True)
def _fresh_labs():
    get_lab_manager()._labs.clear()
    get_lab_run_manager()._runs.clear()
    yield
    get_lab_manager()._labs.clear()
    get_lab_run_manager()._runs.clear()


def _hms(text: str, needle: str) -> int:
    line = next(line for line in text.splitlines() if needle in line)
    clock = next(value for value in line.split() if value.count(":") == 2)
    hours, minutes, seconds = map(int, clock.split(":"))
    return hours * 3600 + minutes * 60 + seconds


async def _patch(client, node: dict, ips: dict[str, str], intent: dict):
    interfaces = [
        {
            **iface,
            "ip": [ips[iface["name"]]] if iface["name"] in ips else iface["ip"],
        }
        for iface in node["interfaces"]
    ]
    response = await client.patch(
        f"/api/nodes/{node['id']}",
        json={"interfaces": interfaces, "intent": intent},
    )
    assert response.status_code == 200, response.text


async def test_rc12_ea_bgp_automatic_router_id_prefers_loopback_then_active_port(client):
    pid, nodes = await _project(
        client,
        "rc12-ea",
        [
            ("IOS", "ios", ["eth0", "Loopback0"]),
            ("FRR", "frr", ["eth0", "unused"]),
            ("PEER", "ios", ["eth0", "eth1"]),
        ],
    )
    await _link(client, pid, nodes["IOS"], "eth0", nodes["PEER"], "eth0")
    await _link(client, pid, nodes["FRR"], "eth0", nodes["PEER"], "eth1")
    await _patch(
        client,
        nodes["IOS"],
        {"eth0": "10.0.5.2/30", "Loopback0": "4.4.4.4/32"},
        {
            "bgp": {
                "asn": 65001,
                "neighbors": [{"ip": "10.0.5.1", "asn": 65002}],
            }
        },
    )
    await _patch(
        client,
        nodes["FRR"],
        {"eth0": "10.0.3.1/30", "unused": "99.99.99.99/30"},
        {
            "bgp": {
                "asn": 65003,
                "neighbors": [{"ip": "10.0.3.2", "asn": 65004}],
            }
        },
    )

    ios = await _ok(client, pid, "IOS", "show ip bgp summary")
    frr = await _ok(client, pid, "FRR", "show ip bgp summary")
    assert "BGP router identifier 4.4.4.4" in ios
    assert "BGP router identifier 10.0.3.1" in frr


async def test_rc12_eb_rebuild_keeps_bgp_counters_age_and_route_age(client):
    pid, nodes = await _project(
        client,
        "rc12-eb",
        [
            ("IOS1", "ios", ["eth0"]),
            ("IOS2", "ios", ["eth0"]),
            ("JUN", "junos", []),
        ],
    )
    await _link(client, pid, nodes["IOS1"], "eth0", nodes["IOS2"], "eth0")
    for n in (1, 2):
        await _patch(
            client,
            nodes[f"IOS{n}"],
            {"eth0": f"10.0.0.{n}/30"},
            {
                "bgp": {
                    "asn": 65000 + n,
                    "neighbors": [
                        {"ip": f"10.0.0.{3 - n}", "asn": 65000 + (3 - n)}
                    ],
                }
            },
        )
    await _patch(
        client,
        nodes["JUN"],
        {},
        {"virtual_ifaces": [{"name": "lo0", "ip": ["8.8.8.8/32"]}]},
    )
    await _step(client, pid, 120)
    started = await client.post(f"/api/lab/{pid}/run", params={"speed": 0.1})
    assert started.status_code == 200, started.text
    assert (await client.post(f"/api/lab/{pid}/run/pause")).status_code == 200

    before_bgp = await _ok(client, pid, "IOS1", "show ip bgp summary")
    before_route = await _ok(client, pid, "JUN", "show route")
    before_row = next(
        row.split()
        for row in before_bgp.splitlines()
        if row.startswith("10.0.0.2")
    )
    before = (int(before_row[3]), int(before_row[4]), _hms(before_bgp, "10.0.0.2"))
    before_age = _hms(before_route, "8.8.8.8/32")

    extra = await client.post(
        "/api/nodes",
        json={
            "project_id": pid,
            "name": "EDIT",
            "kind": "router",
            "nos": "frr",
        },
    )
    assert extra.status_code in (200, 201), extra.text

    after_route = await _ok(client, pid, "JUN", "show route")
    after_bgp = await _ok(client, pid, "IOS1", "show ip bgp summary")
    after_row = next(
        row.split()
        for row in after_bgp.splitlines()
        if row.startswith("10.0.0.2")
    )
    after = (int(after_row[3]), int(after_row[4]), _hms(after_bgp, "10.0.0.2"))
    after_age = _hms(after_route, "8.8.8.8/32")
    await _stop_run(client, pid)

    assert after[0] >= before[0]
    assert after[1] >= before[1]
    assert after[2] >= before[2]
    assert after_age >= before_age


async def test_rc12_ec_routeros_columns_and_ios_prefix_detail(client):
    pid, nodes = await _project(
        client,
        "rc12-ec",
        [
            ("ROS1", "routeros", ["eth0"]),
            ("ROS2", "routeros", ["eth0"]),
            ("IOS", "ios", ["eth0"]),
        ],
    )
    await _link(client, pid, nodes["ROS1"], "eth0", nodes["ROS2"], "eth0")
    for n in (1, 2):
        console = "\n".join(
            [
                f"/ip address add address=10.6.0.{n}/30 interface=eth0",
                f"/routing ospf instance add name=o1 router-id={n}.{n}.{n}.{n}",
                "/routing ospf area add name=backbone area-id=0.0.0.0 instance=o1",
                "/routing ospf interface-template add area=backbone networks=10.6.0.0/30",
            ]
        )
        await _patch(
            client,
            nodes[f"ROS{n}"],
            {"eth0": f"10.6.0.{n}/30"},
            {
                "ospf": {
                    "enabled": True,
                    "name": "o1",
                    "router_id": f"{n}.{n}.{n}.{n}",
                    "areas": {"eth0": 0},
                },
                "console_config": console,
            },
        )
    await _patch(
        client,
        nodes["IOS"],
        {},
        {
            "static_routes": [
                {"prefix": "10.9.0.0/24", "next_hop": "10.0.0.1"}
            ]
        },
    )
    await _step(client, pid, 90)

    instances = await _ok(client, pid, "ROS1", "/routing ospf instance print")
    instance_lines = instances.splitlines()
    assert instance_lines[1] == "Columns: NAME, VERSION, ROUTER-ID"
    assert instance_lines[3].split() == ["0", "o1", "2", "1.1.1.1"]

    neighbors = await _ok(client, pid, "ROS1", "/routing ospf neighbor print")
    neighbor_lines = neighbors.splitlines()
    row = next(line for line in neighbor_lines if "2.2.2.2" in line)
    assert neighbor_lines[0] == "#  INSTANCE AREA   ADDRESS        ROUTER-ID      STATE"
    assert row == "0  o1       0      10.6.0.2       2.2.2.2        full"

    detail = await _ok(client, pid, "IOS", "show ip route 10.9.0.0")
    assert detail.startswith("Routing entry for 10.9.0.0/24\n")
    assert 'Known via "static", distance 1, metric 0' in detail
    assert "Codes:" not in detail
