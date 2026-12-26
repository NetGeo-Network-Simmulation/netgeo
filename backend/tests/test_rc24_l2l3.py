"""RC24 (QA RC23): L2/L3 console state must survive a lab rebuild, and accepted commands must take effect.

Every test drives the same path as the UI console (``POST /api/lab/{pid}/cli`` -> CliSession -> cliwriteback),
then rebuilds the lab from the stored topology the way Stop/Play and an app restart do.
"""
from __future__ import annotations

import pytest

from app.services.netlab import get_lab_manager

C9300 = "switches:cisco-c9300-48p-access"
EOS7050 = "switches:arista-7050sx3-48yc8c-leaf"
C8235 = "routers:cisco-c8235-e-g2-access"


@pytest.fixture(autouse=True)
def _fresh_labs():
    get_lab_manager()._labs.clear()
    yield
    get_lab_manager()._labs.clear()


class Lab:
    def __init__(self, client, pid):
        self.c, self.pid, self.nodes = client, pid, {}

    async def node(self, name, device_type_id=None, **kw):
        body = {"project_id": self.pid, "name": name, **kw}
        if device_type_id:
            body["device_type_id"] = device_type_id
        resp = await self.c.post("/api/nodes", json=body)
        assert resp.status_code == 201, resp.text
        self.nodes[name] = resp.json()
        return self.nodes[name]

    async def host(self, name, cidr, gw=None):
        return await self.node(name, kind="host", intent={"gateway": gw} if gw else {},
                               interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "eth", "ip": [cidr]}])

    def iface(self, node, name):
        return next(i["id"] for i in self.nodes[node]["interfaces"] if i["name"] == name)

    async def link(self, a, ai, b, bi):
        resp = await self.c.post("/api/links", json={"project_id": self.pid, "a_iface": self.iface(a, ai),
                                                     "b_iface": self.iface(b, bi), "type": "copper"})
        assert resp.status_code == 201, resp.text
        return resp.json()

    async def cli(self, node, *lines, ok=True):
        out = ""
        for line in lines:
            resp = await self.c.post(f"/api/lab/{self.pid}/cli", json={"node": self.nodes.get(node, {}).get("id", node), "command": line})
            assert resp.status_code == 200, resp.text
            o = resp.json()["output"]
            if ok:
                assert not o.lstrip().startswith(("%", "^", "!", "bad command", "syntax error")), (node, line, o)
            out += o
        return out

    async def ping(self, src, dst, count=3):
        resp = await self.c.post(f"/api/lab/{self.pid}/ping", json={"src": src, "dst": dst, "count": count})
        assert resp.status_code == 200, resp.text
        return resp.json()["received"]

    async def restart(self):
        """Stop/Play or an app restart: the lab is thrown away and rebuilt from the stored topology."""
        resp = await self.c.post(f"/api/lab/{self.pid}/rebuild")
        assert resp.status_code < 300, resp.text
        get_lab_manager()._labs.clear()


async def _lab(client, name="rc24"):
    pid = (await client.post("/api/projects", json={"name": name})).json()["id"]
    return Lab(client, pid)


# --- N-30: VLAN access / trunk / SVI state after Stop/Play and restart -------------------------------------------

async def _vlan_state(lab):
    brief = await lab.cli("sw", "show vlan brief")
    v10 = next((ln for ln in brief.splitlines() if ln.startswith("10 ")), "")
    svi = next((ln for ln in (await lab.cli("sw", "show ip interface brief")).splitlines() if ln.startswith("Vlan10")), "")
    return v10, svi.split()[-2:], await lab.ping("h1", "10.10.10.1"), await lab.ping("h1", "10.10.10.12")


