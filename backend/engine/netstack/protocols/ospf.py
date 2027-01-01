"""OSPFv2 — multi-area link-state routing (simplified but event-faithful).

What is modelled (NG-SIM-05, DR/BDR election P-1a, network type + Network
LSA P-1c):
- periodic Hellos to 224.0.0.5 per enabled interface, tagged with the
  interface's **area**; adjacency only forms between same-area neighbors;
- per-area LSDBs: router LSAs flooded within their area, Dijkstra SPF per
  area (cost = ref_bandwidth / interface bandwidth);
- **network type** (RFC 2328 §9.5): an interface is inferred **broadcast**
  when its peer is a Switch, **point-to-point** when it's a direct
  router-router wire (no explicit config knob — see ``_is_lan_iface``,
  same detection ``isis.py`` uses). A point-to-point interface never runs
  DR/BDR election — adjacency goes straight to Full once 2-Way is reached;
- **DR/BDR election** (RFC 2328 §7.3, §9.4), broadcast interfaces only:
  every such interface carries a router priority (default 1, configurable
  per-interface; priority 0 never becomes DR/BDR) and its own election
  state (waiting -> dr | backup | drother); a Wait Timer (= dead_interval)
  gates the first election, with the RFC "BackupSeen" shortcut when a
  Hello already claims a DR/BDR; election is a deterministic total order
  (priority desc, router-id desc, no randomness) and **non-preemptive** —
  a higher-priority router joining after a DR is established does not
  unseat it; only the DR's own death triggers a new election (which
  promotes the BDR and elects a fresh BDR). Adjacency only climbs to Full
  for pairs involving the DR or BDR — a DROther/DROther pair stops at
  2-Way, so LSAs never flood across it;
- **Type-2 Network LSA / pseudonode** (RFC 2328 §12.4.2, §16.1): the DR of
  a broadcast segment (and only the DR) originates a Network LSA listing
  every router Full-adjacent on that segment plus itself, keyed by the
  DR's interface IP; a router's own Router LSA replaces its per-neighbor
  links on that segment with a single ``transit`` link to the pseudonode.
  SPF treats the pseudonode as a vertex with cost 0 to each listed router
  and the interface's cost the other way, gated by the same bidirectional
  check as ``ptp`` links (Network LSA must list the router back). A dead
  or superseded DR's old Network LSA is simply left unreferenced once
  survivors re-originate against the new DR — no route leaks through it;
- **ABR behaviour**: a router with links in area 0 plus others originates
  type-3 summary LSAs — non-backbone intra prefixes into area 0, and
  backbone intra + backbone-learned inter prefixes into its leaf areas
  (summaries are only *consumed* from the backbone, the RFC loop rule);
- inter-area routes installed as ``O IA``-style entries (intra-area wins);
- optional **default originate**: ABR injects 0.0.0.0/0 into leaf areas;
- **Type-5 AS-external LSA / Type-4 ASBR-summary** (RFC 2328 §12.4.3-4): an
  ASBR redistributes routing-table entries (``redistribute: {"static": {...}}``
  config, matched against ``Route.source``) as Type-5 LSAs, injected into
  every area the ASBR touches and relayed unmodified area-to-area by ABRs
  (``_install_everywhere`` — unlike Type-3, the same LSA instance crosses
  every boundary rather than being re-originated per area). **E1** cost =
  external metric + internal cost to the ASBR; **E2** (default) cost =
  external metric alone, with internal cost to the ASBR used only as a
  tie-break, never folded into the installed metric. Preference order is
  intra-area > inter-area > E1 > E2 (RFC 2328 §16.4.1). An ABR that can
  reach an ASBR natively in one area originates a Type-4 describing that
  cost into its other areas — without it, a Type-5 arriving elsewhere has
  no path to compute to the ASBR and the external route can't install
  there;
- dead-interval neighbor expiry, LSA re-origination and route withdrawal;
- **Opaque LSAs** (RFC 5250, Type-10/area-scope only): a generic carrier
  flooded by the same machinery as every other LSA above, storage/seq/
  change-detection included. Used today for Segment Routing (RFC 8665, A5,
  see ``protocols/sr.py``) via two opaque types: RI (opaque type 4, RFC 7770
  sec 2.1.5 -- SRGB) and Extended Prefix (opaque type 7, RFC 7684 -- Prefix-
  SID). OSPF itself is a dumb carrier here: ``originate_routing_info_lsa``/
  ``originate_extended_prefix_lsa`` are called *by* SrProcess, not
  spontaneously.

Not modelled (documented): NSSA areas and Type-7 (NSSA External)
LSAs -- not to be confused with *opaque type* 7 above, a same-numbered but
unrelated field, see ``OpaqueLsa``'s docstring -- LSA aging/refresh, virtual
links, cryptographic authentication (a Hello carries the configured type/key and a mismatch drops it, so the
adjacency behaves right without a digest), OSPFv3, ExStart/Exchange/Loading (LSAs sync in one shot on Full), non-zero Type-5 forwarding address, and external route tags.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from ipaddress import IPv4Address, IPv4Network
from typing import TYPE_CHECKING

from engine.events import EventType, SimEvent
from engine.netstack.frames import ETH_IPV4, PROTO_OSPF, EthernetFrame, Ipv4Packet
from engine.netstack.iface import Interface
from engine.netstack.protocols.bgp import default_router_id
from engine.netstack.routing import Route, Router

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.network import Network

logger = logging.getLogger(__name__)

OSPF_MCAST_IP = IPv4Address("224.0.0.5")
OSPF_MCAST_MAC = "01:00:5e:00:00:05"
REF_BANDWIDTH = 100_000_000.0  # 100 Mbps reference, Cisco default
BACKBONE = 0
LS_INFINITY = 0xFFFFFF  # RFC 2328 §12.4.3: summary at LSInfinity = withdrawn


def _rid_key(router_id: str) -> int:
    """Total order for the DR/BDR tiebreak: numeric so "10.0.0.1" ranks
    above "9.0.0.1" (a plain string compare would get that backwards)."""
    try:
        return int(IPv4Address(router_id))
    except ValueError:
        return 0


# --- OSPF PDUs (payload of Ipv4Packet proto 89) ------------------------------

@dataclass(slots=True)
class OspfHello:
    router_id: str
    neighbors_seen: list[str] = field(default_factory=list)
    hello_interval: float = 10.0
    dead_interval: float = 40.0
    area: int = 0
    priority: int = 1
    dr: str = ""   # router-id the sender believes is DR ("" = none yet)
    bdr: str = ""  # router-id the sender believes is BDR ("" = none yet)
    network_mask: int | None = None   # sending iface prefix length (RFC 2328 §A.3.2)
    mtu: int | None = None   # sender's interface MTU; real OSPF carries it in the DBD (§A.3.3), the sim has no DBD
    stub: bool = False   # the area takes no external routes (the E-bit clear, RFC 2328 §A.2): both ends must agree
    auth: str | None = None   # "md5:<key-id>:<key>" / "text:<key>"; the sim compares it instead of computing a digest

    @property
    def wire_size(self) -> int:
        # Real OSPF Hello already carries netmask/priority/DR/BDR inside its
        # fixed 44-byte base — only the neighbor list grows the size.
        return 44 + 4 * len(self.neighbors_seen)

    def summary(self) -> str:
        return (
            f"OSPF Hello rid={self.router_id} area={self.area} "
            f"seen={len(self.neighbors_seen)}"
        )


@dataclass(slots=True)
class RouterLsa:
    router_id: str
    seq: int
    # ("ptp", neighbor_router_id, cost) — direct router-router link (P2P);
    # ("transit", dr_interface_ip, cost) — broadcast segment, points at the
    #   pseudonode (Network LSA keyed "net|<dr_interface_ip>") instead of at
    #   each neighbor individually (P-1c);
    # ("stub", "prefix/len", cost) — connected prefix, no adjacency needed.
    links: list[tuple[str, str, int]] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"rtr|{self.router_id}"

    @property
    def wire_size(self) -> int:
        return 24 + 12 * len(self.links)

    def copy(self) -> RouterLsa:
        return RouterLsa(self.router_id, self.seq, list(self.links))


@dataclass(slots=True)
class SummaryLsa:
    """Type-3 inter-area prefix summary, originated by an ABR."""

    router_id: str          # the originating ABR
    seq: int
    prefix: str             # "a.b.c.d/nn"
    metric: int

    @property
    def key(self) -> str:
        return f"sum|{self.router_id}|{self.prefix}"

    @property
    def wire_size(self) -> int:
        return 28

    def copy(self) -> SummaryLsa:
        return SummaryLsa(self.router_id, self.seq, self.prefix, self.metric)


@dataclass(slots=True)
class NetworkLsa:
    """Type-2 pseudonode LSA (RFC 2328 §12.4.2) — originated only by the DR
    of a broadcast segment, listing every router Full-adjacent there (DR
    included). Keyed by the DR's own interface IP on that segment, so a new
    DR after a failover naturally gets a fresh key instead of colliding with
    the old one."""

    dr_ip: str               # DR's interface address on the segment (pseudonode id)
    seq: int
    mask: str                 # segment netmask, e.g. "255.255.255.0"
    attached_routers: list[str] = field(default_factory=list)  # sorted, DR included

    @property
    def key(self) -> str:
        return f"net|{self.dr_ip}"

    @property
    def wire_size(self) -> int:
        return 24 + 4 * len(self.attached_routers)

    def copy(self) -> NetworkLsa:
        return NetworkLsa(self.dr_ip, self.seq, self.mask, list(self.attached_routers))


@dataclass(slots=True)
class AsExternalLsa:
    """Type-5 AS-external LSA (RFC 2328 §12.4.3), originated by an ASBR for
    a redistributed prefix. Floods the whole AS unmodified — ABRs relay it
    into every area they're attached to instead of re-originating it like a
    Type-3 summary (see ``_install_everywhere``)."""

    router_id: str          # originating ASBR
    seq: int
    prefix: str              # "a.b.c.d/nn"
    metric: int               # external (redistribution) metric
    metric_type: int = 2      # 1 (E1: += internal cost to ASBR) | 2 (E2: external only)

    @property
    def key(self) -> str:
        return f"ext|{self.router_id}|{self.prefix}"

    @property
    def wire_size(self) -> int:
        return 36

    def copy(self) -> AsExternalLsa:
        return AsExternalLsa(self.router_id, self.seq, self.prefix, self.metric, self.metric_type)


@dataclass(slots=True)
class AsbrSummaryLsa:
    """Type-4 ASBR-summary LSA (RFC 2328 §12.4.3): tells other areas how to
    reach an ASBR. Originated once by the ABR that can see the ASBR natively
    in one of its areas, then relayed AS-wide unmodified, same as Type-5."""

    router_id: str    # originating ABR
    seq: int
    asbr_id: str      # the ASBR this LSA describes reachability to
    metric: int       # originating ABR's own cost to the ASBR

    @property
    def key(self) -> str:
        return f"asbr|{self.router_id}|{self.asbr_id}"

    @property
    def wire_size(self) -> int:
        return 28

    def copy(self) -> AsbrSummaryLsa:
        return AsbrSummaryLsa(self.router_id, self.seq, self.asbr_id, self.metric)


@dataclass(slots=True)
class OpaqueLsa:
    """Generic Type-10 (area-scope) Opaque LSA (RFC 5250 sec 3/4), the carrier
    for the Segment Routing extensions (RFC 8665, A5): Routing Information
    (RFC 7770 sec 2.1.5, **opaque type 4** -- SRGB) and Extended Prefix
    (RFC 7684, **opaque type 7** -- Prefix-SID). Do not confuse this with
    "LSA Type-7" (NSSA external, RFC 3101) -- that's a different LSA *type*
    number entirely; every opaque LSA here is LSA type 10, distinguished by
    the ``opaque_type`` field carried *inside* it.

    Real OSPF packs ``opaque_type<<24 | opaque_id`` into one 32-bit Link
    State ID (RFC 5250 sec 3); modelled here as the two fields directly --
    nothing in this engine parses a wire-format LS ID, so packing one would
    only add an unpack step nobody needs.

    ``tlvs`` is opaque_type-specific:
    - type 4 (RI): ``{"sr_algorithm": [0], "srgb_base": int, "srgb_range": int}``
      -- algorithm 0 = SPF (RFC 8665 sec 3.1, the only one this engine runs).
    - type 7 (Extended Prefix): ``{"prefix": "a.b.c.d/nn", "sid_index": int,
      "flags": {"N": bool, "NP": bool}}`` -- N = node-SID (sec 4.1), NP =
      no-PHP (sec 4.2).
    """

    router_id: str
    opaque_type: int      # 4 = Routing Information, 7 = Extended Prefix
    opaque_id: int
    seq: int
    tlvs: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"opq|{self.opaque_type}|{self.opaque_id}|{self.router_id}"

    @property
    def wire_size(self) -> int:
        return 24 + 4 * len(self.tlvs)

    def copy(self) -> OpaqueLsa:
        return OpaqueLsa(self.router_id, self.opaque_type, self.opaque_id, self.seq, dict(self.tlvs))


Lsa = RouterLsa | SummaryLsa | NetworkLsa | AsExternalLsa | AsbrSummaryLsa | OpaqueLsa


@dataclass(slots=True)
class OspfLsu:
    lsas: list[Lsa] = field(default_factory=list)

    @property
    def wire_size(self) -> int:
        return 28 + sum(l.wire_size for l in self.lsas)

    def summary(self) -> str:
        return f"OSPF LSU {len(self.lsas)} LSA(s)"


@dataclass(slots=True)
class _Neighbor:
    router_id: str
    ip: IPv4Address
    iface_name: str
    area: int = 0
    state: str = "init"          # init | 2-way | full
    last_seen: float = 0.0
    priority: int = 1
    hello_dr: str = ""    # DR this neighbor's last Hello claimed ("" = none)
    hello_bdr: str = ""   # BDR this neighbor's last Hello claimed
    mtu: int | None = None   # its interface MTU (from the Hello, standing in for the DBD)


def _iface_mtu(iface) -> int | None:
    """The port's configured IP MTU (console ``mtu``/``ip mtu``) or its cable's own MTU."""
    att = getattr(iface, "cable", None)
    if att is None:
        return None
    return getattr(iface.device, "cfg_mtu", {}).get(iface.name) or att.base_mtu or att.mtu


@dataclass(slots=True)
class _IfaceDr:
    """Per-interface DR/BDR election state (RFC 2328 §9.4)."""

    state: str = "waiting"   # waiting | dr | backup | drother | down
    dr: str = ""             # elected DR's router-id ("" = none yet)
    bdr: str = ""            # elected BDR's router-id ("" = none yet)
    wait_seq: int = 0        # sequence-guard for the Wait Timer


class OspfProcess:
    """One OSPF instance attached to a Router."""

    proto = "ospf"

    def __init__(
        self,
        router: Router,
        router_id: str | None = None,
        hello_interval: float = 10.0,
        dead_interval: float | None = None,
        ifaces: list[str] | None = None,
        areas: dict[str, int] | None = None,
        default_originate: bool = False,
        priorities: dict[str, int] | None = None,
        redistribute: dict[str, dict] | None = None,
    ) -> None:
        self.router = router
        self._configured_router_id = router_id or None
        self.router_id = router_id or default_router_id(router)
        self.hello_interval = hello_interval
        self.dead_interval = dead_interval if dead_interval is not None else hello_interval * 4
        self.iface_names = ifaces  # None = all L3 interfaces
        # per-interface overrides (IOS `ip ospf hello-interval|dead-interval|cost|authentication`, N-65): iface -> value
        self.iface_hello: dict[str, float] = {}
        self.iface_dead: dict[str, float] = {}
        self.costs: dict[str, int] = {}
        self.auth: dict[str, str] = {}
        self.stub: dict[int, tuple[bool, int | None]] = {}  # stub area -> (no-summary, cost of the default its ABR gives; None: none)
        self.ranges: dict[int, list[IPv4Network]] = {}  # area -> prefixes its ABR announces instead of their parts
        self.passive: set[str] = set()  # advertised, but no Hellos out and no adjacency on it
        self._last_hello: dict[str, float] = {}
        self.areas = {k: int(v) for k, v in (areas or {}).items()}  # iface -> area
        self.default_originate = default_originate
        # `default-information originate [always] [metric M] [metric-type T]`: (always, metric, metric_type) or None
        self.default_info: tuple[bool, int, int] | None = None
        self.priorities = {k: int(v) for k, v in (priorities or {}).items()}  # iface -> priority
        # source ("static"|"connected"|...) -> (metric, metric_type 1|2)
        self.redistribute = self._parse_redistribute(redistribute)
        # (router_id, area) -> neighbor
        self.neighbors: dict[tuple[str, int], _Neighbor] = {}
        # iface name -> DR/BDR election state
        self._iface_dr: dict[str, _IfaceDr] = {}
        # area -> lsa key -> LSA
        self.lsdb: dict[int, dict[str, Lsa]] = {}
        # (area, prefix) -> our originated summary (change detection)
        self._my_summaries: dict[tuple[int, str], SummaryLsa] = {}
        # prefix -> our originated Type-5 (ASBR redistribution, change detection)
        self._my_externals: dict[str, AsExternalLsa] = {}
        # asbr_id -> our originated Type-4 (ABR only, change detection)
        self._my_asbr_summaries: dict[tuple[int, str], AsbrSummaryLsa] = {}
        # our own RI opaque LSA (SRGB), set once SR calls originate_routing_info_lsa
        self._my_ri: OpaqueLsa | None = None
        # prefix -> our own Extended-Prefix opaque LSA (change detection, A5)
        self._my_ext_prefix: dict[str, OpaqueLsa] = {}
        self._seq = 0
        self._started = False
        self._stopped = False  # a replaced process (CLI reconfig) stops ticking
        self._spf_pending = False
        router.processes.append(self)

    @staticmethod
    def _parse_redistribute(redistribute: dict[str, dict] | None) -> dict[str, tuple[int, int]]:
        return {
            str(src): (int((cfg or {}).get("metric", 20)), int((cfg or {}).get("metric_type", 2)))
            for src, cfg in (redistribute or {}).items()
        }

    def set_redistribute(self, net: Network, redistribute: dict[str, dict] | None) -> None:
        """Runtime toggle — lets a scenario pull static/connected routes back
        out of OSPF (or change what's redistributed) without tearing down
        and rebuilding the process."""
        self.redistribute = self._parse_redistribute(redistribute)
        self._originate_external_lsas(net)

    def iface_area(self, iface_name: str) -> int:
        return self.areas.get(iface_name, BACKBONE)

    def hello_for(self, iface_name: str) -> float:
        return self.iface_hello.get(iface_name, self.hello_interval)

    def dead_for(self, iface_name: str) -> float:
        """An interface hello without an explicit dead interval gets 4x hello, as IOS does."""
        return self.iface_dead.get(iface_name, 4 * self.iface_hello[iface_name] if iface_name in self.iface_hello else self.dead_interval)

    def iface_priority(self, iface_name: str) -> int:
        return self.priorities.get(iface_name, 1)

    def _is_lan_iface(self, iface: Interface) -> bool:
        """Broadcast (LAN) segment vs point-to-point wire (RFC 2328 §9.5):
        no explicit network-type knob, so this is inferred from topology —
        the peer is a Switch (several routers can share the segment) or a
        direct router-router link (peer.device.kind == "router"). Same
        detection ``isis.py``'s ``_is_lan_iface`` uses; keep both in sync."""
        return iface.on_lan()

    def my_areas(self) -> list[int]:
        return sorted({self.iface_area(i.name) for i in self._enabled_ifaces()})

    @property
    def is_abr(self) -> bool:
        areas = self.my_areas()
        return len(areas) > 1 and BACKBONE in areas

    def _enabled_ifaces(self) -> list[Interface]:
        out = []
        for name, iface in self.router.interfaces.items():
            if self.iface_names is not None and name not in self.iface_names:
                continue
            if iface.ips:
                out.append(iface)
        return out

    def _area_db(self, area: int) -> dict[str, Lsa]:
        return self.lsdb.setdefault(area, {})

    # ----- lifecycle ---------------------------------------------------------
    def start(self, net: Network) -> None:
        if self._started:
            return
        if self._configured_router_id is None:
            self.router_id = default_router_id(self.router, active_only=True)
        self._started = True
        for iface in self._enabled_ifaces():
            if self._is_lan_iface(iface):
                self._iface_dr[iface.name] = _IfaceDr()
                self._arm_wait_timer(net, iface.name, self.iface_area(iface.name))
        for area in self.my_areas():
            self._originate_lsa(net, area, flood=False)
        self._originate_external_lsas(net, flood=False)
        self._tick(net)

    def replace(self, old: OspfProcess) -> None:
        """Take over from a reconfigured process: stop it and keep its LSA sequence going, or peers still holding
        its old LSAs ignore ours as older (RFC 2328 §13.4 solves this by flooding our LSA back; the sim carries the number)."""
        old.stop()
        self._seq = old._seq
        # What the old one announced is announced again or withdrawn: -1 differs from every real metric. Dropping it left
        # peers with routes nobody announces (LSAs do not age here).
        for mine in ("_my_summaries", "_my_externals", "_my_asbr_summaries"):
            setattr(self, mine, {k: replace(lsa, metric=-1) for k, lsa in getattr(old, mine).items() if lsa.metric < LS_INFINITY})

    def stop(self) -> None:
        self._stopped = True
        self.router.withdraw_routes("ospf")  # a stopped/replaced process must not leave its learned routes behind
        if self in self.router.processes:
            self.router.processes.remove(self)

    def _tick(self, net: Network) -> None:
        if self._stopped:
            return
        # ponytail: keep the loop alive across power-cycles (F36/F47) — gate
        # the work, not the reschedule, so a power-on self-heals within one
        # interval instead of needing an explicit restart.
        if self.router.powered_on:
            self._resume_ifaces(net)
            if self.default_info is not None:
                self._originate_external_lsas(net)  # follows a default route appearing/vanishing
            self._expire_neighbors(net)
            self._send_hellos(net)
        net.scheduler.schedule_after(
            min([self.hello_interval, *self.iface_hello.values()]),  # the fastest interface hello paces the loop
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e: self._tick(net),
                node_id=self.router.node_id,
            ),
        )

    def on_power_off(self, net: Network) -> None:
        """A power loss takes every interface's DR state down with it (no
        adjacency survives a dead router) instead of leaving a stale
        DR/BDR claim behind. ``_tick``'s self-heal brings it back via
        ``_resume_ifaces`` once the router powers back on."""
        for name in self._iface_dr:
            self._down_iface_dr(name)

    # ----- DR/BDR election (RFC 2328 §7.3, §9.4) -------------------------------
    def _down_iface_dr(self, iface_name: str) -> None:
        st = self._iface_dr.get(iface_name)
        if st is None:
            return
        st.wait_seq += 1  # abort any Wait Timer generation still in flight
        st.dr, st.bdr = "", ""
        st.state = "down"

    def _resume_ifaces(self, net: Network) -> None:
        for name, st in self._iface_dr.items():
            if st.state == "down":
                # Flips to "waiting" synchronously below, so the next tick
                # won't see "down" again and re-arm a second time.
                st.dr, st.bdr = "", ""
                st.state = "waiting"
                self._arm_wait_timer(net, name, self.iface_area(name))

    def _arm_wait_timer(self, net: Network, iface_name: str, area: int) -> None:
        st = self._iface_dr[iface_name]
        st.wait_seq += 1
        seq = st.wait_seq
        net.scheduler.schedule_after(
            self.dead_for(iface_name),
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e: self._wait_timer_fired(net, iface_name, area, seq),
                node_id=self.router.node_id,
            ),
        )

    def _wait_timer_fired(self, net: Network, iface_name: str, area: int, seq: int) -> None:
        st = self._iface_dr.get(iface_name)
        if st is None or seq != st.wait_seq:
            return  # superseded by a newer generation (reset, or BackupSeen)
        if st.state != "waiting":
            return
        if not self.router.powered_on:
            return  # on_power_off already tore this interface's DR state down
        self._run_election(net, iface_name, area)

    def _candidates(self, iface_name: str, area: int) -> dict[str, tuple[int, bool, bool]]:
        """router_id -> (priority, self-claims-DR, self-claims-BDR), for
        every router visible on this segment (self plus every neighbor
        that has reached at least 2-Way). The self-claim flags come from
        each router's own last Hello (RFC 2328 §7.3/§9.4 elect off of who
        *declares itself* DR/BDR, not off priority ranking alone) — that's
        what lets a router recognise an already-established DR even on
        its very first election with it, e.g. a late joiner."""
        st = self._iface_dr.get(iface_name)
        out = {
            self.router_id: (
                self.iface_priority(iface_name),
                bool(st and st.dr == self.router_id),
                bool(st and st.bdr == self.router_id),
            )
        }
        for nbr in self.neighbors.values():
            if nbr.iface_name == iface_name and nbr.area == area and nbr.state in ("2-way", "exstart", "exchange", "full"):
                out[nbr.router_id] = (
                    nbr.priority,
                    nbr.hello_dr == nbr.router_id,
                    nbr.hello_bdr == nbr.router_id,
                )
        return out

    def _run_election(self, net: Network, iface_name: str, area: int) -> None:
        st = self._iface_dr.setdefault(iface_name, _IfaceDr())
        st.wait_seq += 1  # commits this generation — a pending Wait Timer is now stale
        candidates = self._candidates(iface_name, area)
        eligible = {rid: v for rid, v in candidates.items() if v[0] > 0}  # priority 0 never wins

        def best(pool: list[str]) -> str:
            return max(pool, key=lambda rid: (eligible[rid][0], _rid_key(rid)))

        def bdr_pool(exclude: str) -> list[str]:
            claiming = [
                rid for rid, (_p, cdr, cbdr) in eligible.items()
                if cbdr and not cdr and rid != exclude
            ]
            return claiming or [rid for rid in eligible if rid != exclude]

        if not eligible:
            dr, bdr = "", ""
        else:
            pool = bdr_pool("")
            bdr = best(pool) if pool else ""
            dr_claims = [rid for rid, (_p, cdr, _c) in eligible.items() if cdr]
            dr = best(dr_claims) if dr_claims else bdr
            if dr and dr == bdr:
                # RFC 2328 §9.4: redo the BDR pick once more with the DR now
                # fixed and excluded — covers both a genuine self-claim tie
                # and the "nobody claims DR yet" fallback picking the same
                # router for both roles.
                pool = bdr_pool(dr)
                bdr = best(pool) if pool else ""

        st.dr, st.bdr = dr, bdr
        if dr == self.router_id:
            st.state = "dr"
        elif bdr == self.router_id:
            st.state = "backup"
        else:
            st.state = "drother"
        net.log_event(
            "ospf.dr_election", device=self.router.name, iface=iface_name,
            dr=dr, bdr=bdr, role=st.state,
        )
        self._update_adjacencies(net, iface_name, area)

    def _set_full(self, net: Network, nbr: _Neighbor, area: int) -> None:
        mine = _iface_mtu(self.router.interfaces.get(nbr.iface_name))
        if nbr.mtu and mine and nbr.mtu != mine:
            # RFC 2328 §10.6: a DBD whose Interface MTU exceeds ours is rejected, so the smaller side sticks in ExStart
            # and the bigger one in Exchange; neither reaches Full (IOS "MTU mismatch", RC23 N-29)
            nbr.state = "exstart" if nbr.mtu > mine else "exchange"
            net.record_drop("ospf_mtu_mismatch")
            return
        nbr.state = "full"
        logger.debug(
            "%s: adjacency FULL with %s (area %s)",
            self.router_id, nbr.router_id, area,
        )
        self._originate_lsa(net, area)
        # Database sync: give the new neighbor this area's entire LSDB.
        self._send_lsu(net, nbr, list(self._area_db(area).values()))

    def _update_adjacencies(self, net: Network, iface_name: str, area: int) -> None:
        st = self._iface_dr.get(iface_name)
        if st is None:
            return
        for nbr in self.neighbors.values():
            if nbr.iface_name != iface_name or nbr.area != area or nbr.state == "init":
                continue
            should_be_full = self.router_id in (st.dr, st.bdr) or nbr.router_id in (st.dr, st.bdr)
            if should_be_full and nbr.state != "full":
                self._set_full(net, nbr, area)
            elif not should_be_full and nbr.state == "full":
                nbr.state = "2-way"
                self._originate_lsa(net, area)
        # Broadcast segment only: the DR's Network LSA membership may have
        # changed (a neighbor reached/left Full) even when its own role
        # didn't — recompute every time, it's a no-op when unchanged.
        self._originate_network_lsa(net, iface_name, area)

    # ----- hello protocol -------------------------------------------------------
    def _send_hellos(self, net: Network) -> None:
        for iface in self._enabled_ifaces():
            if not iface.is_up or not iface.ip or iface.name in self.passive:
                continue
            if self.iface_hello:  # a per-interface hello: this port's own pace (the loop ticks at the fastest one)
                last = self._last_hello.get(iface.name)
                if last is not None and net.now - last < self.hello_for(iface.name) - 1e-6:
                    continue
                self._last_hello[iface.name] = net.now
            area = self.iface_area(iface.name)
            seen = [
                n.router_id for n in self.neighbors.values() if n.area == area
            ]
            st = self._iface_dr.get(iface.name)
            iface.transmit(
                net,
                EthernetFrame(
                    src_mac=iface.mac,
                    dst_mac=OSPF_MCAST_MAC,
                    ethertype=ETH_IPV4,
                    payload=Ipv4Packet(
                        src=iface.ip.ip,
                        dst=OSPF_MCAST_IP,
                        proto=PROTO_OSPF,
                        ttl=1,
                        dscp=48,
                        payload=OspfHello(
                            router_id=self.router_id,
                            neighbors_seen=seen,
                            hello_interval=self.hello_for(iface.name),
                            dead_interval=self.dead_for(iface.name),
                            area=area,
                            priority=self.iface_priority(iface.name),
                            dr=st.dr if st else "",
                            bdr=st.bdr if st else "",
                            network_mask=iface.ip.network.prefixlen,
                            mtu=_iface_mtu(iface),
                            auth=self.auth.get(iface.name),
                            stub=area in self.stub,
                        ),
                    ),
                ),
            )

    def on_packet(self, net: Network, iface: Interface, pkt: Ipv4Packet) -> None:
        payload = pkt.payload
        if self.iface_names is not None and iface.name not in self.iface_names:
            return  # OSPF is not enabled on this interface (N08): no Hellos in, so no neighbor on it
        if iface.name in self.passive:
            return
        if isinstance(payload, OspfHello):
            self._on_hello(net, iface, pkt.src, payload)
        elif isinstance(payload, OspfLsu):
            self._on_lsu(net, iface, pkt.src, payload)

    def _on_hello(
        self, net: Network, iface: Interface, src: IPv4Address, hello: OspfHello
    ) -> None:
        if hello.router_id == self.router_id:
            return
        area = self.iface_area(iface.name)
        if hello.area != area:
            net.record_drop("ospf_area_mismatch")
            return
        # RFC 2328 §10.5: HelloInterval and RouterDeadInterval must match, and on
        # broadcast/NBMA (not point-to-point) the Network Mask too, else drop.
        if hello.auth != self.auth.get(iface.name):  # RFC 2328 §D.3: authentication type/key mismatch drops the packet
            net.record_drop("ospf_auth_mismatch")
            return
        if hello.stub != (area in self.stub):  # RFC 2328 §10.5: the ExternalRoutingCapability must match
            net.record_drop("ospf_stub_mismatch")
            return
        if (hello.hello_interval != self.hello_for(iface.name) or hello.dead_interval != self.dead_for(iface.name)
                or (iface.name in self._iface_dr and hello.network_mask is not None and iface.ip is not None
                    and hello.network_mask != iface.ip.network.prefixlen)):
            net.record_drop("ospf_hello_mismatch")
            return
        if iface.ips and not any(src in ip.network for ip in iface.ips):
            net.record_drop("ospf_subnet_mismatch")  # IOS "not on common subnet", FRR/Junos the same: no adjacency (N-03)
            return
        key = (hello.router_id, area)
        nbr = self.neighbors.get(key)
        if nbr is None:
            nbr = _Neighbor(
                router_id=hello.router_id, ip=src, iface_name=iface.name,
                area=area, state="init",
            )
            self.neighbors[key] = nbr
        nbr.ip = src
        nbr.iface_name = iface.name
        nbr.last_seen = net.now
        nbr.priority = hello.priority
        nbr.hello_dr = hello.dr
        nbr.hello_bdr = hello.bdr
        if nbr.state == "full" and None not in (nbr.mtu, hello.mtu) and hello.mtu != nbr.mtu:
            nbr.state = "2-way"  # the peer's port MTU changed (it bounced): re-run the exchange and its MTU check
            self._originate_lsa(net, area)
        nbr.mtu = hello.mtu

        if nbr.state != "init" and self.router_id not in hello.neighbors_seen:
            nbr.state = "init"  # RFC 2328 §10.3 1-WayReceived: the neighbor restarted and lost us; re-form and re-sync the LSDB
        if nbr.state == "init":
            if self.router_id in hello.neighbors_seen:
                nbr.state = "2-way"
            else:
                return  # not yet 2-Way: no election, no adjacency possible

        st = self._iface_dr.get(iface.name)
        if st is None:
            # Point-to-point (RFC 2328 §9.5): no DR/BDR election at all —
            # adjacency climbs straight to Full once 2-Way is reached.
            if nbr.state != "full":
                self._set_full(net, nbr, area)
            return
        if st.state == "waiting":
            if hello.dr or hello.bdr:
                # RFC 2328 §9.4 BackupSeen: a Hello already claiming a
                # DR/BDR lets us skip the rest of the Wait Timer.
                self._run_election(net, iface.name, area)
            return
        if not st.bdr:
            # NeighborChange: this router might fill a still-empty BDR
            # slot (e.g. rejoining after a drop). Non-preemptive for an
            # already-seated DR — see _run_election.
            self._run_election(net, iface.name, area)
        else:
            self._update_adjacencies(net, iface.name, area)

    def _expire_neighbors(self, net: Network) -> None:
        dead = [
            key
            for key, n in self.neighbors.items()
            if n.last_seen and (net.now - n.last_seen > self.dead_for(n.iface_name)
                                # carrier lost (shutdown here or on the peer, cable pulled): the adjacency goes down at the next
                                # tick instead of waiting out the dead interval (N-39)
                                or n.iface_name in self.passive
                                or not getattr(self.router.interfaces.get(n.iface_name), "is_up", True))
        ]
        if not dead:
            return
        touched: dict[str, int] = {}  # iface_name -> area, for interfaces with a dead neighbor
        for key in dead:
            rid, area = key
            nbr = self.neighbors.pop(key)
            touched[nbr.iface_name] = area
            st = self._iface_dr.get(nbr.iface_name)
            if st is not None and rid in (st.dr, st.bdr):
                # The DR or BDR itself died: re-elect now rather than
                # waiting — RFC 2328's NeighborChange event.
                self._run_election(net, nbr.iface_name, area)
        logger.debug("%s: neighbors dead: %s", self.router_id, dead)
        for _rid, area in dead:
            self._originate_lsa(net, area)
        for iface_name, area in touched.items():
            self._update_adjacencies(net, iface_name, area)
        self._schedule_spf(net)

    # ----- LSA origination / flooding -----------------------------------------------
    def _iface_cost(self, iface: Interface) -> int:
        if iface.name in self.costs:
            return self.costs[iface.name]
        att = iface.cable
        if att is None and iface.virtual and self.router.nos in ("junos", "vrp"):
            return 0  # Junos and VRP advertise a loopback as a stub with metric 0 (IOS, NX-OS, XR: 1)
        bw = att.bandwidth_bps if att else 1e9
        return max(1, int(REF_BANDWIDTH / max(bw, 1.0)))

    def _dr_ip(self, iface: Interface, area: int) -> IPv4Address | None:
        """The elected DR's interface address on this segment — the target
        of a ``transit`` Router LSA link and the Network LSA's key."""
        st = self._iface_dr.get(iface.name)
        if st is None or not st.dr:
            return None
        if st.dr == self.router_id:
            return iface.ip.ip if iface.ip else None
        nbr = next(
            (
                n for n in self.neighbors.values()
                if n.iface_name == iface.name and n.area == area and n.router_id == st.dr
            ),
            None,
        )
        return nbr.ip if nbr else None

    def _originate_lsa(self, net: Network, area: int, flood: bool = True) -> None:
        self._seq += 1
        links: list[tuple[str, str, int]] = []
        for iface in self._enabled_ifaces():
            if self.iface_area(iface.name) != area:
                continue
            cost = self._iface_cost(iface)
            for ip in iface.ips:
                links.append(("stub", str(ip.network), cost))
            if self._is_lan_iface(iface):
                # Broadcast segment: one link to the pseudonode instead of
                # one per Full neighbor (P-1c) — only once we're actually
                # Full with someone there (otherwise there's no pseudonode
                # to point at yet).
                has_full = any(
                    n.iface_name == iface.name and n.area == area and n.state == "full"
                    for n in self.neighbors.values()
                )
                dr_ip = self._dr_ip(iface, area)
                if has_full and dr_ip is not None:
                    links.append(("transit", str(dr_ip), cost))
            else:
                for nbr in self.neighbors.values():
                    if (
                        nbr.iface_name == iface.name
                        and nbr.area == area
                        and nbr.state == "full"
                    ):
                        links.append(("ptp", nbr.router_id, cost))
        lsa = RouterLsa(router_id=self.router_id, seq=self._seq, links=links)
        self._area_db(area)[lsa.key] = lsa
        if flood:
            self._flood(net, lsa, area, exclude_rid=None)
        self._schedule_spf(net)

    def _originate_network_lsa(self, net: Network, iface_name: str, area: int) -> None:
        """Only the DR originates a Network LSA for its segment (RFC 2328
        §12.4.2), and only once it has >=1 Full neighbor there. Handles
        origination, membership updates, and withdrawal (DR role lost, or
        membership drops back to solo) in one pass — each is just "recompute
        the attached-router list and flood it if it changed"."""
        st = self._iface_dr.get(iface_name)
        iface = self.router.interfaces.get(iface_name)
        if st is None or iface is None or iface.ip is None:
            return
        db = self._area_db(area)
        key = f"net|{iface.ip.ip}"
        attached: list[str] = []
        if st.state == "dr":
            attached = sorted(
                {self.router_id} | {
                    n.router_id for n in self.neighbors.values()
                    if n.iface_name == iface_name and n.area == area and n.state == "full"
                }
            )
            if len(attached) < 2:
                attached = []  # nobody else attached yet: nothing to advertise
        current = db.get(key)
        if isinstance(current, NetworkLsa) and current.attached_routers == attached:
            return  # unchanged, including "still nothing to advertise"
        if not attached and current is None:
            return  # never originated one for this segment — nothing to withdraw
        self._seq += 1
        lsa = NetworkLsa(
            dr_ip=str(iface.ip.ip), seq=self._seq,
            mask=str(iface.ip.network.netmask), attached_routers=attached,
        )
        db[lsa.key] = lsa
        self._flood(net, lsa, area, exclude_rid=None)
        self._schedule_spf(net)

    def _install_everywhere(self, net: Network, lsa: Lsa, flood: bool = True) -> None:
        """Inject an AS-scoped LSA (Type-5, or a relayed/originated Type-4)
        into every area this router touches. Unlike Type-3, these aren't
        re-originated per area — the same LSA instance just has to reach
        every area's LSDB so ABRs relay it on unchanged (RFC 2328 §12.4.3-4)."""
        for area in self.my_areas():
            if area in self.stub:
                continue
            db = self._area_db(area)
            current = db.get(lsa.key)
            if current is not None and current.seq >= lsa.seq:
                continue
            db[lsa.key] = lsa.copy()
            if flood:
                self._flood(net, lsa, area, exclude_rid=None)

    def _originate_external_lsas(self, net: Network, flood: bool = True) -> None:
        """ASBR redistribution (RFC 2328 §12.4.3): match routing-table entries
        against ``self.redistribute`` (source -> (metric, metric_type)) and
        originate one Type-5 per redistributed prefix. Withdrawal (config
        change, or the redistributed route disappearing) uses the same
        LSInfinity trick as Type-3 summaries."""
        wanted: dict[str, tuple[int, int]] = {}
        for route in self.router.routes:
            cfg = self.redistribute.get(route.source)
            if cfg is not None and self.router.usable(route):
                wanted[str(route.prefix)] = cfg
        if self.default_info is not None:  # a Type-5 default, from a non-OSPF default route unless `always`
            always, metric, mtype = self.default_info
            if always or any(r.prefix.prefixlen == 0 and r.source not in ("ospf", "connected") and self.router.usable(r) for r in self.router.routes):
                wanted.setdefault("0.0.0.0/0", (metric, mtype))

        for prefix, (metric, mtype) in wanted.items():
            current = self._my_externals.get(prefix)
            if current is not None and (current.metric, current.metric_type) == (metric, mtype):
                continue
            self._seq += 1
            lsa = AsExternalLsa(self.router_id, self._seq, prefix, metric, mtype)
            self._my_externals[prefix] = lsa
            self._install_everywhere(net, lsa, flood=flood)

        for prefix, lsa in list(self._my_externals.items()):
            if prefix in wanted or lsa.metric >= LS_INFINITY:
                continue
            self._seq += 1
            dead = AsExternalLsa(self.router_id, self._seq, prefix, LS_INFINITY, lsa.metric_type)
            self._my_externals[prefix] = dead
            self._install_everywhere(net, dead, flood=flood)

        self._schedule_spf(net)

    def _originate_asbr_summaries(
        self,
        net: Network,
        asbr_cost_by_area: dict[int, dict[str, int]],
        asbr_native_by_area: dict[int, dict[str, int]],
    ) -> None:
        """Type-4 (RFC 2328 §12.4.3): mirrors Type-3 summarization exactly
        (``_originate_summaries``) — re-originated per target area, not
        blindly relayed like Type-5. A backbone ABR also re-advertises what
        it learned about an ASBR from one leaf area's Type-4 into its other
        leaf areas, so a multi-hop area chain converges the same way
        inter-area prefixes do. Without a Type-4 in an area, a Type-5
        arriving there has no path to compute to the ASBR that originated
        it, so the external route can't install (§16.3)."""
        if not self.is_abr and not self._my_asbr_summaries:
            return
        wanted: dict[tuple[int, str], int] = {}   # (into_area, asbr_id) -> metric
        backbone_asbrs: dict[str, int] = dict(asbr_cost_by_area.get(BACKBONE, {}))

        for area in self.my_areas() if self.is_abr else ():
            if area == BACKBONE:
                for leaf in self.my_areas():
                    if leaf == BACKBONE:
                        continue
                    for asbr, cost in asbr_cost_by_area.get(leaf, {}).items():
                        cur = wanted.get((BACKBONE, asbr))
                        if cur is None or cost < cur:
                            wanted[(BACKBONE, asbr)] = cost
            elif area not in self.stub:
                known = dict(backbone_asbrs)
                for leaf in self.my_areas():
                    if leaf not in (BACKBONE, area):
                        known |= {k: min(c, known.get(k, c)) for k, c in asbr_cost_by_area.get(leaf, {}).items()}
                for asbr, cost in known.items():
                    if asbr in asbr_native_by_area.get(area, {}):
                        continue  # already directly known there
                    wanted[(area, asbr)] = cost

        for (area, asbr), cost in sorted(wanted.items()):
            if asbr == self.router_id:
                continue
            current = self._my_asbr_summaries.get((area, asbr))
            if current is not None and current.metric == cost:
                continue
            self._seq += 1
            lsa = AsbrSummaryLsa(self.router_id, self._seq, asbr, cost)
            self._my_asbr_summaries[(area, asbr)] = lsa
            self._area_db(area)[lsa.key] = lsa
            self._flood(net, lsa, area, exclude_rid=None)

        for (area, asbr), lsa in list(self._my_asbr_summaries.items()):
            if (area, asbr) in wanted or lsa.metric >= LS_INFINITY:
                continue
            self._seq += 1
            dead = AsbrSummaryLsa(self.router_id, self._seq, asbr, LS_INFINITY)
            self._my_asbr_summaries[(area, asbr)] = dead
            self._area_db(area)[dead.key] = dead
            self._flood(net, dead, area, exclude_rid=None)

    # ----- Segment Routing opaque LSAs (RFC 8665, A5) -------------------------
    def originate_routing_info_lsa(self, net: Network, srgb_base: int, srgb_range: int) -> None:
        """RI opaque LSA (RFC 7770 sec 2.1.5, Type-10/opaque-type-4): advertises
        this router's SR-Algorithm + SRGB (RFC 8665 sec 3.1/5.1-5.2) into every
        area it touches. Called by a sibling SrProcess (not spontaneously --
        OSPF itself has no notion of SR); a no-op once the SRGB stops changing,
        same pattern as every other self-originated LSA here."""
        tlvs = {"sr_algorithm": [0], "srgb_base": srgb_base, "srgb_range": srgb_range}
        if self._my_ri is not None and self._my_ri.tlvs == tlvs:
            return
        self._seq += 1
        lsa = OpaqueLsa(self.router_id, opaque_type=4, opaque_id=0, seq=self._seq, tlvs=tlvs)
        self._my_ri = lsa
        for area in self.my_areas():
            self._area_db(area)[lsa.key] = lsa.copy()
            self._flood(net, lsa, area, exclude_rid=None)

    def originate_extended_prefix_lsa(
        self, net: Network, prefix: str, sid_index: int, *, node: bool = True, no_php: bool = False
    ) -> None:
        """Extended Prefix opaque LSA (RFC 7684, Type-10/opaque-type-7): carries
        a Prefix-SID sub-TLV (RFC 8665 sec 4.1) -- index, N-flag (node-SID) and
        NP-flag (no-PHP, sec 4.2) -- for one of this router's own prefixes
        (typically its loopback).

        ponytail: ``opaque_id`` is fixed at 0, so only one Extended-Prefix-LSA
        per router is representable today (this engine's SR only ever
        advertises the loopback's node-SID). A second SR-enabled prefix on the
        same router would collide on this LSA's key -- upgrade: hash the
        prefix into ``opaque_id`` if that's ever needed."""
        tlvs = {"prefix": prefix, "sid_index": sid_index, "flags": {"N": node, "NP": no_php}}
        current = self._my_ext_prefix.get(prefix)
        if current is not None and current.tlvs == tlvs:
            return
        self._seq += 1
        lsa = OpaqueLsa(self.router_id, opaque_type=7, opaque_id=0, seq=self._seq, tlvs=tlvs)
        self._my_ext_prefix[prefix] = lsa
        for area in self.my_areas():
            self._area_db(area)[lsa.key] = lsa.copy()
            self._flood(net, lsa, area, exclude_rid=None)

    def opaque_rows(self) -> list[dict]:
        """``show ip ospf database opaque-area``: every opaque LSA in every
        area this router touches, our own included."""
        seen: dict[str, Lsa] = {}
        for area in self.my_areas():
            for lsa in self._area_db(area).values():
                if isinstance(lsa, OpaqueLsa):
                    seen[lsa.key] = lsa
        return [
            {
                "opaque_type": lsa.opaque_type,
                "opaque_id": lsa.opaque_id,
                "router_id": lsa.router_id,
                "seq": lsa.seq,
                "tlvs": dict(lsa.tlvs),
            }
            for lsa in sorted(seen.values(), key=lambda l: (l.opaque_type, l.opaque_id, l.router_id))
        ]

    def _flood(
        self, net: Network, lsa: Lsa, area: int, exclude_rid: str | None
    ) -> None:
        for nbr in self.neighbors.values():
            if nbr.area != area or nbr.state != "full" or nbr.router_id == exclude_rid:
                continue
            self._send_lsu(net, nbr, [lsa])

    def _send_lsu(self, net: Network, nbr: _Neighbor, lsas: list[Lsa]) -> None:
        if not lsas:
            return
        iface = self.router.interfaces.get(nbr.iface_name)
        if iface is None or not iface.ip:
            return
        self.router.send_ip(
            net,
            Ipv4Packet(
                src=iface.ip.ip,
                dst=nbr.ip,
                proto=PROTO_OSPF,
                ttl=1,
                dscp=48,
                payload=OspfLsu(lsas=[l.copy() for l in lsas]),
            ),
        )

    def _on_lsu(
        self, net: Network, iface: Interface, src: IPv4Address, lsu: OspfLsu
    ) -> None:
        area = self.iface_area(iface.name)
        db = self._area_db(area)
        sender_rid = next(
            (n.router_id for n in self.neighbors.values()
             if n.ip == src and n.area == area),
            None,
        )
        changed = False
        for lsa in lsu.lsas:
            if area in self.stub and isinstance(lsa, (AsExternalLsa, AsbrSummaryLsa)):
                continue
            current = db.get(lsa.key)
            if current is None or lsa.seq > current.seq:
                db[lsa.key] = lsa
                self._flood(net, lsa, area, exclude_rid=sender_rid)
                changed = True
                if isinstance(lsa, AsExternalLsa):
                    # Type-5 floods the whole AS unmodified, not just this
                    # area — an ABR relays the same instance on into its
                    # other areas. Type-4 differs (RFC 2328 §12.4.3): each
                    # ABR *re-originates its own*, scoped to its own areas,
                    # exactly like a Type-3 summary — see
                    # ``_originate_asbr_summaries``, not a blind relay here.
                    self._install_everywhere(net, lsa)
        if changed:
            self._schedule_spf(net)

    # ----- SPF ------------------------------------------------------------------------
    def _schedule_spf(self, net: Network) -> None:
        """Debounce SPF: one run per burst of LSDB changes."""
        if self._spf_pending:
            return
        self._spf_pending = True
        net.scheduler.schedule_after(
            0.05,
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e: self._run_spf(net),
                node_id=self.router.node_id,
            ),
        )

    def _spf_area(self, area: int) -> tuple[dict[str, int], dict[str, str]]:
        """Dijkstra over one area's LSAs: (dist, first_hop) by rid. A
        broadcast segment's pseudonode (RFC 2328 §16.1) is a vertex keyed
        "net|<dr_ip>" — cost 0 from pseudonode to each attached router,
        the interface's cost the other way — but never surfaces in the
        returned dicts as a hop: ``first_hop`` always names a real router,
        since that's the only kind of vertex with a ``_Neighbor`` (IP +
        egress iface) to route through."""
        db = self._area_db(area)
        adj: dict[str, list[tuple[str, int]]] = {}
        for lsa in db.values():
            if isinstance(lsa, RouterLsa):
                for kind, target, cost in lsa.links:
                    if kind == "ptp":
                        peer = db.get(f"rtr|{target}")
                        if not isinstance(peer, RouterLsa):
                            continue
                        if not any(
                            k == "ptp" and t == lsa.router_id for k, t, _ in peer.links
                        ):
                            continue  # not bidirectional -> not usable
                        adj.setdefault(lsa.router_id, []).append((target, cost))
                    elif kind == "transit":
                        net_lsa = db.get(f"net|{target}")
                        if not isinstance(net_lsa, NetworkLsa):
                            continue
                        if lsa.router_id not in net_lsa.attached_routers:
                            continue  # pseudonode doesn't list us back
                        adj.setdefault(lsa.router_id, []).append((net_lsa.key, cost))
            elif isinstance(lsa, NetworkLsa):
                for rid in lsa.attached_routers:
                    peer = db.get(f"rtr|{rid}")
                    if not isinstance(peer, RouterLsa):
                        continue
                    if not any(
                        k == "transit" and t == lsa.dr_ip for k, t, _ in peer.links
                    ):
                        continue  # router doesn't point back at this pseudonode
                    adj.setdefault(lsa.key, []).append((rid, 0))

        import heapq

        def is_pseudonode(v: str) -> bool:
            return v.startswith("net|")

        dist: dict[str, int] = {self.router_id: 0}
        first_hop: dict[str, str] = {}
        heap: list[tuple[int, str, str | None]] = [(0, self.router_id, None)]
        visited: set[str] = set()
        while heap:
            d, rid, fh = heapq.heappop(heap)
            if rid in visited:
                continue
            visited.add(rid)
            if fh is not None:
                first_hop[rid] = fh
            for nxt, cost in adj.get(rid, ()):
                nd = d + cost
                if nxt not in dist or nd < dist[nxt]:
                    dist[nxt] = nd
                    # Only lock in a first hop once we land on a real router —
                    # a pseudonode is a transparent waypoint, not a hop itself.
                    new_fh = fh if fh is not None else (None if is_pseudonode(nxt) else nxt)
                    heapq.heappush(heap, (nd, nxt, new_fh))
        return dist, first_hop

    def _run_spf(self, net: Network) -> None:
        self._spf_pending = False
        if self._stopped:
            return  # an SPF queued before stop() must not re-install routes from the dead LSDB
        local_prefixes = {ip.network for ip in self.router.all_ips()}
        # prefix -> (next_hop, iface, metric, rank, tiebreak)
        # rank: 0=intra-area, 1=inter-area (Type-3), 2=E1, 3=E2 (RFC 2328 §16.4.1)
        desired: dict[IPv4Network, tuple[IPv4Address, str, int, int, int]] = {}
        # area -> {prefix: metric} of *intra-area* reachable prefixes (for ABR
        # summarization) — includes our own connected prefixes in that area.
        intra_by_area: dict[int, dict[str, int]] = {}
        # area -> {asbr_id: cost} best cost to each ASBR *when standing in
        # that area* — native RouterLsa reachability, or via a Type-4 seen
        # there. Feeds Type-4 (re-)origination into this router's other
        # areas, exactly like intra_by_area feeds Type-3.
        asbr_cost_by_area: dict[int, dict[str, int]] = {}
        # area -> {asbr_id: cost}, native reachability only (no Type-4
        # involved) — the "already known there, skip" check for Type-4
        # origination, same role intra_by_area plays for Type-3.
        asbr_native_by_area: dict[int, dict[str, int]] = {}

        for area in self.my_areas():
            dist, first_hop = self._spf_area(area)
            db = self._area_db(area)
            intra: dict[str, int] = {}
            area_asbr_cost: dict[str, int] = {}
            area_asbr_native: dict[str, int] = {}
            for iface in self._enabled_ifaces():
                if self.iface_area(iface.name) == area:
                    for ip in iface.ips:
                        intra[str(ip.network)] = self._iface_cost(iface)

            def nbr_for(rid: str, first_hop=first_hop, area=area):
                fh = first_hop.get(rid)
                return self.neighbors.get((fh, area)) if fh else None

            def offer(prefix: IPv4Network, nh, iface_name, total: int, rank: int, tiebreak: int = 0):
                """Install preference (RFC 2328 §16.4.1): lower rank always
                wins outright, then lower total; ``tiebreak`` (E2's forwarding
                cost to the ASBR) only breaks an exact (rank, total) tie and
                is never folded into the installed metric."""
                cur = desired.get(prefix)
                key = (rank, total, tiebreak)
                if cur is None or key < (cur[3], cur[2], cur[4]):
                    desired[prefix] = (nh, iface_name, total, rank, tiebreak)

            for lsa in db.values():
                if isinstance(lsa, RouterLsa):
                    rid = lsa.router_id
                    if rid == self.router_id or rid not in dist:
                        continue
                    nbr = nbr_for(rid)
                    if nbr is None:
                        continue
                    for kind, target, cost in lsa.links:
                        if kind != "stub":
                            continue
                        prefix = IPv4Network(target)
                        total = dist[rid] + cost
                        intra_cur = intra.get(target)
                        if intra_cur is None or total < intra_cur:
                            intra[target] = total
                        if prefix in local_prefixes:
                            continue
                        offer(prefix, nbr.ip, nbr.iface_name, total, 0)
                elif isinstance(lsa, SummaryLsa):
                    # Consume summaries only from the backbone unless we are
                    # an internal (single-area) router — the RFC loop rule.
                    if self.is_abr and area != BACKBONE:
                        continue
                    if lsa.router_id == self.router_id:
                        continue
                    if lsa.metric >= LS_INFINITY:
                        continue  # withdrawn summary
                    abr_dist = dist.get(lsa.router_id)
                    nbr = nbr_for(lsa.router_id)
                    if abr_dist is None or nbr is None:
                        continue
                    prefix = IPv4Network(lsa.prefix)
                    if prefix in local_prefixes:
                        continue
                    offer(prefix, nbr.ip, nbr.iface_name, abr_dist + lsa.metric, 1)
                elif isinstance(lsa, AsExternalLsa):
                    # Type-5/Type-4 are AS-wide (not backbone-gated like
                    # Type-3) — consumed in every area we have them in.
                    asbr = lsa.router_id
                    if asbr == self.router_id or lsa.metric >= LS_INFINITY:
                        continue
                    native = dist.get(asbr)
                    via_rid, internal_cost = asbr, native
                    if internal_cost is None:
                        # Not natively reachable here — only a Type-4 from an
                        # ABR in this area can bridge us to the ASBR; without
                        # one this LSA is unusable in this area (§16.3).
                        best: tuple[int, str] | None = None
                        for t4 in db.values():
                            if (
                                not isinstance(t4, AsbrSummaryLsa)
                                or t4.asbr_id != asbr
                                or t4.metric >= LS_INFINITY
                            ):
                                continue
                            abr_dist = dist.get(t4.router_id)
                            if abr_dist is None:
                                continue
                            cand = abr_dist + t4.metric
                            if best is None or cand < best[0]:
                                best = (cand, t4.router_id)
                        if best is None:
                            continue
                        internal_cost, via_rid = best
                    else:
                        area_asbr_native[asbr] = min(area_asbr_native.get(asbr, internal_cost), internal_cost)
                    area_asbr_cost[asbr] = min(area_asbr_cost.get(asbr, internal_cost), internal_cost)
                    nbr = nbr_for(via_rid)
                    if nbr is None:
                        continue
                    prefix = IPv4Network(lsa.prefix)
                    if prefix in local_prefixes:
                        continue
                    if lsa.metric_type == 1:
                        offer(prefix, nbr.ip, nbr.iface_name, lsa.metric + internal_cost, 2)
                    else:
                        offer(prefix, nbr.ip, nbr.iface_name, lsa.metric, 3, tiebreak=internal_cost)
            intra_by_area[area] = intra
            asbr_cost_by_area[area] = area_asbr_cost
            asbr_native_by_area[area] = area_asbr_native

        self.router.withdraw_routes("ospf")
        for prefix, (nh, iface_name, metric, rank, _tiebreak) in desired.items():
            self.router.install_route(
                Route(
                    prefix=prefix,
                    next_hop=nh,
                    iface_name=iface_name,
                    source="ospf",
                    metric=metric,
                    external=rank >= 2,
                )
            )

        if self.is_abr or self._my_summaries:
            self._originate_summaries(net, desired, intra_by_area)
        self._originate_asbr_summaries(net, asbr_cost_by_area, asbr_native_by_area)

    # ----- ABR summarization (type-3) ---------------------------------------------
    def _ranged(self, area: int, prefixes: dict[str, int]) -> dict[str, int]:
        """``area A range P``: the parts of P are announced as P alone, at the largest of their costs (RFC 2328 §12.4.3)."""
        out: dict[str, int] = {}
        for prefix, metric in prefixes.items():
            own = next((r for r in self.ranges.get(area, ()) if IPv4Network(prefix).subnet_of(r)), None)
            key = str(own) if own is not None else prefix
            out[key] = max(metric, out.get(key, 0))
        return out

    def set_areas(self, net: Network, stub: dict[int, tuple[bool, int | None]], ranges: dict[int, list[IPv4Network]]) -> None:
        """Stub areas and area ranges of the live process. An area that turns stub (or back) starts its adjacencies again."""
        stub = {a: v for a, v in stub.items() if a != BACKBONE}  # the backbone carries externals by definition
        if (stub, ranges) == (self.stub, self.ranges):
            return
        turned = self.stub.keys() ^ stub.keys()
        self.stub, self.ranges = stub, ranges
        for area in turned:
            for key in [k for k in self.neighbors if k[1] == area]:
                del self.neighbors[key]
            db = self._area_db(area)
            for key in [k for k, lsa in db.items() if isinstance(lsa, (AsExternalLsa, AsbrSummaryLsa))]:
                del db[key]
            for key in [k for k in self._my_asbr_summaries if k[0] == area]:
                del self._my_asbr_summaries[key]
        if self._started and not self._stopped:
            for lsa in {k: v for db in self.lsdb.values() for k, v in db.items() if isinstance(v, AsExternalLsa)}.values():
                self._install_everywhere(net, lsa)  # an area that is no stub any more gets them back
            for area in self.my_areas():
                self._originate_lsa(net, area)
            self._schedule_spf(net)

    def _originate_summaries(
        self,
        net: Network,
        desired: dict[IPv4Network, tuple[IPv4Address, str, int, int, int]],
        intra_by_area: dict[int, dict[str, int]],
    ) -> None:
        wanted: dict[tuple[int, str], int] = {}   # (into_area, prefix) -> metric

        backbone_prefixes: dict[str, int] = dict(intra_by_area.get(BACKBONE, {}))
        # Inter-area (Type-3) prefixes learned via backbone summaries are
        # re-advertised into leaf areas so multi-hop area chains (1—0—2)
        # converge. External (E1/E2, rank 2/3) routes are excluded — those
        # are re-flooded verbatim as Type-5/Type-4, never repackaged as Type-3.
        for prefix, (_nh, _if, metric, rank, _tb) in desired.items():
            if rank == 1:
                backbone_prefixes.setdefault(str(prefix), metric)

        for area in self.my_areas() if self.is_abr else ():
            if area == BACKBONE:
                # Leaf intra prefixes go into the backbone.
                for leaf in self.my_areas():
                    if leaf == BACKBONE:
                        continue
                    for prefix, metric in self._ranged(leaf, intra_by_area.get(leaf, {})).items():
                        cur = wanted.get((BACKBONE, prefix))
                        if cur is None or metric < cur:
                            wanted[(BACKBONE, prefix)] = metric
            else:
                no_summary, cost = self.stub.get(area, (False, None))
                if cost is not None:  # what the stub area is not told about is behind its ABR
                    wanted[(area, "0.0.0.0/0")] = cost
                if no_summary:
                    continue
                known = dict(backbone_prefixes)
                for leaf in self.my_areas():  # another leaf area of this same router: its networks come from here, not over the backbone
                    if leaf not in (BACKBONE, area):
                        for prefix, metric in self._ranged(leaf, intra_by_area.get(leaf, {})).items():
                            known[prefix] = min(metric, known.get(prefix, metric))
                for prefix, metric in known.items():
                    if prefix in intra_by_area.get(area, {}):
                        continue  # already intra there
                    wanted[(area, prefix)] = metric
                if self.default_originate:
                    wanted[(area, "0.0.0.0/0")] = 1

        for (area, prefix), metric in sorted(wanted.items()):
            current = self._my_summaries.get((area, prefix))
            if current is not None and current.metric == metric:
                continue
            self._seq += 1
            lsa = SummaryLsa(
                router_id=self.router_id, seq=self._seq, prefix=prefix, metric=metric
            )
            self._my_summaries[(area, prefix)] = lsa
            self._area_db(area)[lsa.key] = lsa
            self._flood(net, lsa, area, exclude_rid=None)

        # Withdraw summaries for prefixes that vanished: deleting locally is
        # not enough — other routers would keep the stale route forever. Flood
        # a newer instance at LSInfinity so receivers drop it (RFC 2328 trick);
        # the infinity instance stays in the DB for sync with late joiners.
        for (area, prefix), lsa in list(self._my_summaries.items()):
            if (area, prefix) in wanted or lsa.metric >= LS_INFINITY:
                continue
            self._seq += 1
            dead = SummaryLsa(
                router_id=self.router_id, seq=self._seq,
                prefix=prefix, metric=LS_INFINITY,
            )
            self._my_summaries[(area, prefix)] = dead
            self._area_db(area)[dead.key] = dead
            self._flood(net, dead, area, exclude_rid=None)

    # ----- introspection ------------------------------------------------------------------
    def neighbor_rows(self) -> list[dict]:
        return [
            {
                "router_id": n.router_id,
                "ip": str(n.ip),
                "iface": n.iface_name,
                "area": n.area,
                "state": n.state,
                "priority": n.priority,
                "role": self._role(n),
                "last_seen": n.last_seen,
            }
            for n in self.neighbors.values()
        ]

    def _role(self, n: _Neighbor) -> str:
        """DR, BDR or DROTHER on a LAN segment, ``-`` on a point-to-point link (no election)."""
        st = self._iface_dr.get(n.iface_name)
        if st is None or not st.dr:
            return "-"
        return "DR" if n.router_id == st.dr else "BDR" if n.router_id == st.bdr else "DROTHER"

    def dr_rows(self) -> list[dict]:
        return [
            {"iface": name, "state": st.state, "dr": st.dr, "bdr": st.bdr}
            for name, st in self._iface_dr.items()
        ]
