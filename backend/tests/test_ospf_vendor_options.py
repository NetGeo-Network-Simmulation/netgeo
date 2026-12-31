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