async def test_n30_c9300_access_vlan_and_svi_survive_rebuild(client):
    lab = await _lab(client)
    await lab.node("sw", C9300)
    await lab.host("h1", "10.10.10.11/24", "10.10.10.1")
    await lab.host("h2", "10.10.10.12/24", "10.10.10.1")
    await lab.link("h1", "eth0", "sw", "GigabitEthernet1/0/1")
    await lab.link("h2", "eth0", "sw", "GigabitEthernet1/0/2")
    await lab.cli("sw", "enable", "configure terminal", "ip routing", "vlan 10", "exit",
                  "interface GigabitEthernet1/0/1", "switchport mode access", "switchport access vlan 10", "exit",
                  "interface GigabitEthernet1/0/2", "switchport mode access", "switchport access vlan 10", "exit",
                  "interface GigabitEthernet1/0/3", "shutdown", "exit",
                  "interface Vlan10", "ip address 10.10.10.1 255.255.255.0", "no shutdown", "end")
    before = await _vlan_state(lab)
    assert "Gi1/0/1" in before[0] and "Gi1/0/2" in before[0], before
    assert before[1:] == (["up", "up"], 3, 3), before
    for _ in range(2):  # Stop/Play, then a second restart from the store
        await lab.restart()
        assert await _vlan_state(lab) == before
        assert "administratively down" in await lab.cli("sw", "show ip interface brief | include 1/0/3")


async def test_n30_eos_trunk_to_c9300_survives_rebuild(client):
    lab = await _lab(client)
    await lab.node("sw", C9300)
    await lab.node("eos", kind="switch", nos="eos",  # copper ports: the C9300-48P has no SFP28 uplink to cable
                   interfaces=[{"id": "", "node_id": "", "name": f"Ethernet{n}", "type": "eth"} for n in (1, 2)])
    await lab.host("h1", "10.10.10.11/24", "10.10.10.1")
    await lab.host("h2", "10.10.10.12/24", "10.10.10.1")
    await lab.link("h1", "eth0", "sw", "GigabitEthernet1/0/1")
    await lab.link("sw", "GigabitEthernet1/0/2", "eos", "Ethernet1")
    await lab.link("h2", "eth0", "eos", "Ethernet2")
    await lab.cli("sw", "enable", "configure terminal", "vlan 10", "exit",
                  "interface GigabitEthernet1/0/1", "switchport mode access", "switchport access vlan 10", "exit",
                  "interface GigabitEthernet1/0/2", "switchport mode trunk", "switchport trunk allowed vlan 10", "exit",
                  "interface Vlan10", "ip address 10.10.10.1 255.255.255.0", "no shutdown", "end")
    await lab.cli("eos", "enable", "configure terminal", "vlan 10", "exit",
                  "interface Ethernet1", "switchport mode trunk", "switchport trunk allowed vlan 10", "exit",
                  "interface Ethernet2", "switchport access vlan 10", "end")
    before = await _vlan_state(lab)
    eos_before = await lab.cli("eos", "show vlan")
    assert "Et2" in next(ln for ln in eos_before.splitlines() if ln.startswith("10 ")), eos_before
    assert before[1:] == (["up", "up"], 3, 3), before
    await lab.restart()
    assert await _vlan_state(lab) == before
    assert await lab.cli("eos", "show vlan") == eos_before


# --- N-35: OSPF on a C9300 L3 switch exchanges routes for SVI and routed-port networks ----------------------------

async def _l3sw_ospf_lab(client):
    lab = await _lab(client)
    await lab.node("sw", C9300)
    await lab.node("r1", C8235)
    await lab.host("h50", "172.20.50.10/24", "172.20.50.1")
    await lab.link("h50", "eth0", "sw", "GigabitEthernet1/0/5")
    await lab.link("sw", "GigabitEthernet1/0/1", "r1", "TwoPointFiveGigE0/0/1")
    await lab.cli("sw", "enable", "configure terminal", "ip routing", "vlan 50", "exit",
                  "interface GigabitEthernet1/0/5", "switchport mode access", "switchport access vlan 50", "exit",
                  "interface Vlan50", "ip address 172.20.50.1 255.255.255.0", "no shutdown", "exit",
                  "interface GigabitEthernet1/0/1", "no switchport", "ip address 10.20.0.1 255.255.255.252", "no shutdown", "exit",
                  "router ospf 10", "network 10.20.0.0 0.0.0.3 area 0", "network 172.20.50.0 0.0.0.255 area 0", "end")
    await lab.cli("r1", "enable", "configure terminal",
                  "interface TwoPointFiveGigE0/0/1", "ip address 10.20.0.2 255.255.255.252", "no shutdown", "exit",
                  "interface Loopback0", "ip address 9.9.9.9 255.255.255.255", "exit",
                  "router ospf 1", "network 10.20.0.0 0.0.0.3 area 0", "network 9.9.9.9 0.0.0.0 area 0", "end")
    return lab


