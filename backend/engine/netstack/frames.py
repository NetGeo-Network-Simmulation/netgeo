"""Layered protocol data units (PDUs).

Every frame that moves through the netstack is an :class:`EthernetFrame`
carrying an L3+ payload — some (ARP, IPv4/IPv6, TCP/UDP, ICMP) are defined
here; others (OSPF, BGP, VRRP, ...) are defined in their own protocol module
under ``engine/netstack/protocols/`` and just duck-type as ``payload``: any
object works as long as consumers only rely on the attributes they read.
Sizes are modelled on real wire formats so serialization delay, MTU checks
and queueing behave like the real thing. Frames are plain dataclasses —
cheap to construct, easy to inspect, and each knows how to summarise itself
for packet capture.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from ipaddress import IPv4Address, IPv6Address
from typing import Any, ClassVar

from engine.netstack.addr import BROADCAST_MAC

# EtherTypes
ETH_IPV4 = 0x0800
ETH_ARP = 0x0806
ETH_VLAN = 0x8100
ETH_IPV6 = 0x86DD
ETH_MPLS = 0x8847        # MPLS unicast (labelled data plane)
ETH_LDP = 0x8848         # reused here for LDP-lite label-mapping discovery

# IP protocol numbers
PROTO_ICMP = 1
PROTO_TCP = 6
PROTO_UDP = 17
PROTO_ICMPV6 = 58
PROTO_OSPF = 89
PROTO_GRE = 47

_PROTO_NAMES = {
    PROTO_ICMP: "icmp",
    PROTO_TCP: "tcp",
    PROTO_UDP: "udp",
    PROTO_ICMPV6: "icmpv6",
    PROTO_OSPF: "ospf",
    PROTO_GRE: "gre",
}


# ---------------------------------------------------------------------------
# L4 / application payloads
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class IcmpMessage:
    """ICMP. type 8/0 = echo request/reply, 11 = time exceeded,
    3 = destination unreachable (code 0 net, 1 host, 3 port, 4 frag needed)."""

    type: int = 8
    code: int = 0
    ident: int = 0
    seq: int = 0
    data_len: int = 56
    # For error messages (type 3/11): identifying bits of the offending packet,
    # so traceroute/ping sessions can correlate errors to their probes.
    original: tuple[str, str] | None = None   # (src_ip, dst_ip)
    orig_ident: int = 0
    orig_seq: int = 0
    # The offending packet's protocol and L4 source port (0 for ICMP), so a NAT can find the
    # binding an error belongs to and rewrite the quoted header (RFC 5508 REQ-3, NAT-3).
    orig_proto: str = ""
    orig_sport: int = 0

    @property
    def wire_size(self) -> int:
        return 8 + self.data_len

    def summary(self) -> str:
        names = {8: "echo-request", 0: "echo-reply", 11: "time-exceeded", 3: "unreachable"}
        base = names.get(self.type, f"type{self.type}")
        if self.type in (8, 0):
            return f"ICMP {base} id={self.ident} seq={self.seq}"
        return f"ICMP {base} code={self.code}"


@dataclass(slots=True)
class Icmpv6Message:
    """ICMPv6 incl. NDP (RFC 4443/4861).

    Types: 128/129 = echo request/reply, 1 = destination unreachable,
    3 = time exceeded, 135/136 = neighbor solicitation/advertisement,
    133/134 = router solicitation/advertisement.
    """

    type: int = 128
    code: int = 0
    ident: int = 0
    seq: int = 0
    data_len: int = 56
    # NDP fields: NS/NA carry the target address; NS/NA/RS/RA carry the
    # sender's link-layer address option; RA carries advertised /64 prefixes.
    target: IPv6Address | None = None
    ll_addr: str | None = None
    prefixes: tuple[str, ...] = ()
    router_lifetime: int = 1800
    # For error messages (type 1/3): identifying bits of the offending packet.
    original: tuple[str, str] | None = None   # (src_ip, dst_ip)
    orig_ident: int = 0
    orig_seq: int = 0

    NAMES: ClassVar[dict[int, str]] = {
        128: "echo-request",
        129: "echo-reply",
        1: "unreachable",
        2: "packet-too-big",
        3: "time-exceeded",
        135: "neighbor-solicitation",
        136: "neighbor-advertisement",
        133: "router-solicitation",
        134: "router-advertisement",
    }

    @property
    def wire_size(self) -> int:
        if self.type in (128, 129):
            return 8 + self.data_len
        if self.type in (135, 136):
            return 24 + (8 if self.ll_addr else 0)
        if self.type == 134:
            return 16 + (8 if self.ll_addr else 0) + 32 * len(self.prefixes)
        if self.type == 133:
            return 8 + (8 if self.ll_addr else 0)
        return 8 + 48  # errors carry the invoking packet's leading bytes

    def summary(self) -> str:
        base = self.NAMES.get(self.type, f"type{self.type}")
        if self.type in (128, 129):
            return f"ICMPv6 {base} id={self.ident} seq={self.seq}"
        if self.type == 135:
            return f"ICMPv6 who-has {self.target}"
        if self.type == 136:
            return f"ICMPv6 {self.target} is-at {self.ll_addr}"
        if self.type == 134:
            return f"ICMPv6 {base} prefixes={','.join(self.prefixes) or '-'}"
        if self.type in (1, 3):
            return f"ICMPv6 {base} code={self.code}"
        return f"ICMPv6 {base}"


@dataclass(slots=True)
class UdpSegment:
    src_port: int = 0
    dst_port: int = 0
    payload: Any = None
    payload_len: int = 0

    @property
    def wire_size(self) -> int:
        inner = getattr(self.payload, "wire_size", None)
        return 8 + (inner if inner is not None else self.payload_len)

    def summary(self) -> str:
        inner = getattr(self.payload, "summary", None)
        tail = f" {inner()}" if callable(inner) else ""
        return f"UDP {self.src_port}->{self.dst_port}{tail}"


@dataclass(slots=True)
class TcpSegment:
    """TCP segment: flags + ports + real seq/ack numbers (RFC 9293 §3.1).
    BGP/L3VPN/EVPN still frame their own segments directly over port 179
    with seq/ack left at 0 (a pre-existing shortcut, untouched by A2-1) —
    the :mod:`engine.netstack.protocols.tcp` state machine is the only
    producer of non-zero seq/ack, for connections it originates or accepts."""

    src_port: int = 0
    dst_port: int = 0
    flags: str = "PSH"          # SYN | SYN-ACK | ACK | PSH | FIN | RST | RST-ACK
    seq: int = 0
    ack: int = 0
    window: int = 65535
    payload: Any = None
    payload_len: int = 0

    @property
    def wire_size(self) -> int:
        inner = getattr(self.payload, "wire_size", None)
        return 20 + (inner if inner is not None else self.payload_len)

    def summary(self) -> str:
        inner = getattr(self.payload, "summary", None)
        tail = f" {inner()}" if callable(inner) else ""
        return f"TCP {self.src_port}->{self.dst_port} [{self.flags}]{tail}"


@dataclass(slots=True)
class DhcpMessage:
    """DHCP over UDP 67/68. op: discover|offer|request|ack|nak."""

    op: str = "discover"
    client_mac: str = ""
    your_ip: str | None = None
    server_ip: str | None = None
    subnet_mask: str | None = None
    gateway: str | None = None
    dns: str | None = None
    lease_s: int = 86400
    xid: int = 0
    giaddr: str | None = None   # relay agent address (RFC 2131 §4.1); set by the first relay, None from a client

    @property
    def wire_size(self) -> int:
        return 300  # typical DHCP message size

    def summary(self) -> str:
        return f"DHCP {self.op} {self.your_ip or ''}".strip()


@dataclass(slots=True)
class DnsMessage:
    """DNS over UDP 53 (RFC 1035). ``qtype``: "A" (RFC 1035 §3.2.2, default —
    back-compat with callers built before A vs AAAA existed) or "AAAA"
    (RFC 3596). ``rcode`` (response only): "noerror" — NODATA when
    ``answer`` is also empty (RFC 2308 §2.2), i.e. the name exists but has
    no record of this type — or "nxdomain" — the name doesn't exist at all
    (RFC 1035 §4.1.1)."""

    op: str = "query"           # query | response
    qname: str = ""
    qtype: str = "A"            # A | AAAA
    answer: str | None = None   # A/AAAA record (IPv4/IPv6 string) or None
    rcode: str = "noerror"      # noerror | nxdomain (response only)
    xid: int = 0

    @property
    def wire_size(self) -> int:
        return 12 + len(self.qname) + ((28 if self.qtype == "AAAA" else 16) if self.answer else 0)

    def summary(self) -> str:
        if self.op == "query":
            return f"DNS query {self.qname} {self.qtype}"
        if self.answer:
            return f"DNS response {self.qname} -> {self.answer}"
        return f"DNS response {self.qname} -> {self.rcode.upper()}"


# ---------------------------------------------------------------------------
# L3
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class Ipv4Packet:
    src: IPv4Address
    dst: IPv4Address
    proto: int = PROTO_ICMP
    ttl: int = 64
    dscp: int = 0               # QoS marking (0 = best effort, 46 = EF)
    dont_fragment: bool = True
    payload: IcmpMessage | UdpSegment | TcpSegment | Any = None
    payload_len: int = 0        # used when payload has no wire_size
    # Fragmentation (RFC 791 sec 3.2). All fragments of one datagram share
    # ``identification``; ``fragment_offset`` is the byte offset of this
    # fragment's data within the original payload (always a multiple of 8).
    identification: int = 0
    more_fragments: bool = False
    fragment_offset: int = 0
    # Byte length of *this fragment's* data. Only meaningful when the packet
    # is a fragment (more_fragments or fragment_offset set) -- drives
    # wire_size then, independent of whatever ``payload`` still carries
    # (only the offset-0 fragment keeps the real L4 object, for reassembly).
    frag_len: int = 0

    @property
    def wire_size(self) -> int:
        if self.more_fragments or self.fragment_offset:
            return 20 + self.frag_len
        inner = getattr(self.payload, "wire_size", None)
        return 20 + (inner if inner is not None else self.payload_len)

    @property
    def proto_name(self) -> str:
        return _PROTO_NAMES.get(self.proto, str(self.proto))

    def summary(self) -> str:
        inner = getattr(self.payload, "summary", None)
        tail = f" {inner()}" if callable(inner) else f" proto={self.proto_name}"
        frag = (
            f" frag[id={self.identification} off={self.fragment_offset} mf={int(self.more_fragments)}]"
            if self.more_fragments or self.fragment_offset
            else ""
        )
        return f"IPv4 {self.src} -> {self.dst} ttl={self.ttl}{tail}{frag}"


# RFC 8200 extension header type numbers this engine can recognize on an
# ``Ipv6Packet.ext_headers`` chain: Hop-by-Hop Options, Routing, Fragment,
# Destination Options, plus the two common IPsec headers (RFC 4302/4303) —
# named individually rather than "anything not in _PROTO_NAMES" because a
# recognized-vs-not distinction is exactly what ACL classification needs.
IPV6_EXT_HOP_BY_HOP = 0
IPV6_EXT_ROUTING = 43
IPV6_EXT_FRAGMENT = 44
IPV6_EXT_ESP = 50
IPV6_EXT_AH = 51
IPV6_EXT_DEST_OPTS = 60
_KNOWN_IPV6_EXT_HEADERS = frozenset(
    {IPV6_EXT_HOP_BY_HOP, IPV6_EXT_ROUTING, IPV6_EXT_FRAGMENT, IPV6_EXT_ESP, IPV6_EXT_AH, IPV6_EXT_DEST_OPTS}
)
# RFC 7112: a header chain long enough that a stateless filter can't reach
# the upper-layer header is itself the attack, regardless of whether every
# individual header in it is well-formed. 8 is generous headroom over any
# legitimate chain (real ones rarely exceed 2-3) while still bounding the
# walk so a hostile chain can't be used to burn CPU (see ext_headers_ok).
MAX_IPV6_EXT_HEADERS = 8


@dataclass(slots=True)
class Ipv6Packet:
    """IPv6 header (40 bytes fixed). ``proto`` is always the resolved
    upper-layer protocol (matching ``payload``'s real type) — this is a
    structured simulation, not serialized wire bytes, so nothing needs to
    walk a byte chain to find it the way real IPv6 forwarding does.

    ``ext_headers`` separately records which RFC 8200 extension headers
    (Hop-by-Hop, Routing, Fragment, Destination Options, ...) sit in front
    of that upper-layer header on the wire. It changes nothing for ``proto``/
    ``payload`` consumers (empty by default, exactly today's behaviour) but
    lets ACL classification (:meth:`ext_headers_ok`, used by
    ``Router._acl_permits``) refuse to trust a chain that is too long or
    contains a header type it doesn't recognize — the RFC 7112 evasion this
    engine can actually model without a full byte-level v6 header parser.
    """

    src: IPv6Address
    dst: IPv6Address
    proto: int = PROTO_ICMPV6
    hop_limit: int = 64
    dscp: int = 0               # traffic-class DSCP bits
    payload: Icmpv6Message | UdpSegment | TcpSegment | Any = None
    payload_len: int = 0
    ext_headers: tuple[int, ...] = ()

    @property
    def wire_size(self) -> int:
        inner = getattr(self.payload, "wire_size", None)
        return 40 + (inner if inner is not None else self.payload_len)

    @property
    def proto_name(self) -> str:
        return _PROTO_NAMES.get(self.proto, str(self.proto))

    def ext_headers_ok(self) -> bool:
        """False if the extension-header chain is too long (resource-
        exhaustion bound) or contains a type this engine doesn't recognize
        (an unparseable chain) — either way, an ACL cannot trust its own
        proto/port read of this packet. True (including the common case of
        no extension headers at all) means classification is trustworthy."""
        return (
            len(self.ext_headers) <= MAX_IPV6_EXT_HEADERS
            and all(h in _KNOWN_IPV6_EXT_HEADERS for h in self.ext_headers)
        )

    def summary(self) -> str:
        inner = getattr(self.payload, "summary", None)
        tail = f" {inner()}" if callable(inner) else f" proto={self.proto_name}"
        return f"IPv6 {self.src} -> {self.dst} hlim={self.hop_limit}{tail}"


# ---------------------------------------------------------------------------
# L2 control
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class ArpPacket:
    op: str                      # "request" | "reply"
    sender_mac: str
    sender_ip: IPv4Address
    target_mac: str
    target_ip: IPv4Address

    @property
    def wire_size(self) -> int:
        return 28

    def summary(self) -> str:
        if self.op == "request":
            return f"ARP who-has {self.target_ip} tell {self.sender_ip}"
        return f"ARP {self.sender_ip} is-at {self.sender_mac}"


@dataclass(slots=True)
class LacpFrame:
    """IEEE 802.1AX-2020 §6.4.2.3 LACPDU: Actor and Partner information TLVs.

    ``system``/``key``/``port`` are the Actor's System ID, Key and Port (kept as
    names: the device id, the port-channel name, the member name);
    ``port_number`` orders ports like the 16-bit Port Number does. ``state``
    and ``partner_state`` are the Actor_State / Partner_State octets (bit
    constants in :mod:`engine.netstack.lag`). The Partner fields echo what the
    sender currently believes about the receiver (its Partner_Oper values).
    """

    system: str                  # Actor_System (device identity)
    key: str                     # Actor_Key (port-channel name)
    port: str                    # Actor_Port (member name)
    system_priority: int = 32768
    port_priority: int = 32768
    port_number: int = 0
    state: int = 0               # Actor_State octet
    partner_system: str = ""
    partner_system_priority: int = 0
    partner_key: str = ""
    partner_port: str = ""
    partner_port_priority: int = 0
    partner_port_number: int = 0
    partner_state: int = 0       # Partner_State octet

    @property
    def wire_size(self) -> int:
        return 110               # fixed LACPDU size on the wire

    def summary(self) -> str:
        return f"LACP {self.system} key={self.key} port={self.port} state=0x{self.state:02x}"


@dataclass(slots=True)
class BpduFrame:
    """RST BPDU (IEEE 802.1Q-2022 clause 14, simplified: one flags byte modelled as
    four separate booleans instead of a bitfield).

    ``port_role``/``learning``/``forwarding`` mirror the sending port's own
    role/state at transmit time (see ``Switch._hello``). ``proposal`` and
    ``agreement`` drive the RSTP-b rapid-transition handshake — see
    ``Switch._handle_bpdu``/``_sync_and_agree`` for how they're consumed.
    """

    root_id: str                 # bridge id of the claimed root ("prio.mac")
    root_cost: int
    bridge_id: str               # sender bridge id
    port_id: int
    port_role: str = "designated"          # role of the *sending* port
    learning: bool = False
    forwarding: bool = False
    proposal: bool = False       # RSTP-b rapid transition handshake
    agreement: bool = False      # RSTP-b rapid transition handshake
    tc: bool = False             # topology change in progress (§17.31)

    @property
    def wire_size(self) -> int:
        return 36                # +1 byte flags octet vs. plain 802.1D

    def summary(self) -> str:
        return (
            f"RST BPDU root={self.root_id} cost={self.root_cost} "
            f"from={self.bridge_id} role={self.port_role}"
        )


# ---------------------------------------------------------------------------
# IS-IS (OSI CLNS) control — rides directly on L2, not over IP
# ---------------------------------------------------------------------------
# Unlike OSPF/BGP, IS-IS PDUs are carried straight in an Ethernet frame to the
# AllL2ISs multicast, distinguished by payload *type* (there is no EtherType —
# real IS-IS uses 802.3 length + LLC SAP 0xFE). Sizes below approximate the
# real PDU: common header + per-neighbour / per-prefix TLV entries.
ALL_L1_ISS_MAC = "01:80:c2:00:00:14"
ALL_L2_ISS_MAC = "01:80:c2:00:00:15"
ETH_ISIS = 0x00FE  # sentinel, not a real EtherType (IS-IS = 802.3/LLC SAP 0xFE)


@dataclass(slots=True)
class IsisHello:
    """IS-IS Hello (IIH). ``ip_addresses`` is the sending interface's own
    address(es) (TLV 132) so the receiver can use it as the route next-hop;
    ``neighbors_seen`` drives the P2P 3-way handshake. ``priority`` and
    ``lan_id`` (TLV 129/6 territory, simplified) only carry meaning on a LAN
    IIH: ``priority`` is the sender's LAN priority for DIS election (ISO
    10589 §8.4.5); ``lan_id`` is the sender's own candidate pseudonode LSP-ID
    for this circuit (``system_id.circuit_id``, P-1d) — advertised whether or
    not the sender is currently DIS, so that whoever *is* elected DIS on this
    segment tells everyone else which LSP-ID its pseudonode LSP will use
    ("" = not a LAN interface)."""

    system_id: str
    neighbors_seen: list[str] = field(default_factory=list)
    ip_addresses: list[str] = field(default_factory=list)
    hold_time: float = 30.0
    level: int = 2
    area_id: str = "49.0001"
    priority: int = 64
    lan_id: str = ""

    @property
    def wire_size(self) -> int:
        return (
            27 + 6 * len(self.neighbors_seen) + 4 * len(self.ip_addresses)
            + 1 + (7 if self.lan_id else 0)
        )

    def summary(self) -> str:
        return (
            f"IS-IS IIH sysid={self.system_id} L{self.level} "
            f"seen={len(self.neighbors_seen)}"
        )


@dataclass(slots=True)
class IsisLsp:
    """IS-IS Link State PDU. ``links`` mirrors OSPF's router-LSA link list:
    ("is", neighbour_system_id, metric) for a direct/pseudonode adjacency and
    ("ip", "a.b.c.d/nn", metric) for reachable prefixes.

    ``circuit_id`` (P-1d, ISO 10589 §7.2.5) is 0 for a normal router LSP and
    non-zero for a **pseudonode LSP** — the LAN's DIS originates one of
    these per broadcast circuit, keyed by ``key`` below, listing every IS
    attached to the segment (itself included) via ``("is", system_id, 0)``
    entries. A router's own LSP then carries a single ``("is", pseudonode_
    key, metric)`` link for that circuit instead of one per neighbour."""

    system_id: str
    seq: int
    links: list[tuple[str, str, int]] = field(default_factory=list)
    level: int = 2
    circuit_id: int = 0

    @property
    def key(self) -> str:
        return f"{self.system_id}.{self.circuit_id:02d}"

    @property
    def wire_size(self) -> int:
        return 27 + 12 * len(self.links)

    def copy(self) -> IsisLsp:
        return IsisLsp(self.system_id, self.seq, list(self.links), self.level, self.circuit_id)

    def summary(self) -> str:
        return (
            f"IS-IS LSP sysid={self.system_id} seq={self.seq} "
            f"links={len(self.links)}"
        )


# For isinstance dispatch at the device edge (routing.py) without importing the
# protocol module — keeps the frames layer dependency-free.
ISIS_PDUS = (IsisHello, IsisLsp)


# ---------------------------------------------------------------------------
# MPLS (NG-SIM-08) — label-switched data plane + LDP-lite control + VPNv4
# ---------------------------------------------------------------------------
# The data plane is a label stack (top-of-stack first) wrapping an inner IPv4
# packet; each label is a 4-byte shim on the wire. LDP label-mapping messages
# ride raw Ethernet to an all-routers multicast (real LDP uses UDP/TCP 646);
# VPNv4 routes ride the existing TCP:179 side-channel (see mpls.L3vpnProcess).
ALL_LDP_MAC = "01:00:5e:00:00:02"   # 224.0.0.2 all-routers, used for LDP disc.


@dataclass(slots=True)
class MplsPacket:
    """A label-switched packet: ``labels`` is the stack (top first), ``inner``
    the payload IPv4 packet. Egress pops to the inner packet.

    Label stack entry fields (RFC 3032 §2.1, TC per RFC 5462): ``ttl`` and
    ``tc`` are the top entry's; the uniform model (RFC 3443 §3.1) gives every
    entry the same TTL, and S is implied by position (last label = bottom)."""

    labels: list[int] = field(default_factory=list)
    inner: Any = None       # Ipv4Packet
    ttl: int = 255
    tc: int = 0

    @property
    def wire_size(self) -> int:
        inner = getattr(self.inner, "wire_size", 0)
        return 4 * len(self.labels) + inner

    def copy(self) -> MplsPacket:
        import copy

        return MplsPacket(list(self.labels), copy.deepcopy(self.inner), self.ttl, self.tc)

    def summary(self) -> str:
        stack = "/".join(str(l) for l in self.labels)
        tail = self.inner.summary() if self.inner is not None else "-"
        return f"MPLS [{stack}] | {tail}"


@dataclass(slots=True)
class LdpBinding:
    """LDP label-mapping: the advertising router's prefix -> local label table.
    ``src_ip`` is the advertising interface address so a receiver can key the
    binding against its RIB next hop (the frame carries no IP header)."""

    router_id: str
    src_ip: str
    bindings: dict[str, int] = field(default_factory=dict)   # "a.b.c.d/nn" -> label

    @property
    def wire_size(self) -> int:
        return 20 + 8 * len(self.bindings)

    def copy(self) -> LdpBinding:
        return LdpBinding(self.router_id, self.src_ip, dict(self.bindings))

    def summary(self) -> str:
        return f"LDP label-mapping from {self.router_id} ({len(self.bindings)} FEC)"


@dataclass(slots=True)
class VpnRoute:
    """One VPNv4 NLRI: an RD-qualified prefix with route-targets, the
    originating PE next hop and the per-VRF VPN label."""

    rd: str
    prefix: str
    rt: tuple[str, ...]
    next_hop: str
    label: int

    @property
    def wire_size(self) -> int:
        return 24 + 4 * len(self.rt)


@dataclass(slots=True)
class VpnUpdate:
    """MP-BGP-lite VPNv4 UPDATE (full snapshot of the sender's exported VRF
    routes) carried as the payload of a TCP:179 segment."""

    routes: list[VpnRoute] = field(default_factory=list)

    @property
    def wire_size(self) -> int:
        return 23 + sum(r.wire_size for r in self.routes)

    def summary(self) -> str:
        return f"MP-BGP VPNv4 UPDATE {len(self.routes)} route(s)"


# LDP rides raw L2 (dispatched at the device frame edge, like IS-IS PDUs). SR
# no longer has a PDU of its own here (NG-SIM-09 A5) -- its SID advertisements
# ride OSPF opaque LSAs (RFC 8665, see protocols/ospf.py's OpaqueLsa) instead
# of a bespoke flood, so it needs no frame-edge dispatch at all.
MPLS_L2_PDUS = (LdpBinding,)


# ---------------------------------------------------------------------------
# EVPN/VXLAN (NG-SIM-10) — L2-over-L3 overlay
# ---------------------------------------------------------------------------
# VXLAN wraps a tenant Ethernet frame in an 8-byte VXLAN header carried over
# UDP:4789 (outer IP VTEP->VTEP). EVPN Type-2 (MAC/IP) and Type-3 (IMET,
# ingress-replication) routes ride the existing BGP TCP:179 side-channel, like
# the VPNv4 side-channel used by mpls.L3vpnProcess.
VXLAN_UDP_PORT = 4789


@dataclass(slots=True)
class GrePacket:
    """RFC 2784 GRE carrying an IPv4 datagram (protocol type 0x0800): a 4-byte header, no key/checksum/sequence."""

    inner: Any = None       # inner Ipv4Packet

    @property
    def wire_size(self) -> int:
        return 4 + getattr(self.inner, "wire_size", 0)

    def summary(self) -> str:
        return f"GRE | {self.inner.summary() if self.inner is not None else '-'}"


@dataclass(slots=True)
class VxlanPacket:
    """A VXLAN-encapsulated tenant frame: the VNI plus the inner Ethernet
    frame. Egress VTEP decaps and bridges ``inner`` onto a local access port."""

    vni: int
    inner: Any = None       # inner EthernetFrame
    # RFC 7432 split-horizon metadata. Real EVPN carries an ESI label; the
    # simulator keeps the equivalent ESI directly on the tunnel packet.
    ingress_esi: str = ""

    @property
    def wire_size(self) -> int:
        inner = getattr(self.inner, "size_bytes", 0)
        return 8 + inner       # 8-byte VXLAN header + inner L2 frame

    def copy(self) -> VxlanPacket:
        import copy

        return VxlanPacket(self.vni, copy.deepcopy(self.inner), self.ingress_esi)

    def summary(self) -> str:
        tail = self.inner.summary() if self.inner is not None else "-"
        return f"VXLAN vni={self.vni} | {tail}"


@dataclass(slots=True)
class EvpnRoute:
    """One EVPN NLRI. ``route_type`` 1 = Ethernet A-D (per-ES when ``vni`` is 0,
    per-EVI otherwise, RFC 7432 sec 7.1), 2 = MAC/IP advertisement (``mac``/
    ``ip``), 3 = Inclusive Multicast (IMET, ingress-replication for BUM),
    4 = Ethernet Segment (DF-election membership, sec 7.4/8.5).
    ``vtep`` is the advertising VTEP IP (the overlay next hop)."""

    route_type: int          # 1 (Ethernet A-D) | 2 (MAC/IP) | 3 (IMET) | 4 (ES)
    vni: int
    vtep: str
    mac: str = ""            # Type-2 only
    ip: str = ""            # Type-2 MAC/IP (optional, unused for pure-L2)
    esi: str = ""             # Type-1/2/4, RFC 7432 sec 5: 10-octet colon-hex

    @property
    def wire_size(self) -> int:
        if self.route_type in (1, 4):
            return 25 + 10   # + ESI (10 octets, sec 5)
        return 25 + (12 if self.route_type == 2 else 0)


@dataclass(slots=True)
class EvpnUpdate:
    """MP-BGP-lite EVPN UPDATE (full snapshot of the sender's advertised MAC
    and IMET routes) carried as the payload of a TCP:179 segment."""

    routes: list[EvpnRoute] = field(default_factory=list)

    @property
    def wire_size(self) -> int:
        return 23 + sum(r.wire_size for r in self.routes)

    def summary(self) -> str:
        return f"BGP EVPN UPDATE {len(self.routes)} route(s)"


# ---------------------------------------------------------------------------
# L2 frame
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class EthernetFrame:
    """The unit that traverses links.

    ``vlan`` is the 802.1Q tag (None = untagged). ``size_bytes`` is derived
    from the payload plus L2 overhead unless explicitly overridden (traffic
    generators may want fixed-size frames).
    """

    src_mac: str
    dst_mac: str
    ethertype: int = ETH_IPV4
    vlan: int | None = None
    payload: Ipv4Packet | Ipv6Packet | ArpPacket | BpduFrame | Any = None
    explicit_size: int | None = None
    # Assigned by the Network at first transmit (0 = unassigned) so ids are
    # deterministic per lab — a rebuilt lab replays with identical frame ids.
    id: int = 0
    l2_hops: int = 0             # bridges crossed (Ethernet has no TTL; see Switch.on_frame's loop cap)

    L2_OVERHEAD = 18             # dst+src+type+FCS
    VLAN_OVERHEAD = 4

    @property
    def size_bytes(self) -> int:
        if self.explicit_size is not None:
            return self.explicit_size
        inner = getattr(self.payload, "wire_size", 46)
        overhead = self.L2_OVERHEAD + (self.VLAN_OVERHEAD if self.vlan is not None else 0)
        return max(64, inner + overhead)

    @property
    def is_broadcast(self) -> bool:
        return self.dst_mac == BROADCAST_MAC

    def clone(self) -> EthernetFrame:
        """Copy for flooding — each egress port gets its own frame instance
        (id reassigned at transmit) *and its own payload*, so two receivers
        can independently mutate TTL / NAT fields without corrupting each
        other."""
        import copy

        return replace(self, id=0, payload=copy.deepcopy(self.payload))

    def summary(self) -> str:
        inner = getattr(self.payload, "summary", None)
        tail = inner() if callable(inner) else f"ethertype=0x{self.ethertype:04x}"
        tag = f" vlan={self.vlan}" if self.vlan is not None else ""
        return f"{self.src_mac} > {self.dst_mac}{tag} | {tail}"

    def layers(self) -> dict:
        """Structured dict for the capture inspector UI."""
        out: dict[str, Any] = {
            "eth": {
                "src": self.src_mac,
                "dst": self.dst_mac,
                "vlan": self.vlan,
                "size": self.size_bytes,
            }
        }
        p = self.payload
        if isinstance(p, MplsPacket):
            out["mpls"] = {"labels": list(p.labels)}
            inner = p.inner
            if isinstance(inner, Ipv4Packet):
                out["ipv4"] = {
                    "src": str(inner.src), "dst": str(inner.dst),
                    "ttl": inner.ttl, "proto": inner.proto_name,
                }
            return out
        if isinstance(p, ArpPacket):
            out["arp"] = {
                "op": p.op,
                "sender_ip": str(p.sender_ip),
                "target_ip": str(p.target_ip),
            }
        elif isinstance(p, BpduFrame):
            out["stp"] = {"root": p.root_id, "cost": p.root_cost, "bridge": p.bridge_id}
        elif isinstance(p, Ipv6Packet):
            out["ipv6"] = {
                "src": str(p.src),
                "dst": str(p.dst),
                "hop_limit": p.hop_limit,
                "proto": p.proto_name,
                "dscp": p.dscp,
            }
            l4 = p.payload
            if isinstance(l4, Icmpv6Message):
                out["icmpv6"] = {
                    "type": l4.type,
                    "name": Icmpv6Message.NAMES.get(l4.type, str(l4.type)),
                    "code": l4.code,
                    "seq": l4.seq,
                    "target": str(l4.target) if l4.target else None,
                }
            elif isinstance(l4, (UdpSegment, TcpSegment)):
                key = "udp" if isinstance(l4, UdpSegment) else "tcp"
                out[key] = {"src_port": l4.src_port, "dst_port": l4.dst_port}
                if isinstance(l4, TcpSegment):
                    out[key].update(flags=l4.flags, seq=l4.seq, ack=l4.ack)
                app = l4.payload
                if isinstance(app, DnsMessage):
                    out["dns"] = {
                        "op": app.op, "qname": app.qname, "qtype": app.qtype,
                        "answer": app.answer, "rcode": app.rcode,
                    }
                elif app is not None and hasattr(app, "summary"):
                    out["app"] = {"info": app.summary()}
        elif isinstance(p, Ipv4Packet):
            out["ipv4"] = {
                "src": str(p.src),
                "dst": str(p.dst),
                "ttl": p.ttl,
                "proto": p.proto_name,
                "dscp": p.dscp,
                "identification": p.identification,
                "more_fragments": p.more_fragments,
                "fragment_offset": p.fragment_offset,
            }
            l4 = p.payload
            if isinstance(l4, IcmpMessage):
                out["icmp"] = {"type": l4.type, "code": l4.code, "seq": l4.seq}
            elif isinstance(l4, (UdpSegment, TcpSegment)):
                key = "udp" if isinstance(l4, UdpSegment) else "tcp"
                out[key] = {"src_port": l4.src_port, "dst_port": l4.dst_port}
                if isinstance(l4, TcpSegment):
                    out[key].update(flags=l4.flags, seq=l4.seq, ack=l4.ack)
                app = l4.payload
                if isinstance(app, DhcpMessage):
                    out["dhcp"] = {"op": app.op, "your_ip": app.your_ip}
                elif isinstance(app, DnsMessage):
                    out["dns"] = {
                        "op": app.op, "qname": app.qname, "qtype": app.qtype,
                        "answer": app.answer, "rcode": app.rcode,
                    }
                elif app is not None and hasattr(app, "summary"):
                    out["app"] = {"info": app.summary()}
            elif l4 is not None and hasattr(l4, "summary"):
                # Control-plane payloads defined outside this module
                # (OSPF/VRRP/...) show up generically in the inspector.
                out["data"] = {"info": l4.summary()}
        return out
