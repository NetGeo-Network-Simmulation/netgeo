"""RSTP root path cost from port speed: IEEE 802.1Q-2022 clause 13, Table 13-4.

R (root, priority 4096) -- A over 100 Mb/s (Port Path Cost 200 000);
R -- B and B -- A over 1 Gb/s (20 000 each). Counting hops, A's root port
would be the direct link; by Table 13-4 the path via B costs 40 000 and wins,
so A's direct port becomes Alternate.
"""
from __future__ import annotations

from engine.netstack import Network
from engine.netstack.switching import Switch


def _lab():
    net = Network(seed=111)
    r = net.add_device(Switch("R", priority=4096))
    a = net.add_device(Switch("A", priority=32768))
    b = net.add_device(Switch("B", priority=16384))
    net.connect("ra", net.add_iface(r, "p1"), net.add_iface(a, "toR"), bandwidth_bps=100e6)
    net.connect("rb", net.add_iface(r, "p2"), net.add_iface(b, "toR"), bandwidth_bps=1e9)
    net.connect("ba", net.add_iface(b, "toA"), net.add_iface(a, "toB"), bandwidth_bps=1e9)
    return net, a


def test_table_13_4_defaults():
    _net, a = _lab()
    assert a.port_path_cost("toR") == 200_000 and a.port_path_cost("toB") == 20_000


def test_root_port_follows_speed_based_cost_not_hops():
    net, a = _lab()
    net.run(until=15.0)
    assert a.interfaces["toB"].stp_role == "root"
    assert a.interfaces["toR"].stp_role == "alternate"
    assert a._current_root(net)[2] == 40_000


def test_admin_port_cost_override():
    net, a = _lab()
    a.stp_port_cost["toR"] = 1_000
    net.run(until=15.0)
    assert a.interfaces["toR"].stp_role == "root"
