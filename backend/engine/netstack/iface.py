"""Interfaces and link attachments — the physical layer of the netstack.

Realism model per egress interface:

- **Serialization**: a frame occupies the transmitter for ``size*8/bandwidth``
  seconds; frames queue behind it (FIFO within a class).
- **Queueing/QoS**: two egress queues — priority (DSCP >= 40, e.g. EF/CS6
  control traffic) and best-effort. Priority is always drained first. Each
  queue has a bounded depth; overflow is a **tail drop**.
- **Shaping** (optional, per interface): a single-rate token bucket gates
  *when* the strict-priority winner may leave, after it's chosen but before
  serialization. A frame short on tokens isn't dropped — it stays at the head
  of its queue and a scheduler event retries once enough tokens accrue.
- **Propagation**: fixed one-way delay plus optional uniform jitter drawn from
  the simulation's seeded RNG (deterministic).
- **Loss**: independent per-frame drop probability, same RNG.
- **MTU**: frames whose L3 payload exceeds the link MTU are dropped
  (routers send ICMP frag-needed upstream — handled at the device layer).

All transmission state lives here so devices only decide *what* to send and
*where*; the physics is uniform for every device type.
"""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field, replace
from ipaddress import IPv4Address, IPv4Interface, IPv6Address, IPv6Interface
from typing import TYPE_CHECKING


def _zeros() -> list:
    return [0] * N_CLASSES

from engine.events import EventType, SimEvent
from engine.netstack.addr import MacAddr, link_local_for, solicited_node
from engine.netstack.frames import EthernetFrame, Ipv4Packet, Ipv6Packet
from engine.netstack.qos import (
    DRAIN_ORDER,
    N_CLASSES,
    QosClass,
    QosConfig,
    class_name,
    classify,
)

# shortcut: logical ports are told apart from physical ones by name; upgrade when interfaces carry a kind.
_LOGICAL = re.compile(r"(?i)(?:lo|loopback|vlan|vlanif|bvi|irb|system|tunnel|tun|gre|bridge|br|dummy|null|po"
                      r"|port-channel|bond|ae|nve|vxlan)[\d/.:]*")
_LOOPBACK = re.compile(r"(?i)(?:lo|loopback|system|dummy)[\d/.:]*")

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.device import Device
    from engine.netstack.network import Network

PRIORITY_DSCP_THRESHOLD = 40  # CS5 and above ride the priority queue (legacy constant kept for external callers)


@dataclass(slots=True)
class FrameContext:
    """Event payload for PACKET_TX/RX: the frame plus where it happened.
    Consumed by the ledger (record enrichment) and the packet animation."""

    frame: EthernetFrame
    link_id: str
    iface: str      # qualified "device:port" at the recording end
    qos_class: str | None = None  # "EF"/"AF"/"BE" when QoS enabled; absent otherwise

    def ledger_fields(self) -> dict:
        d = {
            "link": self.link_id,
            "iface": self.iface,
            "frame_id": self.frame.id,
            "size": self.frame.size_bytes,
            "info": self.frame.summary(),
        }
        if self.qos_class is not None:
            d["qos_class"] = self.qos_class
        return d


@dataclass(slots=True)
class IfaceCounters:
    rx_frames: int = 0
    tx_frames: int = 0
    rx_bytes: int = 0
    tx_bytes: int = 0
    drops_queue: int = 0
    drops_loss: int = 0
    drops_mtu: int = 0
    drops_down: int = 0
    drops_policed: int = 0
    # Per-class counters (len N_CLASSES: EF=0, AF=1, BE=2, NC=3, LE=4) — additive; zero when QoS disabled.
    tx_by_class: list = field(default_factory=_zeros)
    drops_queue_by_class: list = field(default_factory=_zeros)
    drops_policed_by_class: list = field(default_factory=_zeros)
    # Times the egress shaper held a frame back for lack of tokens (not a
    # drop — counts distinct wait decisions, see Interface._arm_shaper_retry).
    shaper_delays: int = 0

    def as_dict(self) -> dict:
        return {
            "rx_frames": self.rx_frames,
            "tx_frames": self.tx_frames,
            "rx_bytes": self.rx_bytes,
            "tx_bytes": self.tx_bytes,
            "drops": {
                "queue": self.drops_queue,
                "loss": self.drops_loss,
                "mtu": self.drops_mtu,
                "down": self.drops_down,
                "policed": self.drops_policed,
            },
            "tx_by_class": list(self.tx_by_class),
            "drops_queue_by_class": list(self.drops_queue_by_class),
            "drops_policed_by_class": list(self.drops_policed_by_class),
            "shaper_delays": self.shaper_delays,
        }


