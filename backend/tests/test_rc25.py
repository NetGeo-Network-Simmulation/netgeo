"""RC25 fixes for QA rc24 (memory-vault research/qa/netgeo-qa-2026-12-06-release-1.3.0rc24.md). Every check drives the UI
console path (``POST /api/lab/{pid}/cli``) or the REST API, and rebuilds the lab the way Stop/Play does where the finding
is about lab state."""
from __future__ import annotations

import re

from tests.test_rc24_l2l3 import _fresh_labs, _lab  # noqa: F401  (autouse fixture)

FG = "firewalls:fortinet-fortigate-120g-utm"
PA = "firewalls:paloalto-pa560-ngfw"


# --- N-54 / N-55: FortiOS, PAN-OS, VyOS configuration survives Stop/Play and exports as vendor syntax -------------

async def test_n54_fortios_panos_vyos_config_survives_stop_play(client):
    lab = await _lab(client)
    await lab.node("f", FG)
    await lab.node("pa", PA)
    await lab.node("vyx", kind="router", nos="vyos")
    f_if = lab.nodes["f"]["interfaces"][1]["name"]
    pa_if = lab.nodes["pa"]["interfaces"][0]["name"]
    await lab.link("f", f_if, "pa", pa_if)  # a port without a cable has no route
    await lab.cli("f", "config system interface", f"edit {f_if}", "set ip 10.51.0.1 255.255.255.0", "set allowaccess ping",
                  "set alias WAN", "next", "end", "config router static", "edit 3", "set dst 10.99.0.0 255.255.0.0",
                  "set gateway 10.51.0.2", f"set device {f_if}", "next", "end", "config system global", "set hostname FGX", "end")
    await lab.cli("f", "config firewall policy", "edit 7", "set action accept", "next", "end", ok=False)
    await lab.cli("pa", "configure", "set deviceconfig system hostname PA-X",
                  f"set network interface ethernet {pa_if} layer3 ip 10.52.0.1/24")
    await lab.cli("pa", "set zone dmz network layer3 " + pa_if, ok=False)
    await lab.cli("pa", "commit", "exit")
    await lab.cli("vyx", "configure", "set system host-name vyx", "set protocols static route 10.88.0.0/16 next-hop 10.0.0.9",
                  "set nat source rule 10 outbound-interface name eth0", "commit", "save", "exit")

    async def check():
        out = await lab.cli("f", f"show system interface {f_if}")
        assert "set allowaccess ping" in out and "set alias WAN" in out and "set ip 10.51.0.1 255.255.255.0" in out, out
        assert "edit 7" in await lab.cli("f", "show firewall policy")
        assert "set dst 10.99.0.0 255.255.0.0" in await lab.cli("f", "show router static")
        assert (await lab.cli("f", "get system status")).count("Hostname: FGX") == 1
        rt = await lab.cli("f", "get router info routing-table all")
        assert len(re.findall(r"10\.99\.0\.0/16", rt)) == 1, rt  # one row, not the stored copy plus the console's
        assert "hostname: PA-X" in await lab.cli("pa", "show system info")
        assert "dmz" in await lab.cli("pa", "show config running")
        cmds = await lab.cli("vyx", "show configuration commands")
        assert "set system host-name vyx" in cmds and "set protocols static route 10.88.0.0/16 next-hop 10.0.0.9" in cmds, cmds
        assert "set nat source rule 10" in cmds

    await check()
    await lab.restart()
    await check()
    await lab.restart()
    await check()  # twice: replaying the stored text must not grow it

    cfg = (await lab.c.get(f"/api/projects/{lab.pid}/configs/export")).json()["configs"]
    # the typed hostnames renamed the nodes
    assert cfg["FGX"].startswith("config system global") and "set alias WAN" in cfg["FGX"] and "config firewall policy" in cfg["FGX"]
    assert "set deviceconfig system hostname PA-X" in cfg["PA-X"] and "ForgeOS" not in cfg["PA-X"]
    assert "set system host-name vyx" in cfg["vyx"]


async def test_n55_unedited_fortigate_exports_fortios_syntax(client):
    lab = await _lab(client)
    await lab.node("f", FG)
    await lab.node("pa", PA)
    cfg = (await lab.c.get(f"/api/projects/{lab.pid}/configs/export")).json()["configs"]
    assert cfg["f"].startswith('config system global\n    set hostname "f"\nend\nconfig system interface\n'), cfg["f"]
    assert cfg["pa"].startswith("set deviceconfig system hostname pa\n"), cfg["pa"]


