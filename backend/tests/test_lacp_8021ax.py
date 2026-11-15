"""LACP conformance against IEEE 802.1AX-2020 clause 6.4 (sim only, no containers).

Clause numbers are those of the 2020 edition: §6.4.2.3 LACPDU structure,
§6.4.4 constants, §6.4.12 Receive machine, §6.4.13 Periodic Transmission
machine, §6.4.14 Selection Logic, §6.4.15 Mux machine (coupled control),
§6.4.16 Transmit machine.
"""
from __future__ import annotations

from engine.netstack import Network
from engine.netstack import lag as L
from engine.netstack.addr import parse_ip_interface
from engine.netstack.frames import LacpFrame
from engine.netstack.lag import LagInterface
from engine.netstack.routing import Router


def _pair(a_kw=None, b_kw=None, links=2, seed=51):
    net = Network(seed=seed)
    r1, r2 = net.add_device(Router("r1")), net.add_device(Router("r2"))
    names = [f"eth{i}" for i in range(1, links + 1)]
    for i, n in enumerate(names, 1):
        net.connect(f"l{i}", net.add_iface(r1, n), net.add_iface(r2, n))
    lag1 = r1.create_lag("po1", names, **(a_kw or {}))
    lag2 = r2.create_lag("po1", names, **(b_kw or {}))
    lag1.ips = [parse_ip_interface("10.0.0.1/30")]
    lag2.ips = [parse_ip_interface("10.0.0.2/30")]
    r1.sync_connected_routes()
    r2.sync_connected_routes()
    return net, lag1, lag2


def _active(lag: LagInterface, net: Network) -> list[str]:
    return [m.name for m in lag.active_members(net.now)]


def _pdus(net: Network, src_dev: str, t0: float) -> list:
    return [r for r in net.capture.records(limit=100000)
            if r.direction == "tx" and r.time >= t0 and f"| LACP {src_dev} " in r.info]


def test_timer_constants_match_6_4_4():
    assert (L.FAST_PERIODIC_TIME, L.SLOW_PERIODIC_TIME) == (1.0, 30.0)
    assert (L.SHORT_TIMEOUT_TIME, L.LONG_TIMEOUT_TIME) == (3.0, 90.0)
    assert L.AGGREGATE_WAIT_TIME == 2.0


def test_lacpdu_carries_actor_and_partner_info_6_4_2_3(monkeypatch):
    """Once bundled, each LACPDU's Actor info is the sender and its Partner info
    echoes the receiver; Actor_State has Activity|Timeout|Aggregation|Sync|
    Collecting|Distributing set and Defaulted/Expired clear."""
    net, lag1, _ = _pair()
    seen: list[LacpFrame] = []
    orig = LagInterface.on_lacp

    def spy(self, n, m, pdu):
        if self is lag1:
            seen.append(pdu)
        orig(self, n, m, pdu)

    monkeypatch.setattr(LagInterface, "on_lacp", spy)
    net.run_for(8.0)
    last = seen[-1]
    assert (last.system, last.key) == ("r2", "po1")
    assert (last.partner_system, last.partner_key) == ("r1", "po1")
    assert last.partner_port == last.port          # same-named member on both ends
    want = L.ST_ACTIVITY | L.ST_TIMEOUT | L.ST_AGGREGATION | L.ST_SYNC | L.ST_COLLECTING | L.ST_DISTRIBUTING
    assert last.state == want and last.partner_state == want


def test_mux_waits_aggregate_wait_time_before_attaching_6_4_15():
    net, lag1, _ = _pair()
    net.run_for(1.5)
    p = lag1.lacp["eth1"]
    assert p.rx == "CURRENT" and p.selected == "SELECTED" and p.mux == "WAITING"
    assert _active(lag1, net) == []
    net.run_for(3.0)
    assert {q.mux for q in lag1.lacp.values()} == {"COLLECTING_DISTRIBUTING"}
    assert _active(lag1, net) == ["eth1", "eth2"]


def test_passive_passive_never_bundles_active_passive_does_6_4_13():
    net, lag1, _ = _pair({"mode": "passive"}, {"mode": "passive"})
    net.run_for(10.0)
    assert _active(lag1, net) == []
    assert not [r for r in net.capture.records(limit=5000) if "LACP" in r.info]

    net, lag1, lag2 = _pair({"mode": "lacp"}, {"mode": "passive"})
    net.run_for(10.0)
    assert _active(lag1, net) == _active(lag2, net) == ["eth1", "eth2"]
    assert not lag2.lacp["eth1"].actor_state & L.ST_ACTIVITY
    assert net.ping("r1", "10.0.0.2", count=2).received == 2