async def _ospf_converged(lab):
    await lab.cli("sw", "ping 10.20.0.2", ok=False)  # advance the sim past dead/hello + SPF
    for _ in range(8):
        await lab.ping("h50", "10.20.0.2", count=5)
    sw_routes = await lab.cli("sw", "show ip route")
    r1_routes = await lab.cli("r1", "show ip route")
    assert "FULL" in await lab.cli("sw", "show ip ospf neighbor")
    assert any(ln.lstrip().startswith("O") and "9.9.9.9" in ln for ln in sw_routes.splitlines()), sw_routes
    assert any(ln.lstrip().startswith("O") and "172.20.50.0" in ln for ln in r1_routes.splitlines()), r1_routes
    assert await lab.ping("h50", "9.9.9.9") == 3


async def test_n35_c9300_ospf_advertises_svi_and_installs_routes(client):
    lab = await _l3sw_ospf_lab(client)
    await _ospf_converged(lab)
    brief = await lab.cli("sw", "show ip ospf interface brief")
    rows = [ln.split() for ln in brief.splitlines()[1:] if ln.strip()]
    assert rows and all(r[1] == "10" for r in rows), brief
    assert {r[0] for r in rows} >= {"Vl50", "Gi1/0/1"} or {r[0] for r in rows} >= {"Vlan50", "GigabitEthernet1/0/1"}, brief
    await lab.restart()
    await _ospf_converged(lab)


# --- N-02: Arista EOS 7050 as an L3 leaf: routed ports, SVI, OSPF, BGP -------------------------------------------

async def test_n02_eos_routed_ports_svi_ospf_bgp(client):
    lab = await _lab(client)
    await lab.node("leaf1", EOS7050)
    await lab.node("leaf2", EOS7050)
    await lab.node("h1", kind="host", intent={"gateway": "10.10.10.1"},
                   interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "sfp28", "ip": ["10.10.10.11/24"]}])
    await lab.link("leaf1", "Ethernet1", "leaf2", "Ethernet1")
    await lab.link("leaf1", "Ethernet2", "leaf2", "Ethernet2")
    await lab.link("h1", "eth0", "leaf1", "Ethernet3")
    await lab.cli("leaf1", "enable", "configure", "no ip routing", "end")  # config-gen ships `ip routing`; prove the gate
    assert "IP routing not enabled" in await lab.cli("leaf1", "show ip route", ok=False)
    for n, me, lo in (("leaf1", "10.23.0.1/30", "1.1.1.1/32"), ("leaf2", "10.23.0.2/30", "2.2.2.2/32")):
        await lab.cli(n, "enable", "configure", "ip routing",
                      "interface Ethernet1", "no switchport", f"ip address {me}", "exit",
                      "interface Ethernet2", "no switchport", "exit",
                      "interface Loopback0", f"ip address {lo}", "exit",
                      "router ospf 1", f"router-id {lo[:-3]}", "network 10.23.0.0/30 area 0.0.0.0",
                      f"network {lo} area 0.0.0.0", "network 10.10.10.0/24 area 0.0.0.0", "exit",
                      "router bgp 6500" + n[-1], f"router-id {lo[:-3]}",
                      f"neighbor {'10.23.0.2' if n == 'leaf1' else '10.23.0.1'} remote-as 6500{'2' if n == 'leaf1' else '1'}",
                      "end")
    await lab.cli("leaf1", "configure", "vlan 10", "exit", "interface Ethernet3", "switchport access vlan 10", "exit",
                  "interface Vlan10", "ip address 10.10.10.1/24", "exit",
                  "router bgp 65001", "network 10.10.10.0/24", "end")

    async def check():
        for _ in range(8):
            await lab.ping("h1", "10.23.0.2", count=5)
        assert "FULL" in await lab.cli("leaf1", "show ip ospf neighbor")
        r2 = await lab.cli("leaf2", "show ip route")
        assert any(ln.split()[:1] == ["O"] and "1.1.1.1/32" in ln for ln in r2.splitlines()), r2
        assert any(ln.split()[:1] == ["O"] and "10.10.10.0/24" in ln for ln in r2.splitlines()), r2
        bgp = await lab.cli("leaf2", "show ip bgp summary")
        assert "Estab" in bgp and bgp.split()[-2:] == ["1", "1"], bgp
        assert await lab.ping("h1", "2.2.2.2") == 3
        vlan = await lab.cli("leaf1", "show vlan")
        ports = {p.strip(",") for ln in vlan.splitlines()[2:] for p in ln.split()[3:]}
        assert not {"Et1", "Et2", "Lo0", "Vl10"} & ports, vlan  # routed ports do not bridge
        assert "Et3" in next(ln for ln in vlan.splitlines() if ln.startswith("10 ")), vlan

    await check()
    await lab.restart()
    await check()