# --- T-27: a bad interface address is refused, and a stored one never breaks the lab ------------------------------

async def test_t27_bad_ip_refused_by_patch_and_stored_one_does_not_break_lab(client):
    from app.services.netlab import get_lab_run_manager
    from app.store import get_repo

    lab = await _lab(client)
    h1 = await lab.host("h1", "10.10.10.11/24")
    await lab.host("h2", "10.10.10.12/24")
    await lab.link("h1", "eth0", "h2", "eth0")
    iface = h1["interfaces"][0]
    for bad in ("abc", "10.10.10.300/24", "10.10.10.12/33", "10.10.10.11", "/33"):
        resp = await lab.c.patch(f"/api/nodes/{h1['id']}", json={"interfaces": [{**iface, "ip": [bad]}]})
        assert resp.status_code == 422, (bad, resp.text)
        assert "eth0" in resp.text and ("not a valid IP address" in resp.text or "prefix length" in resp.text), resp.text
    assert (await lab.c.get(f"/api/nodes/{h1['id']}")).json()["interfaces"][0]["ip"] == ["10.10.10.11/24"]  # old value kept
    resp = await lab.c.post("/api/nodes", json={"project_id": lab.pid, "name": "h3", "kind": "host",
                                                "interfaces": [{"id": "", "node_id": "", "name": "eth0", "ip": ["abc"]}]})
    assert resp.status_code == 422, resp.text
    assert (await lab.c.patch(f"/api/nodes/{h1['id']}", json={"interfaces": [{**iface, "ip": ["2001:db8::1/64"]}]})).status_code == 200

    # a bad address that reached the store anyway (old state file, import) is reported, not a crash of every console
    await get_repo().update_node(h1["id"], {"interfaces": [h1["interfaces"][0] | {"ip": ["abc"]}]})
    await lab.restart()
    assert "PING" in await lab.cli("h2", "ping -c 1 10.10.10.12")
    st = (await lab.c.get(f"/api/lab/{lab.pid}/status")).json()
    assert any(w["kind"] == "bad_ip" and w["ip"] == "abc" for w in st.get("warnings") or st["data"]["warnings"]), st
    resp = await lab.c.post(f"/api/lab/{lab.pid}/run")
    assert resp.status_code == 422 and "h1 eth0: 'abc' is not a valid IP address" in resp.text, resp.text
    assert get_lab_run_manager().status(lab.pid)["state"] == "idle"
    archive = (await lab.c.get(f"/api/projects/{lab.pid}/archive")).json()
    resp = await lab.c.post("/api/projects/import", json=archive)
    assert resp.status_code == 422 and "h1 eth0: 'abc' is not a valid IP address" in resp.text, resp.text


# --- N-41: IOS per-interface spanning-tree statements stay in (config-if), are stored, and drive STP ----------------

C9300 = "switches:cisco-c9300-48p-access"


async def _step(lab, seconds=30):
    resp = await lab.c.post(f"/api/lab/{lab.pid}/step", json={"duration": seconds * 3})
    assert resp.status_code == 200, resp.text


