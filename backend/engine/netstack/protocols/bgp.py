"""BGP-4 — path-vector routing between autonomous systems (RFC 4271 subset).

What is modelled (v3, NG-SIM-08 follow-on — full FSM):
- the RFC 4271 §8 six-state FSM per neighbor: Idle, Connect, Active,
  OpenSent, OpenConfirm, Established — including NOTIFICATION handling
  (§6, §8) and Hold/Keepalive timer negotiation (§4.2, §4.4);
- explicit neighbor configuration (eBGP and iBGP by ASN comparison);
- session establishment over the simulated TCP port 179 (OPEN/KEEPALIVE
  exchange — real packets across the topology, so a broken data path means
  no session); the peer's router-id is learned from its OPEN;
- UPDATE messages carrying the full Adj-RIB-Out snapshot (implicit withdraw:
  a prefix missing from the latest update is removed); every route carries
  its attributes: AS-path, next-hop, local-pref, communities, originator;
- AS-path loop prevention + originator-id loop prevention for reflection;
- **route reflection**: a speaker with ``rr_client`` neighbors reflects
  iBGP-learned routes — client routes to everyone, non-client routes to
  clients (RFC 4456): ORIGINATOR_ID + CLUSTER_LIST loop checks, cluster-list length tie-break;
- **communities**: propagated end-to-end; well-known ``no-export`` honoured
  (never advertised to an eBGP peer);
- **prefix filtering**: per-neighbor in/out prefix lists with ge/le, first
  match wins, implicit deny when a list is configured;
- **route maps** (per-neighbor in/out, after the prefix list): match
  prefix-list / community (RFC 1997, RFC 8092 large) / AS-path regex, set
  local-pref / MED / community (replace, additive, none) / AS-path prepend;
  first match wins, implicit deny. Well-known NO_ADVERTISE is honoured too;
- **RFC 8212** eBGP default-deny without policy (``ebgp_requires_policy``,
  off by default to match the vendor defaults NetGeo renders);
- **simple import/export policy knobs** (no route-map language): per-neighbor
  ``local_pref_in`` stamps local-pref on receipt (never itself accepted from
  a peer — §5.1.5 well-known discretionary, intra-AS only); per-neighbor
  ``med_out`` sets MED offered to that eBGP neighbor, reset at every eBGP
  hop (§5.1.4, non-transitive) but unchanged across iBGP; per-network
  ``origin`` on ``advertise_network`` (§5.1.1, set at injection time only);
- **best-path selection (P-5)**: full RFC 4271 §9.1.2.2 (a)-(j) tie-break
  ladder — local-pref, AS-path length, origin type, MED (same neighboring
  AS only, unless ``always_compare_med``), eBGP-over-iBGP, IGP metric to
  the next-hop, route age, router-id, cluster-list length, peer address
  (last resort, not first — see ``BgpProcess._better`` for which of these
  are no-ops in this engine and why);
- iBGP split-horizon for non-reflectors; NEXT_HOP per RFC 4271 §5.1.3 (own
  address to eBGP; an eBGP-learned NEXT_HOP is kept toward iBGP unless
  ``next_hop_self``) and RFC 4456 §10 (a reflector never changes it); a route
  whose NEXT_HOP does not resolve via a non-BGP route is excluded (§9.1.2.1)
  and BGP routes resolve recursively through the IGP when forwarding.

Not modelled: confederations, MP-BGP, dynamic capability negotiation (so
NOTIFICATION 2/4 "Unsupported Optional Parameter" has no live trigger — the
wire format supports it, nothing in this engine ever sends it).

Transport note: this engine has no standalone TCP process — BGP frames its
own segments directly over IP (``TcpSegment`` with SYN/PSH flags for wire
realism). There is therefore no independent "transport connected" signal
distinct from BGP message delivery. Connect/Active are approximated using a
real, already-modelled signal instead of an invented one: whether the local
routing table currently resolves an egress toward the peer's IP
(``Router.egress_for``). No route yet -> Connect, then Active on retry
(exactly the classic "stuck in Active" troubleshooting symptom when the IGP
hasn't converged); route resolves -> OPEN is sent and the FSM moves to
OpenSent to wait for the peer's OPEN, same as a real implementation waiting
out its transport handshake.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from ipaddress import IPv4Address, IPv4Network
from typing import TYPE_CHECKING

from engine.events import EventType, SimEvent
from engine.netstack.frames import PROTO_TCP, Ipv4Packet, TcpSegment
from engine.netstack.iface import Interface
from engine.netstack.routing import Route, Router

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.network import Network

logger = logging.getLogger(__name__)

# RFC 1997 well-known communities. No confederations here, so NO_EXPORT_SUBCONFED
# ("local-AS") behaves like NO_EXPORT.
NO_EXPORT = "no-export"
NO_ADVERTISE = "no-advertise"
NO_EXPORT_SUBCONFED = "local-AS"
_WELL_KNOWN = {NO_EXPORT, NO_ADVERTISE, NO_EXPORT_SUBCONFED}
# RFC 8212 per vendor (shipped defaults; field memory, UNVERIFIED primary page):
# - IOS-XR: deny without route-policy; modelled by its console dialect
#   (``route-policy`` / ``bgp unsafe-ebgp-policy``, cli/iosxr.py), not here;
# - FRR: ``bgp ebgp-requires-policy`` on by default, but config-gen's frr.j2
#   renders ``no bgp ebgp-requires-policy`` on every eBGP node, so off;
# - IOS-XE, NX-OS, EOS, JunOS, forgeos: accept/advertise without policy.
# Hence ``ebgp_requires_policy`` defaults to False; set it to get RFC 8212.

# RFC 4271 §8: the six FSM states, in the order a session normally climbs.
STATES = ("idle", "connect", "active", "open-sent", "open-confirm", "established")

# RFC 4271 §4.5 NOTIFICATION error codes (only what this engine can trigger).
NOTIFICATION_CODES = {
    1: "Message Header Error",
    2: "OPEN Message Error",
    3: "UPDATE Message Error",
    4: "Hold Timer Expired",
    5: "Finite State Machine Error",
    6: "Cease",
}
NOTIFICATION_SUBCODES = {
    (2, 2): "Bad Peer AS",
    (2, 4): "Unsupported Optional Parameter",
}


def _rid_key(router_id: str) -> int:
    """BGP Identifier as its 32-bit unsigned value (RFC 6286 §2.1)."""
    try:
        return int(IPv4Address(router_id))
    except ValueError:
        return 0


def _loopback(name: str) -> bool:
    """IOS ``Loopback*``, FRR ``lo``, Junos ``lo0`` and ROS ``lo0`` bridges."""
    low = name.lower()
    return low.startswith(("lo", "loopback"))


def default_router_id(router: Router, *, active_only: bool = False) -> str:
    """IOS/FRR-style automatic protocol Router ID.

    Prefer the highest address on any loopback; otherwise use the highest
    address on an operational interface.  The active-only pass happens when
    the network starts because a speaker is normally built before its links
    are attached.
    """
    interfaces = list(router.interfaces.values())
    loopbacks = [
        address.ip
        for iface in interfaces
        if _loopback(iface.name)
        for address in iface.ips
    ]
    usable = [
        address.ip
        for iface in interfaces
        if not active_only or iface.is_up
        for address in iface.ips
    ]
    return str(max(loopbacks or usable, default=IPv4Address("0.0.0.0")))


_default_router_id = default_router_id  # backwards-compatible private name


# --- route attributes ----------------------------------------------------------

#: RFC 4271 §9.1.2.2 (c): IGP < EGP < Incomplete, lowest wins.
ORIGIN_RANK = {"igp": 0, "egp": 1, "incomplete": 2}


@dataclass(slots=True)
class BgpAttrs:
    """Path attributes carried with every prefix in an UPDATE."""

    as_path: tuple[int, ...] = ()
    next_hop: str = ""
    local_pref: int = 100
    communities: tuple[str, ...] = ()
    originator: str = ""          # router-id of the speaker that injected
                                  # the route into this AS (RFC 4456-ish)
    origin: str = "igp"           # "igp" | "egp" | "incomplete" (§4.3);
                                  # every route this engine originates is a
                                  # network statement, so "igp" is the only
                                  # value ever produced -- "incomplete" is
                                  # reachable only by a test constructing
                                  # BgpAttrs directly, no redistribution path
                                  # sets it today.
    med: int = 0                  # MULTI_EXIT_DISC (§9.1.2.2 (d)); set via
                                  # ``add_neighbor(..., med_out=N)`` on the
                                  # advertising side -- see BgpProcess._advertise
                                  # for the non-transitive reset at eBGP
                                  # boundaries (§5.1.4: MED never crosses a
                                  # second AS hop).
    cluster_list: tuple[str, ...] = ()  # RFC 4456 §8 CLUSTER_LIST, newest reflector first

    @property
    def wire_size(self) -> int:
        return 14 + 2 * len(self.as_path) + 4 * len(self.communities) + 4 * len(self.cluster_list)


# --- prefix lists ----------------------------------------------------------------

@dataclass(slots=True)
class PrefixRule:
    """One prefix-list entry. Without ge/le the match is exact (Cisco style)."""

    action: str                   # "permit" | "deny"
    prefix: IPv4Network
    ge: int | None = None
    le: int | None = None

    def matches(self, p: IPv4Network) -> bool:
        if not p.subnet_of(self.prefix):
            return False
        lo = self.ge if self.ge is not None else self.prefix.prefixlen
        hi = self.le if self.le is not None else (
            32 if self.ge is not None else self.prefix.prefixlen
        )
        return lo <= p.prefixlen <= hi


def _parse_plist(rules: Iterable | None) -> tuple[PrefixRule, ...]:
    out: list[PrefixRule] = []
    for r in rules or []:
        if isinstance(r, PrefixRule):
            out.append(r)
        else:  # dict from intent JSON
            out.append(
                PrefixRule(
                    action=str(r.get("action", "permit")),
                    prefix=IPv4Network(r["prefix"]),
                    ge=int(r["ge"]) if r.get("ge") is not None else None,
                    le=int(r["le"]) if r.get("le") is not None else None,
                )
            )
    return tuple(out)


def check_community(c: str) -> str:
    """RFC 1997 ``ASN:value`` (16+16 bit), RFC 8092 large ``a:b:c`` (3x32 bit) or a well-known name."""
    parts = c.split(":")
    ok = c in _WELL_KNOWN or (
        len(parts) in (2, 3) and all(x.isdigit() for x in parts)
        and all(int(x) < (1 << (16 if len(parts) == 2 else 32)) for x in parts))
    if not ok:
        raise ValueError(f"bad BGP community {c!r}")
    return c


@dataclass(slots=True)
class RouteMapEntry:
    """One ``route-map NAME permit|deny SEQ``: every ``match_*`` given must hold
    (a community match is any-of); sets apply only on permit."""

    action: str = "permit"
    seq: int = 10
    match_prefix_list: tuple[PrefixRule, ...] | None = None
    match_community: tuple[str, ...] | None = None
    match_as_path: str | None = None          # Cisco-style regex, ``_`` = delimiter
    set_local_pref: int | None = None
    set_med: int | None = None
    set_community: tuple[str, ...] | None = None   # ("none",) clears
    community_additive: bool = False
    set_as_path_prepend: tuple[int, ...] = ()
    cont: bool = False                        # Junos ``then next term``: apply the sets and keep walking
    default: str | None = None                # Junos ``default-action accept|reject``

    def matches(self, prefix: IPv4Network, attrs: BgpAttrs) -> bool:
        if self.match_prefix_list is not None and not _plist_permits(self.match_prefix_list, prefix):
            return False
        if self.match_community is not None and not set(self.match_community) & set(attrs.communities):
            return False
        if self.match_as_path is not None:
            rx = self.match_as_path.replace("_", r"(?:^|$|[ ,{}()])")
            if not re.search(rx, " ".join(map(str, attrs.as_path))):
                return False
        return True


@dataclass(slots=True)
class RouteMap:
    """Ordered entries, first match wins, implicit deny when nothing matches."""

    entries: tuple[RouteMapEntry, ...] = ()

    def apply(self, prefix: IPv4Network, attrs: BgpAttrs) -> BgpAttrs | None:
        default = None
        for e in sorted(self.entries, key=lambda e: e.seq):
            if not e.matches(prefix, attrs):
                continue
            default = e.default or default
            if e.action == "default":          # end of a Junos policy chain: accepted unless a default-action rejects
                return None if default == "reject" else attrs
            if e.action != "permit":
                return None
            comms = attrs.communities
            if e.set_community is not None:
                new = () if e.set_community == ("none",) else e.set_community
                comms = tuple(dict.fromkeys((*comms, *new))) if e.community_additive else new
            attrs = replace(
                attrs,
                local_pref=attrs.local_pref if e.set_local_pref is None else e.set_local_pref,
                med=attrs.med if e.set_med is None else e.set_med,
                communities=comms,
                as_path=(*e.set_as_path_prepend, *attrs.as_path),
            )
            if not e.cont:
                return attrs
        return None

    @classmethod
    def parse(cls, entries: Iterable, prefix_lists: dict | None = None) -> RouteMap:
        """From intent JSON: ``[{"seq", "action", "match": {"prefix_list": NAME|[rules],
        "community": [...], "as_path": RX}, "set": {"local_pref", "med", "community": [...],
        "community_additive": bool, "as_path_prepend": [asn, ...]}}]``."""
        out = []
        for raw in entries:
            m, st = raw.get("match") or {}, raw.get("set") or {}
            pl = m.get("prefix_list")
            if isinstance(pl, str):
                pl = (prefix_lists or {})[pl]
            action = str(raw.get("action", "permit"))
            if action not in ("permit", "deny"):
                raise ValueError(f"bad route-map action {action!r}")
            out.append(RouteMapEntry(
                action=action, seq=int(raw.get("seq", 10 * (len(out) + 1))),
                match_prefix_list=_parse_plist(pl) if pl is not None else None,
                match_community=tuple(check_community(c) for c in m["community"]) if m.get("community") else None,
                match_as_path=re.compile(str(m["as_path"])).pattern if m.get("as_path") else None,
                set_local_pref=int(st["local_pref"]) if st.get("local_pref") is not None else None,
                set_med=int(st["med"]) if st.get("med") is not None else None,
                set_community=(("none",) if st["community"] in ("none", ["none"]) else
                               tuple(check_community(c) for c in st["community"]))
                if st.get("community") is not None else None,
                community_additive=bool(st.get("community_additive", False)),
                set_as_path_prepend=tuple(int(a) for a in st.get("as_path_prepend") or ()),
            ))
        return cls(tuple(out))


def _plist_permits(plist: tuple[PrefixRule, ...], p: IPv4Network) -> bool:
    if not plist:
        return True
    for rule in plist:
        if rule.matches(p):
            return rule.action == "permit"
    return False  # implicit deny


# --- BGP messages (payload of TcpSegment port 179) ----------------------------

@dataclass(slots=True)
class BgpOpen:
    asn: int
    router_id: str
    hold_time: float = 90.0

    @property
    def wire_size(self) -> int:
        return 29

    def summary(self) -> str:
        return f"BGP OPEN as={self.asn} rid={self.router_id}"


@dataclass(slots=True)
class BgpKeepalive:
    @property
    def wire_size(self) -> int:
        return 19

    def summary(self) -> str:
        return "BGP KEEPALIVE"


@dataclass(slots=True)
class BgpUpdate:
    """Full Adj-RIB-Out snapshot: prefix -> attributes."""

    routes: dict[str, BgpAttrs] = field(default_factory=dict)

    @property
    def wire_size(self) -> int:
        return 23 + sum(a.wire_size for a in self.routes.values())

    def summary(self) -> str:
        return f"BGP UPDATE {len(self.routes)} route(s)"


@dataclass(slots=True)
class BgpNotification:
    """RFC 4271 §4.5 — tears down the session on send *and* on receipt."""

    code: int
    subcode: int = 0

    @property
    def wire_size(self) -> int:
        return 21

    def summary(self) -> str:
        name = NOTIFICATION_CODES.get(self.code, f"code {self.code}")
        return f"BGP NOTIFICATION {name} (subcode {self.subcode})"


BGP_PORT = 179
_EPHEMERAL = 49152  # IANA dynamic range start (RFC 6335)


def uptime_text(up_since: float | None, now: float, never: str = "never") -> str:
    """A summary row's ``up_since`` as the ``hh:mm:ss`` Up/Down column (R08)."""
    if up_since is None:
        return never
    t = int(now - up_since)
    return f"{t // 3600:02d}:{t // 60 % 60:02d}:{t % 60:02d}"


