"""#24: IPv6 survives config import, and the pre-run OSPF lint flags pairs that never reach Full."""
from __future__ import annotations

from app.models import Interface, Link, Node, Project, Topology
from app.services.configimport import infer_links, parse_ios, parse_routeros
from app.services.ospf_lint import ospf_mismatches

_IOS_V6 = """
hostname R1
interface GigabitEthernet0/0
 ip address 10.0.0.1 255.255.255.0
 ipv6 address 2001:DB8:0:1::1/64
 ipv6 address FE80::1 link-local
 ipv6 address 2001:db8:0:9::/64 eui-64
interface GigabitEthernet0/1
 ipv6 address fe80::2/64
ipv6 route 2001:db8:99::/48 2001:db8:0:1::2
ipv6 route ::/0 GigabitEthernet0/0
"""

_ROS_V6 = """
/ipv6 address
add address=2001:db8:0:1::2/64 interface=ether1
add address=fe80::5/64 interface=ether2
/ipv6 route
add dst-address=2001:db8:77::/48 gateway=2001:db8:0:1::1
add gateway=2001:db8:0:1::1
/system identity
set name=MT1
"""


def test_ios_ipv6_addresses_and_routes_are_imported():
    p = parse_ios(_IOS_V6)
    g0 = next(i for i in p["interfaces"] if i["name"] == "GigabitEthernet0/0")
    assert g0["ip"] == ["10.0.0.1/24", "2001:db8:0:1::1/64"]  # link-local and eui-64 skipped
    g1 = next(i for i in p["interfaces"] if i["name"] == "GigabitEthernet0/1")
    assert g1["ip"] == []
    assert {"prefix": "2001:db8:99::/48", "next_hop": "2001:db8:0:1::2"} in p["static_routes"]
    assert {"prefix": "::/0", "next_hop": "GigabitEthernet0/0"} in p["static_routes"]


def test_routeros_ipv6_and_v6_link_inference():
    p = parse_routeros(_ROS_V6)
    assert p["interfaces"] == [{"name": "ether1", "ip": ["2001:db8:0:1::2/64"]}]
    assert {"prefix": "2001:db8:77::/48", "next_hop": "2001:db8:0:1::1"} in p["static_routes"]
    assert {"prefix": "::/0", "next_hop": "2001:db8:0:1::1"} in p["static_routes"]
    ios = parse_ios(_IOS_V6)
    entries = [("a", "r1", c) for c in ios["interfaces"][0]["ip"] if ":" in c] + [("b", "mt1", "2001:db8:0:1::2/64")]
    assert infer_links(entries) == [("a", "b")]


def _node(nid, ospf, ip="10.0.0.{}/24"):
    return Node(id=nid, project_id="p", name=nid.upper(), kind="router",
                interfaces=[Interface(id=f"{nid}:e0", node_id=nid, name="eth0", ip=[ip.format(nid[-1])])],
                intent={"ospf": {"enabled": True, **ospf}})


def _topo(a, b):
    return Topology(project=Project(id="p", name="p"), nodes=[a, b], links=[Link(id="l1", project_id="p", a_iface="r1:e0", b_iface="r2:e0")])


def _titles(topo):
    return sorted(f["title"] for f in ospf_mismatches(topo))


def test_clean_pair_has_no_findings():
    assert _titles(_topo(_node("r1", {"areas": {"eth0": 0}}), _node("r2", {}))) == []  # missing entry = area 0


def test_each_mismatch_is_flagged():
    a = _node("r1", {"areas": {"eth0": 1}, "hello": 1, "router_id": "1.1.1.1"})
    b = _node("r2", {"areas": {"eth0": 0}, "router_id": "1.1.1.1"}, ip="10.9.9.2/24")
    assert _titles(_topo(a, b)) == ["Duplicate OSPF router-id", "OSPF area mismatch",
                                    "OSPF hello/dead interval mismatch", "OSPF neighbors on different subnets"]


def test_dead_defaults_to_four_hellos_and_one_sided_cases():
    assert _titles(_topo(_node("r1", {"hello": 5}), _node("r2", {"hello": 5, "dead": 20}))) == []
    assert _titles(_topo(_node("r1", {"ifaces": ["lo0"]}), _node("r2", {}))) == ["OSPF enabled on one side only"]
    assert _titles(_topo(_node("r1", {"passive": ["eth0"]}), _node("r2", {}))) == ["OSPF passive on one side"]
    plain = _node("r2", {})
    plain.intent = {}
    assert _titles(_topo(_node("r1", {}), plain)) == []  # no OSPF there: nothing to lint


async def test_lint_endpoint(client):
    pid = (await client.post("/api/projects", json={"name": "lint"})).json()["id"]
    assert (await client.get(f"/api/projects/{pid}/lint/ospf")).json() == []
    assert (await client.get("/api/projects/nope/lint/ospf")).status_code == 404