# --- N-20: IOS-XE / EOS ACLs are enforced on routed ports and SVIs, counted, replaced, and survive a rebuild -------

async def _acl_lab(client, router_type=C8235, r_if="TwoPointFiveGigE0/0/1"):
    lab = await _lab(client)
    await lab.node("sw", C9300)
    await lab.node("r1", router_type)
    await lab.host("h10", "10.10.10.11/24", "10.10.10.1")
    await lab.host("h20", "10.20.20.11/24", "10.20.20.1")
    await lab.link("h10", "eth0", "sw", "GigabitEthernet1/0/1")
    await lab.link("h20", "eth0", "sw", "GigabitEthernet1/0/2")
    await lab.link("sw", "GigabitEthernet1/0/3", "r1", r_if)
    await lab.cli("sw", "enable", "configure terminal", "ip routing", "vlan 10", "exit", "vlan 20", "exit",
                  "interface GigabitEthernet1/0/1", "switchport access vlan 10", "exit",
                  "interface GigabitEthernet1/0/2", "switchport access vlan 20", "exit",
                  "interface Vlan10", "ip address 10.10.10.1 255.255.255.0", "exit",
                  "interface Vlan20", "ip address 10.20.20.1 255.255.255.0", "exit",
                  "interface GigabitEthernet1/0/3", "no switchport", "ip address 10.0.0.1 255.255.255.252", "exit",
                  "ip route 1.1.1.1 255.255.255.255 10.0.0.2", "end")
    await lab.cli("r1", "enable", "configure terminal", f"interface {r_if}", "ip address 10.0.0.2 255.255.255.252",
                  "no shutdown", "exit", "interface Loopback0", "ip address 1.1.1.1 255.255.255.255", "exit",
                  "ip route 10.0.0.0 255.0.0.0 10.0.0.1", "end")
    return lab


