"""Power feed graph (PWR-2a): load propagation against hand-computed values, and the two-UPS double-count regression.

Numbers: the synthetic UPS has a flat 95 % curve and 20 W idle loss, so one hop is ``P_in = P_out / 0.95 + 20`` and its loss heat
``0.05 * P_out + 20``. A server draws 300 W typical / 400 W max.
"""
from __future__ import annotations

import pytest

from app.services.power_graph import analyze
from app.services.power_source import runtime
from app.services.rack_power import project_graph, rack_power

from tests.power_graph_support import CAT, RACK, RUNTIME, ats, devices, feed, node, pdu, server, ups

HOP_400 = 400 / 0.95 + 20            # 441.0526...: a UPS delivering 400 W draws this
HOP_441 = HOP_400 / 0.95 + 20        # 484.2659...: a second UPS in front of the first
DEVS = devices(ups(), pdu(), ats(), server(), server("p:one", psus=1), server("p:aa", psus=2, policy="active-standby"),
               server("p:three", psus=3), server("p:big", typical=500, max_w=800, psus=2))


def graph(nodes, feeds, devs=DEVS, **kw):
    return project_graph(nodes, feeds, devs, CAT, **kw)


def test_one_hop_inflates_the_load_by_the_efficiency_and_idle_loss():
    ns = [node("u", "p:ups"), node("s", "p:one", psus=1, ru=5)]
    g = graph(ns, [feed("a", "utility:PLN", "u"), feed("b", "u", "s")])
    assert g["nodes"]["s"]["max"]["p_in_w"] == 400 and g["nodes"]["s"]["typical"]["p_in_w"] == 300
    u = g["nodes"]["u"]
    assert u["max"]["p_out_w"] == 400 and u["max"]["p_in_w"] == pytest.approx(HOP_400, abs=1e-3)
    assert u["typical"]["p_in_w"] == pytest.approx(300 / 0.95 + 20, abs=1e-3)
    assert u["max"]["heat_w"] == pytest.approx(0.05 * 400 + 20) and u["state"] == "mains"
    assert g["utilities"]["utility:PLN"]["max"] == pytest.approx(HOP_400, abs=1e-3)      # what the grid delivers
    assert g["feeds"]["a"]["max"] == pytest.approx(HOP_400, abs=1e-3) and g["feeds"]["b"]["max"] == 400


def test_hops_compound_and_a_pdu_passes_power_through():
    ns = [node("u1", "p:ups"), node("u2", "p:ups", ru=3), node("pd", "p:pdu", ru=5), node("s", "p:one", psus=1, ru=7)]
    g = graph(ns, [feed("w", "utility:PLN", "u1"), feed("x", "u1", "u2", from_outlet="iec-c19"), feed("y", "u2", "pd", from_outlet="iec-c19"),
                   feed("z", "pd", "s")])
    assert g["nodes"]["pd"]["max"]["p_in_w"] == 400 == g["nodes"]["pd"]["max"]["p_out_w"]
    assert g["nodes"]["u2"]["max"]["p_in_w"] == pytest.approx(HOP_400, abs=1e-3)
    assert g["nodes"]["u1"]["max"]["p_out_w"] == pytest.approx(HOP_400, abs=1e-3)
    assert g["nodes"]["u1"]["max"]["p_in_w"] == pytest.approx(HOP_441, abs=1e-3)
    assert g["utilities"]["utility:PLN"]["max"] == pytest.approx(HOP_441, abs=1e-3)
    assert g["nodes"]["u1"]["max"]["heat_w"] == pytest.approx(0.05 * HOP_400 + 20, abs=1e-3)


def test_active_active_splits_equally_and_a_missing_feed_leaves_the_survivor_the_whole_load():
    ns = [node("ua", "p:ups"), node("ub", "p:ups", ru=3), node("s", "p:srv", psus=2, ru=5)]
    both = graph(ns, [feed("a", "ua", "s", to_psu="psu1"), feed("b", "ub", "s", "B", to_psu="psu2")])
    assert both["feeds"]["a"]["max"] == both["feeds"]["b"]["max"] == 200 and both["feeds"]["a"]["typical"] == 150
    one = graph(ns, [feed("a", "ua", "s", to_psu="psu1")])
    assert one["feeds"]["a"]["max"] == 400 and one["nodes"]["s"]["redundancy"]["single_fed"] is True