async def test_n41_ios_interface_spanning_tree(client):
    lab = await _lab(client)
    await lab.node("s1", C9300)
    await lab.node("s2", C9300)
    await lab.link("s1", "GigabitEthernet1/0/1", "s2", "GigabitEthernet1/0/1")
    await lab.link("s1", "GigabitEthernet1/0/2", "s2", "GigabitEthernet1/0/2")
    await lab.link("s1", "GigabitEthernet1/0/5", "s2", "GigabitEthernet1/0/5")
    await lab.cli("s1", "enable", "configure terminal", "spanning-tree vlan 1 priority 4096", "end")
    await _step(lab)
    await lab.cli("s2", "enable")
    root = lambda out: next(ln.split()[0] for ln in out.splitlines() if re.match(r"\S+ +Root ", ln))
    assert root(await lab.cli("s2", "show spanning-tree")) == "Gi1/0/1"
    await lab.cli("s2", "configure terminal", "interface GigabitEthernet1/0/1", "spanning-tree portfast",
                  "spanning-tree cost 200000")
    assert (await lab.cli("s2", "description UPLINK")) == "" and "(config-if)#" in (await lab.c.post(
        f"/api/lab/{lab.pid}/cli", json={"node": "s2", "command": "spanning-tree port-priority 64"})).json()["prompt"]
    await lab.cli("s2", "end")
    run = await lab.cli("s2", "show running-config interface GigabitEthernet1/0/1")
    for st in ("spanning-tree portfast", "description UPLINK", "spanning-tree cost 200000", "spanning-tree port-priority 64"):
        assert f" {st}\n" in run, run
    await _step(lab)
    assert root(await lab.cli("s2", "show spanning-tree")) == "Gi1/0/2"  # the cost moved the root port
    await lab.cli("s2", "configure terminal", "interface GigabitEthernet1/0/5", "spanning-tree bpduguard enable", "end")
    await _step(lab, 10)
    out = await lab.cli("s2", "show running-config interface GigabitEthernet1/0/5", ok=False)
    assert "%SPANTREE-2-BLOCK_BPDUGUARD: Received BPDU on port Gi1/0/5" in out, out
    assert "Gi1/0/5" not in await lab.cli("s2", "show spanning-tree")  # err-disabled: the port is down
    await lab.restart()
    await _step(lab)
    assert "BLOCK_BPDUGUARD" in await lab.cli("s2", "enable", ok=False)  # still guarded after Stop/Play
    assert root(await lab.cli("s2", "show spanning-tree")) == "Gi1/0/2"  # Stop/Play keeps the per-port cost


# --- N-65: IOS per-interface OSPF hello/dead, cost and MD5 authentication ------------------------------------------

C8235 = "routers:cisco-c8235-e-g2-access"


def _ios_if(name, ip):
    return [f"interface {name}", f"ip address {ip} 255.255.255.252", "no shutdown", "exit"]


async def _ospf_triangle(lab):
    for n in ("r1", "r2", "r3"):
        await lab.node(n, C8235)
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    await lab.link("r1", "GigabitEthernet0/0/2-sfp", "r3", "GigabitEthernet0/0/1-sfp")
    await lab.link("r2", "GigabitEthernet0/0/2-sfp", "r3", "GigabitEthernet0/0/2-sfp")
    plan = {"r1": [("GigabitEthernet0/0/1", "10.0.12.1"), ("GigabitEthernet0/0/2", "10.0.13.1")],
            "r2": [("GigabitEthernet0/0/1", "10.0.12.2"), ("GigabitEthernet0/0/2", "10.0.23.1")],
            "r3": [("GigabitEthernet0/0/1", "10.0.13.2"), ("GigabitEthernet0/0/2", "10.0.23.2")]}
    for n, (rid, ifs) in zip(plan, enumerate(plan.values(), 1)):
        lines = ["enable", "configure terminal"]
        for name, ip in ifs:
            lines += _ios_if(name, ip)
        lines += ["interface Loopback0", f"ip address {rid}.{rid}.{rid}.{rid} 255.255.255.255", "exit",
                  "router ospf 1", f"router-id {rid}.{rid}.{rid}.{rid}", "network 10.0.0.0 0.0.255.255 area 0",
                  f"network {rid}.{rid}.{rid}.{rid} 0.0.0.0 area 0", "end"]
        await lab.cli(n, *lines)
    await _step(lab, 45)


def _nbrs(out):
    return {ln.split()[0] for ln in out.splitlines() if "FULL" in ln}


