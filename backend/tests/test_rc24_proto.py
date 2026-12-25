"""RC24 worker C (QA rc23 protocols): every check drives the UI console path (``POST /api/lab/{pid}/cli``) and, where the
finding is about lab state, rebuilds the lab the way Stop/Play does. Commands either take effect or are refused."""
from __future__ import annotations

import re

import pytest

from engine.netstack.cli import CliSession
from engine.netstack.network import Network
from engine.netstack.routing import Router
from tests.test_rc24_l2l3 import (  # noqa: F401  (autouse fixture)
    C8235,
    C9300,
    _fresh_labs,
    _lab,
)

MX204 = "routers:juniper-mx204-edge"
CCR = "routers:mikrotik-ccr2004-1g-12s-2xs"


async def _run(lab, seconds=30):
    """Advance simulated time (the UI's Play)."""
    resp = await lab.c.post(f"/api/lab/{lab.pid}/step", json={"duration": seconds * 3})
    assert resp.status_code == 200, resp.text


# --- N-23: iBGP route reflector (RFC 4456) --------------------------------------------------------------------

async def _rr_lab(client):
    lab = await _lab(client)
    await lab.node("rr", C8235)
    await lab.node("c1", C8235)
    await lab.node("j", MX204)
    await lab.node("m", CCR)
    await lab.link("rr", "GigabitEthernet0/0/1-sfp", "c1", "GigabitEthernet0/0/1-sfp")
    await lab.link("rr", "GigabitEthernet0/0/2-sfp", "j", "xe-0/1/0")
    await lab.link("rr", "TwoPointFiveGigE0/0/1", "m", "ether1")
    await lab.cli("rr", "enable", "configure terminal",
                  "interface GigabitEthernet0/0/1", "ip address 10.0.1.1 255.255.255.252", "no shutdown", "exit",
                  "interface GigabitEthernet0/0/2", "ip address 10.0.2.1 255.255.255.252", "no shutdown", "exit",
                  "interface TwoPointFiveGigE0/0/1", "ip address 10.0.3.1 255.255.255.252", "no shutdown", "exit",
                  "router bgp 65000", "bgp router-id 10.255.0.1",
                  "neighbor 10.0.1.2 remote-as 65000", "neighbor 10.0.1.2 route-reflector-client",
                  "neighbor 10.0.2.2 remote-as 65000", "neighbor 10.0.2.2 route-reflector-client",
                  "neighbor 10.0.3.2 remote-as 65000", "neighbor 10.0.3.2 route-reflector-client", "end")
    await lab.cli("c1", "enable", "configure terminal",
                  "interface GigabitEthernet0/0/1", "ip address 10.0.1.2 255.255.255.252", "no shutdown", "exit",
                  "interface Loopback0", "ip address 10.255.1.1 255.255.255.255", "exit",
                  "router bgp 65000", "bgp router-id 10.255.1.1", "neighbor 10.0.1.1 remote-as 65000",
                  "network 10.255.1.1 mask 255.255.255.255", "end")
    await lab.cli("j", "configure", "set interfaces xe-0/1/0 unit 0 family inet address 10.0.2.2/30",
                  "set routing-options autonomous-system 65000", "set routing-options router-id 10.255.3.1",
                  "set protocols bgp group IBGP type internal", "set protocols bgp group IBGP neighbor 10.0.2.1", "commit", "exit")
    await lab.cli("m", "/ip address add address=10.0.3.2/30 interface=ether1",
                  "/ip address add address=10.255.2.1/32 interface=lo",
                  "/routing bgp connection add name=rr remote.address=10.0.3.1 remote.as=65000 as=65000 local.role=ibgp "
                  "output.network=10.255.2.1/32")
    return lab


async def test_n23_route_reflector_reflects_between_clients(client):
    lab = await _rr_lab(client)

    async def check(nhs_all: bool):
        await _run(lab, 10)
        c1 = await lab.cli("c1", "show ip route bgp")
        jr = await lab.cli("j", "show route protocol bgp")
        assert "10.255.2.1/32" in jr, jr
        if nhs_all:  # next hop is the RR, so the reflected route resolves on every client
            assert re.search(r"^B +10\.255\.2\.1/32 \[200/\d+\] via 10\.0\.1\.1", c1, re.MULTILINE), c1
        detail = await lab.cli("c1", "show ip bgp 10.255.2.1")
        assert "Originator: 10.255.2.1, Cluster list: 10.255.0.1" in detail or "Cluster list: 10.255.0.1" in detail, detail

    await lab.cli("rr", "configure terminal", "router bgp 65000", "neighbor 10.0.1.2 next-hop-self all",
                  "neighbor 10.0.2.2 next-hop-self all", "neighbor 10.0.3.2 next-hop-self all", "end")
    await check(True)
    await lab.restart()
    await check(True)


# --- N-24: Junos originates prefixes through an export policy-statement -----------------------------------------

