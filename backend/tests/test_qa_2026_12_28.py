"""Bugs found by the strict QA of v1.3.0-alpha.1 (28 Dec 2026), each driven through the real REST API."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest
from starlette.testclient import TestClient

from app.api.device_types import device_index
from app.core import security as sec
from app.main import app
from app.services import netlab
from tests.conftest import make_auth_headers

PORT = {"ios": "GigabitEthernet0/{}", "eos": "Ethernet{}", "nxos": "Ethernet1/{}", "vrp": "GigabitEthernet0/0/{}", "junos": "ge-0/0/{}"}


def port(nos: str, n: int) -> str:
    return PORT[nos].format(n + (nos in ("eos", "nxos")))


class Lab:
    def __init__(self):
        self.h = TestClient(app, headers=make_auth_headers())
        self.pid, self.n = self.h.post("/api/projects", json={"name": "qa"}).json()["id"], {}

    def node(self, name, nos="ios", ports=3, kind="router", ips=None, **more):
        names = ips or {port(nos, k): [] for k in range(ports)}
        r = self.h.post("/api/nodes", json={"project_id": self.pid, "name": name, "kind": kind, "nos": nos, **more,
                                            "interfaces": [{"id": "", "node_id": "", "name": p, "ip": a} for p, a in names.items()]})
        assert r.status_code == 201, r.text
        self.n[name] = r.json()

    def host(self, name, ip, gw=None):
        self.node(name, "forgeos", kind="host", ips={"eth0": [ip]}, intent={"gateway": gw} if gw else {})

    def link(self, a, pa, b, pb):
        end = lambda n, p: next(i["id"] for i in self.n[n]["interfaces"] if i["name"] == p)
        r = self.h.post("/api/links", json={"project_id": self.pid, "a_iface": end(a, pa), "b_iface": end(b, pb)})
        assert r.status_code == 201, r.text
        return r.json()

    def cli(self, name, *lines):
        out = ""
        for ln in lines:
            sec._rate_buckets.clear()
            r = self.h.post(f"/api/lab/{self.pid}/cli", json={"node": self.n[name]["id"], "command": ln})
            assert r.status_code == 200, r.text
            out += r.json()["output"]
        return out

    def ping(self, a, dst):
        return self.h.post(f"/api/lab/{self.pid}/ping", json={"src": self.n[a]["id"], "dst": dst, "count": 3}).json().get("received")

    def run(self, seconds):
        if self.pid not in (labs := netlab.get_lab_manager()._labs):
            self.rebuild()
        lab = labs[self.pid]
        lab.do_run(until=lab.net.now + seconds)

    def rebuild(self):
        assert self.h.post(f"/api/lab/{self.pid}/rebuild").status_code == 200

    def dev(self, name):
        return netlab.get_lab_manager()._labs[self.pid].net.find_device(self.n[name]["id"])

    def routes(self, name, *src):
        return {(str(r.prefix), str(r.next_hop), r.metric) for r in self.dev(name).routes if r.source in src}

    def addr(self, name, nos, n, ip):
        p = port(nos, n)
        self.cli(name, *{
            "ios": ("enable", "configure terminal", f"interface {p}", f"ip address {ip} 255.255.255.0", "no shutdown", "end"),
            "eos": ("enable", "configure terminal", "ip routing", f"interface {p}", "no switchport", f"ip address {ip}/24", "end"),
            "nxos": ("configure terminal", f"interface {p}", "no switchport", f"ip address {ip}/24", "no shutdown", "end"),
            "vrp": ("system-view", f"interface {p}", f"ip address {ip} 24", "return"),
            "junos": ("configure", f"set interfaces {p} unit 0 family inet address {ip}/24", "commit and-quit")}[nos])


@pytest.fixture
def lab():
    return Lab()


def between(lab, nos):
    """Host A, a router and host B."""
    lab.node("R1", nos)
    lab.host("A", "10.1.0.10/24", "10.1.0.1")
    lab.host("B", "10.2.0.10/24", "10.2.0.1")
    lab.link("A", "eth0", "R1", port(nos, 0))
    lab.link("B", "eth0", "R1", port(nos, 1))
    lab.addr("R1", nos, 0, "10.1.0.1")
    lab.addr("R1", nos, 1, "10.2.0.1")


def ospf_pair(lab, nos, *extra):
    """R1 of ``nos`` and an IOS R2, OSPF area 0 between them; ``extra`` is typed on R1."""
    lab.node("R1", nos)
    lab.node("R2", "ios")
    lab.host("A", "10.1.0.10/24", "10.1.0.1")
    lab.link("A", "eth0", "R1", port(nos, 0))
    lab.link("R1", port(nos, 1), "R2", port("ios", 1))
    lab.addr("R1", nos, 0, "10.1.0.1")
    lab.addr("R1", nos, 1, "10.0.12.1")
    lab.addr("R2", "ios", 1, "10.0.12.2")
    lab.cli("R2", "configure terminal", "interface Loopback0", "ip address 10.2.0.1 255.255.255.0", "ip ospf network point-to-point",
            "router ospf 1", "network 10.0.0.0 0.255.255.255 area 0", "end")
    p0, p1 = port(nos, 0), port(nos, 1)
    lab.cli("R1", *{
        "ios": ("configure terminal", "router ospf 1", "network 10.0.0.0 0.255.255.255 area 0", "end"),
        "eos": ("configure terminal", "router ospf 1", "network 10.0.0.0/8 area 0", "end"),
        "nxos": ("configure terminal", "feature ospf", "router ospf 1", f"interface {p0}", "ip router ospf 1 area 0", f"interface {p1}",
                 "ip router ospf 1 area 0", "end"),
        "vrp": ("system-view", "ospf 1", "area 0", "network 10.0.0.0 0.255.255.255", "return"),
        "junos": ("configure", f"set protocols ospf area 0 interface {p0}.0 passive", f"set protocols ospf area 0 interface {p1}.0", "commit and-quit"),
    }[nos], *extra)
    lab.run(100)


def test_every_catalogue_device_has_a_console_dialect_or_none():
    for key in device_index():
        netlab._vendor_cli_nos(key)  # passive and power packs state no NOS: this raised and took the whole lab down


@pytest.mark.parametrize("nos,deny,insert,remove", [
    ("ios", ("configure terminal", "ip access-list extended X", "10 deny ip host 10.1.0.10 any", "20 permit ip any any",
             "interface GigabitEthernet0/0", "ip access-group X in", "end"),
     ("configure terminal", "ip access-list extended X", "5 permit ip host 10.1.0.10 any", "end"),
     ("configure terminal", "ip access-list extended X", "no 5", "end")),
    ("vrp", ("system-view", "acl 3000", "rule 10 deny ip source 10.1.0.10 0", "rule 20 permit ip", "quit",
             "interface GigabitEthernet0/0/0", "traffic-filter inbound acl 3000", "return"),
     ("system-view", "acl 3000", "rule 5 permit ip source 10.1.0.10 0", "return"),
     ("system-view", "acl 3000", "undo rule 5", "return")),
])
def test_acl_entries_run_in_sequence_order(lab, nos, deny, insert, remove):
    between(lab, nos)
    lab.cli("R1", *deny)
    assert lab.ping("A", "10.2.0.10") == 0
    lab.cli("R1", *insert)
    assert lab.ping("A", "10.2.0.10") == 3
    lab.cli("R1", *remove)
    assert lab.ping("A", "10.2.0.10") == 0


def test_ios_refuses_a_sequence_number_that_is_taken(lab):
    lab.node("R1")
    out = lab.cli("R1", "enable", "configure terminal", "ip access-list extended X", "10 deny ip any any", "10 permit ip any any")
    assert "Duplicate sequence number" in out
    assert "10 deny" in (run := lab.cli("R1", "do show running-config")) and "10 permit" not in run


def test_junos_filter_edit_reaches_the_data_plane(lab):
    between(lab, "junos")
    f = "firewall family inet filter X term"
    lab.cli("R1", "configure", f"set {f} T1 from source-address 10.1.0.10/32", f"set {f} T1 then discard", f"set {f} T2 then accept",
            "set interfaces ge-0/0/0 unit 0 family inet filter input X", "commit")
    assert lab.ping("A", "10.2.0.10") == 0
    lab.cli("R1", f"delete {f} T1", "commit")
    assert lab.ping("A", "10.2.0.10") == 3


@pytest.mark.parametrize("nos,cost", [
    ("nxos", ("configure terminal", "interface Ethernet1/2", "ip ospf cost 77", "end")),
    ("vrp", ("system-view", "interface GigabitEthernet0/0/1", "ospf cost 77", "return")),
    ("junos", ("configure", "set protocols ospf area 0 interface ge-0/0/1.0 metric 77", "commit and-quit")),
])
def test_ospf_cost_counts_and_survives_a_rebuild(lab, nos, cost):
    ospf_pair(lab, nos, *cost)
    metric = {m for p, _nh, m in lab.routes("R1", "ospf") if p.startswith("10.2.0.")}
    assert metric and min(metric) >= 77
    lab.rebuild()
    lab.run(100)
    assert {m for p, _nh, m in lab.routes("R1", "ospf") if p.startswith("10.2.0.")} == metric


@pytest.mark.parametrize("nos,static", [
    ("ios", ("configure terminal", "ip route 172.16.0.0 255.255.0.0 10.1.0.10", "router ospf 1", "redistribute static subnets", "end")),
    ("eos", ("configure terminal", "ip route 172.16.0.0/16 10.1.0.10", "router ospf 1", "redistribute static", "end")),
    ("vrp", ("system-view", "ip route-static 172.16.0.0 16 10.1.0.10", "ospf 1", "import-route static", "return")),
])
def test_redistribution_into_ospf(lab, nos, static):
    ospf_pair(lab, nos, *static)
    assert "172.16.0.0/16" in {p for p, _nh, _m in lab.routes("R2", "ospf")}
    lab.rebuild()
    lab.run(100)
    assert "172.16.0.0/16" in {p for p, _nh, _m in lab.routes("R2", "ospf")}


def test_bgp_neighbor_shutdown_and_network_rule(lab):
    for r in ("R1", "R2"):
        lab.node(r)
    lab.link("R1", port("ios", 1), "R2", port("ios", 1))
    lab.addr("R1", "ios", 1, "10.0.12.1")
    lab.addr("R2", "ios", 1, "10.0.12.2")
    lab.cli("R2", "configure terminal", "router bgp 2", "neighbor 10.0.12.1 remote-as 1", "end")
    lab.cli("R1", "configure terminal", "router bgp 1", "neighbor 10.0.12.2 remote-as 2", "network 50.0.0.0 mask 255.0.0.0",
            "network 10.0.12.0 mask 255.255.255.0", "end")
    lab.run(90)
    bgp = lambda n: next(p for p in lab.dev(n).processes if p.proto == "bgp")
    learned = {str(p) for peer in bgp("R2").peers.values() for p in peer.rib_in}
    assert learned == {"10.0.12.0/24"}  # 50.0.0.0/8 is not in R1's routing table
    lab.cli("R1", "configure terminal", "ip route 50.0.0.0 255.0.0.0 10.0.12.99", "end")
    lab.run(90)
    assert "50.0.0.0/8" in {str(p) for peer in bgp("R2").peers.values() for p in peer.rib_in}
    lab.cli("R1", "configure terminal", "router bgp 1", "neighbor 10.0.12.2 shutdown", "end")
    lab.run(30)
    assert [p.state for p in bgp("R1").peers.values()] == ["idle"]
    lab.rebuild()
    lab.run(90)
    assert [p.state for p in bgp("R1").peers.values()] == ["idle"]
    lab.cli("R1", "enable", "configure terminal", "router bgp 1", "no neighbor 10.0.12.2 shutdown", "end")
    lab.run(90)
    assert [p.state for p in bgp("R1").peers.values()] == ["established"]


def test_ibgp_between_loopbacks_needs_update_source(lab):
    for r in ("R1", "R2"):
        lab.node(r)
    lab.link("R1", port("ios", 1), "R2", port("ios", 1))
    for r, me, far in (("R1", 1, 2), ("R2", 2, 1)):
        lab.addr(r, "ios", 1, f"10.0.12.{me}")
        lab.cli(r, "configure terminal", "interface Loopback0", f"ip address {me}.{me}.{me}.{me} 255.255.255.255",
                f"ip route {far}.{far}.{far}.{far} 255.255.255.255 10.0.12.{far}", "router bgp 65001", f"neighbor {far}.{far}.{far}.{far} remote-as 65001", "end")
    lab.run(120)
    state = lambda: [p.state for d in ("R1", "R2") for q in lab.dev(d).processes if q.proto == "bgp" for p in q.peers.values()]
    assert "established" not in state()
    for r, far in (("R1", 2), ("R2", 1)):
        lab.cli(r, "enable", "configure terminal", "router bgp 65001", f"neighbor {far}.{far}.{far}.{far} update-source Loopback0", "end")
    lab.run(120)
    assert state() == ["established"] * 2


C9300 = {"kind": "switch", "device_type_id": "switches:cisco-c9300-48p-access"}


def test_port_channel_takes_the_settings_of_its_members_and_a_deleted_vlan_stops(lab):
    g = "GigabitEthernet1/0/{}".format
    for sw in ("S1", "S2"):
        lab.node(sw, "ios", ips={g(k): [] for k in range(1, 7)}, **C9300)
        lab.cli(sw, "enable", "configure terminal", "vlan 10", "exit", f"interface {g(1)}", "switchport mode access", "switchport access vlan 10",
                "interface range gi1/0/3 - 4", "switchport mode trunk", "interface range gi1/0/5 - 6", "shutdown", "end")
        assert [lab.dev(sw).interfaces[g(k)].enabled for k in (5, 6)] == [False, False]  # a range typed inside a range
    lab.host("A", "10.0.10.10/24")
    lab.host("B", "10.0.10.11/24")
    lab.link("A", "eth0", "S1", g(1))
    lab.link("B", "eth0", "S2", g(1))
    for k in (3, 4):
        lab.link("S1", g(k), "S2", g(k))
    lab.run(60)
    assert lab.ping("A", "10.0.10.11") == 3
    for sw in ("S1", "S2"):
        lab.cli(sw, "enable", "configure terminal", "interface range gi1/0/3 - 4", "channel-group 1 mode active", "end")
    lab.run(60)
    assert lab.ping("A", "10.0.10.11") == 3
    lab.cli("S1", "configure terminal", "no vlan 10", "end")
    assert lab.ping("A", "10.0.10.11") == 0
    lab.cli("S1", "configure terminal", "vlan 10", "end")
    assert lab.ping("A", "10.0.10.11") == 3


def test_ipv6_only_port_static_route_and_dhcp_exclusion_survive_a_rebuild(lab):
    for r in ("R1", "R2"):
        lab.node(r)
    lab.link("R1", port("ios", 1), "R2", port("ios", 1))
    lab.cli("R1", "enable", "configure terminal", "ipv6 unicast-routing", "interface g0/1", "ipv6 address 2001:db8:12::1/64", "no shutdown", "exit",
            "ipv6 route 2001:db8:2::/64 2001:db8:12::2", "interface g0/0", "ip address 10.1.0.1 255.255.255.0", "exit",
            "ip dhcp excluded-address 10.1.0.1 10.1.0.99", "ip dhcp pool LAN", "network 10.1.0.0 255.255.255.0", "default-router 10.1.0.1", "end")
    lab.cli("R2", "enable", "configure terminal", "ipv6 unicast-routing", "interface g0/1", "ipv6 address 2001:db8:12::2/64", "no shutdown",
            "interface lo0", "ipv6 address 2001:db8:2::1/64", "end")
    assert lab.ping("R1", "2001:db8:2::1") == 3
    lab.rebuild()
    assert lab.ping("R1", "2001:db8:2::1") == 3
    assert lab.dev("R1").dhcp_pools[0].excluded == ((1, 99),)


def test_nat_statement_is_removed_with_a_short_interface_name(lab):
    lab.node("R1")
    lab.cli("R1", "enable", "configure terminal", "ip nat inside source list 1 interface g0/1 overload", "no ip nat inside source list 1 interface g0/1 overload", "end")
    assert "ip nat inside source" not in lab.cli("R1", "show running-config")


def test_link_api_refuses_what_cannot_be(lab):
    lab.host("A", "10.0.0.1/24")
    lab.host("B", "10.0.0.2/24")
    ln = lab.link("A", "eth0", "B", "eth0")
    for bad in ({"loss": 5}, {"bandwidth": 0}, {"mtu": 0}, {"delay": -5}):
        assert lab.h.patch(f"/api/links/{ln['id']}", json=bad).status_code == 422, bad
    assert lab.h.post("/api/links", json={"project_id": "nope", "a_iface": "x", "b_iface": "y"}).status_code == 404
    assert lab.h.post("/api/nodes", json={"project_id": "nope", "name": "X", "kind": "host"}).status_code == 404
    a = lab.n["A"]["interfaces"][0]["id"]
    assert lab.h.post("/api/links", json={"project_id": lab.pid, "a_iface": a, "b_iface": a}).status_code == 422
    assert lab.h.patch(f"/api/nodes/{lab.n['B']['id']}", json={"name": "A"}).status_code == 409
    assert lab.h.patch(f"/api/nodes/{lab.n['B']['id']}", json={"name": "B"}).status_code == 200


def test_a_powered_off_device_runs_no_ping(lab):
    lab.host("A", "10.0.0.1/24")
    assert lab.ping("A", "10.0.0.1") == 3
    assert lab.h.post(f"/api/nodes/{lab.n['A']['id']}/power", json={"state": "off"}).status_code == 200
    r = lab.h.post(f"/api/lab/{lab.pid}/ping", json={"src": lab.n["A"]["id"], "dst": "10.0.0.1", "count": 1})
    assert "powered off" in r.text


def test_archive_keeps_what_if_scenarios_and_points_them_at_the_new_ids(lab):
    lab.host("A", "10.0.0.1/24")
    lab.host("B", "10.0.0.2/24")
    ln = lab.link("A", "eth0", "B", "eth0")
    r = lab.h.post(f"/api/projects/{lab.pid}/whatif", json={"name": "cut", "mutations": [{"kind": "link_down", "target_id": ln["id"]}],
                                                            "probes": [{"src": lab.n["A"]["id"], "dst": lab.n["B"]["id"]}]})
    assert r.status_code == 201, r.text
    env = lab.h.get(f"/api/projects/{lab.pid}/archive").json()
    new = lab.h.post("/api/projects/import", json=env).json()
    pid = new.get("id") or new["project"]["id"]
    topo, (got,) = lab.h.get(f"/api/projects/{pid}/topology").json(), lab.h.get(f"/api/projects/{pid}/whatif").json()
    assert got["mutations"][0]["target_id"] == topo["links"][0]["id"] != ln["id"]
    assert {got["probes"][0]["src"], got["probes"][0]["dst"]} == {n["id"] for n in topo["nodes"]}


def test_a_link_runs_at_the_speed_of_its_ports_unless_told_otherwise(lab):
    ends = []
    for n in "AB":
        r = lab.h.post("/api/nodes", json={"project_id": lab.pid, "name": n, "kind": "switch", "nos": "ios", "seed_ports": True}).json()
        ends.append({k: [i["id"] for i in r["interfaces"] if i["type"] == k] for k in ("eth", "sfp", "qsfp")})
    new = lambda k, n=0, **more: lab.h.post("/api/links", json={"project_id": lab.pid, "a_iface": ends[0][k][n], "b_iface": ends[1][k][n], **more}).json()
    assert [new(k)["bandwidth"] for k in ("eth", "sfp", "qsfp")] == [1000, 10_000, 100_000]
    assert new("qsfp", 1, bandwidth=40_000)["bandwidth"] == 40_000


def test_an_old_port_list_from_a_client_does_not_change_what_is_cabled(lab):
    lab.host("A", "10.0.0.1/24")
    lab.host("B", "10.0.0.2/24")
    url = f"/api/nodes/{lab.n['A']['id']}"
    cabled = lambda: lab.h.get(url).json()["interfaces"][0]["peer_link_id"]
    first = lab.link("A", "eth0", "B", "eth0")
    old = lab.h.get(url).json()["interfaces"]
    lab.h.delete(f"/api/links/{first['id']}")
    lab.h.patch(url, json={"interfaces": old})
    assert cabled() is None
    second = lab.link("A", "eth0", "B", "eth0")
    lab.h.patch(url, json={"interfaces": old})
    assert cabled() == second["id"]


@pytest.mark.parametrize("nos, typed", [("ios", ("enable", "configure terminal", "hostname Alpha", "end")), ("junos", ("configure", "set system host-name Alpha", "commit")),
                                        ("fortios", ("config system global", "set hostname Alpha", "end")), ("panos", ("configure", "set deviceconfig system hostname Alpha", "commit"))])
def test_a_rename_or_a_copy_on_the_canvas_reaches_the_console_text(lab, nos, typed):
    pack = next((d.id for d in device_index().values() if nos in ("fortios", "panos") and nos in (d.nos or [])), None)
    new = {"project_id": lab.pid, "name": "R1", "kind": "firewall" if pack else "router", **({"device_type_id": pack} if pack else {"nos": nos, "seed_ports": True})}
    lab.n["R1"] = lab.h.post("/api/nodes", json=new).json()
    node = lambda n: lab.h.get(f"/api/nodes/{lab.n[n]['id']}").json()
    lab.cli("R1", *typed)
    assert node("R1")["name"] == "Alpha"
    lab.n["R2"] = lab.h.post("/api/nodes", json={**new, "name": "Alpha", "intent": node("R1")["intent"]}).json()
    assert lab.h.patch(f"/api/nodes/{lab.n['R1']['id']}", json={"name": "Beta"}).status_code == 200
    for n, name in (("R1", "Beta"), ("R2", lab.n["R2"]["name"])):
        lab.cli(n, "?")
        prompt = lab.h.post(f"/api/lab/{lab.pid}/cli", json={"node": lab.n[n]["id"], "command": ""}).json()["prompt"]
        assert name in prompt and node(n)["name"] == name and "Alpha\n" not in node(n)["intent"]["console_config"] + "\n"


def test_a_port_keeps_the_vlan_settings_of_the_mode_it_is_not_in(lab):
    lab.node("S1", "ios", 2, kind="switch")
    lab.cli("S1", "enable", "configure terminal", f"interface {port('ios', 0)}", "switchport trunk native vlan 20", "switchport trunk allowed vlan 10,20", "end")
    lab.cli("S1", "configure terminal", f"interface {port('ios', 1)}", "switchport access vlan 30", "switchport mode trunk", "end")
    lab.rebuild()
    first, second = (lab.dev("S1").interfaces[port("ios", n)] for n in (0, 1))
    assert (first.vlan_mode, first.native_vlan, first.trunk_vlans) == ("access", 20, {10, 20})
    assert (second.vlan_mode, second.access_vlan) == ("trunk", 30)


def test_a_lab_build_and_an_import_do_not_repeat_slow_work_per_device(lab, monkeypatch, tmp_path):
    from app.api import device_types
    from app.store import MemoryRepository, memory

    for n in range(12):
        lab.node(f"S{n}", kind="switch")
    reads, real = [], device_types._load_pack_overrides
    monkeypatch.setattr(device_types, "_load_pack_overrides", lambda: reads.append(1) or real())
    lab.rebuild()
    assert len(reads) <= 4  # the catalogue is parsed once, not once per device

    writes, store = [], MemoryRepository(tmp_path / "state.json", 0)
    monkeypatch.setattr(memory, "write_private_text", lambda path, text: writes.append(text))
    with store.batch():
        for _ in range(5):
            store._save()
        assert not writes
    assert len(writes) == 1


@pytest.mark.parametrize("second, starts", [("same", False), ("other", True)])
def test_one_engine_per_state_file(tmp_path, second, starts):
    """Two engines on one file: each kept its own copy in memory and the last to save dropped the other's projects."""
    code = ("import sys, time; sys.path[:0] = ['../packaging', '.']; import launcher; launcher.time.sleep = lambda s: None\n"
            "launcher._own_state_file('headless'); launcher._own_state_file('headless'); print('up', flush=True); sys.stdin.read()")
    run = lambda name: subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                        env={**os.environ, "NETGEO_STATE_STORE": str(tmp_path / name)})
    one = run("same")
    assert one.stdout.readline() == "up\n"
    two = run(second)
    out, err = two.communicate("", timeout=60)
    assert (out == "up\n", two.returncode == 0) == (starts, starts), err
    assert starts or "already running" in err
    one.communicate("", timeout=60)
    assert run("same").communicate("", timeout=60)[0] == "up\n"  # free again once the first has ended
