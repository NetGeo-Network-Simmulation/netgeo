"""L3 routing: the Router (and Firewall) device.

Implements the real forwarding pipeline:

    ingress ACL -> local-delivery check -> TTL decrement (ICMP time-exceeded)
    -> NAT (in->out source translation / out->in destination restore)
    -> longest-prefix-match route lookup (ICMP unreachable when none)
    -> egress ACL -> ARP resolution -> transmit

plus the service plane: DHCP server pools, an authoritative DNS zone, and
attachment points for dynamic routing processes (OSPF/BGP) which install
routes with their administrative distance.
"""
from __future__ import annotations

import zlib
from dataclasses import dataclass, field, replace
from ipaddress import (
    IPv4Address,
    IPv4Network,
    IPv6Address,
    IPv6Network,
)
from typing import TYPE_CHECKING, Any

from engine.events import EventType, SimEvent
from engine.netstack.addr import (
    ALL_NODES_V6,
    ALL_ROUTERS_V6,
    BROADCAST_MAC,
    LIMITED_BROADCAST,
    MacAddr,
)
from engine.netstack.device import L3Device
from engine.netstack.frames import (
    ETH_ARP,
    ETH_IPV4,
    ETH_IPV6,
    ETH_MPLS,
    ISIS_PDUS,
    MPLS_L2_PDUS,
    PROTO_GRE,
    PROTO_ICMP,
    PROTO_ICMPV6,
    PROTO_OSPF,
    PROTO_TCP,
    PROTO_UDP,
    VXLAN_UDP_PORT,
    ArpPacket,
    DhcpMessage,
    DnsMessage,
    EthernetFrame,
    GrePacket,
    IcmpMessage,
    Icmpv6Message,
    Ipv4Packet,
    Ipv6Packet,
    MplsPacket,
    TcpSegment,
    UdpSegment,
    VxlanPacket,
)
from engine.netstack.iface import Interface
from engine.netstack.qos import apply_marking

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.network import Network

# Administrative distances (Cisco-style).
AD = {"connected": 0, "static": 1, "ebgp": 20, "ospf": 110, "isis": 115,
      "rip": 120, "ibgp": 200, "vpnv4": 200}
# What a vendor ranks differently; "ospf_ext" is an OSPF E1/E2 route.
_JUNOS_AD = {"static": 5, "ospf": 10, "ospf_ext": 150, "isis": 18, "rip": 100, "ebgp": 170, "ibgp": 170, "vpnv4": 170}
VENDOR_AD = {
    "vrp": {"static": 60, "ospf": 10, "ospf_ext": 150, "isis": 15, "rip": 100, "ebgp": 255, "ibgp": 255, "vpnv4": 255},
    "junos": _JUNOS_AD, "sros": _JUNOS_AD, "srl": _JUNOS_AD, "eos": {"ebgp": 200},
}


def distance_of(r: Route | Route6, ad: dict[str, int] = AD) -> int:
    """The route's own distance (``ip route ... 200``), else its protocol's in the ``ad`` table."""
    if r.distance is not None:
        return r.distance
    return ad.get("ospf_ext" if r.external and "ospf_ext" in ad else r.source, 255)


@dataclass(slots=True)
class Route:
    prefix: IPv4Network
    next_hop: IPv4Address | None      # None = directly connected
    iface_name: str | None            # egress interface (resolved if None)
    source: str = "static"            # connected|static|ospf|ebgp|ibgp|rip|vpnv4
    metric: int = 0
    vpn_label: int | None = None      # MPLS VPN label for a VPNv4 route (else None)
    blackhole: bool = False           # RouterOS `blackhole`: matching packets are dropped without an ICMP answer
    external: bool = False            # OSPF E1/E2 route (Junos shows it at preference 150)
    distance: int | None = None       # a static route's own administrative distance (floating static)

    @property
    def ad(self) -> int:
        return distance_of(self)

    def as_dict(self) -> dict:
        d = {
            "prefix": str(self.prefix),
            "next_hop": str(self.next_hop) if self.next_hop else None,
            "iface": self.iface_name,
            "source": self.source,
            "metric": self.metric,
            "ad": self.ad,
        }
        if self.external:
            d["external"] = True
        if self.vpn_label is not None:
            d["vpn_label"] = self.vpn_label
        return d


def _flow_key(pkt: Ipv4Packet | Ipv6Packet) -> bytes:
    """Deterministic 5-tuple (src, dst, proto, src_port, dst_port) for ECMP
    per-flow hashing, encoded as fixed-width bytes. Family-agnostic: v4/v6
    addresses' own ``.packed`` already differ in length, which is all that
    distinguishes the two families here.

    Degrades to a 3-tuple (no ports) for packets with no L4 ports — ICMP/
    ICMPv6, non-first fragments — rather than inventing fake ports. Byte
    order is fixed here and nowhere else, so it need not match wire format."""
    parts = [pkt.src.packed, pkt.dst.packed, pkt.proto.to_bytes(1, "big")]
    sport = getattr(pkt.payload, "src_port", None)
    dport = getattr(pkt.payload, "dst_port", None)
    if sport is not None and dport is not None:
        parts.append(sport.to_bytes(2, "big"))
        parts.append(dport.to_bytes(2, "big"))
    return b"".join(parts)


def flow_key_v4(pkt: Ipv4Packet) -> bytes:
    return _flow_key(pkt)


def flow_key_v6(pkt: Ipv6Packet) -> bytes:
    return _flow_key(pkt)


def _lpm(
    routes: list[Route] | list[Route6],
    dst: IPv4Address | IPv6Address,
    flow_key: bytes | None = None,
    ad: dict[str, int] = AD,
) -> Route | Route6 | None:
    """Longest-prefix match over a route list; ties broken by (ad, metric),
    and — among routes still tied on (prefixlen, ad, metric), i.e. genuinely
    equal-cost — by a deterministic per-flow hash (ECMP). Shared by the
    global v4 RIB, every per-VRF RIB, and the v6 RIB (``Route``/``Route6``
    have the same shape: prefix/next_hop/iface_name/ad/metric).

    ``flow_key`` is ``None`` for lookups with no packet context (BGP
    next-hop resolution, ARP/DNS egress, reachability tool, ...): those keep
    picking the first-installed route of the winning group, exactly as
    before ECMP existed.

    Hashing uses ``zlib.crc32``, never the builtin ``hash()`` — the builtin
    is salted per-process by ``PYTHONHASHSEED``, which would make the chosen
    path differ across runs and break journal replay determinism.
    """
    best_key: tuple[int, int, int] | None = None
    candidates: list[Route] = []
    for r in routes:
        if dst not in r.prefix:
            continue
        key = (-r.prefix.prefixlen, distance_of(r, ad), r.metric)
        if best_key is None or key < best_key:
            best_key = key
            candidates = [r]
        elif key == best_key:
            candidates.append(r)
    if not candidates:
        return None
    if flow_key is None or len(candidates) == 1:
        return candidates[0]
    # Equal-cost group: pick a stable order independent of RIB insertion
    # order (never rely on set/dict iteration order for this), then hash
    # the flow onto it so every packet of the same flow lands on the same
    # index every time.
    ordered = sorted(candidates, key=lambda r: (str(r.next_hop), r.iface_name or ""))
    idx = zlib.crc32(flow_key) % len(ordered)
    return ordered[idx]


_MASKS = [(0xFFFFFFFF << (32 - n)) & 0xFFFFFFFF for n in range(33)]


class RouteTable(list):
    """The global v4 RIB: still a plain ``list[Route]`` (callers append and
    reassign freely) plus a prefix index for LPM. Any list mutation drops the
    index; it is rebuilt on the next lookup. Route objects are never edited in
    place (replacement installs a new Route), so the index stays valid."""

    _idx: tuple | None = None   # ({plen: {net_int: [Route] in list order}}, [(mask, nets)] longest first)

    def index(self) -> tuple:
        if self._idx is None:
            by_len: dict[int, dict[int, list[Route]]] = {}
            for r in self:
                p = r.prefix
                by_len.setdefault(p.prefixlen, {}).setdefault(int(p.network_address), []).append(r)
            self._idx = (by_len, [(_MASKS[n], by_len[n]) for n in sorted(by_len, reverse=True)])
        return self._idx

    def lookup(self, dst: IPv4Address, flow_key: bytes | None = None, ad: dict[str, int] = AD) -> Route | None:
        """Same answer as ``_lpm(self, dst, flow_key)``: the longest matching
        prefix bucket holds exactly the routes that tie on prefix length, in
        list order, and ``_lpm`` applies the (ad, metric) + ECMP tie-break."""
        d = int(dst)
        for mask, nets in self.index()[1]:
            cands = nets.get(d & mask)
            if cands:
                return _lpm(cands, dst, flow_key, ad)
        return None

    def same_prefix(self, prefix: IPv4Network) -> list[Route]:
        return self.index()[0].get(prefix.prefixlen, {}).get(int(prefix.network_address), [])

    def add(self, route: Route) -> None:
        """Append and keep the index current (no O(R) rebuild)."""
        list.append(self, route)
        if self._idx is not None:
            p = route.prefix
            nets = self._idx[0].get(p.prefixlen)
            if nets is None:  # new prefix length: the longest-first order changes
                self._idx = None
            else:
                nets.setdefault(int(p.network_address), []).append(route)


def _dropping_index(name: str):
    method = getattr(list, name)

    def mutate(self, *args):
        self._idx = None
        return method(self, *args)
    return mutate


for _name in ("append", "extend", "insert", "remove", "pop", "clear", "sort", "reverse",
              "__setitem__", "__delitem__", "__iadd__", "__imul__"):
    setattr(RouteTable, _name, _dropping_index(_name))


@dataclass(slots=True)
class LfibEntry:
    """One MPLS forwarding entry: swap the top label (or pop at the egress LSR)
    and send to the LDP-learned L2 next hop."""

    prefix: str
    action: str                       # "swap" | "pop"
    out_label: int | None
    nh_ip: IPv4Address | None
    nh_mac: str | None
    out_iface: str | None


@dataclass(slots=True)
class AdjSidEntry:
    """One SR adjacency-SID: pop the label and send out this specific L2
    adjacency (NG-SIM-09). Written by SrProcess from OSPF's own Full-neighbor
    table (A5 -- no longer LDP's), read by :meth:`Router._mpls_forward`."""

    out_iface: str
    nh_mac: str
    peer_router_id: str


@dataclass(slots=True)
class Vrf:
    """A VPN routing/forwarding instance: its own RIB, isolated from the
    global table and from every other VRF (NG-SIM-08)."""

    name: str
    rd: str = ""
    rt_import: frozenset = frozenset()
    rt_export: frozenset = frozenset()
    vpn_label: int = 0
    routes: list[Route] = field(default_factory=list)

    def lookup(self, dst: IPv4Address, flow_key: bytes | None = None) -> Route | None:
        return _lpm(self.routes, dst, flow_key)

    def install(self, route: Route) -> None:
        self.routes = [
            r for r in self.routes
            if not (r.prefix == route.prefix and r.source == route.source)
        ]
        self.routes.append(route)

    def withdraw(self, source: str) -> None:
        self.routes = [r for r in self.routes if r.source != source]

    def route_rows(self) -> list[dict]:
        return [r.as_dict() for r in sorted(
            self.routes, key=lambda r: (r.prefix.network_address, r.prefix.prefixlen, r.ad)
        )]


@dataclass(slots=True)
class Route6:
    """An IPv6 RIB entry — same shape as :class:`Route`, looked up through
    the same shared ``_lpm`` (LPM + tie-break + per-flow ECMP hash)."""

    prefix: IPv6Network
    next_hop: IPv6Address | None      # None = directly connected
    iface_name: str | None
    source: str = "static"
    metric: int = 0
    external: bool = False
    distance: int | None = None

    @property
    def ad(self) -> int:
        return distance_of(self)

    def as_dict(self) -> dict:
        return {
            "prefix": str(self.prefix),
            "next_hop": str(self.next_hop) if self.next_hop else None,
            "iface": self.iface_name,
            "source": self.source,
            "metric": self.metric,
            "ad": self.ad,
        }