async def test_n65_ios_ospf_interface_cost_timers_and_md5(client):
    lab = await _lab(client)
    await _ospf_triangle(lab)
    assert _nbrs(await lab.cli("r1", "show ip ospf neighbor")) == {"2.2.2.2", "3.3.3.3"}
    assert "* 10.0.13.2" in await lab.cli("r1", "show ip route 3.3.3.3")
    # (a) cost: the direct link to r3 gets expensive, SPF goes round through r2
    await lab.cli("r1", "configure terminal", "interface GigabitEthernet0/0/2", "ip ospf cost 500", "end")
    await _step(lab, 10)
    assert "* 10.0.12.2" in await lab.cli("r1", "show ip route 3.3.3.3")
    out = await lab.cli("r1", "show ip ospf interface GigabitEthernet0/0/2")
    assert "Cost: 500" in out and "GigabitEthernet0/0/1" not in out, out
    # (b) a timer mismatch on Gi0/0/1 drops only r2; r3 on Gi0/0/2 stays FULL
    await lab.cli("r1", "configure terminal", "interface GigabitEthernet0/0/1", "ip ospf hello-interval 3",
                  "ip ospf dead-interval 12", "end")
    await _step(lab, 50)
    assert _nbrs(await lab.cli("r1", "show ip ospf neighbor")) == {"3.3.3.3"}
    assert "Hello 3, Dead 12" in await lab.cli("r1", "show ip ospf interface Gi0/0/1")
    await lab.cli("r1", "configure terminal", "interface GigabitEthernet0/0/1", "no ip ospf hello-interval",
                  "no ip ospf dead-interval", "end")
    await _step(lab, 30)
    assert _nbrs(await lab.cli("r1", "show ip ospf neighbor")) == {"2.2.2.2", "3.3.3.3"}
    # (c) MD5 on one side only: that adjacency goes down; configuring the peer brings it back
    await lab.cli("r1", "configure terminal", "interface GigabitEthernet0/0/2", "ip ospf authentication message-digest",
                  "ip ospf message-digest-key 1 md5 SECRET", "end")
    await _step(lab, 50)
    assert _nbrs(await lab.cli("r1", "show ip ospf neighbor")) == {"2.2.2.2"}
    assert "Cryptographic authentication enabled" in await lab.cli("r1", "show ip ospf interface Gi0/0/2")
    await lab.restart()  # Stop/Play keeps the per-interface settings in the sim
    await _step(lab, 50)
    await lab.cli("r1", "enable")
    assert _nbrs(await lab.cli("r1", "show ip ospf neighbor")) == {"2.2.2.2"}
    await lab.cli("r3", "enable", "configure terminal", "interface GigabitEthernet0/0/1", "ip ospf authentication message-digest",
                  "ip ospf message-digest-key 1 md5 SECRET", "end")
    await _step(lab, 30)
    assert _nbrs(await lab.cli("r1", "show ip ospf neighbor")) == {"2.2.2.2", "3.3.3.3"}


# --- N-70: Play on a lab with nothing configured keeps running; config typed afterwards converges ----------------

async def test_n70_play_first_then_configure_converges(client):
    import asyncio

    from app.services.netlab import get_lab_run_manager

    lab = await _lab(client)
    await lab.node("r1", C8235)
    await lab.node("r2", C8235)
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    resp = await lab.c.post(f"/api/lab/{lab.pid}/run", params={"speed": 100})
    assert resp.status_code == 200, resp.text
    try:
        await asyncio.sleep(0.5)
        st = (await lab.c.get(f"/api/lab/{lab.pid}/run/status")).json()
        st = st.get("data", st)
        assert st["state"] == "running" and st["sim_time"] > 0, st  # alive with nothing queued, the clock runs
        for n, ip, rid in (("r1", "10.0.12.1", 1), ("r2", "10.0.12.2", 2)):
            await lab.cli(n, "enable", "configure terminal", *_ios_if("GigabitEthernet0/0/1", ip),
                          "router ospf 1", f"router-id {rid}.{rid}.{rid}.{rid}", "network 10.0.12.0 0.0.0.3 area 0", "end")
        for _ in range(40):  # ~60 sim-s at 100x: hello 10 s, so FULL well before
            await asyncio.sleep(0.1)
            if _nbrs(await lab.cli("r1", "show ip ospf neighbor")) == {"2.2.2.2"}:
                break
        assert _nbrs(await lab.cli("r1", "show ip ospf neighbor")) == {"2.2.2.2"}
        st = (await lab.c.get(f"/api/lab/{lab.pid}/run/status")).json()
        assert st.get("data", st)["state"] == "running"
    finally:
        await get_lab_run_manager().stop(lab.pid)


# --- N-71: IOS route-map set local-preference / as-path prepend / metric on BGP neighbors ------------------------