@dataclass(slots=True)
class _Peer:
    ip: IPv4Address
    remote_asn: int
    state: str = "idle"                  # see STATES
    hold_time: float = 90.0              # negotiated (min of both sides) once known
    router_id: str = ""                  # learned from the peer's OPEN
    rr_client: bool = False
    admin_down: bool = False             # neighbor administratively shut down
    update_source: str | None = None     # port whose address the session and next-hop-self use
    hold_seq: int = 0                    # sequence-guard for the Hold Timer
    connect_retry_seq: int = 0           # sequence-guard for the ConnectRetryTimer
    transitions: list[tuple[float, str]] = field(default_factory=list)
    plist_in: tuple[PrefixRule, ...] = ()
    plist_out: tuple[PrefixRule, ...] = ()
    # Import policy (RFC 4271 §5.1.5): local-pref is a well-known
    # discretionary attribute that only ever circulates *within* this AS --
    # stamped on receipt from this neighbor, never itself received from one
    # (an eBGP peer's own local-pref, if any, is not ours to trust).
    local_pref_in: int | None = None
    # Export policy (§5.1.4): MED offered specifically to this neighbor.
    med_out: int | None = None
    # RFC 4271 §5.1.3: eBGP-learned routes keep their NEXT_HOP toward iBGP
    # peers unless this is set (vendor "neighbor X next-hop-self").
    next_hop_self: bool = False
    next_hop_self_all: bool = False      # IOS-XE ``next-hop-self all``: reflected iBGP routes too
    send_community: bool = True          # IOS/NX-OS/EOS/VRP consoles turn it off until configured
    route_map_in: RouteMap | None = None
    route_map_out: RouteMap | None = None
    rib_in: dict[IPv4Network, BgpAttrs] = field(default_factory=dict)
    raw_in: dict = field(default_factory=dict)  # the last UPDATE before import policy: a soft-in refresh re-runs it (N-71)
    # Last Adj-RIB-Out snapshot actually sent — updates go out only on
    # change, otherwise two speakers ping-pong identical UPDATEs forever
    # and the storm tail-drops real traffic in the egress queues.
    adj_out: dict[str, BgpAttrs] | None = None
    msgs_in: int = 0                     # messages received / sent (show bgp summary MsgRcvd/MsgSent, R08)
    msgs_out: int = 0
    # TCP ports of this session: the connecting (active) side uses an ephemeral source port, the passive one 179.
    lport: int = BGP_PORT
    rport: int = BGP_PORT