async def test_n24_junos_export_policy_advertises_own_prefixes(client):
    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("j", MX204)
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "j", "xe-0/1/0")
    await lab.cli("r1", "enable", "configure terminal",
                  "interface GigabitEthernet0/0/1", "ip address 10.0.9.1 255.255.255.252", "no shutdown", "exit",
                  "router bgp 65001", "neighbor 10.0.9.2 remote-as 65002", "end")
    await lab.cli("j", "configure", "set interfaces xe-0/1/0 unit 0 family inet address 10.0.9.2/30",
                  "set interfaces lo0 unit 0 family inet address 10.255.1.1/32",
                  "set routing-options autonomous-system 65002", "set routing-options router-id 10.255.1.1",
                  "set routing-options static route 192.0.2.0/24 discard",
                  "set policy-options policy-statement EXP term lo from route-filter 10.255.1.1/32 exact",
                  "set policy-options policy-statement EXP term lo then accept",
                  "set policy-options policy-statement EXP term st from protocol static",
                  "set policy-options policy-statement EXP term st then accept",
                  "set protocols bgp group EBGP type external", "set protocols bgp group EBGP peer-as 65001",
                  "set protocols bgp group EBGP neighbor 10.0.9.1", "commit", "exit", ok=False)  # the discard line carries a not-simulated note
    await _run(lab, 10)
    adv = await lab.cli("j", "show route advertising-protocol bgp 10.0.9.1")
    assert "10.255.1.1/32" not in adv, "no export policy applied yet: Junos advertises nothing of its own"
    await lab.cli("j", "configure", "set protocols bgp group EBGP export EXP", "commit", "exit")

    async def check():
        await _run(lab, 10)
        adv = await lab.cli("j", "show route advertising-protocol bgp 10.0.9.1")
        assert re.search(r"^\* 10\.255\.1\.1/32 +Self", adv, re.MULTILINE) and "192.0.2.0/24" in adv, adv
        assert "10.0.9.0/30" not in adv, adv  # the direct /30 is not accepted by any term
        r1 = await lab.cli("r1", "show ip route bgp")
        assert "10.255.1.1/32" in r1 and re.search(r"^B +192\.0\.2\.0/24 \[20/", r1, re.MULTILINE), r1

    await check()
    await lab.restart()
    await check()


# --- N-26: HSRP (IOS) / VRRP (IOS, Junos) election, virtual IP, preempt, failover -----------------------------

async def _fhrp_lab(client, r2_type=C8235, r2_if="GigabitEthernet0/0/1-sfp"):
    lab = await _lab(client)
    await lab.node("sw", C9300)
    await lab.node("r1", C8235)
    await lab.node("r2", r2_type)
    await lab.host("h1", "192.168.100.50/24", "192.168.100.1")
    await lab.link("r1", "TwoPointFiveGigE0/0/1", "sw", "GigabitEthernet1/0/1")
    await lab.link("r2", r2_if, "sw", "GigabitEthernet1/0/2") if r2_type == C8235 else None
    await lab.link("h1", "eth0", "sw", "GigabitEthernet1/0/3")
    return lab


async def test_n26_hsrp_election_vip_failover_and_preempt(client):
    lab = await _fhrp_lab(client, r2_if="TwoPointFiveGigE0/0/1")
    for n, me, prio in (("r1", "192.168.100.2", 110), ("r2", "192.168.100.3", 100)):
        await lab.cli(n, "enable", "configure terminal", "interface TwoPointFiveGigE0/0/1",
                      f"ip address {me} 255.255.255.0", "no shutdown", "standby 1 ip 192.168.100.1",
                      f"standby 1 priority {prio}", "standby 1 preempt", "end")

    async def active_is(name, other_state="Standby"):
        await _run(lab, 8)
        brief = await lab.cli(name, "show standby brief")
        row = brief.splitlines()[-1].split()
        assert row[:6] == ["Tw0/0/1", "1", "110" if name == "r1" else "100", "P", "Active", "local"] and row[-1] == "192.168.100.1", brief
        other = "r2" if name == "r1" else "r1"
        assert f"State is {other_state}" in await lab.cli(other, "show standby"), other
        assert await lab.ping("h1", "192.168.100.1") == 3

    await active_is("r1")
    detail = await lab.cli("r1", "show standby")
    assert "Active virtual MAC address is 0000.0c07.ac01" in detail and "Standby router is 192.168.100.3, priority 100" in detail, detail
    assert "% VRRP is not running" not in detail
    await lab.cli("r1", "configure terminal", "interface TwoPointFiveGigE0/0/1", "shutdown", "end")
    await active_is("r2", other_state="Init")
    await lab.cli("r1", "configure terminal", "interface TwoPointFiveGigE0/0/1", "no shutdown", "end")
    await active_is("r1")  # preempt: the higher priority router takes the VIP back
    await lab.restart()
    await active_is("r1")


async def test_n26_vrrp_between_ios_and_junos(client):
    lab = await _lab(client)
    await lab.node("sw", C9300)
    await lab.node("r1", C8235)
    await lab.node("j", MX204)
    await lab.host("h1", "192.168.100.50/24", "192.168.100.1")
    await lab.link("r1", "TwoPointFiveGigE0/0/1", "sw", "GigabitEthernet1/0/1")
    await lab.link("h1", "eth0", "sw", "GigabitEthernet1/0/3")
    sfp = next(i["name"] for i in lab.nodes["sw"]["interfaces"] if "Ten" in i["name"] or "sfp" in i["name"].lower())
    await lab.link("j", "xe-0/1/0", "sw", sfp)
    await lab.cli("r1", "enable", "configure terminal", "interface TwoPointFiveGigE0/0/1",
                  "ip address 192.168.100.2 255.255.255.0", "no shutdown", "vrrp 1 ip 192.168.100.1", "vrrp 1 priority 90", "end")
    await lab.cli("j", "configure", "set interfaces xe-0/1/0 unit 0 family inet address 192.168.100.3/24 vrrp-group 1 virtual-address 192.168.100.1",
                  "set interfaces xe-0/1/0 unit 0 family inet address 192.168.100.3/24 vrrp-group 1 priority 120", "commit", "exit")

    async def check():
        await _run(lab, 8)
        assert "Backup" in await lab.cli("r1", "show vrrp brief") and "192.168.100.3" in await lab.cli("r1", "show vrrp brief")
        assert "master" in await lab.cli("j", "show vrrp")
        assert await lab.ping("h1", "192.168.100.1") == 3
        assert (await lab.cli("r1", "show standby brief", ok=False)).count("192.168.100.1") == 0  # VRRP is not HSRP

    await check()
    await lab.restart()
    await check()


