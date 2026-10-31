"""Power feed graph (PWR-2a): N / N+1 / 2N, single points of failure, and the failure simulation."""
from __future__ import annotations

import pytest

from app.exceptions.base import AppException
from app.services.power_source import runtime
from app.services.rack_power import project_failure, project_graph
from tests.power_graph_support import (
    CAT,
    RUNTIME,
    ats,
    devices,
    feed,
    node,
    pdu,
    server,
    ups,
)

HOP_400 = 400 / 0.95 + 20
DEVS = devices(ups(), ups("p:ups500", rated_w=500), pdu(), ats(), server(), server("p:one", psus=1), server("p:three", psus=3),
               server("p:big", typical=500, max_w=800, psus=2))


def graph(nodes, feeds, devs=DEVS):
    return project_graph(nodes, feeds, devs, CAT)


def verdict(g, nid):
    return g["nodes"][nid]["redundancy"]


def two_ups(ups_dev="p:ups"):
    ns = [node("ua", ups_dev, ru=1), node("ub", ups_dev, ru=3), node("s1", "p:srv", psus=2, ru=10), node("s2", "p:srv", psus=2, ru=12)]
    feeds = [feed("pa", "utility:PLN-A", "ua"), feed("pb", "utility:PLN-B", "ub", "B"),
             feed("a1", "ua", "s1", to_psu="psu1"), feed("a2", "ua", "s2", to_psu="psu1"),
             feed("b1", "ub", "s1", "B", to_psu="psu2"), feed("b2", "ub", "s2", "B", to_psu="psu2")]
    return ns, feeds


def ids(items):
    return {i["node_id"] for i in items}


# --- redundancy -------------------------------------------------------------------------------------------------------
def test_independent_a_and_b_paths_are_2n():
    g = graph(*two_ups())
    v = verdict(g, "s1")
    assert (v["status"], v["feeds"], v["spof"], v["single_fed"]) == ("2N", 2, False, False) and v["sides"] == {"A": 1, "B": 1}


def test_three_independent_feeds_are_n_plus_1_and_one_feed_is_n():
    ns = [node("ua", "p:ups"), node("ub", "p:ups", ru=3), node("t", "p:three", psus=3, ru=5), node("o", "p:one", psus=1, ru=7)]
    g = graph(ns, [feed("a", "ua", "t"), feed("b", "ub", "t", "B"), feed("c", "ua", "t", "A"), feed("d", "ub", "o", "B")])
    assert verdict(g, "t")["status"] == "N+1" and not verdict(g, "t")["spof"]
    assert verdict(g, "o") == {**verdict(g, "o"), "status": "N", "single_fed": True, "spof": False}


def test_two_psus_on_the_same_ups_are_a_single_point_of_failure_even_via_two_pdus():
    ns = [node("u", "p:ups"), node("p1", "p:pdu", ru=3), node("p2", "p:pdu", ru=5), node("s", "p:srv", psus=2, ru=10)]
    feeds = [feed("g", "utility:PLN", "u"), feed("x1", "u", "p1", from_outlet="iec-c19"), feed("x2", "u", "p2", "B", from_outlet="iec-c19"),
             feed("y1", "p1", "s", to_psu="psu1"), feed("y2", "p2", "s", "B", to_psu="psu2")]
    v = verdict(graph(ns, feeds), "s")
    assert v["spof"] is True and v["status"] == "N" and v["nominal"] == "2N"          # wired as A/B, but not independent
    assert [x["id"] for x in v["spof_nodes"]] == ["u", "utility:PLN"]                  # nearest first
    assert [x["kind"] for x in v["spof_nodes"]] == ["ups", "utility"]


def test_a_shared_utility_alone_is_a_spof_when_the_upses_are_separate():
    ns, feeds = two_ups()
    feeds[1] = feed("pb", "utility:PLN-A", "ub", "B")
    v = verdict(graph(ns, feeds), "s1")
    assert v["spof"] and [x["id"] for x in v["spof_nodes"]] == ["utility:PLN-A"] and v["status"] == "N"


def test_an_ats_with_two_utilities_is_2n_at_its_inlets_and_its_load_is_single_fed():
    ns = [node("sw", "p:ats"), node("s", "p:one", psus=1, ru=5)]
    g = graph(ns, [feed("a", "utility:PLN", "sw"), feed("b", "utility:GEN", "sw", "B"), feed("o", "sw", "s")])
    assert verdict(g, "sw")["status"] == "2N" and verdict(g, "s")["status"] == "N" and verdict(g, "s")["single_fed"]


def test_psu_ratings_cap_the_verdict():
    ns = [node("ua", "p:ups"), node("ub", "p:ups", ru=3), node("b", "p:big", psus=2, ru=5, part="PSU-300"),
          node("c", "p:big", psus=2, ru=8)]
    feeds = [feed("a", "ua", "b", to_psu="psu1"), feed("b", "ub", "b", "B", to_psu="psu2"),
             feed("c", "ua", "c", to_psu="psu1"), feed("d", "ub", "c", "B", to_psu="psu2")]
    g = graph(ns, feeds)
    assert verdict(g, "b")["status"] == "N" and verdict(g, "b")["nominal"] == "2N" and verdict(g, "b")["capacity_limited"]   # 2 x 300 W < 800 W
    assert verdict(g, "c")["status"] == "2N" and not verdict(g, "c")["capacity_limited"]                                    # 2 x 1000 W


