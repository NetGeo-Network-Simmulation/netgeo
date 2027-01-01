"""OSPF settings of RouterOS and Junos that used to be stored only, checked against an IOS neighbour through the real REST API."""
from __future__ import annotations

import re

import pytest

from tests.test_qa_2026_12_28 import Lab, port


def pair(nos, ios=(), far=()):
    """R1 (``nos``) -- R2 (IOS), OSPF area 0 between them; ``ios`` = extra lines of R2's port, ``far`` = R1's lines."""
    lab = Lab()
    lab.n["R1"] = lab.h.post("/api/nodes", json={"project_id": lab.pid, "name": "R1", "kind": "router", "nos": nos, "seed_ports": True}).json()
    p = [i["name"] for i in lab.n["R1"]["interfaces"]][:2]
    lab.node("R2", "ios")
    lab.host("H", "10.9.0.5/24", "10.9.0.1")
    lab.link("R1", p[0], "R2", port("ios", 0))
    lab.link("H", "eth0", "R1", p[1])
    lab.cli("R2", "enable", "configure terminal", f"interface {port('ios', 0)}", "ip address 10.0.0.2 255.255.255.0", "no shutdown", *ios, "exit",
            "router ospf 1", "network 10.0.0.0 0.0.0.255 area 0", "end")
    lab.cli("R1", *(x.replace("{0}", p[0]).replace("{1}", p[1]) for x in far))
    lab.run(60)
    return lab


def learnt(lab, prefix="10.9.0.0/24"):
    return next((r.metric for r in lab.dev("R2").routes if r.source == "ospf" and str(r.prefix) == prefix), None)


ROS = ["/ip address add address=10.0.0.1/24 interface={0}", "/ip address add address=10.9.0.1/24 interface={1}",
       "/routing ospf instance add name=o router-id=1.1.1.1", "/routing ospf area add name=b instance=o area-id=0.0.0.0"]
JUNOS = ["configure", "set interfaces {0} unit 0 family inet address 10.0.0.1/24", "set interfaces {1} unit 0 family inet address 10.9.0.1/24",
         "set protocols ospf area 0 interface {0}.0"]


def test_routeros_cost_and_timers_are_per_interface():
    lab = pair("routeros", ["ip ospf hello-interval 5"], [*ROS, "/routing ospf interface-template add area=b interfaces={1} cost=30 passive",
                                                          "/routing ospf interface-template add area=b interfaces={0} hello-interval=5s dead-interval=20s"])
    assert learnt(lab) == 31
    lab.rebuild()
    lab.run(60)
    assert learnt(lab) == 31


@pytest.mark.parametrize("key, routes", [("s3cret", 2), ("other", None)])
def test_routeros_md5_needs_the_same_key(key, routes):
    lab = pair("routeros", ["ip ospf authentication message-digest", "ip ospf message-digest-key 1 md5 s3cret"],
               [*ROS, f"/routing ospf interface-template add area=b networks=10.0.0.0/8 auth=md5 auth-id=1 auth-key={key}"])
    assert learnt(lab) == routes
    lab.rebuild()
    lab.run(60)
    assert learnt(lab) == routes


@pytest.mark.parametrize("nos, plain, announce", [
    ("routeros", [*ROS, "/routing ospf interface-template add area=b interfaces={0}"], ["/routing ospf instance set [find name=o] redistribute=connected"]),
    ("junos", [*JUNOS, "commit and-quit"], ["configure", "set policy-options policy-statement OUT term d from protocol direct",
                                            "set policy-options policy-statement OUT term d then accept", "set protocols ospf export OUT", "commit and-quit"])])
def test_connected_networks_are_announced_when_asked(nos, plain, announce):
    lab = pair(nos, (), plain)
    assert learnt(lab, "10.0.0.0/24") is None and learnt(lab) is None
    lab.cli("R1", *announce)
    lab.run(30)
    assert learnt(lab) is not None and lab.ping("R2", "10.9.0.5") == 3
    lab.rebuild()
    lab.run(60)
    assert learnt(lab) is not None


def test_routeros_place_before_puts_the_rule_first():
    lab = pair("routeros", (), [*ROS, "/ip firewall filter add chain=forward action=drop"])
    assert lab.ping("R2", "10.9.0.1") == 0  # no route to it yet, only here to build the lab
    lab.cli("R2", "enable", "configure terminal", "ip route 10.9.0.0 255.255.255.0 10.0.0.1", "end")
    assert lab.ping("R2", "10.9.0.5") == 0
    lab.cli("R1", "/ip firewall filter add chain=forward action=accept protocol=icmp place-before=0")
    assert lab.ping("R2", "10.9.0.5") == 3
    assert "no such item" in lab.cli("R1", "/ip firewall filter add chain=forward action=accept place-before=9")


