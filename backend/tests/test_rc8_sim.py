"""RC8 QA sim/console fixes (N02 BGP from the console, N04 console loopbacks, N06 FRR ping repeat)."""
from __future__ import annotations

import pytest

from app.services.netlab import get_lab_manager
from tests.test_rc5_sim import _cli, _pair, _restart


@pytest.fixture(autouse=True)
def _fresh_labs():
    get_lab_manager()._labs.clear()
    yield
    get_lab_manager()._labs.clear()


_BGP = {  # nos -> lines for router n (AS 6500n, loopback n.n.n.n/32 advertised), show-summary command, show-route command
    "ios": (lambda n: ["enable", "configure terminal", "interface eth0", f"ip address 10.0.0.{n} 255.255.255.252", "no shutdown", "exit",
                       "interface Loopback0", f"ip address {n}.{n}.{n}.{n} 255.255.255.255", "exit",
                       f"router bgp 6500{n}", f"neighbor 10.0.0.{3 - n} remote-as 6500{3 - n}",
                       f"network {n}.{n}.{n}.{n} mask 255.255.255.255", "end"],
            "show ip bgp summary", "show ip route"),
    "frr": (lambda n: ["enable", "configure terminal", "interface eth0", f"ip address 10.0.0.{n}/30", "exit",
                       "interface lo", f"ip address {n}.{n}.{n}.{n}/32", "exit",
                       f"router bgp 6500{n}", f"neighbor 10.0.0.{3 - n} remote-as 6500{3 - n}", "address-family ipv4 unicast",
                       f"network {n}.{n}.{n}.{n}/32", "end"],
            "show ip bgp summary", "show ip route"),
    "routeros": (lambda n: [f"/ip address add address=10.0.0.{n}/30 interface=eth0", "/interface bridge add name=lo0",
                            f"/ip address add address={n}.{n}.{n}.{n}/32 interface=lo0",
                            f"/routing bgp connection add name=peer as=6500{n} remote.address=10.0.0.{3 - n} remote.as=6500{3 - n} "
                            "local.role=ebgp output.redistribute=connected"],
                 "/routing bgp session print", "/ip route print"),
}


@pytest.mark.parametrize("nos", list(_BGP))
async def test_console_ebgp_reaches_established_installs_the_route_and_survives_restart(client, nos):
    lines, summary, routes = _BGP[nos]
    pid = await _pair(client, nos)
    for n in (1, 2):
        for line in lines(n):
            out = await _cli(client, pid, f"R{n}", line)
            assert "nvalid" not in out and "error" not in out and "expected" not in out, (nos, line, out)
    assert (await client.post(f"/api/lab/{pid}/step", json={"duration": 60})).status_code == 200
    s = await _cli(client, pid, "R1", summary)
    assert ("established" in s or "00:00:00" in s) and "never" not in s, s
    assert "2.2.2.2/32" in await _cli(client, pid, "R1", routes)
    _restart()
    assert (await client.post(f"/api/lab/{pid}/step", json={"duration": 60})).status_code == 200
    assert "2.2.2.2/32" in await _cli(client, pid, "R1", routes)
    assert "1.1.1.1/32" in await _cli(client, pid, "R2", routes)


_LOOP_OSPF = {  # nos -> lines for router n: OSPF on the /30 and a loopback n.n.n.n/32 joined to area 0
    "routeros": lambda n: [f"/ip address add address=10.0.0.{n}/30 interface=eth0", "/interface bridge add name=lo0",
                           f"/ip address add address={n}.{n}.{n}.{n}/32 interface=lo0",
                           f"/routing ospf instance add name=default router-id={n}.{n}.{n}.{n}",
                           "/routing ospf area add name=backbone area-id=0.0.0.0 instance=default",
                           f"/routing ospf interface-template add area=backbone networks=10.0.0.0/30,{n}.{n}.{n}.{n}/32"],
    "frr": lambda n: ["enable", "configure terminal", "interface eth0", f"ip address 10.0.0.{n}/30", "exit",
                      "interface lo", f"ip address {n}.{n}.{n}.{n}/32", "exit", "router ospf", f"ospf router-id {n}.{n}.{n}.{n}",
                      "network 10.0.0.0/30 area 0", f"network {n}.{n}.{n}.{n}/32 area 0", "end"],
}


@pytest.mark.parametrize("nos", list(_LOOP_OSPF))
async def test_console_loopback_is_a_port_ospf_advertises_and_it_survives_play(client, nos):
    pid = await _pair(client, nos)
    for n in (1, 2):
        for line in _LOOP_OSPF[nos](n):
            await _cli(client, pid, f"R{n}", line)
    show_if, routes = ("/interface print", "/ip route print") if nos == "routeros" else ("show ip interface brief", "show ip route")
    assert (await client.post(f"/api/lab/{pid}/run/stop")).status_code == 200  # Stop + Play rebuilds the lab from the store
    assert (await client.post(f"/api/lab/{pid}/step", json={"duration": 80})).status_code == 200
    assert "lo" in await _cli(client, pid, "R1", show_if)
    assert "1.1.1.1/32" in await _cli(client, pid, "R1", routes)
    assert "2.2.2.2/32" in await _cli(client, pid, "R1", routes)
    ping = "/ping 2.2.2.2 count=1" if nos == "routeros" else "ping 2.2.2.2"
    out = await _cli(client, pid, "R1", ping)
    assert "timeout" not in out.lower() and "100% packet loss" not in out, out


async def test_frr_ping_repeat_is_a_count_not_a_python_error(client):
    pid = await _pair(client, "frr")
    await _cli(client, pid, "R1", "enable", "configure terminal", "interface eth0", "ip address 10.0.0.1/30", "end")
    assert "Sending 1 ICMP" in await _cli(client, pid, "R1", "ping 10.0.0.1 repeat 1")
    assert "invalid literal" not in (out := await _cli(client, pid, "R1", "ping 10.0.0.1 repeat x")) and "Invalid input" in out