class Interface:
    """A device port. Owns addressing, VLAN config and the egress queue."""

    __slots__ = (
        "_bucket_ts",
        "_queues",
        "_shaper_release_time",
        "_shaper_seq",
        "_shaper_tokens",
        "_shaper_ts",
        "_tokens",
        "_transmitting",
        "access_vlan",
        "attachment",
        "counters",
        "device",
        "enabled",
        "ips",
        "ips6",
        # Link aggregation: member ports point at their logical port-channel.
        "lag_parent",
        "mac",
        "name",
        "native_vlan",
        "queue_depth",
        "slaac",
        "stp_role",
        # STP per-port state (used when the owning device is a Switch)
        "stp_state",
        "subs",
        "trunk_vlans",
        "virtual",
        "vlan_mode",
        "wants_cable",
    )

    def __init__(
        self,
        name: str,
        device: Device,
        mac: MacAddr,
        ips: list[IPv4Interface] | None = None,
        queue_depth: int = 64,
    ) -> None:
        self.name = name
        self.device = device
        self.mac = mac
        self.ips: list[IPv4Interface] = ips or []
        self.ips6: list[IPv6Interface] = []      # global/ULA; link-local derived
        self.slaac: bool = False                 # autoconfigure from RA prefixes
        self.vlan_mode: str = "access"          # access | trunk
        self.access_vlan: int = 1
        self.trunk_vlans: set[int] | None = None  # None = allow all
        self.native_vlan: int = 1               # trunk only: untagged <-> this VLAN
        self.enabled: bool = True
        self.virtual: bool = False              # console loopback/bridge: no link, up once it has an address
        self.wants_cable: bool = False          # a stored topology port (app layer): no cable = no carrier (R07)
        self.attachment: LinkAttachment | None = None
        self.counters = IfaceCounters()
        # Three deques indexed by QosClass (EF=0, AF=1, BE=2).
        # When QoS is disabled only EF and BE slots are used — mirrors the
        # former _queue_prio / _queue_be split for disabled-path parity.
        self._queues: tuple[deque[EthernetFrame], ...] = tuple(deque() for _ in range(N_CLASSES))
        self._transmitting = False
        # Token-bucket policing state per class (EF/AF/BE); tokens=None means
        # not yet primed (bucket starts full on first use of that class).
        self._tokens: list = [None] * N_CLASSES
        self._bucket_ts: list = [0.0] * N_CLASSES
        # Egress shaper state — one bucket for the whole interface (not
        # per-class, unlike the policer). None tokens = not yet primed.
        self._shaper_tokens: float | None = None
        self._shaper_ts: float = 0.0
        self._shaper_release_time: float | None = None  # sim-time of the pending retry, if any
        self._shaper_seq: int = 0                        # sequence guard for stale retries
        self.queue_depth = queue_depth
        self.stp_state: str = "forwarding"       # forwarding | learning | listening | blocking
        self.stp_role: str = "designated"        # root | designated | alternate | backup | blocked
        self.lag_parent: Interface | None = None
        self.subs: dict[int | None, SubInterface] | None = None  # 802.1Q sub-interfaces by VLAN (None: untagged)

    # ----- addressing ----------------------------------------------------
    @property
    def ip(self) -> IPv4Interface | None:
        return self.ips[0] if self.ips else None

    def has_ip(self, addr: IPv4Address) -> bool:
        # Hot path (every routed frame): compare the ints already held by the
        # IPv4Interface entries instead of building a fresh ``i.ip`` per entry.
        # Exact type check keeps the old ``i.ip == addr`` answer (False) for
        # non-addresses, IPv6 and IPv4Interface arguments.
        if type(addr) is not IPv4Address:
            return False
        a = int(addr)
        return any(int(i) == a for i in self.ips)

    # ----- IPv6 addressing -------------------------------------------------
    @property
    def link_local(self) -> IPv6Interface:
        """fe80:: address derived from the MAC (EUI-64) — always present on
        an IPv6-capable port, like a real stack."""
        return link_local_for(self.mac)

    def all_ips6(self) -> list[IPv6Interface]:
        return [self.link_local, *self.ips6]

    def has_ip6(self, addr: IPv6Address) -> bool:
        return any(i.ip == addr for i in self.all_ips6())

    def joined_group(self, addr: IPv6Address) -> bool:
        """Is ``addr`` a multicast group this port listens to? (all-nodes and
        the solicited-node group of every configured address)."""
        if not addr.is_multicast:
            return False
        if addr == IPv6Address("ff02::1"):
            return True
        return any(solicited_node(i.ip) == addr for i in self.all_ips6())

    @property
    def qualified_name(self) -> str:
        return f"{self.device.name}:{self.name}"

    # ----- link state -----------------------------------------------------
    @property
    def uncabled(self) -> bool:
        """A topology port whose cable was removed has no carrier: no connected route, nothing originated (R07).
        Engine-only labs keep uncabled ports as stub networks (``wants_cable`` is set by the app's lab builder)."""
        return self.wants_cable and self.attachment is None and not self.virtual and not _LOGICAL.fullmatch(self.name)

    @property
    def is_up(self) -> bool:
        if self.virtual and self.attachment is None:
            return self.enabled and bool(self.ips or self.ips6)
        att = self.attachment
        # an admin-down peer drops the carrier on this end too (N-08)
        return self.enabled and att is not None and att.up and att.peer(self).enabled

    @property
    def l3_up(self) -> bool:
        """Its connected routes are in the table: the interface is up, or it is a loopback nobody shut (no cable to wait for)."""
        return self.is_up or (self.enabled and self.attachment is None and _LOOPBACK.fullmatch(self.name) is not None)

    def peer(self) -> Interface | None:
        return self.attachment.peer(self) if self.attachment else None

    broadcast = False  # an SVI is a LAN leg by construction (l3switch.SviInterface)

    def on_lan(self) -> bool:
        """Broadcast segment (OSPF DR / IS-IS DIS) vs point-to-point wire, inferred from topology: an SVI, or a
        cable to a bridging switchport. A multilayer switch's routed port (``no switchport``) is a wire (N-35)."""
        if self.broadcast:
            return True
        peer = self.peer()
        if peer is None:
            return False
        dev = peer.device
        return dev.kind == "switch" and not (hasattr(dev, "is_routed") and dev.is_routed(peer))

    # ----- VLAN helpers ----------------------------------------------------
    def vlan_allows(self, vlan: int) -> bool:
        if self.vlan_mode == "access":
            return vlan == self.access_vlan
        return self.trunk_vlans is None or vlan in self.trunk_vlans

    # ----- egress path ------------------------------------------------------
    def transmit(self, net: Network, frame: EthernetFrame) -> None:
        """Enqueue a frame for transmission out of this interface."""
        if frame.id == 0:
            frame.id = net.next_frame_id()
        att = self.attachment
        if att is None or not self.is_up:
            if att is None and self.virtual:
                return  # a hello out a loopback/bridge goes nowhere; not a link-down drop
            self.counters.drops_down += 1
            net.record_drop("link_down")
            return

        # MTU check on the L3 payload (L2 headers don't count against MTU).
        if isinstance(frame.payload, (Ipv4Packet, Ipv6Packet)) and frame.payload.wire_size > att.mtu:
            if isinstance(frame.payload, Ipv4Packet) and not frame.payload.dont_fragment:
                self._fragment_and_transmit(net, frame, att.mtu)
                return
            self.counters.drops_mtu += 1
            net.record_drop("mtu_exceeded")
            self.device.on_mtu_drop(net, self, frame)
            return

        qos_cfg = att.qos
        cls = classify(_frame_priority(frame), qos_cfg)
        queue = self._queues[cls]

        # Policing: token bucket per class, checked before queue admission.
        # Only active when QoS is enabled and a rate is configured for this
        # class (police_bps[cls] is not None) — unconfigured classes are
        # unmetered, same opt-in shape as depth_per_class.
        if qos_cfg.enabled:
            rate = qos_cfg.police_bps[int(cls)] if int(cls) < len(qos_cfg.police_bps) else None
            if rate is not None and not self._police(net, cls, rate, qos_cfg.police_burst_bytes, frame.size_bytes):
                self.counters.drops_policed += 1
                self.counters.drops_policed_by_class[int(cls)] += 1
                net.record_drop("qos_policed")
                net.capture.record(net.now, att.id, self.qualified_name, "drop", frame)
                return

        # Depth check: disabled path uses shared depth (legacy); enabled path
        # enforces per-class depth so EF/AF cannot be crowded out by BE.
        if qos_cfg.enabled:
            if len(queue) >= qos_cfg.depth_per_class:
                self.counters.drops_queue += 1
                self.counters.drops_queue_by_class[int(cls)] += 1
                net.record_drop("queue_overflow")
                net.capture.record(net.now, att.id, self.qualified_name, "drop", frame)
                return
        else:
            # Legacy shared-depth check — EF+BE only (AF slot always empty here).
            if len(self._queues[QosClass.EF]) + len(self._queues[QosClass.BE]) >= self.queue_depth:
                self.counters.drops_queue += 1
                net.record_drop("queue_overflow")
                net.capture.record(net.now, att.id, self.qualified_name, "drop", frame)
                return

        queue.append(frame)
        if qos_cfg.enabled:
            net.scheduler.schedule_after(
                0.0,
                SimEvent(
                    time=0.0,
                    type=EventType.PACKET_ENQUEUE,
                    payload=FrameContext(frame, att.id, self.qualified_name,
                                        qos_class=class_name(cls)),
                    node_id=self.device.node_id,
                ),
            )
        if not self._transmitting:
            self._start_next(net)

    def _police(self, net: Network, cls: QosClass, rate_bps: float, burst_bytes: int, size_bytes: int) -> bool:
        """Single-rate, two-colour token-bucket policer for one class.

        This is neither RFC 2697 srTCM (CIR/CBS + EBS) nor RFC 2698 trTCM
        (CIR/CBS + PIR/PBS) — just one bucket, one rate, one burst size; a
        frame either fits (green) or doesn't (red, dropped). See RFC 2475
        §2.3.3.3 for the shaper/dropper split this implements the drop side
        of — the delay side is :meth:`_shape`.

        Refill is computed lazily from elapsed *simulation* time (``net.now``)
        at each call — no wall clock, no periodic timer, so it stays
        deterministic and replay-safe without needing a sequence-guarded
        timer at all (this is not a heap-scheduled event; it's a pure
        function of the already-deterministic sim clock).

        Bucket starts full (burst_bytes) the first time this class is used.
        A frame that doesn't fit is dropped whole — no partial consumption —
        so classes stay independent and a big frame can't starve a later
        small one by leaving the bucket in a fractional state.
        """
        idx = int(cls)
        tokens = self._tokens[idx]
        if tokens is None:
            tokens = float(burst_bytes)
        else:
            elapsed = net.now - self._bucket_ts[idx]
            tokens = min(float(burst_bytes), tokens + elapsed * (rate_bps / 8.0))
        self._bucket_ts[idx] = net.now
        if tokens < size_bytes:
            self._tokens[idx] = tokens
            return False
        self._tokens[idx] = tokens - size_bytes
        return True

    # Retry-driven refill (see _shape) asks "how long until exactly enough
    # tokens", waits exactly that long, then checks again — a fixed point
    # that float rounding can miss by a fraction of a byte on every pass,
    # looping forever a hair short of the threshold. A sub-microbyte slack
    # absorbs that round-trip error without affecting any real timing.
    _TOKEN_EPSILON = 1e-6  # bytes

    def _shape(self, net: Network, size_bytes: int, rate_bps: float, burst_bytes: int) -> float:
        """Interface-wide egress token bucket (Bc bytes @ CIR ``rate_bps``).

        Unlike :meth:`_police` this never drops: it reports how many seconds
        must still elapse before ``size_bytes`` worth of tokens exist, so the
        caller can delay the frame instead. Same lazy-refill-from-``net.now``
        trick, so it stays a pure function of the sim clock (no periodic
        timer, replay-safe) and drifts exactly the way the policer doesn't.
        Returns ``0.0`` when the frame may go now (tokens already consumed).
        """
        # Packet-mode shaping must still make progress when Bc is smaller
        # than one frame. Let this frame grow the effective bucket capacity;
        # it first waits for the missing tokens, then drains normally.
        capacity = max(float(burst_bytes), float(size_bytes))
        tokens = self._shaper_tokens
        if tokens is None:
            tokens = float(burst_bytes)
        else:
            elapsed = net.now - self._shaper_ts
            tokens = min(capacity, tokens + elapsed * (rate_bps / 8.0))
        self._shaper_ts = net.now
        if tokens >= size_bytes - self._TOKEN_EPSILON:
            self._shaper_tokens = max(0.0, tokens - size_bytes)
            return 0.0
        self._shaper_tokens = tokens
        return (size_bytes - tokens) * 8.0 / rate_bps

    def _arm_shaper_retry(self, net: Network, wait: float) -> None:
        """Schedule a retry of :meth:`_start_next` once enough tokens exist.

        ``wait`` is recomputed from scratch on every call to ``_start_next``
        (new arrivals included, via ``transmit``'s ``not self._transmitting``
        check — shaper waits leave ``_transmitting`` False on purpose). If an
        earlier retry is already pending we keep it; a later one is a no-op —
        this is the same sequence-guard idiom as
        ``routing.py``'s ``_frag_timer_seq``: the stale timer fires later,
        finds its ``seq`` superseded, and does nothing.
        """
        release_time = net.now + wait
        if self._shaper_release_time is not None and release_time >= self._shaper_release_time:
            return
        self.counters.shaper_delays += 1
        self._shaper_seq += 1
        seq = self._shaper_seq
        self._shaper_release_time = release_time
        net.scheduler.schedule_after(
            wait,
            SimEvent(
                time=0.0,
                type=EventType.TIMER,
                handler=lambda _c, _e, s=seq: self._shaper_fire(net, s),
                node_id=self.device.node_id,
            ),
        )

    def _shaper_fire(self, net: Network, seq: int) -> None:
        if seq != self._shaper_seq:
            return  # superseded by an earlier-firing retry
        self._shaper_release_time = None
        self._start_next(net)

    def _fragment_and_transmit(self, net: Network, frame: EthernetFrame, mtu: int) -> None:
        """DF=0 and oversized: split into RFC 791 sec 3.2 fragments and
        transmit each (recursing through :meth:`transmit`, so a fragment
        that is still too big for a later, smaller-MTU hop is split again)."""
        pkt = frame.payload
        assert isinstance(pkt, Ipv4Packet)
        inner = getattr(pkt.payload, "wire_size", None)
        is_fragment = pkt.more_fragments or pkt.fragment_offset > 0
        total_len = pkt.frag_len if is_fragment else (
            inner if inner is not None else pkt.payload_len
        )
        max_data = ((mtu - 20) // 8) * 8
        if max_data <= 0:
            # ponytail: no lab topology configures an MTU this small; treat
            # it like DF=1 rather than emit zero-length fragments forever.
            self.counters.drops_mtu += 1
            net.record_drop("mtu_exceeded")
            self.device.on_mtu_drop(net, self, frame)
            return
        ident = pkt.identification or net.next_frame_id()
        offset = 0
        base_offset = pkt.fragment_offset
        while offset < total_len:
            chunk = min(max_data, total_len - offset)
            frag = replace(
                pkt,
                payload=pkt.payload if base_offset == 0 and offset == 0 else None,
                payload_len=0,
                identification=ident,
                more_fragments=pkt.more_fragments or (offset + chunk) < total_len,
                fragment_offset=base_offset + offset,
                frag_len=chunk,
            )
            self.transmit(
                net,
                EthernetFrame(
                    src_mac=frame.src_mac, dst_mac=frame.dst_mac,
                    ethertype=frame.ethertype, vlan=frame.vlan, payload=frag,
                ),
            )
            offset += chunk

    def _start_next(self, net: Network) -> None:
        # Strict-priority drain: NC, EF, AF, BE, LE (qos.DRAIN_ORDER).
        # Disabled path: AF queue is always empty so EF→BE order is preserved
        # bit-for-bit (same as former _queue_prio → _queue_be drain).
        # Peeked, not popped: a shaper delay (below) must leave the frame in
        # place so a higher-priority arrival can still preempt it before it
        # actually leaves — shaping only changes *when*, never the order.
        frame = None
        drained_cls: QosClass | None = None
        for c in DRAIN_ORDER:
            if self._queues[c]:
                frame = self._queues[c][0]
                drained_cls = c
                break
        if frame is None:
            self._transmitting = False
            self._shaper_release_time = None
            return

        att = self.attachment
        assert att is not None

        shaper_bps = att.qos.shaper_bps
        if shaper_bps:
            wait = self._shape(net, frame.size_bytes, shaper_bps, att.qos.shaper_burst_bytes)
            if wait > 0.0:
                self._arm_shaper_retry(net, wait)
                return
        self._shaper_release_time = None

        self._queues[int(drained_cls)].popleft()
        self._transmitting = True
        ser = att.serialization_delay(frame.size_bytes)
        self.counters.tx_frames += 1
        self.counters.tx_bytes += frame.size_bytes
        if att.qos.enabled and drained_cls is not None:
            self.counters.tx_by_class[int(drained_cls)] += 1
        net.capture.record(net.now, att.id, self.qualified_name, "tx", frame)

        # TX completes after serialization — then the next queued frame starts
        # and this frame begins propagating toward the peer. The frame + link
        # ride along as the event payload so the ledger (NG-SIM-01) can show
        # per-PDU records and the canvas can animate them (NG-CAP-04).
        qos_cls_name = class_name(drained_cls) if att.qos.enabled and drained_cls is not None else None
        net.scheduler.schedule_after(
            ser,
            SimEvent(
                time=0.0,
                type=EventType.PACKET_TX,
                handler=lambda _ctx, _ev, f=frame: self._tx_done(net, f),
                payload=FrameContext(frame, att.id, self.qualified_name,
                                     qos_class=qos_cls_name),
                node_id=self.device.node_id,
            ),
        )

    def _tx_done(self, net: Network, frame: EthernetFrame) -> None:
        att = self.attachment
        # Keep the pipe busy with whatever queued up meanwhile.
        self._transmitting = False
        if att is not None and any(self._queues):
            self._start_next(net)

        if att is None or not att.up:
            self.counters.drops_down += 1
            net.record_drop("link_down")
            return

        # Random loss (deterministic via seeded RNG).
        if att.loss > 0.0 and net.rng.random() < att.loss:
            self.counters.drops_loss += 1
            net.record_drop("link_loss")
            net.capture.record(net.now, att.id, self.qualified_name, "drop", frame)
            return

        delay = att.delay
        if att.jitter > 0.0:
            delay += net.rng.uniform(0.0, att.jitter)

        peer = att.peer(self)
        net.scheduler.schedule_after(
            delay,
            SimEvent(
                time=0.0,
                type=EventType.PACKET_RX,
                handler=lambda _ctx, _ev, f=frame, p=peer: p._deliver(net, f),
                payload=FrameContext(frame, att.id, peer.qualified_name),
                node_id=peer.device.node_id,
            ),
        )

    # ----- ingress path -------------------------------------------------------
    def _deliver(self, net: Network, frame: EthernetFrame) -> None:
        if not self.enabled:
            self.counters.drops_down += 1
            net.record_drop("iface_down")
            return
        self.counters.rx_frames += 1
        self.counters.rx_bytes += frame.size_bytes
        if self.attachment is not None:
            net.capture.record(
                net.now, self.attachment.id, self.qualified_name, "rx", frame
            )
        # LAG members hand ingress to their logical port-channel — except
        # LACPDUs, which are negotiated per physical member.
        if self.lag_parent is not None:
            payload = frame.payload
            if type(payload).__name__ == "LacpFrame":
                self.lag_parent.on_lacp(net, self, payload)  # type: ignore[attr-defined]
            else:
                self.lag_parent.hand_up(net, frame)
            return
        self.hand_up(net, frame)

    def hand_up(self, net: Network, frame: EthernetFrame) -> None:
        """Give a received frame to the device: a bridging port takes any VLAN; a routed port gives a tagged frame to the
        sub-interface of its VLAN and drops it when there is none."""
        port: Interface = self
        if not self.device.bridges(self) and (frame.vlan is not None or self.subs):
            sub = (self.subs or {}).get(frame.vlan)
            if sub is None and frame.vlan is not None:
                net.record_drop("vlan_unknown")
                return
            if sub is not None:
                if not sub.is_up:
                    sub.counters.drops_down += 1
                    return
                sub.counters.rx_frames += 1
                sub.counters.rx_bytes += frame.size_bytes
                port = sub
        self.device.on_frame(net, port, frame)

    @property
    def cable(self) -> LinkAttachment | None:
        """The link under this port, a sub-interface's included."""
        return self.attachment

    # ----- introspection ---------------------------------------------------
    def brief(self) -> dict:
        return {
            "name": self.name,
            "mac": str(self.mac),
            "ips": [str(i) for i in self.ips],
            "ips6": [str(i) for i in self.ips6],
            "link_local": str(self.link_local),
            "vlan_mode": self.vlan_mode,
            "access_vlan": self.access_vlan,
            "native_vlan": self.native_vlan,
            "up": self.is_up,
            "stp": {"state": self.stp_state, "role": self.stp_role},
            "counters": self.counters.as_dict(),
        }


def _frame_priority(frame: EthernetFrame) -> int:
    p = frame.payload
    if isinstance(p, (Ipv4Packet, Ipv6Packet)):
        return p.dscp
    return 48  # L2 control (ARP/BPDU) rides the priority queue


@dataclass(slots=True)
class LinkAttachment:
    """The medium between two interfaces (full duplex, symmetric)."""

    id: str
    a: Interface
    b: Interface
    bandwidth_bps: float = 1_000_000_000.0
    delay: float = 0.000_1        # one-way propagation, seconds
    jitter: float = 0.0           # max extra uniform delay, seconds
    loss: float = 0.0             # per-frame drop probability
    mtu: int = 1500
    up: bool = True
    kind: str = "copper"          # copper | fiber | wireless | virtual
    qos: QosConfig = field(default_factory=QosConfig)  # default: disabled, legacy behaviour
    base_mtu: int | None = None   # the cable's own MTU once a console `mtu` lowered ``mtu`` (cfgsim.sync_mtu)

    def __post_init__(self) -> None:
        self.a.attachment = self
        self.b.attachment = self

    def peer(self, iface: Interface) -> Interface:
        return self.b if iface is self.a else self.a

    def serialization_delay(self, size_bytes: int) -> float:
        if self.bandwidth_bps <= 0:
            return 0.0
        return (size_bytes * 8) / self.bandwidth_bps


class SubInterface(Interface):
    """802.1Q sub-interface of a routed port (``GigabitEthernet0/0.10``): its VLAN's frames on the parent's wire.
    ``vlan`` None = no encapsulation configured yet, so it stays down; ``native`` = its VLAN travels untagged."""

    __slots__ = ("native", "parent", "vlan")
    broadcast = True  # a VLAN is a LAN segment

    def __init__(self, name: str, parent: Interface) -> None:
        super().__init__(name=name, device=parent.device, mac=parent.mac)
        self.parent = parent
        self.vlan: int | None = None
        self.native = False

    def set_vlan(self, vlan: int | None, native: bool = False) -> None:
        self.release()
        self.vlan, self.native = vlan, native
        if vlan is not None:
            self.parent.subs = {**(self.parent.subs or {}), None if native else vlan: self}

    def release(self) -> None:
        self.parent.subs = {k: v for k, v in (self.parent.subs or {}).items() if v is not self} or None

    @property
    def is_up(self) -> bool:
        return self.enabled and self.vlan is not None and self.parent.is_up

    @property
    def cable(self) -> LinkAttachment | None:
        return self.parent.cable

    def transmit(self, net: Network, frame: EthernetFrame) -> None:
        if not self.is_up:
            self.counters.drops_down += 1
            net.record_drop("link_down")
            return
        frame.vlan = None if self.native else self.vlan
        self.counters.tx_frames += 1
        self.counters.tx_bytes += frame.size_bytes
        self.parent.transmit(net, frame)
