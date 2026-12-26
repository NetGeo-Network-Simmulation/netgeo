"""RC25 P3 fixes for QA rc24 (memory-vault research/qa/netgeo-qa-2026-12-06-release-1.3.0rc24.md). Every check drives the
UI console path (``POST /api/lab/{pid}/cli``) or the REST API, like tests/test_rc25.py."""
from __future__ import annotations

import re

from tests.test_rc24_l2l3 import (  # noqa: F401  (autouse fixture)
    C8235,
    C9300,
    _fresh_labs,
    _lab,
)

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


# --- N-39: a lost carrier takes the OSPF adjacency down at once, not after the dead interval --------------------------

async def test_n39_ospf_adjacency_drops_with_carrier(client):
    lab = await _lab(client)
    for n in ("r1", "r2"):
        await lab.node(n, C8235)
    await lab.link("r1", "TwoPointFiveGigE0/0/1", "r2", "TwoPointFiveGigE0/0/1")
    for n, ip in (("r1", "10.0.0.1"), ("r2", "10.0.0.2")):
        await lab.cli(n, "enable", "configure terminal", *_ios_if("TwoPointFiveGigE0/0/1", ip), "router ospf 1",
                      "network 0.0.0.0 255.255.255.255 area 0", "end")
    await lab.cli("r2", "ping 10.0.0.1 repeat 50", ok=False)
    assert "FULL" in await lab.cli("r2", "show ip ospf neighbor")
    await lab.cli("r1", "configure terminal", "interface TwoPointFiveGigE0/0/1", "shutdown", "end")
    await lab.cli("r2", "ping 10.0.0.1 repeat 12", ok=False)  # past one hello tick, well inside the 40 s dead interval
    assert "FULL" not in await lab.cli("r2", "show ip ospf neighbor")


# --- N-43 / N-56 / N-52: FortiOS, PAN-OS, VyOS answer `?` and pipes, name their model, mark what they do not simulate ---

FG = "firewalls:fortinet-fortigate-120g-utm"
PA = "firewalls:paloalto-pa560-ngfw"


async def test_n43_n56_firewall_dialects_help_pipes_and_model(client):
    lab = await _lab(client)
    await lab.node("f", FG)
    await lab.node("pa", PA)
    await lab.node("vyx", kind="router", nos="vyos")
    for n, first in (("f", "get"), ("pa", "show"), ("vyx", "show")):
        out = await lab.cli(n, "?")
        assert first in out.split() and "Unknown" not in out and "Invalid" not in out, (n, out)
    assert "set" not in (await lab.cli("f", "get ?")).split() and "system" in (await lab.cli("f", "get ?")).split()
    assert "model: PA-560" in await lab.cli("pa", "show system info")
    assert "Version: FortiGate-120G " in await lab.cli("f", "get system status")
    out = await lab.cli("f", "get system interface | grep port1")
    assert out.strip() and all("port1" in ln for ln in out.splitlines()), out
    assert "port1" not in await lab.cli("f", "get system interface | grep -v port1")
    await lab.cli("vyx", "configure", "set protocols static route 10.8.0.0/16 next-hop 10.0.0.9", "set system host-name vyx", "commit", "exit")
    out = await lab.cli("vyx", "show configuration commands | match static")
    assert out.strip() == "set protocols static route 10.8.0.0/16 next-hop 10.0.0.9", out
    assert "static" not in await lab.cli("vyx", "show configuration commands | no-match static")
    assert (await lab.cli("pa", "show system info | match model")).strip() == "model: PA-560"
    # the N-52 gaps: answered, or marked not simulated; never "parse error"
    for n, cmd in (("f", "get system arp"), ("f", "diagnose ip arp list"), ("f", "get hardware status"), ("f", "get system session list"),
                   ("f", "get system ha status"), ("f", "diagnose sys top"), ("pa", "show running security-policy"),
                   ("vyx", "show nat source translations"), ("vyx", "show system memory")):
        out = await lab.cli(n, cmd)
        assert "parse error" not in out and "Unknown command" not in out and "Invalid command" not in out, (cmd, out)
    for n, cmd in (("f", "execute reboot"), ("pa", "request restart system"), ("vyx", "reboot")):
        assert "NetGeo: " in await lab.cli(n, cmd, ok=False), cmd


# --- N-46 / N-47 / N-51 / N-72: RouterOS and Junos details ------------------------------------------------------------