async def test_n26_vrrp_between_eos_and_routeros(client):
    lab = await _lab(client)
    await lab.node("sw", C9300)
    await lab.node("e", "switches:arista-7050sx3-48yc8c-leaf")
    await lab.node("m", CCR)
    await lab.host("h1", "192.168.100.50/24", "192.168.100.1")
    await lab.link("m", "ether1", "sw", "GigabitEthernet1/0/1")
    await lab.link("h1", "eth0", "sw", "GigabitEthernet1/0/3")
    sfp = next(i["name"] for i in lab.nodes["sw"]["interfaces"] if "Ten" in i["name"] or "sfp" in i["name"].lower())
    await lab.link("e", "Ethernet1", "sw", sfp)
    await lab.cli("e", "enable", "configure", "interface Ethernet1", "no switchport", "ip address 192.168.100.2/24",
                  "vrrp 1 ipv4 192.168.100.1", "vrrp 1 priority-level 200", "end")
    await lab.cli("m", "/ip address add address=192.168.100.3/24 interface=ether1",
                  "/interface vrrp add interface=ether1 vrid=1 priority=150",
                  "/ip address add address=192.168.100.1/32 interface=vrrp1")

    async def check():
        await _run(lab, 8)
        assert "Master" in await lab.cli("e", "show vrrp brief")
        ros = await lab.cli("m", "/interface vrrp print")
        assert "backup" in ros.lower(), ros
        assert await lab.ping("h1", "192.168.100.1") == 3

    await check()
    await lab.cli("e", "configure", "interface Ethernet1", "shutdown", "end")
    await _run(lab, 8)
    assert "master" in (await lab.cli("m", "/interface vrrp print")).lower()
    assert await lab.ping("h1", "192.168.100.1") == 3
    await lab.restart()
    await _run(lab, 8)
    assert "master" in (await lab.cli("m", "/interface vrrp print")).lower()


# --- N-19: STP priority / root election / disable on a bridged loop --------------------------------------------

async def _triangle(client):
    lab = await _lab(client)
    for n in ("swa", "swb", "swc"):
        await lab.node(n, C9300)
    await lab.host("h1", "10.1.1.1/24")
    await lab.host("h2", "10.1.1.2/24")
    await lab.link("swa", "GigabitEthernet1/0/1", "swb", "GigabitEthernet1/0/1")
    await lab.link("swb", "GigabitEthernet1/0/2", "swc", "GigabitEthernet1/0/2")
    await lab.link("swc", "GigabitEthernet1/0/1", "swa", "GigabitEthernet1/0/2")
    await lab.link("h1", "eth0", "swa", "GigabitEthernet1/0/10")
    await lab.link("h2", "eth0", "swb", "GigabitEthernet1/0/10")
    return lab


def _root(out: str) -> bool:
    return "This bridge is the root" in out


async def test_n19_stp_priority_root_and_disable(client):
    lab = await _triangle(client)
    await _run(lab, 20)
    assert await lab.ping("h1", "10.1.1.2") == 3
    bad = await lab.cli("swc", "enable", "configure terminal", "spanning-tree vlan 1 priority 4095", ok=False)
    assert "% Bridge Priority must be in increments of 4096." in bad and "32768 36864" in bad, bad
    assert "pvst" in await lab.cli("swc", "spanning-tree mode ?", ok=False)
    assert "not simulated" in await lab.cli("swc", "spanning-tree vlan 10 priority 8192", ok=False)
    assert "Root bridge for: VLAN0001" in await lab.cli("swa", "show spanning-tree summary", ok=False)
    await lab.cli("swc", "spanning-tree vlan 1 priority 4096", "end")

    async def swc_root():
        await _run(lab, 40)
        out = await lab.cli("swc", "show spanning-tree vlan 1")
        assert _root(out) and "Priority    4097" in out and "(priority 4096 sys-id-ext 1)" in out, out
        assert not _root(await lab.cli("swa", "show spanning-tree")) and not _root(await lab.cli("swb", "show spanning-tree"))
        roles = await lab.cli("swa", "show spanning-tree") + await lab.cli("swb", "show spanning-tree")
        assert re.search(r"^Gi1/0/[12] +Altn BLK", roles, re.MULTILINE), roles  # the loop is cut away from the new root
        assert await lab.ping("h1", "10.1.1.2") == 3

    await swc_root()
    await lab.restart()
    await swc_root()

    for n in ("swa", "swb", "swc"):
        await lab.cli(n, "enable", "configure terminal", "no spanning-tree vlan 1", "end")
        assert "no spanning-tree vlan 1" in await lab.cli(n, "show running-config", ok=False)
    await _run(lab, 5)
    assert "does not exist" in await lab.cli("swa", "show spanning-tree vlan 1", ok=False)
    await lab.ping("h1", "10.1.1.99")   # an ARP broadcast now circulates the loop
    st = (await lab.c.get(f"/api/lab/{lab.pid}/status")).json()
    notices = await lab.cli("swa", "show clock", ok=False) + await lab.cli("swb", "show clock", ok=False)
    assert "%SW_MATM-4-MACFLAP_NOTIF: Host " in notices, (notices, st)


# --- N-27: DHCP relay (ip helper-address) across routers to a RouterOS DHCP server ---------------------------