# --- failure simulation -----------------------------------------------------------------------------------------------
def fail(ns, wiring, **failed):
    return project_failure(ns, wiring, DEVS, CAT, {"nodes": [], "feeds": [], "utilities": [], **failed})


def unit(sim, nid):
    return next(u for u in sim["units"] if u["node_id"] == nid)


def test_failing_one_ups_leaves_the_servers_single_fed_and_doubles_the_other():
    sim = fail(*two_ups(), nodes=["ua"])
    assert ids(sim["lost_power"]) == {"ua"} and ids(sim["single_fed"]) == {"s1", "s2"} and sim["on_battery"] == []
    assert unit(sim, "ub")["load_w"] == {"typical": 600, "max": 800}
    assert unit(sim, "ub")["runtime_min"]["max"] == runtime(RUNTIME, 3000, 800, 0)["runtime_min"]
    assert sim["overloaded"] == [] and (sim["powered"], sim["total"]) == (3, 4)


def test_the_surviving_ups_can_be_pushed_past_its_rating():
    sim = fail(*two_ups("p:ups500"), nodes=["ua"])                  # 400 W each is fine, 800 W on a 500 W unit is not
    assert [(w["node_id"], w["basis"], w["load_w"], w["rated_w"]) for w in sim["overloaded"]] == \
        [("ub", "typical", 600.0, 500), ("ub", "max", 800.0, 500)]


def test_losing_a_utility_puts_that_ups_on_battery_and_the_servers_stay_on_mains_via_the_other_side():
    sim = fail(*two_ups(), utilities=["PLN-A"])
    assert [b["node_id"] for b in sim["on_battery"]] == ["ua"] and sim["lost_power"] == [] and sim["single_fed"] == []
    ua = unit(sim, "ua")
    assert ua["on_battery"] and ua["load_w"]["max"] == 400                                  # still carries its half
    assert sim["on_battery"][0]["hold_min"] == {"typical": runtime(RUNTIME, 3000, 300, 0)["runtime_min"],
                                                "max": runtime(RUNTIME, 3000, 400, 0)["runtime_min"]}


def test_losing_both_utilities_runs_everything_on_battery_for_the_ups_runtime():
    sim = fail(*two_ups(), utilities=["PLN-A", "PLN-B"])
    held = {b["node_id"]: b["hold_min"]["max"] for b in sim["on_battery"]}
    assert set(held) == {"ua", "ub", "s1", "s2"} and set(held.values()) == {runtime(RUNTIME, 3000, 400, 0)["runtime_min"]}
    assert sim["lost_power"] == []


def test_losing_both_upses_or_a_single_psu_feed():
    assert ids(fail(*two_ups(), nodes=["ua", "ub"])["lost_power"]) == {"ua", "ub", "s1", "s2"}
    one = fail(*two_ups(), feeds=["a1"])
    assert ids(one["single_fed"]) == {"s1"} and one["lost_power"] == []
    assert unit(one, "ub")["load_w"]["max"] == 600 and unit(one, "ua")["load_w"]["max"] == 200         # s1 moved wholly to B


def test_a_ups_chain_adds_up_its_runtimes_and_a_dead_ups_without_bypass_drops_its_load():
    ns = [node("u1", "p:ups"), node("u2", "p:ups", ru=3), node("s", "p:one", psus=1, ru=7)]
    feeds = [feed("w", "utility:PLN", "u1"), feed("x", "u1", "u2", from_outlet="iec-c19"), feed("y", "u2", "s")]
    sim = fail(ns, feeds, utilities=["PLN"])
    first, second = runtime(RUNTIME, 3000, HOP_400, 0)["runtime_min"], runtime(RUNTIME, 3000, 400, 0)["runtime_min"]
    assert {b["node_id"]: b["hold_min"]["max"] for b in sim["on_battery"]} == {
        "u1": round(first, 2), "u2": round(first + second, 2), "s": round(first + second, 2)}
    assert ids(fail(ns, feeds, nodes=["u2"])["lost_power"]) == {"u2", "s"}


def test_an_ats_falls_back_to_the_other_source():
    ns = [node("sw", "p:ats"), node("s", "p:one", psus=1, ru=5)]
    feeds = [feed("a", "utility:PLN", "sw"), feed("b", "utility:GEN", "sw", "B"), feed("o", "sw", "s")]
    assert fail(ns, feeds, utilities=["PLN"])["lost_power"] == []
    assert ids(fail(ns, feeds, utilities=["PLN", "GEN"])["lost_power"]) == {"sw", "s"}
    g = project_graph(ns, feeds, DEVS, CAT)
    assert g["feeds"]["b"]["state"] == "standby"


def test_unknown_failure_target_is_refused():
    ns, feeds = two_ups()
    with pytest.raises(AppException) as exc:
        fail(ns, feeds, nodes=["ghost"])
    assert exc.value.code == "unknown_failure_target" and exc.value.status_code == 404