@dataclass(slots=True)
class AclRule:
    """A stateless access-list entry. ``None`` fields match anything.

    One class serves both address families rather than a separate
    Ipv6AclRule: ``proto`` (matched by name, e.g. "icmp" vs "icmpv6" — already
    distinct values, see ``Ipv4Packet.proto_name``/``Ipv6Packet.proto_name``)
    and ``dst_port``/``icmp_type`` apply to either family, while ``src``/
    ``dst`` are IPv4-only and ``src6``/``dst6`` IPv6-only. A rule that sets a
    v4-only address field never matches a v6 packet and vice versa (see
    ``matches``) — no silent cross-family matching. ``icmp_type`` matches
    ICMPv4 *and* ICMPv6 messages alike (both payload classes expose
    ``.type``) so "deny ND" (type 135/136) and "permit echo" (128/129) can be
    written as ordinary rules alongside ``proto="icmpv6"``.

    Extension-header handling: a rule's ``proto``/``dst_port``/``icmp_type``
    always read ``Ipv6Packet.proto``/``.payload`` directly (already the
    resolved upper-layer values — see ``Ipv6Packet`` docstring), never a
    header this class peels off itself. What this class does *not* do is
    decide whether to trust that read at all when the packet carries an
    extension-header chain too long or too strange to vouch for — that
    fail-safe (deny rather than risk matching a spoofed classification) sits
    in ``Router._acl_permits``, gated on ``Ipv6Packet.ext_headers_ok()``,
    because it must apply before any rule (including a trailing bare
    ``permit``) gets a chance to match.
    """

    action: str = "permit"                     # permit | deny | discard (deny without the ICMP unreachable)
    proto: str | None = None                   # icmp|icmpv6|tcp|udp|ospf
    src: IPv4Network | None = None
    dst: IPv4Network | None = None
    src6: IPv6Network | None = None
    dst6: IPv6Network | None = None
    dst_port: int | None = None
    icmp_type: int | None = None                # matches IcmpMessage/Icmpv6Message.type
    src_port: int | None = None
    hits: int = field(default=0, compare=False)  # `show access-lists` "(N matches)"

    def matches(self, pkt: Ipv4Packet | Ipv6Packet) -> bool:
        # ``proto`` is a name ("tcp") or a protocol / RFC 8200 §3 Next Header number ("6")
        if self.proto is not None and self.proto not in (pkt.proto_name, str(pkt.proto)):
            return False
        if isinstance(pkt, Ipv6Packet):
            if self.src is not None or self.dst is not None:
                return False  # v4-scoped rule, never matches v6 traffic
            if self.src6 is not None and pkt.src not in self.src6:
                return False
            if self.dst6 is not None and pkt.dst not in self.dst6:
                return False
        else:
            if self.src6 is not None or self.dst6 is not None:
                return False  # v6-scoped rule, never matches v4 traffic
            if self.src is not None and pkt.src not in self.src:
                return False
            if self.dst is not None and pkt.dst not in self.dst:
                return False
        if self.dst_port is not None:
            l4 = pkt.payload
            port = getattr(l4, "dst_port", None)
            # A non-first IPv6 fragment (Fragment ext header, ``payload``
            # None — no L4 header travels with it, same as an IPv4 non-first
            # fragment) can never satisfy a port-specific rule: ``port`` is
            # None here, ``self.dst_port`` isn't, so this falls through to
            # the next rule / implicit deny rather than matching by accident.
            # A proto-only rule (no dst_port) is unaffected and still matches
            # on ``pkt.proto_name``, which stays correct for every fragment —
            # RFC 8200's Fragment header carries the true next-header just
            # like the fixed IPv4 header does across fragments.
            if port != self.dst_port:
                return False
        if self.src_port is not None and getattr(pkt.payload, "src_port", None) != self.src_port:
            return False
        return self.icmp_type is None or getattr(pkt.payload, "type", None) == self.icmp_type

    def as_dict(self) -> dict:
        return {
            "action": self.action,
            "proto": self.proto,
            "src": str(self.src) if self.src else "any",
            "dst": str(self.dst) if self.dst else "any",
            "src6": str(self.src6) if self.src6 else None,
            "dst6": str(self.dst6) if self.dst6 else None,
            "dst_port": self.dst_port,
            "src_port": self.src_port,
            "icmp_type": self.icmp_type,
        }


@dataclass(slots=True)
class NatBinding:
    inside_ip: IPv4Address
    inside_key: int              # src port (tcp/udp) or icmp ident
    outside_ip: IPv4Address
    outside_key: int
    proto: str
    # RFC 3022 §2.2 static inbound mapping: admin-declared, present from the
    # moment NAT is enabled (not created by outbound traffic) — must never
    # be touched by a dynamic-binding eviction/expiry mechanism.
    static: bool = False
    last_used: float = 0.0       # sim time of the last packet (idle-timeout clock)
    tcp_established: bool = False
    from_cli: bool = False       # static mapping typed on the console: the next config sync owns (and may remove) it
    # Remote (address, port) this mapping has talked to. Only those may answer through a dynamic binding, as an IOS or
    # firewall overload entry does; a static mapping is open to everyone.
    peers: set = field(default_factory=set)


def _v6_words(addr: IPv6Address) -> list[int]:
    packed = int(addr)
    return [(packed >> (16 * (7 - i))) & 0xFFFF for i in range(8)]


def _v6_from_words(words: list[int]) -> IPv6Address:
    packed = 0
    for w in words:
        packed = (packed << 16) | w
    return IPv6Address(packed)


def _ones_add(a: int, b: int) -> int:
    """RFC 1071 16-bit one's-complement add (end-around carry)."""
    s = a + b
    while s > 0xFFFF:
        s = (s & 0xFFFF) + 1
    return s


def _ones_sum(words: list[int]) -> int:
    total = words[0]
    for w in words[1:]:
        total = _ones_add(total, w)
    return total


@dataclass(slots=True)
class Nptv6Mapping:
    """RFC 6296 IPv6-to-IPv6 Network Prefix Translation (NPTv6).

    Deliberately NOT a ``NatBinding``: NPTv6 is stateless and algorithmic
    (§3.2/§3.3) — no per-flow table, no ports, 1:1 always. Outbound and
    inbound both derive from the same two prefixes, so there is nothing to
    store per-flow; a binding table would fake statefulness this protocol
    doesn't have.

    Prefixes /1-/64 are supported. RFC 6296 §3.4: for /48-or-shorter, the
    checksum-adjustment always lands in word 3 (bits 48-63, the subnet
    field) — *not* in a length-dependent word; an earlier version of this
    class used ``plen // 16`` as the target word, which only happens to
    equal 3 at exactly /48 and is wrong for /16 and /32. §3.5/§3.7: for
    /49-/64, the adjustment lands in the first IID word (bits 64-127,
    inspected 64..79, 80..95, 96..111, 112..127 in order) that is not
    0xFFFF; if all four are 0xFFFF there is no word left to adjust and the
    datagram is untranslatable (``_translate`` returns ``None``).
    """

    internal: IPv6Network
    external: IPv6Network
    inside_ifaces: frozenset[str]
    outside_iface: str
    _full_words: int = field(init=False, repr=False)
    _rem_bits: int = field(init=False, repr=False)
    _long_prefix: bool = field(init=False, repr=False)
    _adjustment: int = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.internal.prefixlen != self.external.prefixlen:
            raise ValueError(
                "NPTv6 requires equal internal/external prefix lengths "
                f"(RFC 6296 §3.1); got /{self.internal.prefixlen} vs "
                f"/{self.external.prefixlen}"
            )
        plen = self.internal.prefixlen
        if not 1 <= plen <= 64:
            raise ValueError(
                f"NPTv6 supports prefix lengths /1-/64 (RFC 6296 §3.4/§3.5); got /{plen}"
            )
        self._full_words, self._rem_bits = divmod(plen, 16)
        self._long_prefix = plen > 48
        # §3.1: sum the /64-zero-extended prefix words. ``.network_address``
        # already zero-fills every bit past plen, so words[:4] *is* that
        # zero-extension regardless of how short or unaligned plen is.
        inner_sum = _ones_sum(_v6_words(self.internal.network_address)[:4])
        outer_sum = _ones_sum(_v6_words(self.external.network_address)[:4])
        # sub1(a, b) per RFC 6296 appendix: a + ~b (one's complement).
        self._adjustment = _ones_add(inner_sum, (~outer_sum) & 0xFFFF)

    def _translate(
        self, addr: IPv6Address, new_prefix: IPv6Network, outbound: bool
    ) -> IPv6Address | None:
        words = _v6_words(addr)
        new_words = _v6_words(new_prefix.network_address)
        # §3.2/§3.3: overwrite exactly `plen` bits of the prefix. For
        # non-word-aligned lengths (/49, /56, /60, ...) the boundary word is
        # split bitwise; this never reaches words 4-7 (max plen is /64), so
        # the IID is always untouched by this step.
        words[: self._full_words] = new_words[: self._full_words]
        if self._rem_bits:
            idx = self._full_words
            mask = (0xFFFF << (16 - self._rem_bits)) & 0xFFFF
            words[idx] = (new_words[idx] & mask) | (words[idx] & ~mask & 0xFFFF)

        if self._long_prefix:
            target = next((j for j in (4, 5, 6, 7) if words[j] != 0xFFFF), None)
            if target is None:
                return None  # §3.7: no adjustable IID word — drop
        else:
            target = 3  # §3.4: fixed subnet-id word for /48-or-shorter

        adj = self._adjustment if outbound else (~self._adjustment) & 0xFFFF
        result = _ones_add(words[target], adj)
        words[target] = 0 if result == 0xFFFF else result  # §3.2/§3.3
        return _v6_from_words(words)

    def to_external(self, addr: IPv6Address) -> IPv6Address | None:
        """Internal -> external (source rewrite on egress); ``None`` if
        RFC 6296 §3.7's IID search fails (all four words 0xFFFF)."""
        return self._translate(addr, self.external, outbound=True)

    def to_internal(self, addr: IPv6Address) -> IPv6Address | None:
        """External -> internal (destination rewrite on ingress); ``None``
        if RFC 6296 §3.7's IID search fails (all four words 0xFFFF)."""
        return self._translate(addr, self.internal, outbound=False)


# ----- NAT64 (RFC 6146) ----------------------------------------------------------------
# RFC 6052 §2.1 "Well-Known Prefix". Unlike NPTv6's arbitrary configured
# prefixes, this one is fixed by the RFC — no config knob for it.
NAT64_WELLKNOWN_PREFIX = IPv6Network("64:ff9b::/96")
NAT64_MAX_PORT = 65535
# Binding idle timeouts (s). RFC 6146 §4: UDP >= 2 min, default 5 min;
# TCP established 2 h 4 min; TCP transitory 4 min; ICMP query 60 s.
# NAT44 reuses them: RFC 4787 REQ-5 (UDP >= 2 min), RFC 5382 REQ-5
# (TCP established >= 2 h 4 min, transitory >= 4 min), RFC 5508 REQ-1 (ICMP 60 s).
NAT_UDP_TIMEOUT = 300.0
NAT_TCP_ESTABLISHED_TIMEOUT = 7440.0
NAT_TCP_TRANSITORY_TIMEOUT = 240.0
NAT_ICMP_TIMEOUT = 60.0
NAT64_SESSION_TIMEOUT = NAT_ICMP_TIMEOUT  # legacy name: the shortest (ICMP) timer
NAT_PORT_MIN = 1024   # dynamic outside port/ident range [1024, 65535]


def _nat_timeout(proto: str, tcp_established: bool) -> float:
    if proto == "udp":
        return NAT_UDP_TIMEOUT
    if proto == "tcp":
        return NAT_TCP_ESTABLISHED_TIMEOUT if tcp_established else NAT_TCP_TRANSITORY_TIMEOUT
    return NAT_ICMP_TIMEOUT


def _tcp_established(l4: Any, inbound: bool, was: bool) -> bool:
    """RFC 6146 §3.5.2 / RFC 5382 §5 simplified: a reply-direction segment that
    is not SYN/FIN/RST means the handshake completed; FIN/RST drops back to the
    transitory timer."""
    if not isinstance(l4, TcpSegment):
        return was
    if l4.flags.startswith(("FIN", "RST")):
        return False
    return True if inbound and l4.flags != "SYN" else was


# RFC 6052 §3.1: the Well-Known Prefix MUST NOT represent non-global IPv4
# addresses (RFC 1918, shared/CGN, loopback, link-local, ...). RFC 8215
# 64:ff9b:1::/48 is the local-use prefix for those (not implemented here).
# Documentation ranges (192.0.2/24, 198.51.100/24, 203.0.113/24) are lab
# stand-ins for global hosts, so they are accepted.
_NON_GLOBAL_V4 = tuple(IPv4Network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
    "172.16.0.0/12", "192.168.0.0/16", "192.0.0.0/24", "198.18.0.0/15",
    "224.0.0.0/4", "240.0.0.0/4",
))


def nat64_wkp_allowed(v4: IPv4Address) -> bool:
    return not any(v4 in n for n in _NON_GLOBAL_V4)


def _nat64_embed(v4: IPv4Address) -> IPv6Address:
    """RFC 6052 §2.2: with a /96 prefix, the 32-bit IPv4 address sits
    contiguously in the low 32 bits (no interleaved "u" octet — that's only
    needed for prefixes shorter than /96)."""
    return IPv6Address(int(NAT64_WELLKNOWN_PREFIX.network_address) | int(v4))