async def test_n27_dhcp_relay_to_routeros_server_two_hops_away(client):
    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("r2", C8235)
    await lab.node("m", CCR)
    await lab.node("h1", kind="host", interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "eth", "ip": []}])
    await lab.link("h1", "eth0", "r1", "TwoPointFiveGigE0/0/1")
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    await lab.link("r2", "TwoPointFiveGigE0/0/1", "m", "ether1")
    await lab.cli("r1", "enable", "configure terminal",
                  "interface TwoPointFiveGigE0/0/1", "ip address 192.168.100.1 255.255.255.0", "ip helper-address 10.9.1.2", "no shutdown", "exit",
                  "interface GigabitEthernet0/0/1", "ip address 10.9.0.1 255.255.255.252", "no shutdown", "exit",
                  "ip route 10.9.1.0 255.255.255.252 10.9.0.2", "end")
    await lab.cli("r2", "enable", "configure terminal",
                  "interface GigabitEthernet0/0/1", "ip address 10.9.0.2 255.255.255.252", "no shutdown", "exit",
                  "interface TwoPointFiveGigE0/0/1", "ip address 10.9.1.1 255.255.255.252", "no shutdown", "exit",
                  "ip route 192.168.100.0 255.255.255.0 10.9.0.1", "end")
    await lab.cli("m", "/ip address add address=10.9.1.2/30 interface=ether1",
                  "/ip route add dst-address=0.0.0.0/0 gateway=10.9.1.1",
                  "/ip pool add name=p100 ranges=192.168.100.50-192.168.100.60",
                  "/ip dhcp-server add name=d100 interface=ether1 address-pool=p100 relay=192.168.100.1",
                  "/ip dhcp-server network add address=192.168.100.0/24 gateway=192.168.100.1")

    async def lease():
        await _run(lab, 5)
        out = await lab.cli("h1", "sudo dhclient -v eth0", ok=False)
        assert "No DHCPOFFERS" not in out, out
        ip = await lab.cli("h1", "ip -4 addr show eth0", ok=False)
        assert re.search(r"inet 192\.168\.100\.(5\d|60)/24", ip), ip
        assert await lab.ping("h1", "10.9.1.2") == 3

    await lease()
    await lab.restart()
    await lease()


async def test_n27_routeros_dhcp_relay_to_ios_server(client):
    lab = await _lab(client)
    await lab.node("m", CCR)
    await lab.node("r1", C8235)
    await lab.node("h1", kind="host", interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "eth", "ip": []}])
    await lab.link("h1", "eth0", "m", "ether1")
    await lab.link("m", "sfp-sfpplus1", "r1", "GigabitEthernet0/0/1-sfp")
    await lab.cli("m", "/ip address add address=192.168.50.1/24 interface=ether1",
                  "/ip address add address=10.8.0.2/30 interface=sfp-sfpplus1",
                  "/ip dhcp-relay add name=rel interface=ether1 dhcp-server=10.8.0.1 local-address=192.168.50.1")
    await lab.cli("r1", "enable", "configure terminal",
                  "interface GigabitEthernet0/0/1", "ip address 10.8.0.1 255.255.255.252", "no shutdown", "exit",
                  "ip route 192.168.50.0 255.255.255.0 10.8.0.2",
                  "ip dhcp pool LAN50", "network 192.168.50.0 255.255.255.0", "default-router 192.168.50.1", "end")

    async def lease():
        await _run(lab, 5)
        out = await lab.cli("h1", "sudo dhclient -v eth0", ok=False)
        assert "No DHCPOFFERS" not in out, out
        assert re.search(r"inet 192\.168\.50\.\d+/24", await lab.cli("h1", "ip -4 addr show eth0", ok=False))
        assert await lab.ping("h1", "10.8.0.1") == 3

    await lease()
    await lab.restart()
    await lease()


# --- N-03: OSPF hellos from another subnet form no adjacency ---------------------------------------------------

async def test_n03_ospf_subnet_mismatch_forms_no_adjacency(client):
    lab = await _lab(client)
    await lab.node("j", MX204)
    await lab.node("m", CCR)
    await lab.node("sw", "switches:arista-7050sx3-48yc8c-leaf")
    await lab.link("j", "xe-0/1/0", "sw", "Ethernet1")
    await lab.link("m", "sfp-sfpplus1", "sw", "Ethernet2")
    await lab.cli("j", "configure", "set interfaces xe-0/1/0 unit 0 family inet address 10.23.0.1/30",
                  "set routing-options router-id 2.2.2.2", "set protocols ospf area 0.0.0.0 interface xe-0/1/0.0", "commit", "exit")
    await lab.cli("m", "/ip address add address=10.34.0.2/30 interface=sfp-sfpplus1",
                  "/routing ospf instance add name=default router-id=4.4.4.4",
                  "/routing ospf area add name=backbone area-id=0.0.0.0 instance=default",
                  "/routing ospf interface-template add area=backbone networks=10.34.0.0/30,10.23.0.0/30")

    async def adj(want: bool):
        await _run(lab, 40)
        jn = await lab.cli("j", "show ospf neighbor")
        assert ("Full" in jn) is want, jn
        rn = await lab.cli("m", "/routing ospf neighbor print")
        assert ("Full" in rn or "full" in rn) is want, rn

    await adj(False)
    await lab.restart()
    await adj(False)
    await lab.cli("m", "/ip address set [find address=10.34.0.2/30] address=10.23.0.2/30")
    await adj(True)


# --- N-33: IS-IS from the console (IOS router isis + net, Junos protocols isis + family iso) -------------------