def test_ios_neighbor_table_names_the_role_and_the_time_left():
    lab = pair("routeros", (), [*ROS, "/routing ospf interface-template add area=b networks=10.0.0.0/8"])
    assert re.search(r"1\.1\.1\.1 +1 +FULL/  - +00:00:3\d +10\.0\.0\.1 ", lab.cli("R2", "show ip ospf neighbor"))  # a plain wire: no election
    lan = Lab()
    for n in (1, 2, 3):
        lan.node(f"R{n}")
    lan.node("SW", ports=4, kind="switch")
    for n in (1, 2, 3):
        lan.link(f"R{n}", port("ios", 0), "SW", port("ios", n))
    for n in (1, 2, 3):
        lan.cli(f"R{n}", "enable", "configure terminal", f"interface {port('ios', 0)}", f"ip address 10.0.0.{n} 255.255.255.0", "no shutdown", "exit",
                "router ospf 1", "network 10.0.0.0 0.0.0.255 area 0", "end")
    lan.run(120)
    roles = [re.findall(r"(?:FULL|2WAY)/(\w+)", lan.cli(f"R{n}", "show ip ospf neighbor")) for n in (1, 2, 3)]
    assert sorted(map(sorted, roles)) == [["BDR", "DR"], ["BDR", "DROTHER"], ["DR", "DROTHER"]]


# the ABR's lines for area 1: {S} = its stub statement(s), {R} = a range over its networks
ABR = {
    "ios": (["enable", "configure terminal", "interface {0}", "ip address 10.0.0.1 255.255.255.0", "no shutdown", "interface {1}", "ip address 10.1.0.1 255.255.255.0",
             "no shutdown", "exit", "router ospf 1", "network 10.0.0.0 0.0.0.255 area 0", "network 10.1.0.0 0.0.255.255 area 1", "end"],
            {"stub": ["enable", "configure terminal", "router ospf 1", "area 1 stub", "end"],
             "closed": ["enable", "configure terminal", "router ospf 1", "area 1 stub no-summary", "end"],
             "range": ["enable", "configure terminal", "router ospf 1", "area 1 range 10.1.0.0 255.255.0.0", "end"]}),
    "frr": (["configure terminal", "interface {0}", "ip address 10.0.0.1/24", "interface {1}", "ip address 10.1.0.1/24", "exit",
             "router ospf", "network 10.0.0.0/24 area 0", "network 10.1.0.0/16 area 1", "end"],
            {"stub": ["configure terminal", "router ospf", "area 1 stub", "end"], "closed": ["configure terminal", "router ospf", "area 1 stub no-summary", "end"],
             "range": ["configure terminal", "router ospf", "area 1 range 10.1.0.0/16", "end"]}),
    "iosxr": (["configure", "interface {0}", "ipv4 address 10.0.0.1 255.255.255.0", "no shutdown", "interface {1}", "ipv4 address 10.1.0.1 255.255.255.0", "no shutdown",
               "router ospf 1", "area 0", "interface {0}", "exit", "exit", "area 1", "interface {1}", "commit", "end"],
              {"stub": ["configure", "router ospf 1", "area 1", "stub", "commit", "end"], "closed": ["configure", "router ospf 1", "area 1", "stub no-summary", "commit", "end"],
               "range": ["configure", "router ospf 1", "area 1", "range 10.1.0.0/16", "commit", "end"]}),
    "vrp": (["system-view", "interface {0}", "ip address 10.0.0.1 24", "quit", "interface {1}", "ip address 10.1.0.1 24", "quit",
             "ospf 1", "area 0", "network 10.0.0.0 0.0.0.255", "quit", "area 1", "network 10.1.0.0 0.0.255.255", "return"],
            {"stub": ["system-view", "ospf 1", "area 1", "stub", "return"], "closed": ["system-view", "ospf 1", "area 1", "stub no-summary", "return"],
             "range": ["system-view", "ospf 1", "area 1", "abr-summary 10.1.0.0 255.255.0.0", "return"]}),
    "junos": (["configure", "set interfaces {0} unit 0 family inet address 10.0.0.1/24", "set interfaces {1} unit 0 family inet address 10.1.0.1/24",
               "set protocols ospf area 0 interface {0}.0", "set protocols ospf area 1 interface {1}.0", "commit and-quit"],
              {"stub": ["configure", "set protocols ospf area 1 stub default-metric 1", "commit and-quit"],
               "closed": ["configure", "set protocols ospf area 1 stub no-summaries", "set protocols ospf area 1 stub default-metric 1", "commit and-quit"],
               "range": ["configure", "set protocols ospf area 1 area-range 10.1.0.0/16", "commit and-quit"]}),
    "routeros": (["/ip address add address=10.0.0.1/24 interface={0}", "/ip address add address=10.1.0.1/24 interface={1}", "/routing ospf instance add name=o router-id=9.9.9.9",
                  "/routing ospf area add name=b instance=o area-id=0.0.0.0", "/routing ospf area add name=one instance=o area-id=0.0.0.1",
                  "/routing ospf interface-template add area=b interfaces={0}", "/routing ospf interface-template add area=one interfaces={1}"],
                 {"stub": ["/routing ospf area set [find name=one] type=stub"], "closed": ["/routing ospf area set [find name=one] type=stub no-summaries=yes"]}),
}