async def test_n20_ios_acl_on_svi_and_routed_port(client):
    lab = await _acl_lab(client)
    assert await lab.ping("h10", "10.20.20.11") == 3 and await lab.ping("h10", "1.1.1.1") == 3
    # SVI inbound: only HTTP permitted, implicit deny drops ICMP
    await lab.cli("sw", "configure terminal", "ip access-list extended A1", "permit tcp any any eq 80", "exit",
                  "ip access-list extended NO20", "deny ip any 10.20.20.0 0.0.0.255", "permit ip any any", "exit",
                  "interface Vlan10", "ip access-group A1 in", "end")
    assert await lab.ping("h10", "10.20.20.11") == 0
    await lab.cli("sw", "configure terminal", "interface Vlan10", "ip access-group NO20 in", "end")
    rc = await lab.cli("sw", "show running-config interface Vlan10")
    assert "ip access-group NO20 in" in rc and "A1" not in rc, rc  # the second access-group replaces the first
    assert await lab.ping("h10", "10.20.20.11") == 0 and await lab.ping("h10", "1.1.1.1") == 3
    acls = await lab.cli("sw", "show access-lists NO20")
    assert "(3 matches)" in acls and "deny ip any 10.20.20.0 0.0.0.255" in acls, acls
    ipif = await lab.cli("sw", "show ip interface Vlan10")
    assert "Inbound  access list is NO20" in ipif and "Outgoing access list is not set" in ipif, ipif
    # routed port, inbound, on the router: numbered extended ACL (an outbound list skips router-originated replies)
    await lab.cli("r1", "configure terminal", "access-list 101 deny icmp host 10.10.10.11 any",
                  "access-list 101 permit ip any any", "interface TwoPointFiveGigE0/0/1", "ip access-group 101 in", "end")
    assert await lab.ping("h10", "1.1.1.1") == 0 and await lab.ping("h20", "1.1.1.1") == 3
    assert "(3 matches)" in await lab.cli("r1", "show ip access-lists 101")
    note = await lab.cli("r1", "configure terminal", "ip access-list extended X", "permit tcp any any range 1 9", "end", ok=False)
    assert "not simulated" in note, note
    await lab.restart()  # Stop/Play: enforced from the stored running-config
    assert await lab.ping("h10", "10.20.20.11") == 0 and await lab.ping("h10", "1.1.1.1") == 0
    assert await lab.ping("h20", "1.1.1.1") == 3
    await lab.cli("sw", "enable", "configure terminal", "interface Vlan10", "no ip access-group NO20 in", "end")
    assert await lab.ping("h10", "10.20.20.11") == 3


async def test_n20_eos_and_junos_filters_are_enforced(client):
    lab = await _lab(client)
    await lab.node("leaf", EOS7050)
    await lab.node("mx", "routers:juniper-mx204-edge")
    await lab.node("h1", kind="host", intent={"gateway": "10.1.0.1"},
                   interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "sfp28", "ip": ["10.1.0.10/24"]}])
    await lab.link("h1", "eth0", "leaf", "Ethernet3")
    await lab.link("leaf", "Ethernet1", "mx", "xe-0/1/0")
    await lab.cli("leaf", "enable", "configure", "interface Ethernet3", "no switchport", "ip address 10.1.0.1/24", "exit",
                  "interface Ethernet1", "no switchport", "ip address 10.23.0.1/30", "exit",
                  "ip route 9.9.9.9/32 10.23.0.2", "end")
    await lab.cli("mx", "configure", "set interfaces xe-0/1/0 unit 0 family inet address 10.23.0.2/30",
                  "set interfaces lo0 unit 0 family inet address 9.9.9.9/32",
                  "set routing-options static route 10.1.0.0/24 next-hop 10.23.0.1", "commit and-quit")
    assert await lab.ping("h1", "9.9.9.9") == 3
    await lab.cli("mx", "configure", "set firewall family inet filter F term t1 from protocol icmp",
                  "set firewall family inet filter F term t1 then discard", "set firewall family inet filter F term t2 then accept",
                  "set interfaces xe-0/1/0 unit 0 family inet filter input F", "commit and-quit")
    assert await lab.ping("h1", "9.9.9.9") == 0
    await lab.restart()
    assert await lab.ping("h1", "9.9.9.9") == 0  # the committed filter is rebuilt from the stored config
    await lab.cli("mx", "configure", "delete interfaces xe-0/1/0 unit 0 family inet filter", "commit and-quit")
    assert await lab.ping("h1", "9.9.9.9") == 3
    await lab.cli("leaf", "enable", "configure", "ip access-list NOICMP", "10 deny icmp any any", "20 permit ip any any", "exit",
                  "interface Ethernet3", "ip access-group NOICMP in", "end")
    assert await lab.ping("h1", "9.9.9.9") == 0
    await lab.restart()
    assert await lab.ping("h1", "9.9.9.9") == 0