async def test_n33_isis_ios_junos_adjacency_and_routes(client):
    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("j", MX204)
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "j", "xe-0/1/0")
    await lab.cli("r1", "enable", "configure terminal",
                  "interface Loopback0", "ip address 1.1.1.1 255.255.255.255", "ip router isis CORE", "exit",
                  "interface GigabitEthernet0/0/1", "ip address 10.12.0.1 255.255.255.252", "ip router isis CORE", "no shutdown", "exit",
                  "router isis CORE", "net 49.0001.0000.0000.0001.00", "is-type level-2-only", "end")
    await lab.cli("j", "configure", "set interfaces xe-0/1/0 unit 0 family inet address 10.12.0.2/30",
                  "set interfaces xe-0/1/0 unit 0 family iso",
                  "set interfaces lo0 unit 0 family inet address 3.3.3.3/32",
                  "set interfaces lo0 unit 0 family iso address 49.0001.0000.0000.0003.00",
                  "set protocols isis interface xe-0/1/0.0", "set protocols isis interface lo0.0",
                  "set protocols isis level 1 disable", "commit", "exit")

    async def up():
        await _run(lab, 40)
        nb = await lab.cli("r1", "show isis neighbors")
        assert "0000.0000.0003" in nb and "up" in nb.lower(), nb
        assert "0000.0000.0001" in await lab.cli("j", "show isis adjacency")
        assert "3.3.3.3/32" in await lab.cli("r1", "show ip route isis")
        assert "1.1.1.1/32" in await lab.cli("j", "show route protocol isis")
        assert "LSPs" in await lab.cli("j", "show isis database")
        assert await lab.ping("r1", "3.3.3.3") == 3

    await up()
    await lab.restart()
    await up()
    await lab.cli("r1", "enable", "configure terminal", "no router isis CORE", "end")
    await _run(lab, 40)
    assert "not running" in await lab.cli("r1", "show isis neighbors", ok=False)
    assert "3.3.3.3" not in await lab.cli("r1", "show ip route", ok=False)


# --- N-21 / N-34: OSPFv3, BGP IPv6, GRE and non-IOS/Junos IS-IS are marked, never accepted silently ------------

async def test_n21_n34_unsimulated_features_are_marked(client):
    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("j", MX204)
    await lab.node("m", CCR)
    await lab.node("e", "switches:arista-7050sx3-48yc8c-leaf")
    out = await lab.cli("r1", "enable", "configure terminal", "interface GigabitEthernet0/0/1", "ipv6 ospf 1 area 0", "exit",
                        "router bgp 65001", "address-family ipv6", "exit-address-family", "exit",
                        "interface Tunnel0", "tunnel mode gre ip", "end", ok=False)
    assert "OSPFv3 (IPv6 OSPF) is not simulated" in out and "IPv6 address family is not simulated" in out, out
    assert "GRE" not in out, out  # IOS runs GRE now (test_gre_tunnel_carries_lan_traffic_over_a_transit_router)
    assert "ipv6 ospf 1 area 0" in await lab.cli("r1", "show running-config", ok=False)
    out = await lab.cli("j", "configure", "set protocols ospf3 area 0 interface xe-0/1/0.0",
                        "set interfaces gr-0/0/0 unit 0 tunnel source 1.1.1.1", ok=False)
    assert "OSPFv3" in out and "GRE" in out, out
    assert "OSPFv3" in await lab.cli("m", "/routing ospf instance add name=v3 version=3", ok=False)
    # EOS runs IS-IS now (test_console_l2_redundancy.test_isis_forms_an_adjacency_with_ios)
    assert "IS-IS" not in await lab.cli("e", "enable", "configure", "router isis X", ok=False)


# --- GRE (RFC 2784) on IOS: LAN traffic crosses a transit router that has no route to either LAN ------------------

async def test_gre_tunnel_carries_lan_traffic_over_a_transit_router(client):
    lab = await _lab(client)
    for n in ("r1", "r2", "r3"):
        await lab.node(n, C8235)
    await lab.host("h1", "192.168.1.10/24", gw="192.168.1.1")
    await lab.host("h3", "192.168.3.10/24", gw="192.168.3.1")
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    await lab.link("r2", "GigabitEthernet0/0/2-sfp", "r3", "GigabitEthernet0/0/1-sfp")
    await lab.link("h1", "eth0", "r1", "TwoPointFiveGigE0/0/1")
    await lab.link("h3", "eth0", "r3", "TwoPointFiveGigE0/0/1")
    await lab.cli("r2", "enable", "configure terminal",
                  "interface GigabitEthernet0/0/1", "ip address 10.12.0.2 255.255.255.252", "no shutdown", "exit",
                  "interface GigabitEthernet0/0/2", "ip address 10.23.0.2 255.255.255.252", "no shutdown", "end")
    for n, wan, gw, lan, tun, peer, far, far_lan in (
            ("r1", "10.12.0.1", "10.12.0.2", "192.168.1.1", "172.16.0.1", "10.23.0.1", "10.23.0.0", "192.168.3.0"),
            ("r3", "10.23.0.1", "10.23.0.2", "192.168.3.1", "172.16.0.2", "10.12.0.1", "10.12.0.0", "192.168.1.0")):
        await lab.cli(n, "enable", "configure terminal",
                      "interface GigabitEthernet0/0/1", f"ip address {wan} 255.255.255.252", "no shutdown", "exit",
                      "interface TwoPointFiveGigE0/0/1", f"ip address {lan} 255.255.255.0", "no shutdown", "exit",
                      "interface Tunnel0", f"ip address {tun} 255.255.255.252", "tunnel source GigabitEthernet0/0/1",
                      f"tunnel destination {peer}", "exit",
                      f"ip route {far} 255.255.255.252 {gw}", f"ip route {far_lan} 255.255.255.0 Tunnel0", "end")

    async def check():
        assert await lab.ping("h1", "192.168.3.10") == 3
        assert "Success rate is 100" in await lab.cli("r1", "ping 172.16.0.2")
        assert "192.168.3.0" not in await lab.cli("r2", "show ip route", ok=False)  # only the tunnel knows the LANs

    await check()
    await lab.restart()
    await check()
    await lab.cli("r3", "enable", "configure terminal", "interface Tunnel0", "shutdown", "end")
    assert await lab.ping("h1", "192.168.3.10") == 0