async def test_n71_ios_bgp_route_map_sets(client):
    lab = await _lab(client)
    for n in ("r1", "r2", "r3"):
        await lab.node(n, C8235)
    await lab.link("r1", "GigabitEthernet0/0/1-sfp", "r2", "GigabitEthernet0/0/1-sfp")
    await lab.link("r1", "GigabitEthernet0/0/2-sfp", "r3", "GigabitEthernet0/0/1-sfp")
    await lab.cli("r1", "enable", "configure terminal", *_ios_if("GigabitEthernet0/0/1", "10.0.12.1"),
                  *_ios_if("GigabitEthernet0/0/2", "10.0.13.1"), "router bgp 65001", "bgp router-id 1.1.1.1",
                  "neighbor 10.0.12.2 remote-as 65002", "neighbor 10.0.13.2 remote-as 65003", "end")
    for n, asn, ip in (("r2", 65002, "10.0.12.2"), ("r3", 65003, "10.0.13.2")):
        await lab.cli(n, "enable", "configure terminal", *_ios_if("GigabitEthernet0/0/1", ip),
                      "interface Loopback9", "ip address 9.9.9.9 255.255.255.255", "exit",
                      f"router bgp {asn}", f"bgp router-id {asn - 65000}.{asn - 65000}.{asn - 65000}.{asn - 65000}",
                      f"neighbor {ip[:-1]}1 remote-as 65001", "network 9.9.9.9 mask 255.255.255.255", "end")
    await _step(lab, 30)
    best = lambda out: re.search(r"\* (10\.0\.1\d\.2)", out)[1]
    assert best(await lab.cli("r1", "show ip route 9.9.9.9")) == "10.0.12.2"  # tie: lower router-id
    # outbound prepend on r2 makes its path longer: r1 moves to r3 (applies at once)
    await lab.cli("r2", "configure terminal", "route-map PP permit 10", "set as-path prepend 65002 65002", "exit",
                  "router bgp 65002", "neighbor 10.0.12.1 route-map PP out", "end")
    await _step(lab, 10)
    assert best(await lab.cli("r1", "show ip route 9.9.9.9")) == "10.0.13.2"
    assert re.search(r"10\.0\.12\.2 .*65002 65002 65002 i", await lab.cli("r1", "show ip bgp")), \
        await lab.cli("r1", "show ip bgp")
    # inbound local-preference 200 (+ metric) on r1 beats the longer AS path, after a soft-in refresh as on IOS
    await lab.cli("r1", "configure terminal", "route-map LP permit 10", "set local-preference 200", "set metric 50", "exit",
                  "router bgp 65001", "neighbor 10.0.12.2 route-map LP in", "end")
    await _step(lab, 5)
    assert best(await lab.cli("r1", "show ip route 9.9.9.9")) == "10.0.13.2"  # not yet: inbound waits for the refresh
    await lab.cli("r1", "clear ip bgp * soft in")
    await _step(lab, 5)
    assert best(await lab.cli("r1", "show ip route 9.9.9.9")) == "10.0.12.2"
    assert re.search(r"\*> +(9\.9\.9\.9/32 +)?10\.0\.12\.2 +50 +200 ", await lab.cli("r1", "show ip bgp")), await lab.cli("r1", "show ip bgp")
    await lab.restart()
    await _step(lab, 40)
    await lab.cli("r1", "enable")
    assert best(await lab.cli("r1", "show ip route 9.9.9.9")) == "10.0.12.2"  # Stop/Play keeps the policy


async def test_n71_junos_policy_conditions_the_sim_lacks_are_marked(client):
    lab = await _lab(client)
    await lab.node("j", "routers:juniper-mx204-edge")
    out = await lab.cli("j", "configure", "set policy-options policy-statement LP then local-preference 200",
                        "set protocols bgp group EXT import LP", ok=False)
    assert "NetGeo" not in out, out  # simulated: test_bgp_policy_consoles
    out = await lab.cli("j", "set policy-options policy-statement LP term a from as-path A",
                        "set policy-options policy-statement LP term b from interface ge-0/0/0.0", ok=False)
    assert out.count("NetGeo: this policy condition") == 1, out  # once per console session


# --- N-73: a RouterOS bridge switches L2 between its ports ---------------------------------------------------------

CCR = "routers:mikrotik-ccr2004-1g-12s-2xs"