class Areas(Lab):
    """R0 (IOS, area 0, redistributes 172.31.0.0/16 and has 10.0.9.0/24) -- ABR (``nos``) -- R1 (IOS, area 1, 10.1.1.0/24 and 10.1.2.0/24)."""

    def __init__(self, nos):
        super().__init__()
        base, self.more = ABR[nos]
        self.n["ABR"] = self.h.post("/api/nodes", json={"project_id": self.pid, "name": "ABR", "kind": "router", "nos": nos, "seed_ports": True}).json()
        p = [i["name"] for i in self.n["ABR"]["interfaces"]][:2]
        self.node("R0", "ios")
        self.node("R1", "ios")
        self.link("ABR", p[0], "R0", port("ios", 0))
        self.link("ABR", p[1], "R1", port("ios", 0))
        self.cli("ABR", *(x.replace("{0}", p[0]).replace("{1}", p[1]) for x in base))
        self.cli("R0", "enable", "configure terminal", f"interface {port('ios', 0)}", "ip address 10.0.0.2 255.255.255.0", "no shutdown",
                 "interface Loopback9", "ip address 10.0.9.1 255.255.255.0", "exit", "ip route 172.31.0.0 255.255.0.0 10.0.9.2",
                 "router ospf 1", "network 10.0.0.0 0.0.255.255 area 0", "redistribute static subnets", "end")
        self.cli("R1", "enable", "configure terminal", f"interface {port('ios', 0)}", "ip address 10.1.0.2 255.255.255.0", "no shutdown",
                 "interface Loopback1", "ip address 10.1.1.1 255.255.255.0", "interface Loopback2", "ip address 10.1.2.1 255.255.255.0", "exit",
                 "router ospf 1", "network 10.1.0.0 0.0.255.255 area 1", "end")
        self.run(80)

    def ospf(self, name):
        """What OSPF installed, without the two transit networks; a loopback may be announced as a host route."""
        found = {str(r.prefix) for r in self.dev(name).routes if r.source == "ospf"} - {"10.0.0.0/24", "10.1.0.0/24"}
        return {re.sub(r"\.1/32$", ".0/24", x) for x in found}


@pytest.mark.parametrize("nos", ABR)
def test_stub_totally_stub_and_range(nos):
    lab = Areas(nos)
    assert lab.ospf("R1") == {"10.0.9.0/24", "172.31.0.0/16"}
    lab.cli("ABR", *lab.more["stub"])
    lab.run(80)
    assert lab.ospf("R1") == set()  # only one end is stub: no adjacency (RFC 2328 10.5)
    lab.cli("R1", "enable", "configure terminal", "router ospf 1", "area 1 stub", "end")
    lab.run(80)
    assert lab.ospf("R1") == {"10.0.9.0/24", "0.0.0.0/0"}
    lab.cli("ABR", *lab.more["closed"])
    lab.run(80)
    assert lab.ospf("R1") == {"0.0.0.0/0"}
    lab.rebuild()
    lab.run(80)
    assert lab.ospf("R1") == {"0.0.0.0/0"}
    assert lab.ospf("R0") == {"10.1.1.0/24", "10.1.2.0/24"}
    if "range" in lab.more:
        lab.cli("ABR", *lab.more["range"])
        lab.run(80)
        assert lab.ospf("R0") == {"10.1.0.0/16"}


def test_an_abr_tells_one_leaf_area_about_another():
    lab = Areas("ios")
    lab.node("R2", "ios")
    lab.link("ABR", [i["name"] for i in lab.n["ABR"]["interfaces"]][2], "R2", port("ios", 0))
    third = [i["name"] for i in lab.n["ABR"]["interfaces"]][2]
    lab.cli("ABR", "enable", "configure terminal", f"interface {third}", "ip address 10.2.0.1 255.255.255.0", "no shutdown", "exit",
            "router ospf 1", "network 10.2.0.0 0.0.0.255 area 2", "end")
    lab.cli("R2", "enable", "configure terminal", f"interface {port('ios', 0)}", "ip address 10.2.0.2 255.255.255.0", "no shutdown", "exit",
            "router ospf 1", "network 10.2.0.0 0.0.0.255 area 2", "end")
    lab.run(100)
    assert {"10.1.1.0/24", "10.1.2.0/24", "10.0.9.0/24", "172.31.0.0/16"} <= lab.ospf("R2")


def test_a_changed_process_takes_back_what_the_old_one_announced():
    """Taking an area off its ABR starts a new process; the neighbour kept the old summaries for good."""
    lab = Areas("ios")
    assert lab.ospf("R0") == {"10.1.1.0/24", "10.1.2.0/24"}
    lab.cli("ABR", "enable", "configure terminal", "router ospf 1", "no network 10.1.0.0 0.0.255.255 area 1", "end")
    lab.run(80)
    assert {str(r.prefix) for r in lab.dev("R0").routes if r.source == "ospf"} == set()