async def test_n20_nxos_filter_is_enforced(client):
    lab = await _lab(client)
    await lab.node("nx", "switches:cisco-n9k-c93180yc-fx3-leaf")
    await lab.node("h1", kind="host", intent={"gateway": "10.1.0.1"},
                   interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "sfp28", "ip": ["10.1.0.10/24"]}])
    await lab.node("h2", kind="host", intent={"gateway": "10.2.0.1"},
                   interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "sfp28", "ip": ["10.2.0.10/24"]}])
    await lab.link("h1", "eth0", "nx", "Ethernet1/1")
    await lab.link("h2", "eth0", "nx", "Ethernet1/2")
    await lab.cli("nx", "configure terminal", "feature interface-vlan",
                  "interface Ethernet1/1", "no switchport", "ip address 10.1.0.1/24", "no shutdown", "exit",
                  "interface Ethernet1/2", "no switchport", "ip address 10.2.0.1/24", "no shutdown", "end")
    assert await lab.ping("h1", "10.2.0.10") == 3
    await lab.cli("nx", "configure terminal", "ip access-list NOICMP", "10 deny icmp any any", "20 permit ip any any",
                  "exit", "interface Ethernet1/1", "ip access-group NOICMP in", "end")
    assert await lab.ping("h1", "10.2.0.10") == 0
    assert "10 deny icmp any any" in await lab.cli("nx", "show running-config", ok=False)
    await lab.restart()
    assert await lab.ping("h1", "10.2.0.10") == 0  # rebuilt from the stored running-config
    await lab.cli("nx", "configure terminal", "interface Ethernet1/1", "no ip access-group NOICMP in", "end")
    assert await lab.ping("h1", "10.2.0.10") == 3


async def test_n20_vrp_traffic_filter_is_enforced(client):
    lab = await _lab(client)
    await lab.node("hw", kind="router", nos="vrp", interfaces=[
        {"id": "", "node_id": "", "name": f"GigabitEthernet0/0/{n}", "type": "eth"} for n in (1, 2)])
    for n in (1, 2):
        await lab.node(f"h{n}", kind="host", intent={"gateway": f"10.{n}.0.1"},
                       interfaces=[{"id": "", "node_id": "", "name": "eth0", "type": "eth", "ip": [f"10.{n}.0.10/24"]}])
        await lab.link(f"h{n}", "eth0", "hw", f"GigabitEthernet0/0/{n}")
    await lab.cli("hw", "system-view", "interface GigabitEthernet0/0/1", "ip address 10.1.0.1 255.255.255.0", "quit",
                  "interface GigabitEthernet0/0/2", "ip address 10.2.0.1 255.255.255.0", "return")
    assert await lab.ping("h1", "10.2.0.10") == 3
    await lab.cli("hw", "system-view", "acl number 3000", "rule 5 deny icmp source 10.1.0.10 0 destination any",
                  "rule 10 permit ip", "quit", "interface GigabitEthernet0/0/1", "traffic-filter inbound acl 3000", "return")
    assert await lab.ping("h1", "10.2.0.10") == 0
    await lab.restart()
    assert await lab.ping("h1", "10.2.0.10") == 0  # rebuilt from the stored configuration
    await lab.cli("hw", "system-view", "interface GigabitEthernet0/0/1", "undo traffic-filter inbound", "return")
    assert await lab.ping("h1", "10.2.0.10") == 3


# --- N-01 / N-32 / F-18: one IOS name per port, no `-sfp` twin in tables or exported config --------------------------

async def test_n01_sfp_port_runs_under_its_ios_name(client):
    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("r2", C8235)
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    brief = await lab.cli("r1", "enable", "show ip interface brief")
    names = [ln.split()[0] for ln in brief.splitlines()[1:] if ln.strip()]
    assert len(names) == len(set(names)) and not any(n.endswith("-sfp") for n in names), brief
    assert "GigabitEthernet0/0/1" in names, brief
    for r, ip in (("r1", "10.12.0.1"), ("r2", "10.12.0.2")):
        await lab.cli(r, "enable", "configure terminal", "interface GigabitEthernet0/0/1",
                      f"ip address {ip} 255.255.255.252", "no shutdown", "ip nat outside", "end")
    up = next(ln for ln in (await lab.cli("r1", "show ip interface brief")).splitlines() if ln.startswith("GigabitEthernet0/0/1 "))
    assert up.split()[1] == "10.12.0.1" and up.split()[-2:] == ["up", "up"], up
    assert "!!!!!" in await lab.cli("r1", "ping 10.12.0.2", ok=False)
    await lab.restart()
    assert "!!!!!" in await lab.cli("r1", "enable", "ping 10.12.0.2", ok=False)
    rc = await lab.cli("r1", "show running-config", ok=False)
    exported = (await client.get(f"/api/nodes/{lab.nodes['r1']['id']}/config/download")).text
    for text in (rc, exported):
        assert "-sfp" not in text, text
        heads = [ln for ln in text.splitlines() if ln.startswith("interface ")]
        assert len(heads) == len(set(heads)) and "interface GigabitEthernet0/0/1" in heads, heads