async def test_n46_n47_n51_n72_routeros_and_junos_details(client):
    lab = await _lab(client)
    await lab.node("m", "routers:mikrotik-ccr2116-12g-4splus")
    await lab.node("j", "routers:juniper-mx204-edge")
    await lab.cli("m", "/routing bgp template set default router-id=3.3.3.3", "/ip route add dst-address=10.9.0.0/16 blackhole",
                  "/ip route add dst-address=10.8.0.0/16 gateway=ether1")
    assert "CCR2116-12G-4S+" in await lab.cli("m", "/system resource print") and "NetGeo" not in await lab.cli("m", "/system resource print")
    assert "model: CCR2116-12G-4S+" in await lab.cli("m", "/system routerboard print")
    assert "10.9.0.0/16" in await lab.cli("m", "/ip route print where static")
    assert "10.9.0.0/16" not in await lab.cli("m", "/ip route print where bgp")
    assert "bad command" not in await lab.cli("m", "/ip pool used print", ok=False)
    out = await lab.cli("j", "show interfaces terse")
    assert "et-0/0/0.0" not in out and "et-0/0/0 " in out, out  # an unconfigured port has no logical unit


async def test_n51_routeros_blackhole_drops_silently_and_survives_restart(client):
    lab = await _lab(client)
    await lab.node("r", C8235)
    await lab.node("m", ROS)
    await lab.link("r", "TwoPointFiveGigE0/0/1", "m", "ether1")
    await lab.cli("r", "enable", "configure terminal", *_ios_if("TwoPointFiveGigE0/0/1", "10.6.6.1"), "ip route 10.9.0.0 255.255.0.0 10.6.6.2", "end")
    await lab.cli("m", "/ip address add address=10.6.6.2/30 interface=ether1", "/ip route add dst-address=10.9.0.0/16 blackhole")
    for _ in range(2):
        out = await lab.cli("r", "ping 10.9.1.1 repeat 3")
        assert "U" not in out and "!" not in out, out  # dropped without any answer
        await lab.restart()
        await lab.cli("r", "enable")


async def test_n72_n68_common_command_gaps(client):
    lab = await _lab(client)
    await lab.node("j", "routers:juniper-mx204-edge")
    await lab.node("fr", kind="router", nos="frr")
    await lab.node("r1", C8235)
    await lab.node("r2", C8235)
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    await lab.node("r3", C8235)
    jif = next(i["name"] for i in lab.nodes["j"]["interfaces"] if i["name"].startswith("xe-"))
    await lab.link("j", jif, "r3", "GigabitEthernet0/0/1-sfp")
    await lab.cli("j", "configure", f"set interfaces {jif} unit 0 family inet address 10.1.1.1/24", "commit and-quit")
    out = await lab.cli("j", "show route 10.1.1.0/24 detail")
    assert "10.1.1.0/24 (1 entry" in out and "Preference: 0" in out and "Task: Direct" in out, out
    assert "10.1.1.0/24 (1 entry" in await lab.cli("j", "show route detail")
    await lab.cli("fr", "configure terminal", "router bgp 65001", "bgp router-id 1.1.1.1", "network 1.1.1.1/32", "end")
    assert "Network not in table" in await lab.cli("fr", "show ip bgp 9.9.9.9/32", ok=False)
    for cmd in ("clear ip bgp *", "clear ip bgp * soft out", "clear ip bgp 1.2.3.4 soft in"):
        assert await lab.cli("fr", cmd) == "", cmd
    assert (await lab.cli("fr", "show running-config | include hostname")).strip() == "hostname fr"  # N-68: FRR pipe
    assert "hostname" not in await lab.cli("fr", "show running-config | exclude hostname", ok=False)
    for n, ip in (("r1", "10.2.2.1"), ("r2", "10.2.2.2")):
        await lab.cli(n, "enable", "configure terminal", *_ios_if("GigabitEthernet0/0/1", ip), "router ospf 1", "network 10.2.2.0 0.0.0.3 area 0", "end")
    out = await lab.cli("r1", "show ip ospf interface GigabitEthernet0/0/1")
    assert "Internet Address 10.2.2.1/30, Area 0" in out, out


# --- N-59 / N-68: Windows host console, powered-off node ------------------------------------------------------------