# --- RouterOS /ip firewall filter is enforced on the IPv4 ACL path (N-17 item 10) ------------------------------

async def test_routeros_firewall_filter_enforced(client):
    lab = await _lab(client)
    await lab.node("m", CCR)
    await lab.host("h1", "192.168.10.10/24", gw="192.168.10.1")
    await lab.node("h2", kind="host", intent={"gateway": "192.168.20.1"},
                   interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "sfp", "ip": ["192.168.20.10/24"]}])
    await lab.link("h1", "eth0", "m", "ether1")
    await lab.link("h2", "eth0", "m", "sfp-sfpplus1")
    await lab.cli("m", "/ip address add address=192.168.10.1/24 interface=ether1",
                  "/ip address add address=192.168.20.1/24 interface=sfp-sfpplus1")
    assert await lab.ping("h1", "192.168.20.10") == 3
    out = await lab.cli("m", "/ip firewall filter add chain=forward action=drop protocol=icmp src-address=192.168.10.0/24",
                        "/ip firewall filter add chain=input action=drop protocol=icmp in-interface=sfp-sfpplus1",
                        "/ip firewall filter add chain=input action=accept connection-state=established,related", ok=False)
    assert "not simulated (never matches)" in out and "connection-state" in out, out
    assert re.search(r"^0 +forward +drop +icmp", await lab.cli("m", "/ip firewall filter print"), re.MULTILINE)

    async def enforced():
        assert await lab.ping("h1", "192.168.20.10") == 0          # forward chain drops it
        assert await lab.ping("h2", "192.168.10.10") == 0          # the reply direction is the same forward rule's
        assert await lab.ping("h1", "192.168.10.1") == 3           # input from ether1 is still accepted
        assert await lab.ping("h2", "192.168.20.1") == 0           # input chain drop on sfp-sfpplus1

    await enforced()
    await lab.restart()
    await enforced()
    await lab.cli("m", "/ip firewall filter remove [find chain=forward]")
    assert await lab.ping("h1", "192.168.20.10") == 3
    assert await lab.ping("h2", "192.168.20.1") == 0


# --- FortiOS / PAN-OS policies: stored, and the console says they are not enforced ------------------------------

async def test_fortios_panos_policies_say_not_enforced(client):
    lab = await _lab(client)
    await lab.node("f", "firewalls:fortinet-fortigate-120g-utm")
    await lab.node("pa", "firewalls:paloalto-pa560-ngfw")
    out = await lab.cli("f", "config firewall policy", "edit 1", "set action deny", "next", "end", ok=False)
    assert "not enforced" in out, out
    assert "set action deny" in await lab.cli("f", "show firewall policy")
    out = await lab.cli("pa", "configure", "set rulebase security rules r1 action deny", ok=False)
    assert "not enforced" in out, out


# --- N-18: the same address twice on one LAN is reported --------------------------------------------------------

async def test_n18_duplicate_ip_on_one_lan_is_reported(client):
    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("m", CCR)
    await lab.node("sw", "switches:arista-7050sx3-48yc8c-leaf")
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "sw", "Ethernet1")
    await lab.link("m", "sfp-sfpplus1", "sw", "Ethernet2")
    await lab.cli("m", "/ip address add address=10.23.0.2/30 interface=sfp-sfpplus1")
    out = await lab.cli("r1", "enable", "configure terminal", "interface GigabitEthernet0/0/1",
                        "ip address 10.23.0.2 255.255.255.252", "no shutdown", "end", ok=False)
    assert re.search(r"%IP-4-DUPADDR: Duplicate address 10\.23\.0\.2 on GigabitEthernet0/0/1, sourced by [0-9a-f]{4}\.", out), out

    async def warned():
        st = (await lab.c.get(f"/api/lab/{lab.pid}/status")).json()
        w = st.get("warnings") or st.get("data", {}).get("warnings")
        assert any(x["kind"] == "duplicate_ip" and x["ip"] == "10.23.0.2" for x in w), st

    await warned()
    await lab.restart()
    await warned()
    await lab.cli("m", "/ip address set [find address=10.23.0.2/30] address=10.23.0.1/30")
    st = (await lab.c.get(f"/api/lab/{lab.pid}/status")).json()
    assert not (st.get("warnings") or st.get("data", {}).get("warnings")), st


# --- N-29: interface MTU, ping size/DF and the OSPF MTU check --------------------------------------------------

async def test_n29_mtu_ping_size_df_and_ospf_mtu_mismatch(client):
    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("r2", C8235)
    await lab.host("h1", "192.168.1.10/24", gw="192.168.1.1")
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    await lab.link("h1", "eth0", "r1", "TwoPointFiveGigE0/0/1")
    for n, me, lo in (("r1", "10.12.0.1", "1.1.1.1"), ("r2", "10.12.0.2", "2.2.2.2")):
        await lab.cli(n, "enable", "configure terminal", "interface GigabitEthernet0/0/1", f"ip address {me} 255.255.255.252",
                      "no shutdown", "exit", "interface Loopback0", f"ip address {lo} 255.255.255.255", "exit",
                      "router ospf 1", "network 0.0.0.0 255.255.255.255 area 0", "end")
    await lab.cli("r1", "configure terminal", "interface TwoPointFiveGigE0/0/1", "ip address 192.168.1.1 255.255.255.0",
                  "no shutdown", "end")
    await _run(lab, 40)
    assert "FULL" in await lab.cli("r1", "show ip ospf neighbor")
    await lab.cli("r1", "configure terminal", "interface GigabitEthernet0/0/1", "mtu 1400", "end")

    async def check():
        await _run(lab, 40)
        assert "MTU 1400 bytes" in await lab.cli("r1", "show interfaces GigabitEthernet0/0/1")
        nb = await lab.cli("r1", "show ip ospf neighbor") + await lab.cli("r2", "show ip ospf neighbor")
        assert "FULL" not in nb and ("EXSTART" in nb or "EXCHANGE" in nb), nb
        big = await lab.cli("r1", "ping 10.12.0.2 size 1450 df-bit")
        assert "Sending 5, 1450-byte ICMP Echos" in big and "Packet sent with the DF bit set" in big and "Success rate is 0" in big, big
        assert "Success rate is 100" in await lab.cli("r1", "ping 10.12.0.2 size 1450")     # fragmented without DF
        assert "Success rate is 100" in await lab.cli("r1", "ping 10.12.0.2 size 1400 df-bit")
        h = await lab.cli("h1", "ping -c 2 -s 1472 -M do 10.12.0.2", ok=False)
        assert "1472(1500) bytes of data" in h and "Frag needed and DF set" in h and "100% packet loss" in h, h

    await check()
    await lab.restart()
    await check()
    await lab.cli("r2", "enable", "configure terminal", "interface GigabitEthernet0/0/1", "mtu 1400", "end")
    await _run(lab, 40)
    assert "FULL" in await lab.cli("r1", "show ip ospf neighbor")