def _nat64_extract(v6: IPv6Address) -> IPv4Address | None:
    """Inverse of :func:`_nat64_embed`; ``None`` if ``v6`` isn't in the
    well-known prefix at all."""
    if v6 not in NAT64_WELLKNOWN_PREFIX:
        return None
    return IPv4Address(int(v6) & 0xFFFFFFFF)


# RFC 6145 §4.2/4.3 ICMP type/code translation — only the subset that carries
# a stable per-flow key this engine can bind on (echo) or that a NAT64 router
# plausibly needs to relay (unreachable/too-big/time-exceeded). NDP (133-136)
# never reaches here: it's link-local, filtered in ``_on_ipv6`` long before
# ``_forward6``'s NAT64 hook.
def _icmp6_to_icmp4(msg: Icmpv6Message) -> IcmpMessage | None:
    if msg.type == 128:    # echo request
        return IcmpMessage(type=8, ident=msg.ident, seq=msg.seq, data_len=msg.data_len)
    if msg.type == 129:    # echo reply
        return IcmpMessage(type=0, ident=msg.ident, seq=msg.seq, data_len=msg.data_len)
    if msg.type == 1:      # destination unreachable
        code = {0: 1, 1: 1, 3: 1, 4: 3}.get(msg.code, 1)
        return IcmpMessage(type=3, code=code, orig_ident=msg.orig_ident, orig_seq=msg.orig_seq)
    if msg.type == 2:      # packet too big -> fragmentation needed
        return IcmpMessage(type=3, code=4, orig_ident=msg.orig_ident, orig_seq=msg.orig_seq)
    if msg.type == 3:      # time exceeded
        return IcmpMessage(type=11, code=msg.code, orig_ident=msg.orig_ident, orig_seq=msg.orig_seq)
    return None


def _icmp4_to_icmp6(msg: IcmpMessage) -> Icmpv6Message | None:
    if msg.type == 8:      # echo request
        return Icmpv6Message(type=128, ident=msg.ident, seq=msg.seq, data_len=msg.data_len)
    if msg.type == 0:      # echo reply
        return Icmpv6Message(type=129, ident=msg.ident, seq=msg.seq, data_len=msg.data_len)
    if msg.type == 3:      # destination unreachable
        if msg.code == 4:  # fragmentation needed -> packet too big
            return Icmpv6Message(type=2, code=0, orig_ident=msg.orig_ident, orig_seq=msg.orig_seq)
        code = 1 if msg.code == 3 else 0
        return Icmpv6Message(type=1, code=code, orig_ident=msg.orig_ident, orig_seq=msg.orig_seq)
    if msg.type == 11:     # time exceeded
        return Icmpv6Message(type=3, code=msg.code, orig_ident=msg.orig_ident, orig_seq=msg.orig_seq)
    return None


@dataclass(slots=True)
class Nat64Binding:
    """RFC 6146 stateful binding: one (proto, inside key) <-> (outside key)
    pair, exactly the NAT44 ``NatBinding`` shape but crossing address
    families. The IPv4 remote isn't stored — it's always recoverable
    algorithmically from whichever side of the packet carries the embedded
    address (destination outbound, source inbound), so it needs no slot
    here any more than NPTv6 needs a binding table at all."""

    inside_ip6: IPv6Address
    inside_key: int
    outside_ip4: IPv4Address
    outside_key: int
    proto: str   # "icmp" | "udp" | "tcp" — the v4-side name, shared by both directions
    tcp_established: bool = False


@dataclass(slots=True)
class DhcpPool:
    network: IPv4Network
    gateway: IPv4Address
    dns: IPv4Address | None = None
    range_start: int = 10        # host number of the first lease
    range_end: int = 250
    lease_s: int = 86400
    excluded: tuple[tuple[int, int], ...] = ()  # `ip dhcp excluded-address` blocks as host-number ranges (inclusive)
    leases: dict[str, IPv4Address] = field(default_factory=dict)  # mac -> ip
    lease_seq: dict[str, int] = field(default_factory=dict)  # mac -> expiry-timer epoch (sequence-guard)
    from_cli: bool = False       # built by a console `dhcp` config: replaced wholesale on the next sync

    def allocate(self, mac: str) -> IPv4Address | None:
        if mac in self.leases:
            return self.leases[mac]
        taken = set(self.leases.values())
        base = int(self.network.network_address)
        for host_no in range(self.range_start, self.range_end + 1):
            candidate = IPv4Address(base + host_no)
            if candidate not in taken and candidate != self.gateway and not any(lo <= host_no <= hi for lo, hi in self.excluded):
                self.leases[mac] = candidate
                return candidate
        return None


FRAG_REASSEMBLY_TIMEOUT = 30.0   # seconds (RFC 791 typical 15-255s)


@dataclass(slots=True)
class _FragBuf:
    """In-flight reassembly of one IPv4 datagram (RFC 791 sec 3.2), keyed by
    (src, dst, proto, identification)."""

    parts: dict[int, int] = field(default_factory=dict)   # offset -> frag_len
    payload0: object = None        # real L4 object, from the offset=0 fragment
    template: Ipv4Packet | None = None   # any received fragment (src/dst/ttl/...)
    total_len: int | None = None   # known once the MF=0 fragment arrives

    def complete(self) -> bool:
        if self.total_len is None:
            return False
        covered = 0
        for offset in sorted(self.parts):
            if offset > covered:
                return False
            covered = max(covered, offset + self.parts[offset])
        return covered >= self.total_len