async def test_n73_routeros_bridge_switches_between_ports(client):
    lab = await _lab(client)
    await lab.node("m", "routers:mikrotik-ccr2116-12g-4splus")
    for n, ip in (("h1", "10.0.0.1/24"), ("h2", "10.0.0.2/24"), ("h3", "10.0.0.3/24")):
        await lab.host(n, ip)
    for n, port in (("h1", "ether1"), ("h2", "ether2"), ("h3", "ether3")):
        await lab.link("m", port, n, "eth0")
    assert await lab.ping("h1", "10.0.0.2") == 0  # routed ports: no L2 path yet
    await lab.cli("m", "/interface bridge add name=br1", "/interface bridge port add bridge=br1 interface=ether1",
                  "/interface bridge port add bridge=br1 interface=ether2", "/ip address add address=10.0.0.254/24 interface=br1")
    await _step(lab, 5)
    assert await lab.ping("h1", "10.0.0.2") == 3  # bridged
    assert await lab.ping("h1", "10.0.0.254") == 3  # the bridge interface owns the router address
    assert await lab.ping("h1", "10.0.0.3") == 0  # ether3 is not a bridge port
    hosts = await lab.cli("m", "/interface bridge host print")
    assert "ON-INTERFACE" in hosts and "ether1" in hosts and "br1" in hosts, hosts
    # vlan-filtering: pvid 20 on ether2 puts it in another VLAN
    await lab.cli("m", "/interface bridge port set [find interface=ether2] pvid=20", "/interface bridge set br1 vlan-filtering=yes")
    await _step(lab, 5)
    assert await lab.ping("h1", "10.0.0.2") == 0
    await lab.cli("m", "/interface bridge port set [find interface=ether2] pvid=1")
    await lab.restart()
    await _step(lab, 5)
    assert await lab.ping("h1", "10.0.0.2") == 3  # Stop/Play: rebuilt from the stored console config


# --- N-63 / N-42: OSPF/BGP typed on IOS-XR, VRP, NX-OS and VyOS run the engines; SR Linux says it does not ---------

def _ifs(*pairs):
    return [{"id": "", "node_id": "", "name": n, "type": "eth", "ip": [ip]} for n, ip in pairs]


async def test_n63_n42_ospf_bgp_on_xr_vrp_nxos_vyos(client):
    lab = await _lab(client)
    await lab.node("xr", kind="router", nos="iosxr", interfaces=_ifs(("TenGigE0/0/0/0", "10.1.1.1/30")))
    await lab.node("vrp", kind="router", nos="vrp", interfaces=_ifs(("10GE0/1/0", "10.1.1.2/30"), ("10GE0/1/1", "10.2.2.1/30")))
    await lab.node("nx", kind="router", nos="nxos", interfaces=_ifs(("Ethernet1/1", "10.2.2.2/30"), ("Ethernet1/2", "10.3.3.1/30")))
    await lab.node("vy", kind="router", nos="vyos", interfaces=_ifs(("eth0", "10.3.3.2/30")))
    await lab.link("xr", "TenGigE0/0/0/0", "vrp", "10GE0/1/0")
    await lab.link("vrp", "10GE0/1/1", "nx", "Ethernet1/1")
    await lab.link("nx", "Ethernet1/2", "vy", "eth0")
    assert await lab.ping("xr", "10.3.3.2") == 0
    await lab.cli("xr", "configure", "router ospf 1", "router-id 1.1.1.1", "area 0", "interface TenGigE0/0/0/0", "exit", "exit",
                  "exit", "router bgp 65001", "bgp router-id 1.1.1.1", "neighbor 10.1.1.2", "remote-as 65002", "commit", "end")
    await lab.cli("vrp", "system-view", "ospf 1 router-id 2.2.2.2", "area 0", "network 10.1.1.0 0.0.0.3", "network 10.2.2.0 0.0.0.3",
                  "quit", "quit", "bgp 65002", "router-id 2.2.2.2", "peer 10.1.1.1 as-number 65001", "quit", "commit")
    await lab.cli("nx", "configure terminal", "feature ospf", "router ospf 1", "router-id 3.3.3.3", "exit", "interface Ethernet1/1",
                  "ip router ospf 1 area 0.0.0.0", "exit", "interface Ethernet1/2", "ip router ospf 1 area 0.0.0.0", "end")
    await lab.cli("vy", "configure", "set protocols ospf area 0 network 10.3.3.0/30", "set protocols ospf parameters router-id 4.4.4.4",
                  "commit", "exit")
    for _ in range(2):  # converged now, and again after Stop/Play from the stored console config
        await _step(lab, 60)
        assert await lab.ping("xr", "10.3.3.2") == 3  # XR -> VRP -> NX-OS -> VyOS over OSPF
        assert re.search(r"10\.2\.2\.0/30 \[110/2\] via 10\.1\.1\.2", await lab.cli("xr", "show route"))
        assert re.search(r"2\.2\.2\.2 .*FULL.*4\.4\.4\.4 .*FULL", await lab.cli("nx", "show ip ospf neighbors"), re.DOTALL)
        assert "3.3.3.3" in await lab.cli("vy", "show ip ospf neighbor")
        assert re.search(r"10\.1\.1\.1 .*65001 .*Established", await lab.cli("vrp", "display bgp peer"))
        await lab.restart()