# --- N-07: an address fixed mid-run on a broadcast OSPF segment exchanges routes, not only hellos ------------------

async def test_n07_ospf_address_change_mid_run_syncs_lsdb(client):
    lab = await _lab(client)
    await lab.node("j", MX204)
    await lab.node("m", CCR)
    await lab.node("sw", "switches:arista-7050sx3-48yc8c-leaf")
    await lab.link("j", "xe-0/1/0", "sw", "Ethernet1")
    await lab.link("m", "sfp-sfpplus1", "sw", "Ethernet2")
    await lab.cli("j", "configure", "set interfaces xe-0/1/0 unit 0 family inet address 10.23.0.1/30",
                  "set interfaces lo0 unit 0 family inet address 2.2.2.2/32", "set routing-options router-id 2.2.2.2",
                  "set protocols ospf area 0.0.0.0 interface xe-0/1/0.0", "set protocols ospf area 0.0.0.0 interface lo0.0",
                  "commit", "exit")
    await lab.cli("m", "/ip address add address=10.34.0.2/30 interface=sfp-sfpplus1", "/interface bridge add name=loopback",
                  "/ip address add address=4.4.4.4/32 interface=loopback",
                  "/routing ospf instance add name=default router-id=4.4.4.4",
                  "/routing ospf area add name=backbone area-id=0.0.0.0 instance=default",
                  "/routing ospf interface-template add area=backbone networks=10.34.0.0/30,10.23.0.0/30,4.4.4.4/32")
    await _run(lab, 40)
    await lab.cli("m", "/ip address set [find address=10.34.0.2/30] address=10.23.0.2/30")

    async def synced():
        await _run(lab, 60)
        assert "4.4.4.4/32" in await lab.cli("j", "show route protocol ospf")
        ros = await lab.cli("m", "/ip route print")
        assert "2.2.2.2/32" in ros, ros
        assert await lab.ping("j", "4.4.4.4") == 3

    await synced()
    await lab.restart()
    await synced()


async def test_junos_loopback_costs_nothing_in_ospf(client):
    """QA 20 Dec: IOS showed [110/2] for a directly connected MX's lo0; Junos advertises it with metric 0, IOS with 1."""
    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("r2", C8235)
    await lab.node("j", MX204)
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "j", "xe-0/1/0")
    await lab.link("r1", "GigabitEthernet0/0/2-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    await lab.cli("r1", "enable", "configure terminal",
                  "interface GigabitEthernet0/0/1", "ip address 10.0.1.1 255.255.255.252", "no shutdown", "exit",
                  "interface GigabitEthernet0/0/2", "ip address 10.0.2.1 255.255.255.252", "no shutdown", "exit",
                  "router ospf 1", "network 0.0.0.0 255.255.255.255 area 0", "end")
    await lab.cli("r2", "enable", "configure terminal",
                  "interface GigabitEthernet0/0/1", "ip address 10.0.2.2 255.255.255.252", "no shutdown", "exit",
                  "interface Loopback0", "ip address 2.2.2.2 255.255.255.255", "exit",
                  "router ospf 1", "network 0.0.0.0 255.255.255.255 area 0", "end")
    await lab.cli("j", "configure", "set interfaces xe-0/1/0 unit 0 family inet address 10.0.1.2/30",
                  "set interfaces lo0 unit 0 family inet address 3.3.3.3/32",
                  "set protocols ospf area 0 interface xe-0/1/0.0", "set protocols ospf area 0 interface lo0.0 passive", "commit")
    await _run(lab, 40)
    routes = await lab.cli("r1", "show ip route ospf", ok=False)
    assert re.search(r"3\.3\.3\.3(/32)? \[110/1\]", routes) and re.search(r"2\.2\.2\.2(/32)? \[110/2\]", routes), routes