# --- N-22: `interface range` applies every line to every member -------------------------------------------------

async def test_n22_interface_range_applies_to_all_members(client):
    lab = await _lab(client)
    await lab.node("sw", C9300)
    await lab.node("sw2", C9300)
    await lab.link("sw", "GigabitEthernet1/0/9", "sw2", "GigabitEthernet1/0/9")
    await lab.link("sw", "GigabitEthernet1/0/11", "sw2", "GigabitEthernet1/0/11")
    await lab.cli("sw", "enable", "configure terminal", "interface range GigabitEthernet1/0/5 - 8",
                  "description RANGE-TEST", "switchport access vlan 77", "end")
    for p in (5, 6, 7, 8):
        rc = await lab.cli("sw", f"show running-config interface GigabitEthernet1/0/{p}", ok=False)
        assert "description RANGE-TEST" in rc and "switchport access vlan 77" in rc, rc
    assert "Gi1/0/8" in (await lab.cli("sw", "show vlan brief")).split("77   VLAN0077")[1]
    for sw in ("sw", "sw2"):
        out = await lab.cli(sw, "enable", "configure terminal", "interface range Gi1/0/9 , Gi1/0/11", ok=False)
        assert "(config-if-range)#" in (await client.post(f"/api/lab/{lab.pid}/cli", json={"node": sw, "command": ""})).json()["prompt"], out
        await lab.cli(sw, "channel-group 1 mode active", "end")
    await lab.restart()
    summary = await lab.cli("sw", "enable", "show etherchannel summary", ok=False)
    assert "Po1(SU)" in summary and "1/0/9(P)" in summary and "1/0/11(P)" in summary, summary


# --- N-08 / N-07: shutdown on one end drops the carrier on the peer; OSPF reconverges ----------------------------

async def test_n08_peer_shutdown_drops_carrier_and_ospf_reconverges(client):
    lab = await _lab(client)
    for n in ("r1", "r2"):
        await lab.node(n, C8235)
    await lab.link("r1", "TwoPointFiveGigE0/0/1", "r2", "TwoPointFiveGigE0/0/1")
    for n, ip, lo in (("r1", "10.0.0.1", "1.1.1.1"), ("r2", "10.0.0.2", "2.2.2.2")):
        await lab.cli(n, "enable", "configure terminal", "interface TwoPointFiveGigE0/0/1",
                      f"ip address {ip} 255.255.255.252", "no shutdown", "exit", "interface Loopback0",
                      f"ip address {lo} 255.255.255.255", "exit", "router ospf 1", "network 0.0.0.0 255.255.255.255 area 0", "end")
    await lab.cli("r2", "ping 10.0.0.1 repeat 50", ok=False)
    assert "O        1.1.1.1" in await lab.cli("r2", "show ip route")
    await lab.cli("r1", "configure terminal", "interface TwoPointFiveGigE0/0/1", "shutdown", "end")
    row = next(ln for ln in (await lab.cli("r2", "show ip interface brief")).splitlines() if ln.startswith("TwoPointFiveGigE0/0/1"))
    assert row.split()[-2:] == ["down", "down"], row
    await lab.cli("r2", "ping 2.2.2.2 repeat 60", ok=False)  # advance past the dead interval
    assert "1.1.1.1" not in await lab.cli("r2", "show ip route")
    await lab.cli("r1", "configure terminal", "interface TwoPointFiveGigE0/0/1", "no shutdown", "end")
    await lab.cli("r2", "ping 2.2.2.2 repeat 60", ok=False)
    assert "O        1.1.1.1" in await lab.cli("r2", "show ip route")
