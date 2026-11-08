"""RC3 N3/N4: OSPF passive and the host default gateway reach every dialect's generated config."""
import pytest

from app.models import Interface, Node
from app.services.configgen import render

_IF = [Interface(id="i1", node_id="n", name="ether1", type="eth", ip=["10.0.1.1/24"]),
       Interface(id="i2", node_id="n", name="ether2", type="eth", ip=["10.0.12.1/24"])]
_OSPF = {"enabled": True, "router_id": "1.1.1.1", "passive": ["ether1"],
         "networks": [{"prefix": "10.0.1.0/24", "area": 0}, {"prefix": "10.0.12.0/24", "area": 0}]}


def _node(nos, **intent):
    return Node(id="n", project_id="p", name="R1", nos=nos, interfaces=_IF, intent=intent)


def test_routeros_passive_only_on_passive_template():
    out = render(_node("routeros", ospf=_OSPF), "routeros")
    assert "networks=10.0.1.0/24 passive=yes" in out and "networks=10.0.12.0/24\n" in out


@pytest.mark.parametrize("vendor,needle", [("ios", "passive-interface"), ("eos", "passive-interface"),
                                           ("frr", "passive-interface"), ("vyos", "passive-interface"),
                                           ("junos", " passive")])
def test_passive_other_dialects(vendor, needle):
    assert needle in render(_node(vendor, ospf=_OSPF), vendor)


@pytest.mark.parametrize("vendor,line", [("routeros", "/ip route add dst-address=0.0.0.0/0 gateway=10.0.1.254"),
                                         ("ios", "ip default-gateway 10.0.1.254"), ("eos", "ip route 0.0.0.0/0 10.0.1.254"),
                                         ("frr", "ip route 0.0.0.0/0 10.0.1.254"),
                                         ("vyos", "next-hop '10.0.1.254'"), ("junos", "static route 0.0.0.0/0 next-hop 10.0.1.254"),
                                         ("forgeos", "gateway: 10.0.1.254")])
def test_host_gateway(vendor, line):
    assert line in render(_node(vendor, gateway="10.0.1.254"), vendor)


def test_no_passive_no_gateway_unchanged():
    out = render(_node("routeros", ospf={**_OSPF, "passive": []}), "routeros")
    assert "passive=yes" not in out and "0.0.0.0/0" not in out


_TWO = [Interface(id="i1", node_id="n", name="ether1", type="eth", ip=["10.0.1.1/24", "10.9.9.1/30"])]


@pytest.mark.parametrize("vendor,needle", [("routeros", "address=10.9.9.1/30"), ("ios", "10.9.9.1 255.255.255.252 secondary"),
                                           ("eos", "10.9.9.1/30 secondary"), ("nxos", "10.9.9.1/30 secondary"),
                                           ("iosxr", "10.9.9.1 255.255.255.252 secondary"), ("frr", "ip address 10.9.9.1/30"),
                                           ("junos", "address 10.9.9.1/30"), ("srl", "ipv4 address 10.9.9.1/30"),
                                           ("sros", "ipv4 secondary address 10.9.9.1"), ("forgeos", "10.9.9.1/30")])
def test_every_ipv4_address_of_an_interface_is_rendered(vendor, needle):
    node = Node(id="n", project_id="p", name="R1", nos=vendor, interfaces=_TWO, intent={})
    assert needle in render(node, vendor)


@pytest.mark.parametrize("vendor,needle", [("routeros", "instance add name=o1 "), ("srl", "ospf instance o1 "),
                                           ("iosxr", "router ospf o1"), ("nxos", "router ospf o1"), ("bird", "protocol ospf v2 o1 ")])
def test_ospf_instance_name_is_rendered(vendor, needle):
    node = Node(id="n", project_id="p", name="R1", nos=vendor, interfaces=_IF, intent={"ospf": {**_OSPF, "name": "o1"}})
    assert needle in render(node, vendor)
