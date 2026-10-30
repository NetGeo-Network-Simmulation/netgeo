"""#28: Segment Routing through the stored-topology intent, like IS-IS / MPLS (test_isis.py)."""
from __future__ import annotations

import logging

from app.models import Topology
from app.services.netlab import build_network

OSPF = {"enabled": True, "hello": 1, "areas": {"eth0": 0, "lo0": 0}}


def _topo(sr1: dict, sr2: dict) -> Topology:
    def node(i: int, sr: dict) -> dict:
        return {
            "id": f"n{i}", "project_id": "p1", "name": f"r{i}", "kind": "router",
            "interfaces": [
                {"id": f"e{i}", "node_id": f"n{i}", "name": "eth0", "ip": [f"10.0.12.{i}/30"]},
                {"id": f"lo{i}", "node_id": f"n{i}", "name": "lo0", "ip": [f"10.255.0.{i}/32"]},
            ],
            "intent": {"ospf": {**OSPF, "router_id": f"10.255.0.{i}"}, "sr": sr},
        }
    return Topology.model_validate({
        "project": {"id": "p1", "name": "t"},
        "nodes": [node(1, sr1), node(2, sr2)],
        "links": [{"id": "l1", "project_id": "p1", "a_iface": "e1", "b_iface": "e2"}],
    })


def _sr(net, name):
    return next((p for p in net.devices[name].processes if p.proto == "sr"), None)


def test_sr_intent_programs_node_sid_lfib():
    net = build_network(_topo({"enabled": True, "node_sid": 101}, {"enabled": True, "node_sid": 102}))
    net.start()
    net.run(until=30.0)
    assert _sr(net, "r1").node_sid == 101
    assert 16000 + 102 in net.devices["r1"].lfib  # r2's node-SID learned over OSPF opaque LSAs


def test_sr_intent_rejects_bad_input(caplog):
    caplog.set_level(logging.WARNING)
    good = {"enabled": True, "node_sid": 102}
    # (r1 config, r2 config, message, the router that must end up without SR)
    cases = [
        ({"enabled": True, "node_sid": 8000}, {"enabled": False}, "outside SRGB range", "r1"),
        ({"enabled": True, "node_sid": 1, "srgb_base": 8, "srgb_range": 100}, {"enabled": False}, "label space", "r1"),
        ({"enabled": True, "node_sid": 1, "srgb_base": 1048000, "srgb_range": 1000}, {"enabled": False}, "label space", "r1"),
        ({"enabled": True}, {"enabled": False}, "'node_sid'", "r1"),
        (good, {"enabled": True, "node_sid": 102}, "already used by r1", "r2"),
        (good, {"enabled": True, "node_sid": 1, "srgb_base": 20000}, "SRGB differs", "r2"),
    ]
    for sr1, sr2, msg, rejected in cases:
        caplog.clear()
        net = build_network(_topo(sr1, sr2))
        assert msg in caplog.text, (msg, caplog.text)
        assert _sr(net, rejected) is None
