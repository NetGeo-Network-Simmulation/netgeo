"""MPLS label TTL/TC: RFC 3032 §2.1/§2.4, uniform TTL model RFC 3443 §3.1, TC RFC 5462.

Uses the L3VPN lab of test_mpls_l3vpn (ce_r1 - pe1 - P - pe2 - ce_r2, PHP at P).
A CE echo leaves ce_r1 with IP TTL 64: pe1 decrements to 63 and pushes it into
the label TTL; P swaps/pops with 62; pe2 pops the VPN label with 61 and that is
the IP TTL the far CE receives (each LSR is a visible hop).
"""
from __future__ import annotations

from ipaddress import IPv4Address

from engine.netstack.frames import Ipv4Packet, MplsPacket
from engine.netstack.routing import Router
from tests.test_mpls_l3vpn import _lab


def _spy(monkeypatch):
    seen: list[tuple[str, int, int]] = []
    orig = Router._mpls_forward

    def spy(self, net, iface, mpls: MplsPacket):
        if iface is not None:
            seen.append((self.name, mpls.ttl, mpls.tc))
        return orig(self, net, iface, mpls)

    monkeypatch.setattr(Router, "_mpls_forward", spy)
    return seen


def test_push_copies_ip_ttl_and_each_lsr_decrements(monkeypatch):
    net = _lab()
    seen = _spy(monkeypatch)
    delivered: list[int] = []
    orig = Router._vrf_deliver

    def vrf_spy(self, n, pkt: Ipv4Packet, vrf, *rest):
        if self.name == "pe2":
            delivered.append(pkt.ttl)
        return orig(self, n, pkt, vrf, *rest)

    monkeypatch.setattr(Router, "_vrf_deliver", vrf_spy)
    assert net.ping("ce_r1", "10.1.2.10", count=1).received == 1
    assert ("p", 63, 0) in seen        # labelled at pe1 with the decremented IP TTL
    assert ("pe2", 62, 0) in seen      # P decremented it once (PHP keeps the VPN label)
    assert 61 in delivered             # popped at pe2 with 61, copied into the IP header


def test_tc_copied_from_dscp_class_selector(monkeypatch):
    net = _lab()
    seen = _spy(monkeypatch)
    pe1 = net.devices["pe1"]
    pkt = Ipv4Packet(src=net.devices["ce_r1"].interfaces["eth0"].ip.ip, dst=IPv4Address("10.1.2.10"),
                     ttl=64, dscp=46)
    pe1._forward_vrf(net, pkt, "red")
    net.run_for(1.0)
    assert ("p", 63, 5) in seen        # EF (46) -> class selector 5


def test_label_ttl_expiry_drops_inside_the_lsp():
    """A probe with IP TTL 2 is labelled with TTL 1 at pe1 and expires at P
    (RFC 3032 §2.4.1) instead of crossing the LSP untouched; the traceroute
    still reaches the far CE with larger TTLs."""
    net = _lab()
    tr = net.traceroute("ce_r1", "10.1.2.10", max_hops=6)
    assert net.drops.get("mpls_ttl_expired", 0) >= 1
    assert tr.reached and max(tr.hops) == 4      # ce_r1 -> pe1 -> P -> pe2 -> ce_r2
