"""RC25 P3 fixes for QA rc24 (memory-vault research/qa/netgeo-qa-2026-12-06-release-1.3.0rc24.md). Every check drives the
UI console path (``POST /api/lab/{pid}/cli``) or the REST API, like tests/test_rc25.py."""
from __future__ import annotations

import re

from tests.test_rc24_l2l3 import C8235, C9300, _fresh_labs, _lab  # noqa: F401  (autouse fixture)

ROS = "routers:mikrotik-ccr2004-1g-12s-2xs"


def _ios_if(name, ip, mask="255.255.255.252"):
    return [f"interface {name}", f"ip address {ip} {mask}", "no shutdown", "exit"]


# --- N-40 / N-49: a dropped packet times out, only a reject/ACL-deny of a request answers U --------------------------

async def test_n40_n49_silent_drop_times_out_reject_answers_unreachable(client):
    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("r2", C8235)
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    for n, ip in (("r1", "10.5.5.1"), ("r2", "10.5.5.2")):
        await lab.cli(n, "enable", "configure terminal", *_ios_if("GigabitEthernet0/0/1", ip), "end")
    ping = "ping 10.5.5.2 repeat 3"
    assert "!!!" in await lab.cli("r1", ping)
    # N-40: r1's own ping, its echo reply denied on the way in: r2 is told, r1 only times out
    await lab.cli("r1", "configure terminal", "ip access-list extended DENYICMP", "deny icmp any any", "permit ip any any", "exit",
                  "interface GigabitEthernet0/0/1", "ip access-group DENYICMP in", "end")
    out = await lab.cli("r1", ping)
    assert "U" not in out and "..." in out, out
    # N-49: the same ACL on r2 denies the request: r1 is the one told (U)
    await lab.cli("r1", "configure terminal", "interface GigabitEthernet0/0/1", "no ip access-group DENYICMP in", "end")
    await lab.cli("r2", "configure terminal", "ip access-list extended DENYICMP", "deny icmp any any", "permit ip any any", "exit",
                  "interface GigabitEthernet0/0/1", "ip access-group DENYICMP in", "end")
    assert "U" in await lab.cli("r1", ping)


async def test_n49_routeros_drop_is_silent_reject_answers(client):
    lab = await _lab(client)
    await lab.node("r", C8235)
    await lab.node("m", ROS)
    await lab.link("r", "TwoPointFiveGigE0/0/1", "m", "ether1")
    await lab.cli("r", "enable", "configure terminal", *_ios_if("TwoPointFiveGigE0/0/1", "10.6.6.1"), "end")
    await lab.cli("m", "/ip address add address=10.6.6.2/30 interface=ether1")
    ping = "ping 10.6.6.2 repeat 3"
    assert "!!!" in await lab.cli("r", ping)
    await lab.cli("m", "/ip firewall filter add chain=input protocol=icmp action=drop")
    out = await lab.cli("r", ping)
    assert "U" not in out and "..." in out, out
    await lab.cli("m", "/ip firewall filter remove [find]")
    await lab.cli("m", "/ip firewall filter add chain=input protocol=icmp action=reject")
    assert "U" in await lab.cli("r", ping)


# --- N-50: IOS DHCP pool counts the whole subnet and its excluded block ---------------------------------------------

async def test_n50_ios_dhcp_pool_total_and_excluded(client):
    lab = await _lab(client)
    await lab.node("r", C8235)
    await lab.cli("r", "enable", "configure terminal", "ip dhcp excluded-address 192.168.1.1 192.168.1.9",
                  "ip dhcp pool P", "network 192.168.1.0 255.255.255.0", "default-router 192.168.1.1", "end")
    out = await lab.cli("r", "show ip dhcp pool")
    assert re.search(r"Total addresses\s+: 254", out) and re.search(r"Excluded addresses\s+: 9", out), out
    assert "192.168.1.10 " in out and "192.168.1.1  " in out and "192.168.1.254" in out and "0 / 9 / 254" in out, out


# --- N-67: `no ip routing` and a shut-down VLAN stop traffic; speed/duplex are marked ----------------------------------

async def test_n67_no_ip_routing_vlan_shutdown_and_speed_duplex(client):
    lab = await _lab(client)
    await lab.node("sw", C9300)
    await lab.host("h1", "10.10.10.11/24", "10.10.10.1")
    await lab.host("h2", "10.20.20.11/24", "10.20.20.1")
    await lab.link("h1", "eth0", "sw", "GigabitEthernet1/0/1")
    await lab.link("h2", "eth0", "sw", "GigabitEthernet1/0/2")
    await lab.cli("sw", "enable", "configure terminal", "ip routing", "vlan 10", "exit", "vlan 20", "exit",
                  "interface GigabitEthernet1/0/1", "switchport mode access", "switchport access vlan 10", "exit",
                  "interface GigabitEthernet1/0/2", "switchport mode access", "switchport access vlan 20", "exit",
                  "interface Vlan10", "ip address 10.10.10.1 255.255.255.0", "no shutdown", "exit",
                  "interface Vlan20", "ip address 10.20.20.1 255.255.255.0", "no shutdown", "end")
    assert await lab.ping("h1", "10.20.20.11") == 3
    await lab.cli("sw", "configure terminal", "no ip routing", "end")
    assert await lab.ping("h1", "10.20.20.11") == 0
    assert await lab.ping("h1", "10.10.10.1") == 3  # the SVI still answers for itself
    await lab.cli("sw", "configure terminal", "ip routing", "end")
    assert await lab.ping("h1", "10.20.20.11") == 3
    await lab.cli("sw", "configure terminal", "vlan 20", "shutdown", "end")
    assert await lab.ping("h1", "10.20.20.11") == 0 and await lab.ping("h2", "10.20.20.1") == 0
    await lab.restart()  # the shut VLAN survives Stop/Play
    assert await lab.ping("h2", "10.20.20.1") == 0
    await lab.cli("sw", "enable", "configure terminal", "vlan 20", "no shutdown", "end")
    assert await lab.ping("h1", "10.20.20.11") == 3
    out = await lab.cli("sw", "configure terminal", "interface GigabitEthernet1/0/3", "speed 10", "duplex half", "end", ok=False)
    assert "NetGeo" in out and "speed/duplex" in out, out