async def test_n63_srl_routing_without_a_model_is_marked_once(client):
    lab = await _lab(client)
    await lab.node("sr", kind="router", nos="srl", interfaces=_ifs(("ethernet-1/1", "10.1.1.1/30")))
    out = await lab.cli("sr", "enter candidate", "set / network-instance default protocols bgp autonomous-system 65001",
                        "set / network-instance default protocols ospf instance main admin-state enable")
    assert out == "", out  # typing (or pasting) stays quiet, like the device
    out = await lab.cli("sr", "commit stay", "set / network-instance default protocols bgp router-id 1.1.1.1", "commit now")
    assert "NetGeo:" not in out, out  # OSPFv2 and BGP IPv4 run
    v3 = "set / network-instance default protocols ospf instance six version ospf-v3"
    out = await lab.cli("sr", "enter candidate", v3, "commit stay", "set / network-instance default protocols bgp router-id 1.1.1.2", "commit now")
    assert out.count("NetGeo: on SR Linux only OSPFv2") == 1, out


# --- N-36: EOS show ip route <prefix|address|protocol>, show ip ospf interface [brief], neighbor detail ------------

async def test_n36_eos_route_and_ospf_shows(client):
    lab = await _lab(client)
    await lab.node("e", "switches:arista-7050sx3-48yc8c-leaf")
    await lab.node("r", C8235)
    await lab.link("e", "Ethernet1", "r", "GigabitEthernet0/0/1-sfp")
    await lab.cli("e", "enable", "configure", "ip routing", "interface Ethernet1", "no switchport", "ip address 10.0.36.1/30", "exit",
                  "router ospf 1", "router-id 1.1.1.1", "network 10.0.36.0/30 area 0", "end")
    await lab.cli("r", "enable", "configure terminal", *_ios_if("GigabitEthernet0/0/1", "10.0.36.2"), "interface Loopback0",
                  "ip address 3.3.3.3 255.255.255.255", "exit", "router ospf 1", "router-id 3.3.3.3",
                  "network 10.0.36.0 0.0.0.3 area 0", "network 3.3.3.3 0.0.0.0 area 0", "end")
    await _step(lab, 45)
    one = await lab.cli("e", "show ip route 3.3.3.3")
    assert re.search(r"O\s+3\.3\.3\.3/32 \[110/\d+\] via 10\.0\.36\.2", one) and "10.0.36.0/30" not in one, one
    assert "3.3.3.3/32" in await lab.cli("e", "show ip route 3.3.3.3/32")
    ospf = await lab.cli("e", "show ip route ospf")
    assert "3.3.3.3/32" in ospf and "directly connected" not in ospf, ospf
    assert "3.3.3.3/32" not in await lab.cli("e", "show ip route connected")
    assert "% Invalid input" in await lab.cli("e", "show ip route nonsense", ok=False)
    assert re.search(r"Ethernet1\s+1\s+0", await lab.cli("e", "show ip ospf interface brief"))
    assert "Area 0" in await lab.cli("e", "show ip ospf interface")
    det = await lab.cli("e", "show ip ospf neighbor detail")
    assert "Neighbor 3.3.3.3" in det and "State is FULL" in det, det
    assert "with ID 1.1.1.1" in await lab.cli("e", "show ip ospf")


# --- N-48: Junos / RouterOS MTU bounds DF pings; RouterOS /ping do-not-fragment ------------------------------------

def _rx(out, junos):
    m = re.search(r"(\d+) packets received" if junos else r"received=(\d+)", out)
    assert m, out
    return int(m[1])