def test_periodic_rate_follows_partner_timeout_6_4_13():
    """r1 asks for short timeout (fast), r2 for long (slow): r2 must send to r1
    every Fast_Periodic_Time, r1 to r2 every Slow_Periodic_Time."""
    net, lag1, lag2 = _pair({"rate": "fast"}, {"rate": "slow"}, links=1)
    net.run_for(10.0)
    assert _active(lag1, net) == ["eth1"]
    t0 = net.now
    net.run_for(60.0)
    from_r2, from_r1 = len(_pdus(net, "r2", t0)), len(_pdus(net, "r1", t0))
    assert 58 <= from_r2 <= 62
    assert 1 <= from_r1 <= 3
    # current_while follows the Actor's own timeout (§6.4.12): r2 waits 90 s
    assert lag2.lacp["eth1"].current_while - net.now > L.SHORT_TIMEOUT_TIME
    assert lag1.lacp["eth1"].current_while - net.now <= L.SHORT_TIMEOUT_TIME


def test_partner_silence_expires_then_defaults_6_4_12():
    """Link stays up but the partner stops sending: CURRENT -> EXPIRED after
    Short_Timeout_Time (Partner Sync cleared, traffic stops) -> DEFAULTED after
    another Short_Timeout_Time (Actor Defaulted set)."""
    net, lag1, _ = _pair()
    net.run_for(8.0)
    assert _active(lag1, net) == ["eth1", "eth2"]
    net.devices["r2"].powered_on = False
    t_off = net.now
    net.run_for(L.SHORT_TIMEOUT_TIME + 1.0)
    p = lag1.lacp["eth1"]
    assert p.rx == "EXPIRED" and p.actor_state & L.ST_EXPIRED
    assert not p.partner_state & L.ST_SYNC and p.mux == "ATTACHED"
    assert _active(lag1, net) == []
    net.run_for(t_off + 2 * L.SHORT_TIMEOUT_TIME + 1.0 - net.now)
    assert p.rx == "DEFAULTED" and p.actor_state & L.ST_DEFAULTED and not p.actor_state & L.ST_EXPIRED
    assert p.mux == "DETACHED"
    drops = net.drops.get("lag_no_members", 0)
    net.ping("r1", "10.0.0.2", count=1)
    assert net.drops.get("lag_no_members", 0) > drops


def test_link_failure_drops_member_out_and_back_in_6_4_12_6_4_15():
    net, lag1, lag2 = _pair()
    net.run_for(8.0)
    net.set_link_state("l1", False)
    net.run_for(1.5)
    assert lag1.lacp["eth1"].rx == "PORT_DISABLED" and lag1.lacp["eth1"].mux == "DETACHED"
    assert _active(lag1, net) == _active(lag2, net) == ["eth2"]
    assert net.ping("r1", "10.0.0.2", count=3).received == 3
    net.set_link_state("l1", True)
    net.run_for(6.0)
    assert _active(lag1, net) == ["eth1", "eth2"]


def test_member_to_a_different_partner_is_not_selected_6_4_14():
    """r1 po1 = eth1,eth2 -> r2 and eth3 -> r3: eth3's Partner System differs
    from the Aggregator's LAG ID, so it stays UNSELECTED and carries nothing."""
    net = Network(seed=52)
    r1, r2, r3 = (net.add_device(Router(n)) for n in ("r1", "r2", "r3"))
    for n in ("eth1", "eth2"):
        net.connect(n, net.add_iface(r1, n), net.add_iface(r2, n))
    net.connect("eth3", net.add_iface(r1, "eth3"), net.add_iface(r3, "eth1"))
    lag1 = r1.create_lag("po1", ["eth1", "eth2", "eth3"])
    r2.create_lag("po1", ["eth1", "eth2"])
    lag3 = r3.create_lag("po1", ["eth1"])
    net.run_for(10.0)
    assert _active(lag1, net) == ["eth1", "eth2"]
    assert lag1.lacp["eth3"].selected == "UNSELECTED"
    assert _active(lag3, net) == []      # r3 never sees r1 in sync on that port


def test_max_bundle_puts_surplus_in_standby_by_controlling_system_6_4_14():
    """r1 (system priority 100) controls; its port numbers decide. With
    max_bundle=1 on both ends exactly eth1 bundles and eth2 is STANDBY on both."""
    net, lag1, lag2 = _pair({"max_bundle": 1, "system_priority": 100}, {"max_bundle": 1})
    net.run_for(10.0)
    assert _active(lag1, net) == _active(lag2, net) == ["eth1"]
    assert lag1.lacp["eth2"].selected == lag2.lacp["eth2"].selected == "STANDBY"
    net.set_link_state("l1", False)
    net.run_for(6.0)
    assert _active(lag1, net) == _active(lag2, net) == ["eth2"]


def test_show_etherchannel_marks_standby():
    from engine.netstack.cli import CliSession

    net, _, _ = _pair({"max_bundle": 1, "system_priority": 100}, {"max_bundle": 1})
    net.run_for(10.0)
    out = CliSession(net, net.devices["r1"]).execute("show etherchannel")
    assert "eth1(P)" in out and "eth2(H)" in out


def test_lacp_run_is_deterministic():
    def build():
        n, _, _ = _pair({"rate": "slow"}, {"max_bundle": 1})
        n.run_for(40.0)
        n.ping("r1", "10.0.0.2", count=2)
        return n.ledger.hash()

    assert build() == build()