class Router(L3Device):
    """A router: LPM forwarding, ICMP errors, NAT44, ACLs, DHCP/DNS server."""

    kind = "router"
    acl_out_local = False  # Junos: output filters also see what the router itself sends (N-66)
    acl_quiet = False      # the last ACL verdict was a silent `discard`
    ip_forwarding = True   # a multilayer switch without `ip routing` answers for its own addresses but does not forward (N-67)

    def __init__(
        self, name: str, node_id: str | None = None, nos: str = "forgeos", mode: str = "sim"
    ) -> None:
        super().__init__(name, node_id, nos, mode)
        self.ad = {**AD, **VENDOR_AD.get(nos, {})}
        self.routes = []
        self.routes6: list[Route6] = []
        self.ra_enabled = False           # advertise prefixes for SLAAC
        self.ra_interval = 30.0
        self.acl_in: dict[str, list[AclRule]] = {}    # iface name -> rules
        self.acl_out: dict[str, list[AclRule]] = {}
        # IPv6-only ACLs (``ipv6 traffic-filter`` / ``family inet6 filter``): when an iface has one,
        # IPv6 packets use it instead of ``acl_in``/``acl_out``, and IPv4 never sees it.
        self.acl6_in: dict[str, list[AclRule]] = {}
        self.acl6_out: dict[str, list[AclRule]] = {}
        # NAT
        self.nat_inside: set[str] = set()             # iface names
        self.nat_outside: str | None = None
        self.nat_outside_also: set[str] = set()       # further `ip nat outside` ports
        self.nat_own_ip: set[str] = set()             # those a statement of their own names: they translate to their own address
        self.nat_sources: list[IPv4Network] | None = None  # the ACL/rule's source prefixes; None = every inside address
        self.nat_pool: tuple[IPv4Address, IPv4Address] | None = None  # `ip nat pool` first/last address; None = the port's own
        self.nat_overload = True  # False: every inside host takes a pool address of its own and keeps its ports
        self.nat_static: dict[IPv4Address, IPv4Address] = {}  # 1:1 static NAT, inside local -> inside global
        self._nat_bindings: list[NatBinding] = []
        self._nat_next_key = 20000
        self.nptv6: Nptv6Mapping | None = None
        # NAT64 (RFC 6146)
        self.nat64_inside: set[str] = set()            # iface names
        self.nat64_outside: str | None = None
        self._nat64_bindings: list[Nat64Binding] = []
        self._nat64_next_key = 1024
        # (proto, outside_key) -> expiry-timer epoch (sequence-guard, same
        # idiom as _frag_timer_seq/_arp_age_seq/pool.lease_seq).
        self._nat64_seq: dict[tuple[str, int], int] = {}
        # Services
        self.dhcp_pools: list[DhcpPool] = []
        self.dhcp_helpers: dict[str, list[IPv4Address]] = {}   # iface -> DHCP servers (IOS ``ip helper-address``)
        self.dns_zone: dict[str, IPv4Address] = {}
        self.dns_zone6: dict[str, IPv6Address] = {}     # AAAA records (optional)
        self.dns64_prefix: IPv6Network | None = None    # DNS64 (RFC 6147); None = disabled
        # Dynamic routing processes (duck-typed: .on_packet(net, iface, pkt),
        # .start(net), .on_iface_change(net))
        self.processes: list = []
        self.forwarded = 0
        # MPLS / L3VPN (NG-SIM-08). Written by the LDP/L3VPN processes, read by
        # the forwarding pipeline. Empty on a plain IP router = zero overhead.
        self.mpls_enabled = False
        self.lfib: dict[int, LfibEntry] = {}          # local label -> action
        self.mpls_fec: dict[IPv4Network, LfibEntry] = {}  # FEC prefix -> push
        self.vrfs: dict[str, Vrf] = {}                # vrf name -> instance
        self.iface_vrf: dict[str, str] = {}           # iface name -> vrf name
        self.gre: dict[str, tuple[IPv4Address, IPv4Address]] = {}  # tunnel iface -> (source, destination)
        self.vpn_labels: dict[int, str] = {}          # my VPN label -> vrf name
        self.sr_adj: dict[int, AdjSidEntry] = {}      # SR adjacency-SID -> egress
        # VXLAN access ports (NG-SIM-10): iface names whose ingress frames are
        # bridged into the overlay by the VxlanProcess. Empty = zero overhead.
        self.vxlan_ports: set[str] = set()
        # QoS marking rules (NG-SIM-11 §2.3): applied on the egress forward path.
        # Each rule: {"match": {"proto": "udp", "dst_port": 5060}, "set_dscp": 46}
        self.qos_marking: list[dict] = []
        # IPv4 fragment reassembly (P-4): (src, dst, proto, ident) -> buffer.
        self._frag_bufs: dict[tuple, _FragBuf] = {}
        # Same key -> generation counter, so a stale timeout from a buffer
        # already completed/reused can't fire against the wrong generation
        # (the buffer itself is deleted on completion, so the guard can't
        # live on the buffer object the way OSPF's wait_seq does).
        self._frag_timer_seq: dict[tuple, int] = {}

    # ----- route table management -------------------------------------------------
    @property
    def routes(self) -> RouteTable:
        return self._routes

    @routes.setter
    def routes(self, value: list[Route]) -> None:
        self._routes = value if type(value) is RouteTable else RouteTable(value)

    def sync_connected_routes(self) -> None:
        """(Re)derive connected routes from interface addressing (v4 + v6)."""
        self.routes = [r for r in self.routes if r.source != "connected"]
        self.routes6 = [r for r in self.routes6 if r.source != "connected"]
        for iface in self.interfaces.values():
            if iface.uncabled:  # R07: a port whose cable was removed is not a connected network
                continue
            for ip in iface.ips:
                self.routes.append(
                    Route(
                        prefix=ip.network,
                        next_hop=None,
                        iface_name=iface.name,
                        source="connected",
                    )
                )
            for ip6 in iface.ips6:
                self.routes6.append(
                    Route6(
                        prefix=ip6.network,
                        next_hop=None,
                        iface_name=iface.name,
                        source="connected",
                    )
                )

    def add_static_route(
        self, prefix: str | IPv4Network, next_hop: str | IPv4Address
    ) -> Route:
        route = Route(
            prefix=IPv4Network(prefix),
            next_hop=IPv4Address(next_hop),
            iface_name=None,
            source="static",
            metric=0,
        )
        self.routes.append(route)
        return route

    def install_route(self, route: Route) -> None:
        """Install/replace a dynamic route (same prefix + source)."""
        if any(r.source == route.source for r in self.routes.same_prefix(route.prefix)):
            self.routes = [
                r
                for r in self.routes
                if not (r.prefix == route.prefix and r.source == route.source)
            ]
        self.routes.add(route)

    def withdraw_routes(self, source: str, prefixes: set[IPv4Network] | None = None) -> None:
        self.routes = [
            r
            for r in self.routes
            if not (r.source == source and (prefixes is None or r.prefix in prefixes))
        ]

    def lookup(self, dst: IPv4Address, flow_key: bytes | None = None) -> Route | None:
        """Longest-prefix match; ties broken by admin distance/metric, then
        (for a genuine equal-cost group) a deterministic per-flow hash."""
        route = self.routes.lookup(dst, flow_key, self.ad)
        if route is None or self.usable(route):
            return route
        return _lpm([r for r in self.routes if self.usable(r)], dst, flow_key, self.ad)

    def usable(self, route: Route | Route6) -> bool:
        """False for a connected or static route whose own interface is down: it leaves the table, so a floating static
        or a learned route takes over. Protocol routes are the protocol's to withdraw."""
        if route.source not in ("connected", "static"):
            return True
        if route.iface_name:
            iface = self.interfaces.get(route.iface_name)
            return iface is None or iface.l3_up
        if route.next_hop is None:
            return True
        v4 = route.next_hop.version == 4
        via = [i for i in self.interfaces.values() if any(route.next_hop in ip.network for ip in (i.ips if v4 else i.ips6))]
        return not via or any(i.l3_up for i in via)

    def egress_for(
        self, dst: IPv4Address, flow_key: bytes | None = None
    ) -> tuple[Interface, IPv4Address] | None:
        route = self.lookup(dst, flow_key)
        if route is None:
            return None
        next_hop = route.next_hop if route.next_hop is not None else dst
        iface = self.interfaces.get(route.iface_name) if route.iface_name else None
        if iface is None:
            # Recursive resolution: find the connected iface for the next hop.
            for cand in self.interfaces.values():
                for ip in cand.ips:
                    if next_hop in ip.network:
                        return cand, next_hop
            # A BGP route's NEXT_HOP (kept unchanged across iBGP, RFC 4271 §5.1.3)
            # resolves through the IGP/static route toward it.
            if route.source in ("ebgp", "ibgp") and next_hop != dst:
                via = self.lookup(next_hop, flow_key)
                if via is not None and via.source not in ("ebgp", "ibgp"):
                    return self.egress_for(next_hop, flow_key)
            return None
        return iface, next_hop

    # ----- IPv6 route table --------------------------------------------------------
    def add_static_route6(
        self,
        prefix: str | IPv6Network,
        next_hop: str | IPv6Address,
        iface_name: str | None = None,
    ) -> Route6:
        """Static v6 route. ``iface_name`` is required when the next hop is a
        link-local address (fe80:: is ambiguous without a port)."""
        route = Route6(
            prefix=IPv6Network(prefix),
            next_hop=IPv6Address(next_hop),
            iface_name=iface_name,
            source="static",
            metric=0,
        )
        self.routes6.append(route)
        return route

    def lookup6(self, dst: IPv6Address, flow_key: bytes | None = None) -> Route6 | None:
        """Longest-prefix match; same tie-break + per-flow ECMP hash as
        :meth:`lookup` (shared ``_lpm``)."""
        route = _lpm(self.routes6, dst, flow_key, self.ad)
        if route is None or self.usable(route):
            return route
        return _lpm([r for r in self.routes6 if self.usable(r)], dst, flow_key, self.ad)

    def egress_for6(
        self, dst: IPv6Address, flow_key: bytes | None = None
    ) -> tuple[Interface, IPv6Address] | None:
        if dst.is_link_local or dst.is_multicast:
            return super().egress_for6(dst)
        route = self.lookup6(dst, flow_key)
        if route is None:
            return None
        next_hop = route.next_hop if route.next_hop is not None else dst
        iface = self.interfaces.get(route.iface_name) if route.iface_name else None
        if iface is None:
            for cand in self.interfaces.values():
                for ip6 in cand.ips6:
                    if next_hop in ip6.network:
                        return cand, next_hop
            return None
        return iface, next_hop

    # ----- ingress -----------------------------------------------------------------
    def bridges(self, iface: Interface) -> bool:
        return iface.name in self.vxlan_ports  # an access port of the overlay

    def on_frame(self, net: Network, iface: Interface, frame: EthernetFrame) -> None:
        if not self.powered_on:
            return
        # VXLAN access port (NG-SIM-10): the tenant frame is bridged into the
        # overlay, so it is *not* addressed to this router's MAC — intercept it
        # before the normal "addressed to me" NIC filter drops it.
        if iface.name in self.vxlan_ports:
            for proc in self.processes:
                if getattr(proc, "proto", "") == "vxlan":
                    proc.on_access_frame(net, iface, frame)
            return
        if (
            frame.dst_mac not in (iface.mac, BROADCAST_MAC)
            and frame.dst_mac not in self.mac_aliases
            and not MacAddr(frame.dst_mac).is_multicast
        ):
            return

        payload = frame.payload
        if isinstance(payload, ArpPacket):
            self._handle_arp(net, iface, payload)
            return
        if isinstance(payload, MplsPacket):
            self._mpls_forward(net, iface, payload)
            return
        if isinstance(payload, MPLS_L2_PDUS):
            # LDP rides raw L2 (no IP), dispatched here like IS-IS. Pass the
            # whole frame so the process can learn the L2 next hop (src_mac).
            # SR (NG-SIM-09 A5) no longer has a PDU here -- it reads OSPF's
            # opaque LSAs and arp_table instead, see protocols/sr.py.
            for proc in self.processes:
                if getattr(proc, "proto", "") == "ldp":
                    proc.on_frame(net, iface, frame)
            return
        if isinstance(payload, ISIS_PDUS):
            # IS-IS rides on raw L2 (no IP), so it is dispatched here at the
            # frame edge rather than in _local_deliver like OSPF/BGP.
            for proc in self.processes:
                if getattr(proc, "proto", "") == "isis":
                    proc.on_frame(net, iface, payload)
            return
        if isinstance(payload, Ipv6Packet):
            self._on_ipv6(net, iface, payload)
            return
        if not isinstance(payload, Ipv4Packet):
            return
        pkt = payload

        # Ingress ACL.
        if not self._acl_permits(self.acl_in.get(iface.name), pkt):
            net.record_drop("acl_deny_in")
            if not self.acl_quiet:
                self._send_icmp_error(net, pkt, icmp_type=3, code=13)  # admin prohibited
            return

        # NAT64 return traffic: an IPv4 reply addressed to this router's own
        # outside address, for a session a v6-only inside host opened. Fully
        # handled here (translated + re-injected into the v6 side) — unlike
        # NAT44 inbound below, there's no "continue forwarding" step in the
        # same address family to fall through to.
        if (
            self.nat64_outside
            and iface.name == self.nat64_outside
            and iface.has_ip(pkt.dst)
            and self._nat64_inbound(net, pkt)
        ):
            return

        # Hairpin: an inside host reaching another one through our outside address.
        if self.nat_outside and iface.name in self.nat_inside and self._nat_hairpin(net, pkt):
            if pkt.src != pkt.dst:
                self._forward(net, iface, pkt)
            return

        # NAT precedes local delivery: traffic arriving on the outside iface
        # addressed to the NAT address may belong to an inside binding.
        if (
            self._nat_is_outside(iface.name)
            and (self._nat_address(pkt.dst) or self._nat_global(pkt.dst))
        ):
            if self._nat_inbound(net, pkt):
                self._forward(net, iface, pkt)
                return
            if not self.owns_ip(pkt.dst):
                net.record_drop("nat_no_translation")
                return

        broadcastish = pkt.dst == LIMITED_BROADCAST or (
            iface.ip and pkt.dst == iface.ip.network.broadcast_address
        )
        if self.owns_ip(pkt.dst) or broadcastish or pkt.dst.is_multicast:
            self._local_deliver(net, iface, pkt)
            return

        self._forward(net, iface, pkt)

    def _handle_arp(self, net: Network, iface: Interface, arp: ArpPacket) -> None:
        super()._handle_arp(net, iface, arp)
        if arp.op == "request":
            # Pool and static NAT addresses live on this router: it answers for them on the outside port.
            if self._nat_is_outside(iface.name) and self._nat_global(arp.target_ip) and not iface.has_ip(arp.target_ip):
                iface.transmit(net, EthernetFrame(
                    src_mac=iface.mac, dst_mac=arp.sender_mac, ethertype=ETH_ARP,
                    payload=ArpPacket(op="reply", sender_mac=iface.mac, sender_ip=arp.target_ip,
                                      target_mac=arp.sender_mac, target_ip=arp.sender_ip)))
            # A VRRP master answers for the virtual IP with the virtual MAC.
            for proc in self.processes:
                if getattr(proc, "proto", "") == "vrrp":
                    proc.on_arp_request(net, iface, arp)

    # ----- forwarding pipeline --------------------------------------------------------
    def _forward(self, net: Network, in_iface: Interface, pkt: Ipv4Packet) -> None:
        if not self.ip_forwarding:
            net.record_drop("routing_disabled")
            return
        # Traffic entering a VRF interface is confined to that VRF's RIB — the
        # root of L3VPN isolation (NG-SIM-08).
        vrf_name = self.iface_vrf.get(in_iface.name)
        if vrf_name is not None:
            self._forward_vrf(net, pkt, vrf_name, in_iface.name)
            return
        if pkt.ttl <= 1:
            net.record_drop("ttl_expired")
            self._send_icmp_error(net, pkt, icmp_type=11, code=0)
            return
        pkt.ttl -= 1

        route = self.lookup(pkt.dst, flow_key_v4(pkt))
        if route is None:
            net.record_drop("no_route")
            self._send_icmp_error(net, pkt, icmp_type=3, code=0)
            return
        if route.blackhole:
            net.record_drop("blackhole")
            return
        next_hop = route.next_hop if route.next_hop is not None else pkt.dst
        out = self.interfaces.get(route.iface_name) if route.iface_name else None
        if out is None:
            resolved = self.egress_for(pkt.dst, flow_key_v4(pkt))
            if resolved is None:
                net.record_drop("no_route")
                self._send_icmp_error(net, pkt, icmp_type=3, code=0)
                return
            out, next_hop = resolved

        # NAT: source-translate inside -> outside, restore outside -> inside.
        if self.nat_outside:
            if in_iface.name in self.nat_inside and self._nat_is_outside(out.name) and self._nat_applies(pkt):
                if not self._nat_outbound(net, out, pkt):
                    return
            elif self._nat_is_outside(in_iface.name):
                self._nat_inbound(net, pkt)
                # Destination (and possibly port) may have changed; re-route
                # with a freshly computed flow key.
                resolved = self.egress_for(pkt.dst, flow_key_v4(pkt))
                if resolved is None:
                    net.record_drop("no_route")
                    return
                out, next_hop = resolved

        if not self._acl_permits(self.acl_out.get(out.name), pkt):
            net.record_drop("acl_deny_out")
            if not self.acl_quiet:
                self._send_icmp_error(net, pkt, icmp_type=3, code=13)
            return

        # QoS marking: mutate DSCP before egress enqueue (§2.3).
        if self.qos_marking:
            apply_marking(self.qos_marking, pkt)

        self.forwarded += 1
        self._resolve_and_send(net, out, next_hop, pkt)

    # ----- MPLS / L3VPN forwarding (NG-SIM-08) --------------------------------------
    def _forward_vrf(self, net: Network, pkt: Ipv4Packet, vrf_name: str, in_name: str = "") -> None:
        """Forward an IP packet that entered a VRF interface, using only that
        VRF's RIB. A remote (VPNv4) route triggers MPLS encapsulation; a local
        route stays inside the VRF."""
        if pkt.ttl <= 1:
            net.record_drop("ttl_expired")
            self._send_icmp_error(net, pkt, icmp_type=11, code=0)
            return
        pkt.ttl -= 1
        self._vrf_deliver(net, pkt, vrf_name, in_name)

    def _vrf_deliver(self, net: Network, pkt: Ipv4Packet, vrf_name: str, in_name: str = "") -> None:
        vrf = self.vrfs.get(vrf_name)
        route = vrf.lookup(pkt.dst, flow_key_v4(pkt)) if vrf else None
        if route is not None and not self.usable(route):  # its own port is down: a floating static takes over, as globally
            route = _lpm([r for r in vrf.routes if self.usable(r)], pkt.dst, flow_key_v4(pkt))
        if route is None:
            net.record_drop("no_route")
            self._send_icmp_error(net, pkt, icmp_type=3, code=0)
            return
        if route.vpn_label is not None and route.next_hop is not None:
            self._mpls_encap(net, pkt, route)
            return
        # Local VRF route (a directly-connected CE on this PE): send it out.
        next_hop = route.next_hop if route.next_hop is not None else pkt.dst
        out = self.interfaces.get(route.iface_name) if route.iface_name else None
        if out is None:
            net.record_drop("no_route")
            return
        # Source NAT between two ports of the VRF; the way back is translated on arrival, before the VRF lookup.
        if in_name in self.nat_inside and self._nat_is_outside(out.name) and self._nat_applies(pkt) \
                and not self._nat_outbound(net, out, pkt):
            return
        self.forwarded += 1
        self._resolve_and_send(net, out, next_hop, pkt)

    def _mpls_encap(self, net: Network, pkt: Ipv4Packet, route: Route) -> None:
        """Push [transport_label, vpn_label] and send the labelled packet toward
        the egress PE (``route.next_hop`` = its loopback)."""
        fec = self.mpls_fec.get(IPv4Network(f"{route.next_hop}/32"))
        if fec is None or fec.out_label is None or fec.out_iface is None:
            net.record_drop("mpls_no_lsp")
            return
        out = self.interfaces.get(fec.out_iface)
        if out is None:
            net.record_drop("mpls_no_iface")
            return
        out.transmit(
            net,
            EthernetFrame(
                src_mac=out.mac,
                dst_mac=fec.nh_mac,
                ethertype=ETH_MPLS,
                # RFC 3443 §3.1 uniform model: label TTL = IP TTL (already decremented);
                # TC from the DSCP class selector (RFC 5462 / RFC 3270 default mapping).
                payload=MplsPacket(labels=[fec.out_label, route.vpn_label], inner=pkt,
                                   ttl=pkt.ttl, tc=pkt.dscp >> 3),
            ),
        )

    def _mpls_forward(self, net: Network, iface: Interface, mpls: MplsPacket) -> None:
        """Label-switch: pop VPN labels into the local VRF, pop our own transport
        label at the LSP egress, swap transit labels toward the next LSR.

        TTL (RFC 3032 §2.4, uniform model RFC 3443 §3.1): a received packet's label
        TTL is decremented once here; at <= 1 it is dropped with ICMP Time Exceeded
        to the inner source. Popping to bare IP copies the outgoing TTL into the IP
        header when smaller. ``iface is None`` = imposed locally (SR head end), no
        decrement. shortcut: no ICMP tunnelling along the LSP (RFC 3032 §2.3.2), so
        a P router without a route to the source drops the error; upgrade with a
        VPN-aware traceroute."""
        labels = list(mpls.labels)
        ttl = mpls.ttl
        inner = mpls.inner
        if iface is not None:
            if ttl <= 1:
                net.record_drop("mpls_ttl_expired")
                if isinstance(inner, Ipv4Packet):
                    self._send_icmp_error(net, inner, icmp_type=11, code=0)
                return
            ttl -= 1
        if isinstance(inner, Ipv4Packet) and ttl < inner.ttl:
            inner.ttl = ttl    # uniform model: the hidden IP TTL tracks the label TTL, seen once popped

        def labelled(stack: list[int]) -> MplsPacket:
            return MplsPacket(labels=stack, inner=inner, ttl=ttl, tc=mpls.tc)

        while labels:
            top = labels[0]
            vrf_name = self.vpn_labels.get(top)
            if vrf_name is not None:            # egress PE: this is a VPN label
                if mpls.inner is None:
                    return
                self._vrf_deliver(net, mpls.inner, vrf_name)
                return
            adj = self.sr_adj.get(top)
            if adj is not None:                 # SR adjacency-SID: pop, egress
                labels.pop(0)                   # out this specific L2 adjacency
                out = self.interfaces.get(adj.out_iface)
                if out is None:
                    net.record_drop("mpls_no_iface")
                    return
                out.transmit(
                    net,
                    EthernetFrame(
                        src_mac=out.mac,
                        dst_mac=adj.nh_mac,
                        ethertype=ETH_MPLS,
                        payload=labelled(labels),
                    ),
                )
                return
            entry = self.lfib.get(top)
            if entry is None:
                net.record_drop("mpls_no_label")
                return
            if entry.action == "pop":           # LSP egress for this transport FEC
                labels.pop(0)
                continue                        # examine the next (VPN) label
            if entry.action == "php":           # penultimate hop: pop, don't swap-to-3
                labels.pop(0)
                out = self.interfaces.get(entry.out_iface) if entry.out_iface else None
                if out is None:
                    net.record_drop("mpls_no_iface")
                    return
                if labels:                      # a label (e.g. VPN) survives underneath
                    out.transmit(
                        net,
                        EthernetFrame(
                            src_mac=out.mac,
                            dst_mac=entry.nh_mac,
                            ethertype=ETH_MPLS,
                            payload=labelled(labels),
                        ),
                    )
                elif mpls.inner is not None:    # implicit-null: bare packet to the egress
                    out.transmit(
                        net,
                        EthernetFrame(
                            src_mac=out.mac,
                            dst_mac=entry.nh_mac,
                            ethertype=ETH_IPV4,
                            payload=mpls.inner,
                        ),
                    )
                return
            out = self.interfaces.get(entry.out_iface) if entry.out_iface else None
            if out is None or entry.out_label is None:
                net.record_drop("mpls_no_iface")
                return
            labels[0] = entry.out_label         # swap
            out.transmit(
                net,
                EthernetFrame(
                    src_mac=out.mac,
                    dst_mac=entry.nh_mac,
                    ethertype=ETH_MPLS,
                    payload=labelled(labels),
                ),
            )
            return
        # Stack fully popped and no VPN label matched: forward the inner packet.
        if mpls.inner is not None:
            self._forward(net, iface, mpls.inner)

    def _acl_permits(self, rules: list[AclRule] | None, pkt: Ipv4Packet | Ipv6Packet) -> bool:
        self.acl_quiet = False
        if not rules:
            return True
        # RFC 7112 evasion guard: an extension-header chain this engine can't
        # vouch for (too long, or a header type it doesn't recognize) means
        # the proto/port a rule would match on can't be trusted either — so
        # it never gets the chance to. This only fires when an ACL is
        # actually configured (the ``not rules`` guard above already passed);
        # a link with no ACL has nothing here to evade.
        if isinstance(pkt, Ipv6Packet) and not pkt.ext_headers_ok():
            return False
        for rule in rules:
            if rule.matches(pkt):
                rule.hits += 1
                self.acl_quiet = rule.action == "discard"
                return rule.action == "permit"
        return False  # implicit deny at the end of a configured ACL

    def send_ip(self, net: Network, packet: Ipv4Packet) -> None:
        if self.acl_out_local and (route := self.egress_for(packet.dst)) is not None \
                and not self._acl_permits(self.acl_out.get(route[0].name), packet):
            net.record_drop("acl_deny_out")
            return
        super().send_ip(net, packet)

    def _resolve_and_send(
        self, net: Network, iface: Interface, next_hop: IPv4Address, packet: Ipv4Packet
    ) -> None:
        tun = self.gre.get(iface.name)
        if tun is None:
            super()._resolve_and_send(net, iface, next_hop, packet)
            return
        out = self.egress_for(tun[1])
        if out is None or out[0].name in self.gre:  # IOS takes the tunnel down on recursive routing
            net.record_drop("gre_recursion" if out else "no_route")
            return
        self.send_ip(net, Ipv4Packet(src=tun[0], dst=tun[1], proto=PROTO_GRE, ttl=255, dscp=packet.dscp,
                                     dont_fragment=False, payload=GrePacket(packet)))

    # ----- local delivery ------------------------------------------------------------
    def _local_deliver(self, net: Network, iface: Interface, pkt: Ipv4Packet) -> None:
        # Local import: engine.netstack.protocols/__init__ pulls in ospf.py et al,
        # which import Route/Router from this module — a module-level import here
        # would deadlock on the partially-initialized routing module.
        from engine.netstack.protocols.vrrp import PROTO_VRRP

        if pkt.more_fragments or pkt.fragment_offset:
            reassembled = self._reassemble(net, pkt)
            if reassembled is None:
                return  # buffered, awaiting more fragments (or already done)
            pkt = reassembled

        if pkt.proto == PROTO_ICMP:
            icmp = pkt.payload
            if isinstance(icmp, IcmpMessage) and icmp.type == 0:
                net.ping_reply_received(self, pkt, icmp)
                return
            if isinstance(icmp, IcmpMessage) and icmp.type in (3, 11):
                net.on_icmp(self, pkt, icmp)
                return
            self._handle_icmp_to_self(net, pkt)
            return
        if pkt.proto == PROTO_OSPF:
            for proc in self.processes:
                if getattr(proc, "proto", "") == "ospf":
                    proc.on_packet(net, iface, pkt)
            return
        if pkt.proto == PROTO_GRE and isinstance(pkt.payload, GrePacket):
            inner = pkt.payload.inner
            tun = next((n for n, (src, dst) in self.gre.items() if src == pkt.dst and dst == pkt.src), None)
            if tun is None or not isinstance(inner, Ipv4Packet):
                net.record_drop("gre_no_tunnel")
                return
            ifc = self.interfaces[tun]
            if self.owns_ip(inner.dst) or inner.dst.is_multicast:
                self._local_deliver(net, ifc, inner)
            else:
                self._forward(net, ifc, inner)
            return
        if pkt.proto == PROTO_VRRP:
            for proc in self.processes:
                if getattr(proc, "proto", "") == "vrrp":
                    proc.on_packet(net, iface, pkt)
            return
        if pkt.proto == PROTO_TCP and isinstance(pkt.payload, TcpSegment):
            seg = pkt.payload
            if seg.dst_port == 179 or seg.src_port == 179:
                # Port 179 carries BGP-4 plus the VPNv4 and EVPN side-channels;
                # hand to all — each process ignores messages that aren't its own.
                for proc in self.processes:
                    if getattr(proc, "proto", "") in ("bgp", "l3vpn", "vxlan"):
                        proc.on_packet(net, iface, pkt)
                return
            self._handle_tcp(net, iface, pkt)
            return
        if pkt.proto == PROTO_UDP and isinstance(pkt.payload, UdpSegment):
            udp = pkt.payload
            app = udp.payload
            if isinstance(app, VxlanPacket) and udp.dst_port == VXLAN_UDP_PORT:
                # VTEP decapsulation (NG-SIM-10): hand the overlay packet to the
                # VxlanProcess, which bridges the inner frame to a local access
                # port in the matching VNI.
                for proc in self.processes:
                    if getattr(proc, "proto", "") == "vxlan":
                        proc.on_overlay(net, pkt, app)
                return
            if isinstance(app, DhcpMessage) and udp.dst_port == 67:
                if not self._dhcp_relay(net, iface, app):
                    self._dhcp_serve(net, iface, app)
                return
            if isinstance(app, DnsMessage) and udp.dst_port == 53 and app.op == "query":
                self._dns_serve(net, iface, pkt, udp, app)
                return

    # ----- IPv4 fragment reassembly (P-4, RFC 791 sec 3.2) -----------------------------
    def _reassemble(self, net: Network, pkt: Ipv4Packet) -> Ipv4Packet | None:
        key = (pkt.src, pkt.dst, pkt.proto, pkt.identification)
        buf = self._frag_bufs.get(key)
        if buf is None:
            buf = _FragBuf()
            self._frag_bufs[key] = buf
            self._arm_frag_timer(net, key)
        buf.parts[pkt.fragment_offset] = pkt.frag_len
        if pkt.fragment_offset == 0:
            buf.payload0 = pkt.payload
            buf.template = pkt
        if not pkt.more_fragments:
            buf.total_len = pkt.fragment_offset + pkt.frag_len

        if not buf.complete():
            return None

        del self._frag_bufs[key]
        self._frag_timer_seq.pop(key, None)
        tmpl = buf.template if buf.template is not None else pkt
        return replace(
            tmpl,
            payload=buf.payload0,
            payload_len=buf.total_len or 0,
            identification=0,
            more_fragments=False,
            fragment_offset=0,
            frag_len=0,
        )

    def _arm_frag_timer(self, net: Network, key: tuple) -> None:
        seq = self._frag_timer_seq.get(key, 0) + 1
        self._frag_timer_seq[key] = seq
        net.scheduler.schedule_after(
            FRAG_REASSEMBLY_TIMEOUT,
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e: self._frag_timeout(net, key, seq),
                node_id=self.node_id,
            ),
        )

    def _frag_timeout(self, net: Network, key: tuple, seq: int) -> None:
        if self._frag_timer_seq.get(key) != seq:
            return  # superseded: reassembled already, or a newer datagram reused this key
        buf = self._frag_bufs.pop(key, None)
        self._frag_timer_seq.pop(key, None)
        if buf is None or buf.template is None:
            return
        self._send_icmp_error(net, buf.template, icmp_type=11, code=1)  # reassembly timeout

    # ----- IPv6 ingress + forwarding pipeline ----------------------------------------
    def _on_ipv6(self, net: Network, iface: Interface, pkt: Ipv6Packet) -> None:
        if not self._acl_permits(self.acl6_in.get(iface.name, self.acl_in.get(iface.name)), pkt):
            net.record_drop("acl_deny_in")
            # RFC 4443 §2.4(e.1): never send an ICMPv6 error about a packet
            # destined to a multicast address (NS/RS/RA all are) — deny
            # ND/RA here means it silently doesn't happen, exactly as a
            # real filtered link behaves; a denied unicast packet (e.g. an
            # echo) still gets the usual prohibited-unreachable.
            if not pkt.dst.is_multicast and not self.acl_quiet:
                self._send_icmpv6_error(net, pkt, icmp_type=1, code=1)
            return
        if (
            self.owns_ip6(pkt.dst)
            or iface.joined_group(pkt.dst)
            or pkt.dst == ALL_ROUTERS_V6
        ):
            if pkt.proto == PROTO_ICMPV6 and isinstance(pkt.payload, Icmpv6Message):
                self._handle_icmpv6(net, iface, pkt, pkt.payload)
            elif pkt.proto == PROTO_UDP and isinstance(pkt.payload, UdpSegment):
                udp = pkt.payload
                app = udp.payload
                if isinstance(app, DnsMessage) and udp.dst_port == 53 and app.op == "query":
                    self._dns_serve6(net, iface, pkt, udp, app)
            return
        if pkt.dst.is_multicast or pkt.dst.is_link_local:
            return  # never forwarded off-link
        self._forward6(net, iface, pkt)

    def _forward6(self, net: Network, in_iface: Interface, pkt: Ipv6Packet) -> None:
        if not self.ip_forwarding:
            net.record_drop("routing_disabled")
            return
        if pkt.hop_limit <= 1:
            net.record_drop("hop_limit_expired")
            self._send_icmpv6_error(net, pkt, icmp_type=3, code=0)
            return
        pkt.hop_limit -= 1

        # NAT64 outbound: an inside host reaching into the well-known prefix
        # is leaving the IPv6 realm entirely, so this hop's translation
        # replaces the rest of the IPv6 forwarding pipeline (route lookup,
        # NPTv6, ACL-out) with the IPv4 send path instead.
        if (
            self.nat64_outside
            and in_iface.name in self.nat64_inside
            and pkt.dst in NAT64_WELLKNOWN_PREFIX
        ):
            self._nat64_outbound(net, pkt)
            return

        # NPTv6 inbound: destination arriving from outside, addressed into
        # the external prefix, must be translated back to internal *before*
        # route lookup — the route table only knows the internal prefix.
        if (
            self.nptv6
            and in_iface.name == self.nptv6.outside_iface
            and pkt.dst in self.nptv6.external
        ):
            translated = self.nptv6.to_internal(pkt.dst)
            if translated is None:
                net.record_drop("nptv6_untranslatable")
                self._send_icmpv6_error(net, pkt, icmp_type=1, code=0)
                return
            pkt.dst = translated

        resolved = self.egress_for6(pkt.dst, flow_key_v6(pkt))
        if resolved is None:
            net.record_drop("no_route6")
            self._send_icmpv6_error(net, pkt, icmp_type=1, code=0)
            return
        out, next_hop = resolved

        # NPTv6 outbound: source leaving via the configured outside
        # interface, from within the internal prefix, is rewritten to the
        # external prefix (stateless, algorithmic — RFC 6296 §3.2).
        if (
            self.nptv6
            and in_iface.name in self.nptv6.inside_ifaces
            and out.name == self.nptv6.outside_iface
            and pkt.src in self.nptv6.internal
        ):
            translated = self.nptv6.to_external(pkt.src)
            if translated is None:
                net.record_drop("nptv6_untranslatable")
                self._send_icmpv6_error(net, pkt, icmp_type=1, code=0)
                return
            pkt.src = translated

        if not self._acl_permits(self.acl6_out.get(out.name, self.acl_out.get(out.name)), pkt):
            net.record_drop("acl_deny_out")
            if not self.acl_quiet:
                self._send_icmpv6_error(net, pkt, icmp_type=1, code=1)
            return

        self.forwarded += 1
        self._resolve_and_send6(net, out, next_hop, pkt)

    def on_ndp_router(
        self, net: Network, iface: Interface, pkt: Ipv6Packet, icmp: Icmpv6Message
    ) -> None:
        # Routers answer solicitations immediately (solicited RA).
        if icmp.type == 133 and self.ra_enabled:
            if icmp.ll_addr and not pkt.src.is_unspecified:
                self._nd_learn(net, iface, pkt.src, icmp.ll_addr)
            self._send_ra(net, iface)

    def enable_ra(self, interval: float = 30.0) -> None:
        self.ra_enabled = True
        self.ra_interval = interval

    def on_start(self, net: Network) -> None:
        if not self.ra_enabled:
            return
        for iface in self.interfaces.values():
            if iface.ips6:
                self._schedule_ra(net, iface, first=True)

    def _schedule_ra(self, net: Network, iface: Interface, first: bool = False) -> None:
        net.scheduler.schedule_after(
            0.05 if first else self.ra_interval,
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e, i=iface: self._ra_tick(net, i),
                node_id=self.node_id,
            ),
        )

    def _ra_tick(self, net: Network, iface: Interface) -> None:
        if not self.ra_enabled:
            return
        if self.powered_on and iface.is_up:
            self._send_ra(net, iface)
        self._schedule_ra(net, iface)

    def _send_ra(self, net: Network, iface: Interface) -> None:
        """Unsolicited/solicited RA to all-nodes: advertise this port's /64s."""
        prefixes = tuple(
            str(ip6.network) for ip6 in iface.ips6 if ip6.network.prefixlen == 64
        )
        iface.transmit(
            net,
            EthernetFrame(
                src_mac=iface.mac,
                dst_mac="33:33:00:00:00:01",
                ethertype=ETH_IPV6,
                payload=Ipv6Packet(
                    src=iface.link_local.ip,
                    dst=ALL_NODES_V6,
                    proto=PROTO_ICMPV6,
                    hop_limit=255,
                    payload=Icmpv6Message(
                        type=134,
                        ll_addr=str(iface.mac),
                        prefixes=prefixes,
                        router_lifetime=int(self.ra_interval * 3),
                    ),
                ),
            ),
        )

    def _send_icmpv6_error(
        self, net: Network, offending: Ipv6Packet, icmp_type: int, code: int
    ) -> None:
        # Never generate errors about errors, nor toward multicast sources.
        inner = offending.payload
        if isinstance(inner, Icmpv6Message) and inner.type in (1, 2, 3):
            return
        if offending.src.is_multicast or offending.src.is_unspecified:
            return
        route = self.egress_for6(offending.src)
        if route is None:
            return
        out = route[0]
        src_ip = out.ips6[0].ip if out.ips6 else out.link_local.ip
        orig_ident = getattr(inner, "ident", 0) if isinstance(inner, Icmpv6Message) else 0
        orig_seq = getattr(inner, "seq", 0) if isinstance(inner, Icmpv6Message) else 0
        self.send_ip6(
            net,
            Ipv6Packet(
                src=src_ip,
                dst=offending.src,
                proto=PROTO_ICMPV6,
                hop_limit=64,
                payload=Icmpv6Message(
                    type=icmp_type,
                    code=code,
                    data_len=48,
                    original=(str(offending.src), str(offending.dst)),
                    orig_ident=orig_ident,
                    orig_seq=orig_seq,
                ),
            ),
        )

    # ----- ICMP error generation ----------------------------------------------------
    def _send_icmp_error(
        self, net: Network, offending: Ipv4Packet, icmp_type: int, code: int
    ) -> None:
        # Never generate errors about errors (RFC 1122).
        inner = offending.payload
        if isinstance(inner, IcmpMessage) and inner.type in (3, 11):
            return
        route = self.egress_for(offending.src)
        if route is None:
            return
        src_ip = route[0].ip.ip if route[0].ip else None
        if src_ip is None:
            return
        orig_ident = getattr(inner, "ident", 0) if isinstance(inner, IcmpMessage) else 0
        orig_seq = getattr(inner, "seq", 0) if isinstance(inner, IcmpMessage) else 0
        orig_sport = inner.src_port if isinstance(inner, (UdpSegment, TcpSegment)) else 0
        self.send_ip(
            net,
            Ipv4Packet(
                src=src_ip,
                dst=offending.src,
                proto=PROTO_ICMP,
                ttl=64,
                payload=IcmpMessage(
                    type=icmp_type,
                    code=code,
                    data_len=28,
                    original=(str(offending.src), str(offending.dst)),
                    orig_ident=orig_ident,
                    orig_seq=orig_seq,
                    orig_proto=offending.proto_name,
                    orig_sport=orig_sport,
                ),
            ),
        )

    def on_mtu_drop(self, net: Network, iface: Interface, frame: EthernetFrame) -> None:
        pkt = frame.payload
        if isinstance(pkt, Ipv4Packet):
            self._send_icmp_error(net, pkt, icmp_type=3, code=4)  # frag needed
        elif isinstance(pkt, Ipv6Packet):
            self._send_icmpv6_error(net, pkt, icmp_type=2, code=0)  # packet too big

    # ----- NAT44 (PAT) ------------------------------------------------------------------
    def enable_nat(
        self,
        inside: list[str],
        outside: str,
        port_forwards: list[tuple[str, int, str, int]] | None = None,
        *,
        from_cli: bool = False,
    ) -> None:
        """``port_forwards``: static inbound mappings (RFC 3022 §4, §2.2), each
        ``(proto, outside_port, inside_ip, inside_port)`` — active immediately,
        no prior outbound traffic required. Declared here (config/topology
        intent), not created by traffic, so a rebuild-from-intent replay (e.g.
        ``/seek``) has the binding from the start, same as ``nat_inside``/
        ``nat_outside`` themselves."""
        self._nat_bindings = [b for b in self._nat_bindings  # a console sync restates its own mappings
                              if (b.static or outside == self.nat_outside) and not (from_cli and b.from_cli)]
        self.nat_inside = set(inside)
        self.nat_outside = outside
        self.nat_outside_also = set()
        self.nat_own_ip = set()
        out_iface = self.interfaces.get(outside)
        outside_ip = out_iface.ip.ip if out_iface and out_iface.ip else None
        for proto, out_port, inside_ip, in_port in port_forwards or []:
            if from_cli and any(b.static and b.proto == proto and b.outside_key == out_port for b in self._nat_bindings):
                continue
            self._nat_bindings.append(
                NatBinding(
                    inside_ip=IPv4Address(inside_ip),
                    inside_key=in_port,
                    outside_ip=outside_ip,
                    outside_key=out_port,
                    proto=proto,
                    static=True,
                    from_cli=from_cli,
                )
            )

    def _nat_key(self, pkt: Ipv4Packet) -> int | None:
        l4 = pkt.payload
        if isinstance(l4, IcmpMessage):
            return l4.ident
        if isinstance(l4, (UdpSegment, TcpSegment)):
            return l4.src_port
        return None

    def disable_nat(self) -> None:
        """The console removed NAT: no translation is left to come back to life when it is configured again."""
        self.nat_inside, self.nat_outside, self.nat_sources = set(), None, None
        self.nat_outside_also = set()
        self.nat_own_ip = set()
        self.nat_pool, self.nat_overload, self.nat_static = None, True, {}
        self._nat_bindings = [b for b in self._nat_bindings if b.static and not b.from_cli]

    def _nat_address(self, ip: IPv4Address) -> bool:
        """An address of any outside port: the one translated to need not be the one the reply comes in by."""
        return any(self._nat_is_outside(n) and i.has_ip(ip) for n, i in self.interfaces.items())

    def _nat_is_outside(self, name: str) -> bool:
        return self.nat_outside is not None and (name == self.nat_outside or name in self.nat_outside_also)

    def set_nat_globals(self, pool: tuple[IPv4Address, IPv4Address] | None, overload: bool,
                        static: dict[IPv4Address, IPv4Address]) -> None:
        """Outside addresses other than the port's own. Translations made for the previous pool are dropped."""
        if (pool, overload) != (self.nat_pool, self.nat_overload):
            self._nat_bindings = [b for b in self._nat_bindings if b.static]
        self.nat_pool, self.nat_overload, self.nat_static = pool, overload, static

    def _nat_global(self, ip: IPv4Address) -> bool:
        return (self.nat_pool is not None and self.nat_pool[0] <= ip <= self.nat_pool[1]) or ip in self.nat_static.values()

    def _nat_pool_ip(self, inside: IPv4Address) -> IPv4Address | None:
        """Pool address for ``inside``. Overload shares the first one; otherwise the host keeps the address it has, or takes
        the first free one, until the pool runs out."""
        first, last = self.nat_pool
        if self.nat_overload:
            return first  # ponytail: one address (64k ports per protocol); IOS moves to the next when it is full
        used = {b.outside_ip: b.inside_ip for b in self._nat_bindings if not b.static}
        held = next((o for o, i in used.items() if i == inside), None)
        if held is not None:
            return held
        taken = used.keys() | set(self.nat_static.values())
        return next((ip for ip in map(IPv4Address, range(int(first), int(last) + 1)) if ip not in taken), None)

    def _nat_applies(self, pkt: Ipv4Packet) -> bool:
        """The ACL/rule names this source, or a static mapping owns it (a published server need not be in the ACL)."""
        if pkt.src in self.nat_static or self.nat_sources is None or any(pkt.src in n for n in self.nat_sources):
            return True
        key = self._nat_key(pkt)
        return any(b.static and b.inside_ip == pkt.src and b.inside_key == key and b.proto == pkt.proto_name
                   for b in self._nat_bindings)

    def _nat_expire(self, now: float) -> None:
        """Drop idle dynamic bindings (lazy, driven by sim time so it stays
        deterministic): RFC 4787 REQ-5, RFC 5382 REQ-5, RFC 5508 REQ-1."""
        self._nat_bindings = [
            b for b in self._nat_bindings
            if b.static or now - b.last_used < _nat_timeout(b.proto, b.tcp_established)
        ]

    def _nat_alloc_key(self, proto: str) -> int | None:
        """Next free outside port/ident in [NAT_PORT_MIN, 65535], wrapping and
        skipping keys still bound for ``proto``; None when the pool is full."""
        used = {b.outside_key for b in self._nat_bindings if b.proto == proto}
        span = NAT64_MAX_PORT - NAT_PORT_MIN + 1
        for i in range(1, span + 1):
            key = NAT_PORT_MIN + (self._nat_next_key - NAT_PORT_MIN + i) % span
            if key not in used:
                self._nat_next_key = key
                return key
        return None

    def _nat_outbound(self, net: Network, out: Interface, pkt: Ipv4Packet) -> bool:
        self._nat_expire(net.now)
        # the address belongs to the interface the statement names, whichever outside port the packet leaves by
        if out.name in self.nat_outside_also - self.nat_own_ip:
            out = self.interfaces.get(self.nat_outside or "", out)
        outside_ip = out.ip.ip if out.ip else None
        if outside_ip is None:
            net.record_drop("nat_no_outside_ip")
            return False
        if (fixed := self.nat_static.get(pkt.src)) is not None:  # 1:1: any protocol, ports untouched
            pkt.src = fixed
            return True
        key = self._nat_key(pkt)
        if key is None:
            net.record_drop("nat_unsupported_proto")
            return False
        # A static mapping owns its inside endpoint (endpoint-independent mapping, RFC 4787 REQ-1):
        # a forwarded server's replies leave from the published port, not a fresh dynamic one.
        proto = pkt.proto_name
        mine = [b for b in self._nat_bindings if b.inside_key == key and b.inside_ip == pkt.src and b.proto == proto
                and (b.static or self.nat_pool is not None or not self.nat_outside_also or b.outside_ip == outside_ip)]
        binding = next((b for b in mine if b.static), mine[0] if mine else None)
        if binding is None:
            if self.nat_pool is not None:
                outside_ip = self._nat_pool_ip(pkt.src)
            out_key = self._nat_alloc_key(pkt.proto_name) if self.nat_pool is None or self.nat_overload else key
            if out_key is None or outside_ip is None:
                net.record_drop("nat_pool_exhausted")
                return False
            binding = NatBinding(
                inside_ip=pkt.src,
                inside_key=key,
                outside_ip=outside_ip,
                outside_key=out_key,
                proto=pkt.proto_name,
            )
            self._nat_bindings.append(binding)
        binding.last_used = net.now
        binding.tcp_established = _tcp_established(pkt.payload, False, binding.tcp_established)
        if not binding.static:
            binding.peers.add((pkt.dst, getattr(pkt.payload, "dst_port", 0)))
        pkt.src = binding.outside_ip
        l4 = pkt.payload
        if isinstance(l4, IcmpMessage):
            l4.ident = binding.outside_key
        elif isinstance(l4, (UdpSegment, TcpSegment)):
            l4.src_port = binding.outside_key
        return True

    def _nat_inbound(self, net: Network, pkt: Ipv4Packet) -> bool:
        """Restore the inside destination for a reply. True if translated."""
        l4 = pkt.payload
        if not self._nat_address(pkt.dst) and not self._nat_global(pkt.dst):
            return False  # not one of our outside addresses, or already translated
        self._nat_expire(net.now)
        fixed = next((i for i, o in self.nat_static.items() if o == pkt.dst), None)
        if fixed is not None:
            if isinstance(l4, IcmpMessage) and l4.type in (3, 11) and l4.original and l4.original[0] == str(pkt.dst):
                l4.original = (str(fixed), l4.original[1])
            pkt.dst = fixed
            return True
        if isinstance(l4, IcmpMessage) and l4.type in (3, 11) and l4.original:
            return self._nat_inbound_error(pkt, l4)
        key: int | None = None
        if isinstance(l4, IcmpMessage):
            key = l4.ident
        elif isinstance(l4, (UdpSegment, TcpSegment)):
            key = l4.dst_port
        if key is None:
            return False
        binding = next(
            (
                b
                for b in self._nat_bindings
                if b.outside_key == key and b.proto == pkt.proto_name
                and (b.outside_ip == pkt.dst or not self._nat_global(pkt.dst))
                and (b.static or (pkt.src, getattr(l4, "src_port", 0)) in b.peers)
            ),
            None,
        )
        if binding is None:
            return False
        binding.last_used = net.now
        binding.tcp_established = _tcp_established(l4, True, binding.tcp_established)
        pkt.dst = binding.inside_ip
        if isinstance(l4, IcmpMessage):
            l4.ident = binding.inside_key
        elif isinstance(l4, (UdpSegment, TcpSegment)):
            l4.dst_port = binding.inside_key
        return True

    def _nat_inbound_error(self, pkt: Ipv4Packet, err: IcmpMessage) -> bool:
        """An ICMP error about a translated packet: find its binding from the quoted header and
        rewrite both the outer destination and the quoted source (RFC 5508 REQ-3/REQ-4, NAT-3), so
        traceroute and PMTUD work through the NAT. Errors do not refresh the binding."""
        proto = err.orig_proto or "icmp"
        key = err.orig_sport if proto in ("udp", "tcp") else err.orig_ident
        quoted_src, quoted_dst = err.original
        binding = next(
            (b for b in self._nat_bindings
             if b.proto == proto and b.outside_key == key and str(b.outside_ip) == quoted_src),
            None,
        )
        if binding is None:
            return False
        pkt.dst = binding.inside_ip
        err.original = (str(binding.inside_ip), quoted_dst)
        if proto in ("udp", "tcp"):
            err.orig_sport = binding.inside_key
        else:
            err.orig_ident = binding.inside_key
        return True

    def _nat_hairpin(self, net: Network, pkt: Ipv4Packet) -> bool:
        """Inside host -> our outside address:mapped port of another inside host (RFC 4787 REQ-9,
        RFC 5382 REQ-8): translate the destination to that host and the source to the sender's own
        mapping, so the peer answers through the NAT too. TCP/UDP only: a ping to the outside
        address is for the router itself."""
        out = self.interfaces.get(self.nat_outside) if self.nat_outside else None
        if out is None or out.ip is None or pkt.dst != out.ip.ip:
            return False
        if not isinstance(pkt.payload, (UdpSegment, TcpSegment)) or not self._nat_inbound(net, pkt):
            return False
        if not self._nat_outbound(net, out, pkt):
            net.record_drop("nat_hairpin_no_mapping")
        return True

    # ----- NPTv6 (RFC 6296) ---------------------------------------------------------------
    def enable_nptv6(
        self,
        internal: IPv6Network,
        external: IPv6Network,
        inside: list[str],
        outside: str,
    ) -> None:
        self.nptv6 = Nptv6Mapping(
            internal=internal,
            external=external,
            inside_ifaces=frozenset(inside),
            outside_iface=outside,
        )

    # ----- NAT64 (RFC 6146) -----------------------------------------------------------------
    def enable_nat64(self, inside: list[str], outside: str) -> None:
        """IPv6-only ``inside`` interfaces reach IPv4 through ``outside``, via
        the RFC 6052 well-known prefix (:data:`NAT64_WELLKNOWN_PREFIX`).
        Single outside IPv4 address (this router's own ``outside`` interface)
        — the same PAT model as :meth:`enable_nat`, no separate address pool.
        # ponytail: no static/inbound port-forward (RFC 6146 allows a
        # v4-initiated flow too, like NAT44's ``port_forwards``); add if a
        # lab scenario needs one.
        """
        self.nat64_inside = set(inside)
        self.nat64_outside = outside

    def enable_dns64(self, prefix: IPv6Network = NAT64_WELLKNOWN_PREFIX) -> None:
        """DNS64 resolver role (RFC 6147): an AAAA query with no real AAAA
        but a real A gets a synthesized AAAA back, the A embedded in
        ``prefix`` the same way :func:`_nat64_embed` does for NAT64 traffic.
        Only the well-known /96 validates — this engine's NAT64 hop
        (``_forward6``) only ever recognizes ``NAT64_WELLKNOWN_PREFIX``, so
        a synthesized address outside it could never actually reach the
        translator.
        ponytail: a configurable Network-Specific Prefix (RFC 6052 §3.1,
        32/40/48/56/64-bit lengths) needs NAT64 itself to accept one first —
        add DNS64 support for those lengths alongside it.
        """
        if prefix != NAT64_WELLKNOWN_PREFIX:
            raise ValueError("DNS64 here only supports the well-known /96 prefix")
        self.dns64_prefix = prefix

    def _nat64_l4_out(
        self, l4: Icmpv6Message | UdpSegment | TcpSegment | Any
    ) -> tuple[str, int, IcmpMessage | UdpSegment | TcpSegment] | None:
        """(v4-side proto name, per-flow key, translated-or-reused L4
        payload) for an outbound (v6->v4) packet; ``None`` for an ICMPv6
        type this engine doesn't translate (NDP never reaches here — it's
        link-local, filtered in ``_on_ipv6`` before ``_forward6`` runs)."""
        if isinstance(l4, Icmpv6Message):
            icmp4 = _icmp6_to_icmp4(l4)
            return None if icmp4 is None else ("icmp", l4.ident, icmp4)
        if isinstance(l4, UdpSegment):
            return "udp", l4.src_port, l4
        if isinstance(l4, TcpSegment):
            return "tcp", l4.src_port, l4
        return None

    def _nat64_outbound(self, net: Network, pkt: Ipv6Packet) -> None:
        dst4 = _nat64_extract(pkt.dst)
        out_iface = self.interfaces.get(self.nat64_outside)
        outside_ip = out_iface.ip.ip if out_iface and out_iface.ip else None
        parsed = self._nat64_l4_out(pkt.payload)
        if dst4 is None or outside_ip is None or parsed is None:
            net.record_drop("nat64_untranslatable")
            return
        if not nat64_wkp_allowed(dst4):  # RFC 6052 §3.1
            net.record_drop("nat64_non_global_v4")
            return
        proto, key, payload4 = parsed
        binding = next(
            (
                b
                for b in self._nat64_bindings
                if b.inside_ip6 == pkt.src and b.inside_key == key and b.proto == proto
            ),
            None,
        )
        if binding is None:
            if self._nat64_next_key > NAT64_MAX_PORT:
                net.record_drop("nat64_pool_exhausted")
                return
            binding = Nat64Binding(
                inside_ip6=pkt.src,
                inside_key=key,
                outside_ip4=outside_ip,
                outside_key=self._nat64_next_key,
                proto=proto,
            )
            self._nat64_next_key += 1
            self._nat64_bindings.append(binding)
        if isinstance(payload4, IcmpMessage):
            payload4.ident = binding.outside_key
        else:
            payload4.src_port = binding.outside_key
        binding.tcp_established = _tcp_established(payload4, False, binding.tcp_established)
        self._arm_nat64_timer(net, binding)
        ipv4_proto = {"icmp": PROTO_ICMP, "tcp": PROTO_TCP, "udp": PROTO_UDP}[proto]
        self.send_ip(
            net,
            Ipv4Packet(
                src=binding.outside_ip4, dst=dst4, proto=ipv4_proto,
                ttl=pkt.hop_limit, payload=payload4,
            ),
        )

    def _nat64_inbound(self, net: Network, pkt: Ipv4Packet) -> bool:
        """Restore the inside IPv6 destination for a NAT64 reply. True if a
        binding matched — the packet is fully translated and re-injected
        into the v6 side here, so the caller has nothing left to do."""
        l4 = pkt.payload
        if isinstance(l4, IcmpMessage):
            payload6 = _icmp4_to_icmp6(l4)
            if payload6 is None:
                return False
            key, proto = l4.ident, "icmp"
        elif isinstance(l4, (UdpSegment, TcpSegment)):
            payload6, key, proto = l4, l4.dst_port, pkt.proto_name
        else:
            return False
        binding = next(
            (b for b in self._nat64_bindings if b.proto == proto and b.outside_key == key),
            None,
        )
        if binding is None:
            return False
        if pkt.ttl <= 1:
            net.record_drop("ttl_expired")
            self._send_icmp_error(net, pkt, icmp_type=11, code=0)
            return True
        if isinstance(payload6, Icmpv6Message):
            payload6.ident = binding.inside_key
        else:
            payload6.dst_port = binding.inside_key
        binding.tcp_established = _tcp_established(payload6, True, binding.tcp_established)
        self._arm_nat64_timer(net, binding)
        self.send_ip6(
            net,
            Ipv6Packet(
                src=_nat64_embed(pkt.src),
                dst=binding.inside_ip6,
                proto=PROTO_ICMPV6 if proto == "icmp" else pkt.proto,
                hop_limit=pkt.ttl - 1,
                payload=payload6,
            ),
        )
        return True

    def _arm_nat64_timer(self, net: Network, binding: Nat64Binding) -> None:
        """(Re)start this session's idle-expiry timer — same sequence-guard
        idiom as ``_arm_frag_timer``/DHCP's ``_arm_lease_expiry``: a stale
        callback from a superseded (refreshed, or already-expired-and-reused)
        generation recognizes itself via the epoch mismatch and no-ops."""
        key = (binding.proto, binding.outside_key)
        seq = self._nat64_seq.get(key, 0) + 1
        self._nat64_seq[key] = seq
        net.scheduler.schedule_after(
            _nat_timeout(binding.proto, binding.tcp_established),  # RFC 6146 §4
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e, k=key, s=seq: self._nat64_expire(k, s),
                node_id=self.node_id,
            ),
        )

    def _nat64_expire(self, key: tuple[str, int], seq: int) -> None:
        if self._nat64_seq.get(key) != seq:
            return  # superseded: refreshed by traffic, or already gone
        self._nat64_seq.pop(key, None)
        proto, outside_key = key
        self._nat64_bindings = [
            b
            for b in self._nat64_bindings
            if not (b.proto == proto and b.outside_key == outside_key)
        ]

    def nat64_rows(self) -> list[dict]:
        return [
            {
                "proto": b.proto,
                "inside": f"{b.inside_ip6}:{b.inside_key}",
                "outside": f"{b.outside_ip4}:{b.outside_key}",
            }
            for b in self._nat64_bindings
        ]

    # ----- DHCP server --------------------------------------------------------------------
    def add_dhcp_pool(self, pool: DhcpPool) -> None:
        self.dhcp_pools.append(pool)

    def _pool_for_iface(self, iface: Interface) -> DhcpPool | None:
        for ip in iface.ips:
            for pool in self.dhcp_pools:
                if pool.network == ip.network:
                    return pool
        return None

    def _dhcp_relay(self, net: Network, iface: Interface, msg: DhcpMessage) -> bool:
        """RFC 1542 / RFC 2131 §4.1 relay agent. A client broadcast on a port with helpers goes to each server as a
        unicast with giaddr = this port's address; a server reply to one of our giaddrs goes back to the client."""
        if msg.giaddr is None and iface.name in self.dhcp_helpers and iface.ip is not None and msg.op in ("discover", "request"):
            for server in self.dhcp_helpers[iface.name]:
                self.send_ip(net, Ipv4Packet(src=iface.ip.ip, dst=server, proto=PROTO_UDP, ttl=64,
                                             payload=UdpSegment(src_port=67, dst_port=67,
                                                                payload=replace(msg, giaddr=str(iface.ip.ip)))))
            net.log_event("dhcp.relay", device=self.name, iface=iface.name, op=msg.op, servers=[str(x) for x in self.dhcp_helpers[iface.name]])
            return True
        if msg.giaddr is not None and msg.op in ("offer", "ack", "nak"):
            out = next((i for i in self.interfaces.values() if any(str(ip.ip) == msg.giaddr for ip in i.ips)), None)
            if out is not None:
                self._dhcp_send(net, out, msg.client_mac, replace(msg, giaddr=None))
            return True
        return False

    def _dhcp_serve(self, net: Network, iface: Interface, msg: DhcpMessage) -> None:
        if msg.giaddr:  # relayed: the pool is the one that holds the relay's address, the reply goes back to it
            gi = IPv4Address(msg.giaddr)
            pool = next((p for p in self.dhcp_pools if gi in p.network), None)
        else:
            pool = self._pool_for_iface(iface)
        if pool is None:
            return
        def to_relay(net_: Network, _iface: Interface, _mac: str, m: DhcpMessage) -> None:
            self.send_ip(net_, Ipv4Packet(src=iface.ip.ip if iface.ip else IPv4Address("0.0.0.0"), dst=IPv4Address(msg.giaddr),
                                          proto=PROTO_UDP, ttl=64,
                                          payload=UdpSegment(src_port=67, dst_port=67, payload=replace(m, giaddr=msg.giaddr))))

        reply = to_relay if msg.giaddr else self._dhcp_send
        if msg.op == "discover":
            offer_ip = pool.allocate(msg.client_mac)
            if offer_ip is None:
                return
            reply(net, iface, msg.client_mac, DhcpMessage(
                op="offer",
                client_mac=msg.client_mac,
                your_ip=str(offer_ip),
                server_ip=str(iface.ip.ip) if iface.ip else None,
                subnet_mask=str(pool.network.prefixlen),
                gateway=str(pool.gateway),
                dns=str(pool.dns) if pool.dns else None,
                lease_s=pool.lease_s,
                xid=msg.xid,
            ))
        elif msg.op == "request" and msg.your_ip:
            leased = pool.leases.get(msg.client_mac)
            if leased is None or str(leased) != msg.your_ip:
                return
            reply(net, iface, msg.client_mac, DhcpMessage(
                op="ack",
                client_mac=msg.client_mac,
                your_ip=msg.your_ip,
                server_ip=str(iface.ip.ip) if iface.ip else None,
                subnet_mask=str(pool.network.prefixlen),
                gateway=str(pool.gateway),
                dns=str(pool.dns) if pool.dns else None,
                lease_s=pool.lease_s,
                xid=msg.xid,
            ))
            self._arm_lease_expiry(net, pool, msg.client_mac)

    def _arm_lease_expiry(self, net: Network, pool: DhcpPool, mac: str) -> None:
        """Start (or restart, on renewal) this lease's expiry timer. One timer
        per mac, guarded by a per-mac epoch (same idiom as the fragment-
        reassembly timeout's ``_frag_timer_seq``) so a stale timer from before
        a renewal can never evict the freshly-renewed lease."""
        seq = pool.lease_seq.get(mac, 0) + 1
        pool.lease_seq[mac] = seq
        net.scheduler.schedule_after(
            pool.lease_s,
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e, p=pool, m=mac, s=seq: self._lease_expire(p, m, s),
                node_id=self.node_id,
            ),
        )

    def _lease_expire(self, pool: DhcpPool, mac: str, seq: int) -> None:
        if pool.lease_seq.get(mac) != seq:
            return  # superseded by a renewal — stale, no-op
        pool.leases.pop(mac, None)
        pool.lease_seq.pop(mac, None)

    def _dhcp_send(
        self, net: Network, iface: Interface, client_mac: str, msg: DhcpMessage
    ) -> None:
        iface.transmit(
            net,
            EthernetFrame(
                src_mac=iface.mac,
                dst_mac=client_mac,   # unicast L2 to the requesting NIC
                ethertype=ETH_IPV4,
                payload=Ipv4Packet(
                    src=iface.ip.ip if iface.ip else IPv4Address("0.0.0.0"),
                    dst=IPv4Address("255.255.255.255"),
                    proto=PROTO_UDP,
                    ttl=64,
                    payload=UdpSegment(src_port=67, dst_port=68, payload=msg),
                ),
            ),
        )

    # ----- DNS server (+ DNS64, RFC 6147) -----------------------------------------------------
    # RFC 6147 §5.1.4: a "real" AAAA in this range must be treated as though
    # it were absent (fall through to synthesis if possible) — the mandatory
    # default of the SHOULD-exclude list. The rest of §5.1.4 (site
    # Pref64::/n, loopback/multicast, an operator-configured exclude list)
    # needs config surface this slice doesn't add.
    # ponytail: add the rest of §5.1.4 if a lab scenario needs it.
    _DNS64_EXCLUDED_V6 = IPv6Network("::ffff:0:0/96")

    def _dns_answer(self, qname: str, qtype: str) -> tuple[str | None, str]:
        """Local-zone lookup (+ DNS64 synthesis for AAAA). Returns
        ``(answer, rcode)``; ``rcode`` is "nxdomain" only when ``qname`` has
        no record of *any* type — a name that exists but lacks this type is
        NODATA: ``rcode="noerror"`` with ``answer=None`` (RFC 2308 §2.2)."""
        qname = qname.lower()
        rcode = "noerror" if (qname in self.dns_zone or qname in self.dns_zone6) else "nxdomain"
        if qtype != "AAAA":
            answer = self.dns_zone.get(qname)
            return (str(answer) if answer else None), rcode
        real6 = self.dns_zone6.get(qname)
        if real6 is not None and real6 not in self._DNS64_EXCLUDED_V6:
            return str(real6), rcode
        if self.dns64_prefix is not None:
            v4 = self.dns_zone.get(qname)
            if v4 is not None and nat64_wkp_allowed(v4):  # RFC 6052 §3.1 / RFC 6147 §5.1.5
                return str(_nat64_embed(v4)), "noerror"
        return None, rcode

    def _dns_serve(
        self,
        net: Network,
        iface: Interface,
        pkt: Ipv4Packet,
        udp: UdpSegment,
        query: DnsMessage,
    ) -> None:
        answer, rcode = self._dns_answer(query.qname, query.qtype)
        self.send_ip(
            net,
            Ipv4Packet(
                src=pkt.dst,
                dst=pkt.src,
                proto=PROTO_UDP,
                ttl=64,
                payload=UdpSegment(
                    src_port=53,
                    dst_port=udp.src_port,
                    payload=DnsMessage(
                        op="response",
                        qname=query.qname,
                        qtype=query.qtype,
                        answer=answer,
                        rcode=rcode,
                        xid=query.xid,
                    ),
                ),
            ),
        )

    def _dns_serve6(
        self,
        net: Network,
        iface: Interface,
        pkt: Ipv6Packet,
        udp: UdpSegment,
        query: DnsMessage,
    ) -> None:
        answer, rcode = self._dns_answer(query.qname, query.qtype)
        self.send_ip6(
            net,
            Ipv6Packet(
                src=pkt.dst,
                dst=pkt.src,
                proto=PROTO_UDP,
                hop_limit=64,
                payload=UdpSegment(
                    src_port=53,
                    dst_port=udp.src_port,
                    payload=DnsMessage(
                        op="response",
                        qname=query.qname,
                        qtype=query.qtype,
                        answer=answer,
                        rcode=rcode,
                        xid=query.xid,
                    ),
                ),
            ),
        )

    # ----- introspection ---------------------------------------------------------------------
    def route_table_rows(self) -> list[dict]:
        """RIB rows; ``active``: the lowest distance for its prefix, the one :meth:`lookup` forwards on (R06)."""
        best: dict = {}
        routes = [r for r in self.routes if self.usable(r)]
        for r in routes:
            best[r.prefix] = min(best.get(r.prefix, 256), distance_of(r, self.ad))
        return [{**r.as_dict(), "ad": (d := distance_of(r, self.ad)), "active": d == best[r.prefix]} for r in sorted(
            routes, key=lambda r: (r.prefix.network_address, r.prefix.prefixlen, distance_of(r, self.ad))
        )]

    def route_table_rows6(self) -> list[dict]:
        return [r.as_dict() for r in sorted(
            (r for r in self.routes6 if self.usable(r)), key=lambda r: (r.prefix.network_address, r.prefix.prefixlen, r.ad)
        )]

    def nat_rows(self) -> list[dict]:
        return [{"proto": "---", "inside": str(i), "outside": str(o), "static": True} for i, o in self.nat_static.items()] + [
            {
                "proto": b.proto,
                "inside": f"{b.inside_ip}:{b.inside_key}",
                "outside": f"{b.outside_ip}:{b.outside_key}",
                "static": b.static,
            }
            for b in self._nat_bindings
        ]

    # ----- MPLS / VRF introspection -------------------------------------------------
    def mpls_forwarding_rows(self) -> list[dict]:
        rows = []
        for local, e in sorted(self.lfib.items()):
            rows.append({
                "local_label": local,
                "prefix": e.prefix,
                "action": e.action,
                "out_label": e.out_label if e.action == "swap" else None,
                "next_hop": str(e.nh_ip) if e.nh_ip else None,
                "out_iface": e.out_iface,
            })
        return rows

    def sr_adj_rows(self) -> list[dict]:
        return [
            {"label": lbl, "peer": e.peer_router_id, "out_iface": e.out_iface}
            for lbl, e in sorted(self.sr_adj.items())
        ]

    def vrf_names(self) -> list[str]:
        return sorted(self.vrfs)

    def vrf_route_rows(self, name: str) -> list[dict]:
        vrf = self.vrfs.get(name)
        return vrf.route_rows() if vrf else []


class Firewall(Router):
    """A router whose forwarding defaults to deny unless ACLs permit.

    Same pipeline as :class:`Router`; the distinction is the default posture:
    interfaces without an explicit ingress ACL use ``default_policy``.
    """

    kind = "firewall"

    def __init__(
        self, name: str, node_id: str | None = None, nos: str = "forgeos", mode: str = "sim"
    ) -> None:
        super().__init__(name, node_id, nos, mode)
        self.default_policy = "permit"   # operators flip to "deny" for strictness

    def _acl_permits(self, rules: list[AclRule] | None, pkt: Ipv4Packet | Ipv6Packet) -> bool:
        if not rules:
            return self.default_policy == "permit"
        return super()._acl_permits(rules, pkt)