def test_active_standby_loads_the_preferred_side_only_and_n_plus_1_shares_equally():
    ns = [node("ua", "p:ups"), node("ub", "p:ups", ru=3), node("s", "p:aa", psus=2, ru=5), node("t", "p:three", psus=3, ru=7)]
    g = graph(ns, [feed("a", "ua", "s"), feed("b", "ub", "s", "B")])
    assert (g["feeds"]["a"]["max"], g["feeds"]["b"]["max"]) == (400, 0)
    assert g["feeds"]["b"]["state"] == "standby" and g["nodes"]["ub"]["max"]["p_out_w"] == 0
    nplus = graph(ns, [feed("a", "ua", "t"), feed("b", "ub", "t", "B"), feed("c", "ua", "t", "B")])   # three feeds, 400 W
    assert [round(f["max"], 3) for f in nplus["feeds"].values()] == [133.333] * 3


def test_an_ats_takes_side_a_and_falls_back_to_b():
    ns = [node("sw", "p:ats"), node("s", "p:one", psus=1, ru=5)]
    feeds = [feed("a", "utility:PLN", "sw"), feed("b", "utility:GEN", "sw", "B"), feed("o", "sw", "s")]
    g = graph(ns, feeds)
    assert g["feeds"]["a"]["max"] == 400 and g["feeds"]["b"]["max"] == 0 and g["feeds"]["b"]["state"] == "standby"
    assert g["nodes"]["sw"]["policy"] == "active-standby"


def test_unknown_efficiency_is_a_lower_bound_and_flows_upstream():
    bare = ups("p:bare").model_copy(update={"power_source": {"kind": "ups", "rated_w": 3000, "inlets": [{"type": "iec-c20", "count": 1}],
                                                                 "outlets": [{"type": "iec-c13", "count": 4}]}})
    ns = [node("u", "p:bare"), node("s", "p:one", psus=1, ru=5)]
    g = graph(ns, [feed("a", "utility:PLN", "u"), feed("b", "u", "s")], devs={**DEVS, "p:bare": bare})
    u = g["nodes"]["u"]["max"]
    assert u["p_in_w"] == 400 and u["eta"] is None and u["heat_w"] is None and u["lower_bound"] is True       # passed through, flagged
    assert g["feeds"]["a"]["lower_bound"]["max"] is True and g["feeds"]["b"]["lower_bound"]["max"] is False


def test_a_consumer_with_unpublished_wattage_makes_every_upstream_figure_a_lower_bound():
    ns = [node("u", "p:ups"), node("s", "p:one", psus=1, ru=5)]
    g = analyze({n.id: n for n in ns}, [feed("a", "utility:PLN", "u"), feed("b", "u", "s")], DEVS, CAT,
                {"s": {"typical_w": 300.0, "max_w": 400.0}}, incomplete={"s"})
    assert g["nodes"]["s"]["max"]["lower_bound"] and g["nodes"]["u"]["max"]["lower_bound"] and g["feeds"]["a"]["lower_bound"]["max"]


def test_runtime_uses_the_load_that_actually_reaches_the_ups():
    ns = [node("u", "p:ups"), node("s", "p:one", psus=1, ru=5)]
    g = graph(ns, [feed("a", "utility:PLN", "u"), feed("b", "u", "s")])
    rt = g["nodes"]["u"]["max"]["runtime"]
    assert rt["runtime_min"] == runtime(RUNTIME, 3000, 400, 0)["runtime_min"] and rt["load_w"] == 400
    assert rt["runtime_min"] > runtime(RUNTIME, 3000, 800, 0)["runtime_min"]              # the whole rack would be shorter


def test_a_hand_edited_loop_is_reported_not_followed():
    ns = [node("u", "p:ups"), node("v", "p:ups", ru=3)]
    g = graph(ns, [feed("a", "u", "v"), feed("b", "v", "u")])
    assert g["cycle"] == ["u", "v"] and g["nodes"] == {}


# --- the P0: two UPS in one rack must not each carry the whole rack ---------------------------------------------------
def two_ups_rack():
    ns = [node("ua", "p:ups", ru=1), node("ub", "p:ups", ru=3), node("s1", "p:srv", psus=2, ru=10), node("s2", "p:srv", psus=2, ru=12)]
    feeds = [feed("pa", "utility:PLN-A", "ua"), feed("pb", "utility:PLN-B", "ub", "B"),
             feed("a1", "ua", "s1", to_psu="psu1"), feed("a2", "ua", "s2", to_psu="psu1"),
             feed("b1", "ub", "s1", "B", to_psu="psu2"), feed("b2", "ub", "s2", "B", to_psu="psu2")]
    return ns, feeds