async def test_n59_windows_host_names_and_cmdlets(client):
    lab = await _lab(client)
    await lab.host("h1", "10.0.0.1/24")
    await lab.node("h2", kind="host", os="windows", interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "eth", "ip": ["10.0.0.2/24"]}])
    await lab.link("h1", "eth0", "h2", "eth0")
    assert await lab.cli("h2", "hostname") == "H2\n" and "H2" in await lab.cli("h2", "ipconfig /all")
    assert "H2" in await lab.cli("h2", "powershell -c hostname")
    assert "Up" in await lab.cli("h2", "powershell -c Get-NetAdapter") and "Ethernet" in await lab.cli("h2", "powershell -c Get-NetAdapter")
    out = await lab.cli("h2", "powershell -c Test-NetConnection -ComputerName 10.0.0.1")
    assert "PingSucceeded    : True" in out, out
    for cmd in ("curl http://10.0.0.1", "pathping 10.0.0.1", "powershell -c curl http://10.0.0.1"):
        assert "NetGeo: " in await lab.cli("h2", cmd, ok=False), cmd


async def test_n68_powered_off_node_console_does_not_run_commands(client):
    lab = await _lab(client)
    await lab.node("j", "routers:juniper-mx204-edge")
    assert "Junos" in await lab.cli("j", "show version")
    resp = await client.post(f"/api/nodes/{lab.nodes['j']['id']}/power", json={"state": "off"})
    assert resp.status_code == 200, resp.text
    out = await lab.cli("j", "show version", ok=False)
    assert "powered off" in out and "Junos" not in out, out
    await client.post(f"/api/nodes/{lab.nodes['j']['id']}/power", json={"state": "on"})
    assert "Junos" in await lab.cli("j", "show version")


# --- N-77: Junos IPv6 loopback + `rib inet6.0` static route; Linux `ip -6 route` ---------------------------------------

async def test_n77_junos_ipv6_loopback_static_and_linux_ip6_route(client):
    lab = await _lab(client)
    await lab.node("j", "routers:juniper-mx204-edge")
    await lab.node("h", kind="host", os="linux", interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "eth",
                                                              "ip": ["10.0.0.2/24", "2001:db8:12::5/64"]}])
    jif = next(i["name"] for i in lab.nodes["j"]["interfaces"] if i["name"].startswith("xe-"))
    await lab.node("r", C8235)
    await lab.link("j", jif, "r", "GigabitEthernet0/0/1-sfp")
    await lab.link("h", "eth0", "r", "TwoPointFiveGigE0/0/1")
    out = await lab.cli("j", "configure", f"set interfaces {jif} unit 0 family inet6 address 2001:db8:12::1/64",
                        "set interfaces lo0 unit 0 family inet6 address 2001:db8:2::1/128",
                        "set routing-options rib inet6.0 static route 2001:db8:1::/64 next-hop 2001:db8:12::9",
                        "set routing-options rib inet6.0 static route 2001:db8:9::/64 discard", "commit and-quit", ok=False)
    assert "only serves as a BGP origin" in out, out
    rt = await lab.cli("j", "show route table inet6.0")
    assert "2001:db8:2::1/128" in rt and "2001:db8:1::/64" in rt, rt
    assert "2001:db8:9::/64" not in rt
    r6 = await lab.cli("h", "ip -6 route")
    assert "2001:db8:12::/64 dev eth0" in r6 and "10.0.0.0/24" not in r6, r6
    assert "10.0.0.0/24 dev eth0" in await lab.cli("h", "ip route") and "2001:db8" not in await lab.cli("h", "ip route")


# --- N-75: LACP partner shown like IOS, OSPF external at Junos preference 150, IOS LSDB lists every router ------------

async def _step(lab, seconds=30):
    resp = await lab.c.post(f"/api/lab/{lab.pid}/step", json={"duration": seconds * 3})
    assert resp.status_code == 200, resp.text


async def test_n75_lacp_neighbor_shows_mac_and_numeric_key(client):
    lab = await _lab(client)
    await lab.node("s1", C9300)
    await lab.node("s2", C9300)
    for p in (1, 2):
        await lab.link("s1", f"GigabitEthernet1/0/{p}", "s2", f"GigabitEthernet1/0/{p}")
    for n in ("s1", "s2"):
        await lab.cli(n, "enable", "configure terminal", "interface range GigabitEthernet1/0/1 - 2", "channel-group 1 mode active", "end")
    await _step(lab, 40)
    out = await lab.cli("s1", "show lacp neighbor")
    assert re.search(r"Gi1/0/1\s+32768,[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}\s+0x1\s", out), out
    assert "Port-channel" not in out and "875f" not in out


