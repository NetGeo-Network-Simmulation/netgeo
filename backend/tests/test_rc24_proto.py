"""RC24 worker C (QA rc23 protocols): every check drives the UI console path (``POST /api/lab/{pid}/cli``) and, where the
finding is about lab state, rebuilds the lab the way Stop/Play does. Commands either take effect or are refused."""
from __future__ import annotations

import re

from tests.test_rc24_l2l3 import C8235, C9300, _fresh_labs, _lab  # noqa: F401  (autouse fixture)

MX204 = "routers:juniper-mx204-edge"
CCR = "routers:mikrotik-ccr2004-1g-12s-2xs"


async def _run(lab, rounds=6):
    """Advance the sim: each lab ping steps simulated time."""
    for _ in range(rounds):
        await lab.cli(next(iter(lab.nodes)), "ping 127.0.0.1", ok=False)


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
            assert re.search(r"^B +10\.255\.2\.1/32 \[200/\d+\] via 10\.0\.1\.1", c1, re.M), c1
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
                  "set protocols bgp group EBGP neighbor 10.0.9.1", "commit", "exit")
    await _run(lab, 10)
    adv = await lab.cli("j", "show route advertising-protocol bgp 10.0.9.1")
    assert "10.255.1.1/32" not in adv, "no export policy applied yet: Junos advertises nothing of its own"
    await lab.cli("j", "configure", "set protocols bgp group EBGP export EXP", "commit", "exit")

    async def check():
        await _run(lab, 10)
        adv = await lab.cli("j", "show route advertising-protocol bgp 10.0.9.1")
        assert re.search(r"^\* 10\.255\.1\.1/32 +Self", adv, re.M) and "192.0.2.0/24" in adv, adv
        assert "10.0.9.0/30" not in adv, adv  # the direct /30 is not accepted by any term
        r1 = await lab.cli("r1", "show ip route bgp")
        assert "10.255.1.1/32" in r1 and re.search(r"^B +192\.0\.2\.0/24 \[20/", r1, re.M), r1

    await check()
    await lab.restart()
    await check()
