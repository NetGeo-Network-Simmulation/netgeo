"""A -48 V load finds its plant by itself: own rack, else a rectifier elsewhere on the site, else the building's DC panel."""
from __future__ import annotations

from app.api.device_types import DeviceType
from app.models import Node, PowerFeed, Rack
from app.services.power_graph import DC_PANEL, implied_dc_feeds
from app.services.rack_power import rack_power

DEV = {
    "sw": DeviceType(id="sw", name="sw", power_watts_idle=300, power_watts_max=480, power_supply={"input": "dc", "count": 2}),
    "ac": DeviceType(id="ac", name="ac", power_watts_idle=100, power_watts_max=200, power_supply={"input": "ac", "count": 1}),
    "rect": DeviceType(id="rect", name="rect", category="power", power_source={"kind": "rectifier-plant", "rated_w": 17500}),
    "pdu": DeviceType(id="pdu", name="pdu", category="power", power_source={"kind": "dc-pdu"}),
}


def rack(rid, domain="ac", site="s"):
    return Rack(id=rid, project_id="p", name=rid.upper(), power_domain=domain, site_id=site)


def node(nid, did, rid, u=1):
    return Node(id=nid, project_id="p", name=nid, device_type_id=did, rack_id=rid, ru_start=u)


def ends(nodes, racks, feeds=()):
    return {f"{f.to_node_id}/{f.to_psu}/{f.side}": f.from_node_id or f.from_utility for f in implied_dc_feeds(nodes, racks, DEV, None, list(feeds))}


def test_a_and_b_come_from_the_rectifiers_of_the_site():
    racks = [rack("r1", "dc"), rack("r2"), rack("r3"), rack("far", site="other")]
    sw, one, two, off = node("sw", "sw", "r1"), node("p1", "rect", "r2"), node("p2", "rect", "r3"), node("p3", "rect", "far")
    assert ends([sw, off], racks) == {"sw/fixed1/A": DC_PANEL, "sw/fixed2/B": DC_PANEL}
    assert ends([sw, one, off], racks) == {"sw/fixed1/A": "p1", "sw/fixed2/B": "p1"}
    assert ends([sw, one, two], racks) == {"sw/fixed1/A": "p1", "sw/fixed2/B": "p2"}


def test_own_plant_comes_first_and_a_drawn_feed_is_kept():
    racks = [rack("r1", "dc"), rack("r2")]
    sw, own, panel, away = node("sw", "sw", "r1"), node("own", "rect", "r1", 5), node("dcdu", "pdu", "r1", 9), node("away", "rect", "r2")
    assert ends([sw, own, away], racks) == {"sw/fixed1/A": "own", "sw/fixed2/B": "own"}
    assert ends([sw, panel, away], racks) == {"dcdu/None/A": "away", "sw/fixed1/A": "dcdu", "sw/fixed2/B": "dcdu"}
    drawn = PowerFeed(id="f", project_id="p", from_node_id="away", to_node_id="sw", to_psu="fixed1")
    assert ends([sw, own, away], racks, [drawn]) == {"sw/fixed2/B": "own"}
    assert ends([node("ac", "ac", "r1"), away], racks) == {}


def test_the_rack_reports_its_supply_by_the_standard():
    racks = [rack("r1", "dc"), rack("r2")]
    nodes = [node("sw", "sw", "r1"), node("p1", "rect", "r2")]
    out = rack_power(racks[0], nodes, DEV, {}, [], racks)
    assert [(s["side"], s["source"], s["rack"]) for s in out["dc_supply"]] == [("A", "p1", "R2"), ("B", "p1", "R2")]
    s = out["dc_supply"][0]
    assert (s["load_w"], s["load_a"], s["protection_min_a"], s["worst_a"]) == (480.0, 10.0, 15.0, 11.85)   # 480 W: 48 V, 1.5 x, 40.5 V
    assert [w["code"] for w in out["warnings"]].count("single_point_of_failure") == 1   # both sides on one plant
    plant = rack_power(racks[1], nodes, DEV, {}, [], racks)
    assert plant["nodes"][0]["power_source"]["max"]["load_w" if "load_w" in plant["nodes"][0]["power_source"]["max"] else "p_out_w"] == 480.0


def test_an_ac_device_beside_a_dc_one_is_not_called_unfed():
    racks = [rack("r1", "mixed"), rack("r2")]
    out = rack_power(racks[0], [node("sw", "sw", "r1"), node("srv", "ac", "r1", 3), node("p1", "rect", "r2")], DEV, {}, [], racks)
    assert "node_unfed" not in [w["code"] for w in out["warnings"]]
    assert out["totals"]["max_w"] == 680