async def test_n75_ospf_external_default_is_preference_150_and_ios_lsdb_is_complete(client):
    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("r2", C8235)
    await lab.node("j", "routers:juniper-mx204-edge")
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    jif = next(i["name"] for i in lab.nodes["j"]["interfaces"] if i["name"].startswith("xe-"))
    await lab.link("r2", "GigabitEthernet0/0/2-sfp", "j", jif)
    await lab.cli("r1", "enable", "configure terminal", *_ios_if("GigabitEthernet0/0/1", "10.0.12.1"), "ip route 0.0.0.0 0.0.0.0 10.0.12.2",
                  "router ospf 1", "router-id 1.1.1.1", "network 10.0.12.0 0.0.0.3 area 0", "default-information originate always", "end")
    await lab.cli("r2", "enable", "configure terminal", *_ios_if("GigabitEthernet0/0/1", "10.0.12.2"), *_ios_if("GigabitEthernet0/0/2", "10.0.23.1"),
                  "router ospf 1", "router-id 2.2.2.2", "network 10.0.12.0 0.0.0.3 area 0", "network 10.0.23.0 0.0.0.3 area 0", "end")
    await lab.cli("j", "configure", f"set interfaces {jif} unit 0 family inet address 10.0.23.2/30", "set routing-options router-id 3.3.3.3",
                  f"set protocols ospf area 0.0.0.0 interface {jif}.0", "commit and-quit")
    await _step(lab, 90)
    db = await lab.cli("r2", "show ip ospf database")
    assert all(rid in db for rid in ("1.1.1.1", "2.2.2.2", "3.3.3.3")), db
    out = await lab.cli("j", "show route 0.0.0.0/0")
    assert "[OSPF/150]" in out, out


# --- N-57: valid IOS syntax is accepted (with a not-simulated note) or refused, never "Invalid input" ---------------

async def test_n57_ios_ospfv3_and_qos_blocks_are_kept_with_a_note(client):
    lab = await _lab(client)
    await lab.node("r", C8235)
    out = await lab.cli("r", "enable", "configure terminal", "ipv6 unicast-routing", "ipv6 router ospf 1", "router-id 1.1.1.1", "exit",
                        "class-map match-any VOICE", "match dscp ef", "exit", "policy-map QOS", "class VOICE", "priority percent 20", "end", ok=False)
    assert "Invalid input" not in out and "OSPFv3" in out and "QoS" in out, out
    cfg = await lab.cli("r", "show running-config", ok=False)
    assert "ipv6 router ospf 1" in cfg and "policy-map QOS" in cfg and "priority percent 20" in cfg, cfg
    for cmd in ("show ipv6 ospf neighbor", "show bgp ipv6 unicast summary", "show class-map", "show policy-map"):
        assert "not implemented in the NetGeo console" in await lab.cli("r", cmd, ok=False), cmd


# --- N-58: EOS trunk table counts declared VLANs, uses Et names; show vlan wraps its Ports column ----------------------

EOS = "switches:arista-7050sx3-48yc8c-leaf"


async def test_n58_eos_trunk_active_vlans_and_show_vlan_wrap(client):
    lab = await _lab(client)
    await lab.node("e", EOS)
    await lab.cli("e", "enable", "configure terminal", "vlan 10", "exit", "vlan 20", "exit", "interface Ethernet1", "switchport mode trunk", "end")
    trunk = await lab.cli("e", "show interfaces trunk")
    assert re.search(r"Et1\s+1,10,20\s", trunk) and "Eth1" not in trunk, trunk
    rows = (await lab.cli("e", "show vlan")).splitlines()
    assert all(len(r) <= 80 for r in rows) and any(r.startswith(" " * 49) for r in rows), rows


async def test_n45_twogigabitethernet_names_reach_the_2g5_port(client):
    lab = await _lab(client)
    await lab.node("r", C8235)
    for nm in ("TwoGigabitEthernet0/0/1", "Tw0/0/1"):
        await lab.cli("r", "enable", "configure terminal", f"interface {nm}", "ip address 10.9.9.1 255.255.255.0", "no shutdown", "end")
        brief = await lab.cli("r", "show ip interface brief")
        assert re.search(r"TwoPointFiveGigE0/0/1\s+10\.9\.9\.1\s", brief), brief
        await lab.cli("r", "configure terminal", "interface Tw0/0/1", "no ip address", "end")