async def test_n48_junos_routeros_mtu_and_df_ping(client):
    lab = await _lab(client)
    await lab.node("j", "routers:juniper-mx204-edge")
    await lab.node("m", CCR)
    await lab.node("r", C8235)
    jif = next(i["name"] for i in lab.nodes["j"]["interfaces"] if i["name"].startswith("xe-"))
    await lab.link("j", jif, "r", "GigabitEthernet0/0/1-sfp")
    await lab.link("m", "sfp-sfpplus1", "r", "GigabitEthernet0/0/2-sfp")
    await lab.cli("r", "enable", "configure terminal", *_ios_if("GigabitEthernet0/0/1", "10.5.5.1"),
                  *_ios_if("GigabitEthernet0/0/2", "10.1.1.1"), "end")
    await lab.cli("j", "configure", f"set interfaces {jif} unit 0 family inet address 10.5.5.2/30", "commit and-quit")
    await lab.cli("m", "/ip address add address=10.1.1.2/30 interface=sfp-sfpplus1")
    jdf, jfrag = "ping 10.5.5.1 size 1450 do-not-fragment count 2", "ping 10.5.5.1 size 1450 count 2"
    mdf, mfrag = "/ping 10.1.1.1 size=1450 do-not-fragment count=2", "/ping 10.1.1.1 size=1450 count=2"
    assert _rx(await lab.cli("j", jdf), True) == 2
    assert _rx(await lab.cli("m", mdf), False) == 2
    await lab.cli("j", "configure", f"set interfaces {jif} mtu 1414", "commit and-quit")  # media MTU: IP MTU 1400
    await lab.cli("m", "/interface set sfp-sfpplus1 mtu=1400")
    for _ in range(2):  # now, and after Stop/Play
        assert _rx(await lab.cli("j", jdf, ok=False), True) == 0
        assert _rx(await lab.cli("j", jfrag), True) == 2  # fragments
        assert _rx(await lab.cli("j", "ping 10.5.5.1 size 1372 do-not-fragment count 2"), True) == 2
        assert _rx(await lab.cli("m", mdf, ok=False), False) == 0
        assert _rx(await lab.cli("m", mfrag), False) == 2
        assert _rx(await lab.cli("m", "/ping 10.1.1.1 size=1400 do-not-fragment count=2"), False) == 2
        await lab.restart()


# --- N-66: Junos output filter also drops what the router sends; discard is silent, reject answers ----------------

async def test_n66_junos_output_filter_and_silent_discard(client):
    lab = await _lab(client)
    await lab.node("j", "routers:juniper-mx204-edge")
    await lab.node("r", C8235)
    jif = next(i["name"] for i in lab.nodes["j"]["interfaces"] if i["name"].startswith("xe-"))
    await lab.link("j", jif, "r", "GigabitEthernet0/0/1-sfp")
    await lab.cli("r", "enable", "configure terminal", *_ios_if("GigabitEthernet0/0/1", "10.5.5.1"), "end")
    flt = ["set firewall family inet filter BLK term T1 from protocol icmp", "set firewall family inet filter BLK term T1 then discard",
           "set firewall family inet filter BLK term T2 then accept"]
    await lab.cli("j", "configure", f"set interfaces {jif} unit 0 family inet address 10.5.5.2/30", *flt,
                  f"set interfaces {jif} unit 0 family inet filter input BLK", "commit and-quit")
    ping = "ping 10.5.5.2 repeat 3"
    assert "..." in await lab.cli("r", ping) and "U" not in await lab.cli("r", ping)  # discard: no unreachable
    await lab.cli("j", "configure", f"delete interfaces {jif} unit 0 family inet filter input",
                  f"set interfaces {jif} unit 0 family inet filter output BLK", "commit and-quit")
    out = await lab.cli("r", ping)
    assert "!" not in out, out  # the echo reply leaves through the output filter
    await lab.cli("j", "configure", f"delete interfaces {jif} unit 0 family inet filter output",
                  f"set interfaces {jif} unit 0 family inet filter input BLK", "set firewall family inet filter BLK term T1 then reject",
                  "delete firewall family inet filter BLK term T1 then discard", "commit and-quit")
    assert "U" in await lab.cli("r", ping)  # reject answers with an unreachable
    await lab.cli("j", "configure", f"delete interfaces {jif} unit 0 family inet filter input", "commit and-quit")
    assert "!!!" in await lab.cli("r", ping)