class BgpProcess:
    """One BGP speaker attached to a Router."""

    proto = "bgp"

    def __init__(
        self,
        router: Router,
        asn: int,
        router_id: str | None = None,
        keepalive_interval: float = 30.0,
        hold_time: float = 90.0,
        always_compare_med: bool = False,
        ebgp_requires_policy: bool = False,
    ) -> None:
        self.router = router
        self.asn = asn
        self._configured_router_id = router_id or None
        self.router_id = router_id or default_router_id(router)
        # Pre-session retry cadence (ConnectRetryTimer, RFC 4271 §8). The
        # post-Established KEEPALIVE cadence is *not* this value — per
        # §4.4 it is always negotiated Hold Time / 3.
        self.keepalive_interval = keepalive_interval
        self.hold_time = hold_time
        # RFC 4271 §9.1.2.2 (d): by default MED is only meaningful between
        # routes from the same neighboring AS. Some deployments turn this
        # off ("bgp always-compare-med") to compare MED across ASes too.
        self.always_compare_med = always_compare_med
        # RFC 8212 §2: no routes in from / out to an eBGP peer without policy
        # (vendor defaults differ, see the note at the top of this module).
        self.ebgp_requires_policy = ebgp_requires_policy
        self.peers: dict[IPv4Address, _Peer] = {}
        self.cluster_id: str | None = None  # RFC 4456 §7; a reflector without one uses its router-id
        # (prefix, communities, origin) advertised by this speaker
        self.networks: list[tuple[IPv4Network, tuple[str, ...], str]] = []
        self.strict_source = False       # vendor consoles: without update-source the session leaves from the egress port
        self.network_needs_route = False  # IOS, NX-OS, VRP consoles: `network` announces only what is in the routing table
        self._started = False
        self._next_port = _EPHEMERAL  # next ephemeral TCP source port for an outgoing connection
        router.processes.append(self)

    # ----- configuration -----------------------------------------------------
    def add_neighbor(
        self,
        peer_ip: str | IPv4Address,
        remote_asn: int,
        rr_client: bool = False,
        prefix_list_in: Iterable | None = None,
        prefix_list_out: Iterable | None = None,
        local_pref_in: int | None = None,
        med_out: int | None = None,
        next_hop_self: bool = False,
        route_map_in: RouteMap | None = None,
        route_map_out: RouteMap | None = None,
    ) -> None:
        ip = IPv4Address(peer_ip)
        self.peers[ip] = _Peer(
            ip=ip,
            remote_asn=remote_asn,
            hold_time=self.hold_time,
            rr_client=rr_client,
            plist_in=_parse_plist(prefix_list_in),
            plist_out=_parse_plist(prefix_list_out),
            local_pref_in=local_pref_in,
            med_out=med_out,
            next_hop_self=next_hop_self,
            route_map_in=route_map_in,
            route_map_out=route_map_out,
        )

    def advertise_network(
        self,
        prefix: str | IPv4Network,
        communities: Iterable[str] = (),
        origin: str = "igp",
    ) -> None:
        if origin not in ORIGIN_RANK:
            raise ValueError(f"unknown BGP origin {origin!r}")
        net_ = IPv4Network(prefix)
        comms = tuple(communities)
        if not any(p == net_ for p, _c, _o in self.networks):
            self.networks.append((net_, comms, origin))

    @property
    def is_reflector(self) -> bool:
        return any(p.rr_client for p in self.peers.values())

    # ----- administrative control ---------------------------------------------
    def shutdown_neighbor(self, net: Network, peer_ip: str | IPv4Address) -> None:
        """``neighbor x.x.x.x shutdown`` — administratively closes the
        session with a Cease NOTIFICATION and stops retrying until
        re-enabled."""
        peer = self.peers.get(IPv4Address(peer_ip))
        if peer is None or peer.admin_down:
            return
        peer.admin_down = True
        if peer.state == "idle":
            return
        self._notify(net, peer, 6, 0)  # Cease

    def no_shutdown_neighbor(self, net: Network, peer_ip: str | IPv4Address) -> None:
        peer = self.peers.get(IPv4Address(peer_ip))
        if peer is None or not peer.admin_down:
            return
        peer.admin_down = False
        self._begin_connect(net, peer)

    # ----- lifecycle ------------------------------------------------------------
    def start(self, net: Network) -> None:
        if self._started:
            return
        if self._configured_router_id is None:
            # Links are attached by now, so an automatic ID can exclude
            # addressed-but-down physical ports as IOS/FRR do.
            self.router_id = default_router_id(self.router, active_only=True)
        self._started = True
        for peer in self.peers.values():
            self._begin_connect(net, peer)

    def on_power_off(self, net: Network) -> None:
        """F47-style hook: a power loss drops every session locally (no
        graceful NOTIFICATION — a dead router can't send one) instead of
        leaving a stale Established claim behind. Goes through
        _close_session, so the ConnectRetryTimer seq-guard bump below
        already covers this path too — no separate bump needed here."""
        for peer in list(self.peers.values()):
            self._close_session(net, peer)

    # ----- state machine plumbing (RFC 4271 §8) --------------------------------
    def _set_state(self, net: Network, peer: _Peer, new_state: str) -> None:
        peer.state = new_state
        peer.transitions.append((net.now, new_state))
        net.log_event(
            "bgp.state", device=self.router.name, peer=str(peer.ip), state=new_state
        )

    def _begin_connect(self, net: Network, peer: _Peer) -> None:
        """Idle -> Connect (Start event)."""
        if peer.admin_down:
            return
        # A fresh cycle starts here: any ConnectRetryTimer armed by an
        # earlier generation (e.g. one that raced a NOTIFICATION-driven
        # close) is no longer this generation's — kill it even though this
        # call may or may not re-arm one of its own below.
        peer.connect_retry_seq += 1
        self._set_state(net, peer, "connect")
        self._attempt_open(net, peer)
        self._maybe_arm_connect_retry(net, peer)

    def _attempt_open(self, net: Network, peer: _Peer) -> None:
        """Try to complete the (approximated) transport connection by
        sending our OPEN. Only succeeds once local routing can actually
        reach the peer — see the module docstring."""
        if not self._send_open(net, peer):
            return
        self._set_state(net, peer, "open-sent")
        self._arm_hold(net, peer, self.hold_time)  # pre-negotiation guard

    def _maybe_arm_connect_retry(self, net: Network, peer: _Peer) -> None:
        if peer.state in ("connect", "active") and not peer.admin_down:
            self._arm_connect_retry(net, peer)

    def _arm_connect_retry(self, net: Network, peer: _Peer) -> None:
        # Sequence-guard (same pattern as _arm_hold / vrrp.py's
        # _timer_seq): the FSM state string alone isn't a safe identity
        # check here because "connect"/"active"/"idle" recur across
        # generations — a stale timer from an earlier generation could
        # fire after the state has cycled back to a value its own guard
        # would accept, and wrongly drive the FSM. The seq makes each
        # arm-to-fire pairing generation-specific.
        peer.connect_retry_seq += 1
        seq = peer.connect_retry_seq
        net.scheduler.schedule_after(
            self.keepalive_interval,
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e: self._connect_retry_fired(net, peer, seq),
                node_id=self.router.node_id,
            ),
        )

    def _connect_retry_fired(self, net: Network, peer: _Peer, seq: int) -> None:
        if seq != peer.connect_retry_seq:
            return  # superseded by a newer generation's chain
        # Stale timer: session already progressed past the pre-OPEN phase,
        # or was administratively shut down in the meantime.
        if peer.admin_down or peer.state in ("open-sent", "open-confirm", "established"):
            return
        if not self.router.powered_on:
            self._arm_connect_retry(net, peer)  # keep listening for power-on
            return
        if peer.state == "idle":
            self._begin_connect(net, peer)  # RFC's optional idle-damping restart
            return
        if peer.state == "connect":
            # No response within one retry window: the (approximated)
            # transport attempt didn't pan out — this is the classic
            # "stuck in Active" state real operators troubleshoot.
            self._set_state(net, peer, "active")
        self._attempt_open(net, peer)
        self._maybe_arm_connect_retry(net, peer)

    def _close_session(self, net: Network, peer: _Peer) -> None:
        """Local teardown to Idle — used for both NOTIFICATION-driven
        closes and hard resets (power loss)."""
        if peer.state == "idle":
            return
        was_established = peer.state == "established"
        # Same reasoning as _begin_connect: kill any in-flight
        # ConnectRetryTimer from before this close, whether or not we're
        # about to arm a fresh one below.
        peer.connect_retry_seq += 1
        peer.rib_in.clear()
        peer.raw_in = {}
        peer.adj_out = None          # a new session must get a fresh UPDATE
        peer.lport = peer.rport = BGP_PORT  # the next session opens a new TCP connection
        self._set_state(net, peer, "idle")
        if was_established:
            for process in self.router.processes:
                if getattr(process, "proto", "") == "vxlan":
                    process.on_bgp_down(net, peer.ip)
        self._decide_and_install(net)
        self._advertise_all(net)
        if not peer.admin_down:
            self._arm_connect_retry(net, peer)

    # ----- timers (Hold Timer + Keepalive Timer, RFC 4271 §4.2/§4.4) -----------
    def _arm_hold(self, net: Network, peer: _Peer, hold_time: float) -> None:
        if hold_time <= 0:
            return  # §4.4: Hold Time 0 means no keepalives, no hold timer
        peer.hold_seq += 1
        seq = peer.hold_seq
        net.scheduler.schedule_after(
            hold_time,
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e: self._hold_fired(net, peer, seq),
                node_id=self.router.node_id,
            ),
        )

    def _hold_fired(self, net: Network, peer: _Peer, seq: int) -> None:
        if seq != peer.hold_seq:
            return  # superseded by activity that reset the timer
        if peer.state not in ("open-sent", "open-confirm", "established"):
            return
        if not self.router.powered_on:
            return  # on_power_off already tore this session down
        self._notify(net, peer, 4, 0)  # Hold Timer Expired

    def _arm_keepalive(self, net: Network, peer: _Peer) -> None:
        if peer.hold_time <= 0:
            return
        net.scheduler.schedule_after(
            peer.hold_time / 3.0,  # §4.4: send at one third of Hold Time
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e: self._keepalive_fired(net, peer),
                node_id=self.router.node_id,
            ),
        )

    def _keepalive_fired(self, net: Network, peer: _Peer) -> None:
        if peer.state != "established":
            return  # session moved on (or died) — this chain simply ends
        if self.router.powered_on:
            self._send(net, peer, BgpKeepalive())
            self._track_next_hops(net)
        self._arm_keepalive(net, peer)

    # ----- transport ---------------------------------------------------------------
    def _source_of(self, peer: _Peer) -> IPv4Address | None:
        """Address of the port ``neighbor X update-source IF`` names."""
        port = self.router.interfaces.get(peer.update_source or "")
        return port.ip.ip if port is not None and port.ip and port.is_up else None

    def _originated(self, prefix: IPv4Network) -> bool:
        """IOS, NX-OS and VRP announce a ``network`` only while the same prefix is in the routing table."""
        return not self.network_needs_route or any(r.prefix == prefix and r.source not in ("ebgp", "ibgp") for r in self.router.routes)

    def _send(self, net: Network, peer: _Peer, msg, flags: str = "PSH") -> bool:
        route = self.router.egress_for(peer.ip)
        src_ip = route[0].ip.ip if route and route[0].ip else None
        directly_connected = bool(
            route and any(peer.ip in address.network for address in route[0].ips)
        )
        if (chosen := self._source_of(peer)) is not None:
            src_ip = chosen
        elif peer.remote_asn == self.asn and not directly_connected and not self.strict_source:
            try:
                router_id = IPv4Address(self.router_id)
            except ValueError:
                router_id = None
            if router_id is not None and any(
                iface.has_ip(router_id) for iface in self.router.interfaces.values()
            ):
                src_ip = router_id
        if src_ip is None:
            return False
        self.router.send_ip(
            net,
            Ipv4Packet(
                src=src_ip,
                dst=peer.ip,
                proto=PROTO_TCP,
                # RFC 4271: single-hop eBGP is sent with TTL 1 (no multihop knob; a non-adjacent eBGP peer keeps 64)
                ttl=1 if peer.remote_asn != self.asn and directly_connected else 64,
                dscp=48,
                payload=TcpSegment(
                    src_port=peer.lport, dst_port=peer.rport, flags=flags, payload=msg
                ),
            ),
        )
        peer.msgs_out += 1
        return True

    def _send_open(self, net: Network, peer: _Peer) -> bool:
        if peer.lport == peer.rport == BGP_PORT:  # we connect: an ephemeral source port to the peer's 179
            peer.lport, self._next_port = self._next_port, self._next_port + 1 if self._next_port < 65535 else _EPHEMERAL
        return self._send(
            net,
            peer,
            BgpOpen(asn=self.asn, router_id=self.router_id, hold_time=self.hold_time),
            flags="SYN",
        )

    def _notify(self, net: Network, peer: _Peer, code: int, subcode: int = 0) -> None:
        net.log_event(
            "bgp.notification", device=self.router.name, peer=str(peer.ip),
            code=code, subcode=subcode, direction="tx",
        )
        self._send(net, peer, BgpNotification(code=code, subcode=subcode))
        self._close_session(net, peer)

    # ----- message handling ------------------------------------------------------------
    def on_packet(self, net: Network, iface: Interface, pkt: Ipv4Packet) -> None:
        seg = pkt.payload
        if not isinstance(seg, TcpSegment):
            return
        peer = self.peers.get(pkt.src)
        if peer is None or peer.admin_down:
            return  # administratively shut down: don't reform the session
        peer.msgs_in += 1
        msg = seg.payload
        if seg.dst_port == BGP_PORT and seg.src_port != BGP_PORT and peer.rport == BGP_PORT and (
                peer.lport == BGP_PORT or (isinstance(msg, BgpOpen) and _rid_key(msg.router_id) > _rid_key(self.router_id))):
            # the peer connected to us; on a collision the connection from the higher BGP Identifier stays (RFC 4271 §6.8)
            peer.lport, peer.rport = BGP_PORT, seg.src_port
        if isinstance(msg, BgpNotification):
            self._on_notification(net, peer, msg)
        elif isinstance(msg, BgpOpen):
            self._on_open(net, peer, msg)
        elif isinstance(msg, BgpKeepalive):
            self._on_keepalive(net, peer)
        elif isinstance(msg, BgpUpdate):
            if peer.state != "established":
                self._notify(net, peer, 5, 0)  # FSM Error: UPDATE out of sequence
                return
            self._arm_hold(net, peer, peer.hold_time)  # any message resets Hold Timer
            self._on_update(net, peer, msg)

    def _on_open(self, net: Network, peer: _Peer, msg: BgpOpen) -> None:
        if peer.state == "established":
            self._notify(net, peer, 5, 0)  # FSM Error: OPEN after session is up
            return
        if msg.asn != peer.remote_asn:
            logger.debug("%s: OPEN from %s wrong ASN %s", self.router_id, peer.ip, msg.asn)
            self._notify(net, peer, 2, 2)  # OPEN Message Error / Bad Peer AS
            return
        peer.hold_time = min(self.hold_time, msg.hold_time)  # §4.2: negotiate the minimum
        peer.router_id = msg.router_id
        if peer.state in ("idle", "connect", "active"):
            # Peer reached us before our own retry fired (simultaneous/passive
            # open) — catch up by sending our OPEN now.
            self._send_open(net, peer)
        self._set_state(net, peer, "open-confirm")
        self._send(net, peer, BgpKeepalive())
        self._arm_hold(net, peer, peer.hold_time)

    def _on_keepalive(self, net: Network, peer: _Peer) -> None:
        if peer.state == "open-confirm":
            self._set_state(net, peer, "established")
            logger.debug("%s: BGP ESTABLISHED with %s", self.router_id, peer.ip)
            self._arm_hold(net, peer, peer.hold_time)
            self._arm_keepalive(net, peer)
            self._advertise(net, peer)
        elif peer.state == "established":
            self._arm_hold(net, peer, peer.hold_time)  # any message resets Hold Timer
        else:
            self._notify(net, peer, 5, 0)  # FSM Error: KEEPALIVE before OPEN exchange

    def _on_notification(self, net: Network, peer: _Peer, msg: BgpNotification) -> None:
        logger.debug(
            "%s: NOTIFICATION from %s code=%s subcode=%s",
            self.router_id, peer.ip, msg.code, msg.subcode,
        )
        net.log_event(
            "bgp.notification", device=self.router.name, peer=str(peer.ip),
            code=msg.code, subcode=msg.subcode, direction="rx",
        )
        self._close_session(net, peer)

    def _no_policy(self, peer: _Peer, out: bool) -> bool:
        """RFC 8212 §2: an eBGP session with no import (or export) policy exchanges nothing."""
        if not self.ebgp_requires_policy or peer.remote_asn == self.asn:
            return False
        return not (peer.plist_out or peer.route_map_out) if out else not (peer.plist_in or peer.route_map_in)

    def refresh_in(self, net: Network, peer: _Peer) -> None:
        """``clear ip bgp ... soft in``: re-run import policy over what the peer last sent (route refresh, RFC 2918)."""
        if peer.state == "established":
            self._on_update(net, peer, BgpUpdate(routes=dict(peer.raw_in)))

    def _on_update(self, net: Network, peer: _Peer, update: BgpUpdate) -> None:
        peer.raw_in = update.routes
        rib: dict[IPv4Network, BgpAttrs] = {}
        for prefix_s, attrs in update.routes.items() if not self._no_policy(peer, out=False) else ():
            if self.asn in attrs.as_path:
                continue  # AS-path loop prevention
            if attrs.originator and attrs.originator == self.router_id:
                continue  # reflection loop prevention (RFC 4456)
            if self.is_reflector and (self.cluster_id or self.router_id) in attrs.cluster_list:
                continue  # RFC 4456 §8: our own CLUSTER_ID means the route looped through this cluster
            prefix = IPv4Network(prefix_s)
            if not _plist_permits(peer.plist_in, prefix):
                continue
            if peer.local_pref_in is not None:
                attrs = replace(attrs, local_pref=peer.local_pref_in)
            if peer.route_map_in is not None:
                attrs = peer.route_map_in.apply(prefix, attrs)
                if attrs is None:
                    continue
            rib[prefix] = attrs
        if rib == peer.rib_in:
            return  # nothing changed — no re-decision, no re-advertisement
        peer.rib_in = rib
        self._decide_and_install(net)
        self._advertise_all(net)

    # ----- decision process ----------------------------------------------------------------
    def best_paths(self) -> dict[IPv4Network, tuple[BgpAttrs, IPv4Address]]:
        """prefix -> (attrs, learned_from_peer_ip)."""
        best: dict[IPv4Network, tuple[BgpAttrs, IPv4Address]] = {}
        for peer in self.peers.values():
            if peer.state != "established":
                continue
            for prefix, attrs in peer.rib_in.items():
                if not self._resolvable(attrs.next_hop):
                    continue  # §9.1.2.1: unresolvable NEXT_HOP is excluded
                cur = best.get(prefix)
                if cur is None or self._better(attrs, peer.ip, cur):
                    best[prefix] = (attrs, peer.ip)
        return best

    def _resolvable(self, next_hop: str) -> bool:
        """§9.1.2.1: NEXT_HOP resolves through a non-BGP route (connected / IGP / static)."""
        try:
            route = self.router.lookup(IPv4Address(next_hop))
        except ValueError:
            return False
        return route is not None and route.source not in ("ebgp", "ibgp")

    def _track_next_hops(self, net: Network) -> None:
        """Re-run the decision when an iBGP NEXT_HOP's reachability changed (IGP converged
        or failed after the UPDATE). shortcut: polled at the keepalive cadence, not
        event-driven next-hop tracking; upgrade if a lab times sub-keepalive failover."""
        sig = (tuple(self._resolvable(a.next_hop) for p in self.peers.values() for a in p.rib_in.values()),
               tuple(self._originated(n) for n, _c, _o in self.networks))
        if sig != getattr(self, "_nh_sig", sig):
            self._decide_and_install(net)
            self._advertise_all(net)
        self._nh_sig = sig

    def _igp_metric_to(self, next_hop: str) -> int:
        """IGP cost from this router to a BGP next-hop, for tie-break (f).
        Falls back to 0 (neutral -- ties rather than wins/loses) when the
        next-hop doesn't parse or isn't in the routing table yet; that
        only happens mid-convergence, never in a settled comparison."""
        try:
            route = self.router.lookup(IPv4Address(next_hop))
        except ValueError:
            return 0
        return route.metric if route else 0

    def _better(
        self,
        attrs: BgpAttrs,
        peer_ip: IPv4Address,
        cur: tuple[BgpAttrs, IPv4Address],
    ) -> bool:
        """RFC 4271 §9.1.2.2 (a)-(j), in order -- each step decides as soon
        as the pair differs, falling through to the next only on an exact
        tie. Step (g) is a permanent, documented no-op in this engine
        rather than invented infrastructure:
        (g) route age: rib_in stores only the latest attrs snapshot per
            peer, no per-route receive timestamp -- add one if a slice
            ever needs real flap-driven stability preference; it falls
            through immediately and never influences the outcome.
        Step (i) compares the RFC 4456 §9 CLUSTER_LIST length.
        """
        cur_attrs, cur_peer_ip = cur
        new_peer = self.peers[peer_ip]
        cur_peer = self.peers[cur_peer_ip]

        # (a) highest local-pref
        if attrs.local_pref != cur_attrs.local_pref:
            return attrs.local_pref > cur_attrs.local_pref
        # (b) shortest AS-path
        if len(attrs.as_path) != len(cur_attrs.as_path):
            return len(attrs.as_path) < len(cur_attrs.as_path)
        # (c) lowest origin type: IGP < EGP < Incomplete
        if attrs.origin != cur_attrs.origin:
            return ORIGIN_RANK[attrs.origin] < ORIGIN_RANK[cur_attrs.origin]
        # (d) lowest MED -- only between routes from the same neighboring
        # AS (leftmost AS_PATH hop; 0 sentinel for a locally-originated/
        # purely-intra-AS route with no hops yet), unless configured to
        # always compare.
        new_nas = attrs.as_path[0] if attrs.as_path else 0
        cur_nas = cur_attrs.as_path[0] if cur_attrs.as_path else 0
        if (self.always_compare_med or new_nas == cur_nas) and attrs.med != cur_attrs.med:
            return attrs.med < cur_attrs.med
        # (e) eBGP over iBGP
        new_ibgp = new_peer.remote_asn == self.asn
        cur_ibgp = cur_peer.remote_asn == self.asn
        if new_ibgp != cur_ibgp:
            return cur_ibgp  # new wins iff *cur* is the iBGP one
        # (f) lowest IGP metric to the BGP next-hop
        new_metric = self._igp_metric_to(attrs.next_hop)
        cur_metric = self._igp_metric_to(cur_attrs.next_hop)
        if new_metric != cur_metric:
            return new_metric < cur_metric
        # (g) route age -- no-op, see docstring above.
        # (h) lowest BGP router-id (originator-id for a reflected route,
        # else the sending peer's own router-id from its OPEN)
        # Compared as 32-bit unsigned integers (RFC 6286 §2.1 BGP Identifier,
        # RFC 4456 §9 ORIGINATOR_ID), never as dotted strings.
        new_rid = _rid_key(attrs.originator or new_peer.router_id)
        cur_rid = _rid_key(cur_attrs.originator or cur_peer.router_id)
        if new_rid != cur_rid:
            return new_rid < cur_rid
        # (i) shortest cluster-list (RFC 4456 §9)
        if len(attrs.cluster_list) != len(cur_attrs.cluster_list):
            return len(attrs.cluster_list) < len(cur_attrs.cluster_list)
        # (j) lowest peer address -- last resort, not first.
        return peer_ip < cur_peer_ip

    def _decide_and_install(self, net: Network) -> None:
        local = {ip.network for ip in self.router.all_ips()}
        my_networks = {p for p, _c, _o in self.networks}
        self.router.withdraw_routes("ebgp")
        self.router.withdraw_routes("ibgp")
        for prefix, (attrs, peer_ip) in self.best_paths().items():
            if prefix in local or prefix in my_networks:
                continue
            peer = self.peers[peer_ip]
            source = "ibgp" if peer.remote_asn == self.asn else "ebgp"
            self.router.install_route(
                Route(
                    prefix=prefix,
                    next_hop=IPv4Address(attrs.next_hop),
                    iface_name=None,
                    source=source,
                    metric=len(attrs.as_path),
                )
            )

    # ----- advertisement ----------------------------------------------------------------------
    def _advertise_all(self, net: Network) -> None:
        for peer in self.peers.values():
            if peer.state == "established":
                self._advertise(net, peer)

    def _advertise(self, net: Network, peer: _Peer) -> None:
        route = self.router.egress_for(peer.ip)
        my_nh = self._source_of(peer) or (route[0].ip.ip if route and route[0].ip else None)
        if my_nh is None:
            return
        is_ibgp_peer = peer.remote_asn == self.asn
        out: dict[str, BgpAttrs] = {}

        def offer(prefix: IPv4Network, attrs: BgpAttrs) -> None:
            if NO_ADVERTISE in attrs.communities or self._no_policy(peer, out=True):
                return
            if not _plist_permits(peer.plist_out, prefix):
                return
            if peer.route_map_out is not None:
                attrs = peer.route_map_out.apply(prefix, attrs)
                if attrs is None:
                    return
                if not is_ibgp_peer:
                    attrs = replace(attrs, local_pref=100)   # §5.1.5: never sent to eBGP
            if not peer.send_community and attrs.communities:
                attrs = replace(attrs, communities=())
            out[str(prefix)] = attrs

        # Locally-originated networks; a connected subnet only on uncabled ports has no route to originate (R07).
        ifs = self.router.interfaces.values()
        dead = {ip.network for i in ifs if i.uncabled for ip in i.ips} - {ip.network for i in ifs if not i.uncabled for ip in i.ips}
        for prefix, comms, origin in self.networks:
            if prefix in dead or not self._originated(prefix):
                continue
            offer(
                prefix,
                BgpAttrs(
                    as_path=() if is_ibgp_peer else (self.asn,),
                    next_hop=str(my_nh),
                    local_pref=100,
                    communities=comms,
                    # originator is an intra-AS attribute; never crosses eBGP.
                    # NB: our own no-export networks ARE offered to eBGP peers
                    # (RFC 1997 binds the *receiving* AS, not the originator).
                    originator=self.router_id if is_ibgp_peer else "",
                    origin=origin,
                    # MED is only meaningful toward this one eBGP neighbor
                    # (§9.1.2.2 (d)); iBGP peers get the neutral default.
                    med=(peer.med_out or 0) if not is_ibgp_peer else 0,
                ),
            )

        # Best learned routes.
        for prefix, (attrs, learned_from) in self.best_paths().items():
            src_peer = self.peers[learned_from]
            learned_ibgp = src_peer.remote_asn == self.asn
            if learned_from == peer.ip:
                continue  # don't echo a peer's routes back to it
            if not is_ibgp_peer and {NO_EXPORT, NO_EXPORT_SUBCONFED} & set(attrs.communities):
                continue  # RFC 1997: received no-export never leaves this AS
            if learned_ibgp and is_ibgp_peer:
                # Plain iBGP split-horizon — unless we are a route reflector
                # and the route involves at least one client (RFC 4456).
                if not (self.is_reflector and (src_peer.rr_client or peer.rr_client)):
                    continue
                if attrs.originator and attrs.originator == peer.router_id:
                    continue  # never reflect a route back to its originator
            # RFC 4271 §5.1.3: to eBGP our own address; to iBGP an eBGP-learned NEXT_HOP is
            # kept unless next-hop-self; RFC 4456 §10: a reflected (iBGP-learned) route keeps it
            # unless the vendor knob says otherwise (IOS-XE ``next-hop-self all``).
            keep_nh = is_ibgp_peer and (not peer.next_hop_self_all if learned_ibgp else not peer.next_hop_self)
            reflected = learned_ibgp and is_ibgp_peer
            offer(
                prefix,
                replace(
                    attrs,
                    as_path=attrs.as_path if is_ibgp_peer else (self.asn, *attrs.as_path),
                    next_hop=attrs.next_hop if keep_nh else str(my_nh),
                    local_pref=attrs.local_pref if is_ibgp_peer else 100,
                    # First injection into the AS stamps the originator;
                    # stripped again when the route leaves the AS.
                    originator=(attrs.originator or self.router_id) if is_ibgp_peer else "",
                    # RFC 4456 §8: a reflector prepends its CLUSTER_ID; the list never leaves the AS.
                    cluster_list=((self.cluster_id or self.router_id, *attrs.cluster_list) if reflected
                                  else attrs.cluster_list if is_ibgp_peer else ()),
                    # MED is non-transitive (§5.1.4): it rides unchanged
                    # through iBGP but is reset at every eBGP hop -- carrying
                    # a neighboring AS's own MED across a second AS boundary
                    # would let that AS influence a comparison it has no
                    # business being part of.
                    med=attrs.med if is_ibgp_peer else (peer.med_out or 0),
                ),
            )

        if peer.adj_out is not None and out == peer.adj_out:
            return  # snapshot unchanged since last send
        peer.adj_out = dict(out)
        self._send(net, peer, BgpUpdate(routes=out))

    # ----- introspection -------------------------------------------------------------------------
    def summary_rows(self) -> list[dict]:
        return [
            {
                "neighbor": str(p.ip),
                "remote_as": p.remote_asn,
                "state": p.state,
                "prefixes_received": len(p.rib_in),
                "rr_client": p.rr_client,
                "msgs_in": p.msgs_in,
                "msgs_out": p.msgs_out,
                # sim time the session last came up (show bgp summary Up/Down, R08)
                "up_since": p.transitions[-1][0] if p.state == "established" and p.transitions else None,
            }
            for p in self.peers.values()
        ]
