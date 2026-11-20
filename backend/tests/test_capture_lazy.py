"""Lazy capture: records render info/layers/wire on read, from a header snapshot
taken at record time, so later in-place forwarding edits do not rewrite history."""
from __future__ import annotations

import dataclasses
from ipaddress import IPv4Address

from engine.netstack.capture import _HEADERS, CaptureManager
from engine.netstack.frames import EthernetFrame, IcmpMessage, Ipv4Packet
from engine.netstack.pcapng import frame_bytes


def test_snapshot_relies_on_slots_matching_init_order():
    for cls in _HEADERS:
        assert cls.__slots__ == tuple(f.name for f in dataclasses.fields(cls) if f.init), cls


def test_record_survives_in_place_ttl_and_nat_edits():
    pkt = Ipv4Packet(IPv4Address("192.168.1.10"), IPv4Address("203.0.113.1"), payload=IcmpMessage(ident=1, seq=1))
    frame = EthernetFrame("02:00:00:00:00:01", "02:00:00:00:00:02", payload=pkt, id=7)
    want = (frame.summary(), frame.layers(), frame_bytes(frame), frame.size_bytes)
    cap = CaptureManager()
    cap.record(1.0, "l1", "r:eth0", "rx", frame)
    pkt.ttl -= 1                              # router forwarding
    pkt.src = IPv4Address("203.0.113.2")      # NAT44 source rewrite
    pkt.payload.ident = 20001                 # NAT44 ICMP id rewrite
    frame.vlan = 10                           # switch egress retag
    rec = cap.records("l1")[0]
    assert (rec.info, rec.layers, rec.wire, rec.size) == want


def test_snapshot_keeps_mpls_ttl_tc_and_isolates_labels():
    from engine.netstack.capture import snapshot
    from engine.netstack.frames import MplsPacket

    m = MplsPacket([100, 200], None, ttl=7, tc=5)
    s = snapshot(m)
    m.ttl = 1
    m.labels.append(1)
    assert (s.ttl, s.tc, s.labels) == (7, 5, [100, 200])