def row(out, nid):
    return next(r for r in out["nodes"] if r["node_id"] == nid)


def test_two_ups_feeding_dual_psu_servers_each_carry_half_and_the_rack_total_is_the_real_sum():
    ns, feeds = two_ups_rack()
    out = rack_power(RACK, ns, DEVS, CAT, feeds)
    assert out["feeds_mode"] == "graph"
    ua, ub = row(out, "ua")["power_source"], row(out, "ub")["power_source"]
    assert ua["max"]["p_out_w"] == ub["max"]["p_out_w"] == 400 and ua["typical"]["p_out_w"] == 300
    assert ua["max"]["p_out_w"] + ub["max"]["p_out_w"] == 800                      # the servers' real sum, not 1600
    assert ua["load_basis"] == "feeds" and ua["max"]["heat_w"] == pytest.approx(40)
    it = row(out, "s1")["max_w"] + row(out, "s2")["max_w"]
    assert it == 800
    assert out["totals"]["max_w"] == pytest.approx(800 + 40 + 40) and out["totals"]["typical_w"] == pytest.approx(600 + 35 + 35)
    assert ua["max"]["runtime"]["runtime_min"] == runtime(RUNTIME, 3000, 400, 0)["runtime_min"]


def test_without_feeds_two_ups_split_the_it_draw_instead_of_each_taking_all_of_it():
    ns, _ = two_ups_rack()
    out = rack_power(RACK, ns, DEVS, CAT)
    assert out["feeds_mode"] == "legacy"
    ua, ub = row(out, "ua")["power_source"], row(out, "ub")["power_source"]
    assert ua["load_basis"] == ub["load_basis"] == "rack-it-draw-split" and ua["load_share"] == 0.5
    assert ua["max"]["p_out_w"] == ub["max"]["p_out_w"] == 400
    assert out["totals"]["max_w"] == pytest.approx(800 + 40 + 40)                  # was 800 + 60 + 60 with the whole draw twice
    assert [w["code"] for w in out["warnings"]] == ["unfed_sources_split"]
    assert out["feed_redundancy"] is None and out["ab_balance"] is None


def test_one_ups_without_feeds_keeps_the_pwr1_behaviour():
    ns = [node("u", "p:ups", ru=1), node("s", "p:srv", psus=2, ru=10)]
    out = rack_power(RACK, ns, DEVS, CAT)
    u = row(out, "u")["power_source"]
    assert u["load_basis"] == "rack-it-draw" and "load_share" not in u and u["max"]["p_out_w"] == 400
    assert out["totals"]["max_w"] == pytest.approx(400 + 40) and out["warnings"] == []


def test_in_graph_mode_a_source_nobody_fed_through_carries_nothing_and_an_unfed_server_is_reported():
    ns, feeds = two_ups_rack()
    ns += [node("idle", "p:ups", ru=5), node("lone", "p:srv", psus=2, ru=14)]
    out = rack_power(RACK, ns, DEVS, CAT, feeds)
    idle = row(out, "idle")["power_source"]
    assert idle["load_basis"] == "unfed" and idle["max"]["p_out_w"] == 0 and idle["max"]["heat_w"] == 20      # idle loss only
    assert {w["code"] for w in out["warnings"]} >= {"source_unconnected", "node_unfed"}
    assert row(out, "lone")["feeds"]["state"] == "unfed" and out["feed_redundancy"]["unfed"] == 1
    assert out["totals"]["max_w"] == pytest.approx(800 + 400 + 40 + 40 + 20)       # the unfed server still draws 400 W


def test_a_rack_whose_feeds_form_a_loop_falls_back_to_the_legacy_budget():
    ns = [node("u", "p:ups", ru=1), node("v", "p:ups", ru=3), node("s", "p:srv", psus=2, ru=10)]
    out = rack_power(RACK, ns, DEVS, CAT, [feed("a", "u", "v"), feed("b", "v", "u")])
    assert out["feeds_mode"] == "legacy" and out["warnings"][0]["code"] == "power_cycle"