async def test_loopbacks_of_xr_vrp_eos_and_nxos_are_reachable_over_ospf(client):
    """QA 20 Dec: XR, VRP and NX-OS took the loopback into the configuration but never into the lab: OSPF did not
    advertise it, BGP picked another router id and a ping to it died."""
    lab = await _lab(client)
    x, v1, v2 = "TenGigE0/0/0/0", "GigabitEthernet1/0/49", "GigabitEthernet1/0/50"
    for name, kind in (("xr", "routers:cisco-asr9006-core"), ("vrp", "switches:huawei-s5735-l48t4s-a-v2"),
                       ("eos", "switches:arista-7050sx3-48yc8c-leaf"), ("nx", "switches:cisco-n9k-c93180yc-fx3-leaf")):
        await lab.node(name, kind)
    await lab.link("xr", x, "vrp", v1)
    await lab.link("vrp", v2, "eos", "Ethernet1")
    await lab.link("eos", "Ethernet2", "nx", "Ethernet1/1")
    await lab.cli("xr", "configure", f"interface {x}", "ipv4 address 10.0.1.1 255.255.255.252", "no shutdown", "exit",
                  "interface Loopback0", "ipv4 address 1.1.1.1 255.255.255.255", "exit",
                  "router ospf 1", "area 0", f"interface {x}", "exit", "interface Loopback0", "commit", "end")
    await lab.cli("vrp", "system-view", f"interface {v1}", "undo portswitch", "ip address 10.0.1.2 30", "quit",
                  f"interface {v2}", "undo portswitch", "ip address 10.0.2.1 30", "quit",
                  "interface LoopBack0", "ip address 2.2.2.2 32", "quit",
                  "ospf 1", "area 0", "network 10.0.0.0 0.0.255.255", "network 2.2.2.2 0.0.0.0", "return")
    await lab.cli("eos", "enable", "configure", "ip routing", "interface Ethernet1", "no switchport", "ip address 10.0.2.2/30",
                  "interface Ethernet2", "no switchport", "ip address 10.0.3.1/30", "interface Loopback0", "ip address 3.3.3.3/32",
                  "router ospf 1", "network 0.0.0.0/0 area 0", "end")
    await lab.cli("nx", "configure terminal", "feature ospf", "router ospf 1", "exit", "interface Ethernet1/1", "no switchport", "ip address 10.0.3.2/30",
                  "ip router ospf 1 area 0", "no shutdown", "interface loopback0", "ip address 4.4.4.4/32",
                  "ip router ospf 1 area 0", "end")

    async def check():
        await _run(lab, 40)
        for far in ("1.1.1.1", "2.2.2.2", "3.3.3.3"):
            assert " 0.00% packet loss" in await lab.cli("nx", f"ping {far}"), far
        routes = await lab.cli("xr", "show route ospf", ok=False)
        assert re.search(r"2\.2\.2\.2/32 \[110/1\]", routes) and re.search(r"4\.4\.4\.4/32 \[110/4\]", routes), routes
        assert "1.1.1.1" in await lab.cli("vrp", "display ospf peer brief", ok=False)  # router id from the loopback

    await check()
    await lab.restart()
    await check()


async def test_nokia_loopbacks_exist_in_the_lab(client):
    """QA 20 Dec: ``lo0`` (SR Linux) and ``system`` (SR OS) were configuration text only: a ping to them was unreachable."""
    lab = await _lab(client)
    for n in ("a", "b"):
        await lab.node(n, "switches:nokia-7220-ixr-d3l-leaf")
    for n in ("r", "q"):
        await lab.node(n, "routers:nokia-7750-sr-1se-edge")
    await lab.link("a", "ethernet-1/1", "b", "ethernet-1/1")
    await lab.link("r", "1/1/c1/1", "q", "1/1/c1/1")
    for n, me, lo, peer, far in (("a", "10.0.0.1", "1.1.1.1", "10.0.0.2", "2.2.2.2"), ("b", "10.0.0.2", "2.2.2.2", "10.0.0.1", "1.1.1.1")):
        await lab.cli(n, "enter candidate", "set / interface ethernet-1/1 admin-state enable",
                      f"set / interface ethernet-1/1 subinterface 0 ipv4 address {me}/30",
                      f"set / interface lo0 subinterface 0 ipv4 address {lo}/32",
                      f"set / network-instance default next-hop-groups group g nexthop 1 ip-address {peer}",
                      f"set / network-instance default static-routes route {far}/32 next-hop-group g", "commit now")
    for n, me, lo, peer, far in (("r", "10.1.0.1", "3.3.3.3", "10.1.0.2", "4.4.4.4"), ("q", "10.1.0.2", "4.4.4.4", "10.1.0.1", "3.3.3.3")):
        await lab.cli(n, "edit-config private", "/configure port 1/1/c1/1 admin-state enable",
                      f"/configure router Base interface toP port 1/1/c1/1 ipv4 primary address {me} prefix-length 30",
                      f"/configure router Base interface system ipv4 primary address {lo} prefix-length 32",
                      f"/configure router Base static-routes route {far}/32 route-type unicast next-hop {peer} admin-state enable",
                      "commit", "quit-config")

    async def check():
        assert "(5/5)" in await lab.cli("a", "ping 2.2.2.2")
        assert "(5/5)" in await lab.cli("r", "ping 4.4.4.4")

    await check()
    brief = await lab.cli("a", "show interface brief | grep ethernet-1/1 ")
    assert "ethernet-1/1 " in brief and "ethernet-1/2 " not in brief, brief
    await lab.restart()
    await check()


@pytest.mark.parametrize(("nos", "lines", "port"), [
    ("routeros", ["/ip address add address=9.9.9.9/32 interface=lo"], "lo"),
    ("vyos", ["configure", "set interfaces loopback lo address 9.9.9.9/32", "commit"], "lo"),
    ("vyos", ["configure", "set interfaces dummy dum0 address 9.9.9.9/32", "commit"], "dum0"),
    ("panos", ["configure", "set network interface loopback units loopback.1 ip 9.9.9.9/32", "commit"], "loopback.1"),
])
def test_loopback_of_the_other_consoles_owns_its_address(nos, lines, port):
    net = Network(seed=1)
    dev = net.add_device(Router("R1", nos=nos))
    net.add_iface(dev, "eth0", [])
    net.start()
    s = CliSession(net, dev)
    for line in lines:
        assert "does not match" not in s.execute(line)
    assert [str(ip) for ip in dev.interfaces[port].ips] == ["9.9.9.9/32"] and dev.interfaces[port].is_up
