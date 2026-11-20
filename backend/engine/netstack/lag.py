"""Link aggregation — LACP / static LAG (NG-SIM-04, IEEE 802.1AX-2020 clause 6).

A :class:`LagInterface` is a *logical* port-channel (the Aggregator) owning
the IP/VLAN/STP configuration; its physical members (Aggregation Ports) keep
their link attachments and point back via ``Interface.lag_parent``. Egress
picks a member by deterministic flow hashing (CRC32 over MACs/IPs/ports —
per-flow ordering is preserved, like real hash-based LAGs; frame distribution
is implementation-defined, 802.1AX-2020 §6.2.4). Ingress on a member is handed
to the device as if it arrived on the logical port, so MAC learning, STP and
routing all see one interface — which is why a dual-link LAG between two
switches does **not** get STP-blocked.

LACP (802.1AX-2020 §6.4), per member port:
- LACPDU Actor/Partner information and the state octet (§6.4.2.3);
- timer constants (§6.4.4): fast/slow periodic 1 s/30 s, short/long timeout
  3 s/90 s, Aggregate_Wait_Time 2 s;
- Receive machine (§6.4.12): CURRENT / EXPIRED / DEFAULTED / PORT_DISABLED,
  ``current_while`` follows the Actor's own LACP_Timeout;
- Periodic Transmission machine (§6.4.13): NO_PERIODIC when both ends are
  passive, otherwise FAST/SLOW following the *Partner's* LACP_Timeout;
- Selection Logic (§6.4.14): a port joins only when its Partner System/Key
  match the Aggregator's LAG ID; with ``max_bundle`` the surplus ports go
  STANDBY in the controlling system's port priority/number order;
- Mux machine, coupled control (§6.4.15): DETACHED → WAITING (wait_while) →
  ATTACHED (Actor Sync) → COLLECTING_DISTRIBUTING (Partner Sync);
- Transmit machine (§6.4.16): NTT sends a LACPDU at once.
Only COLLECTING_DISTRIBUTING members carry traffic. Static mode trusts link
state alone (no LACPDUs).

Deviations (vendor defaults, documented, not RFC/IEEE): NetGeo defaults to
``rate="fast"`` so labs converge in seconds; Cisco IOS-XE / Arista EOS /
JunOS default to slow (``lacp rate normal`` / ``periodic slow``).

shortcut: one Aggregator per port-channel (a port with a different Partner is
left UNSELECTED instead of moving to a second Aggregator), timers are
evaluated on a 1 s tick plus every received LACPDU, no Churn Detection
(§6.4.17), no 3-per-second transmit rate limit, no Version 2 TLVs; upgrade
when a lab needs dynamic Aggregator moves or sub-second timer precision.
"""
from __future__ import annotations

import zlib
from typing import TYPE_CHECKING

from engine.events import EventType, SimEvent
from engine.netstack.frames import EthernetFrame, Ipv4Packet, Ipv6Packet, LacpFrame
from engine.netstack.iface import Interface

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.device import Device
    from engine.netstack.network import Network

LACP_MCAST_MAC = "01:80:c2:00:00:02"   # Slow_Protocols_Multicast_Address
ETH_SLOW = 0x8809

# 802.1AX-2020 §6.4.4 constants (seconds)
FAST_PERIODIC_TIME = 1.0
SLOW_PERIODIC_TIME = 30.0
SHORT_TIMEOUT_TIME = 3.0
LONG_TIMEOUT_TIME = 90.0
AGGREGATE_WAIT_TIME = 2.0
TICK = 1.0
# Back-compat names (fast rate)
LACP_INTERVAL = FAST_PERIODIC_TIME
LACP_TIMEOUT = SHORT_TIMEOUT_TIME

# 802.1AX-2020 §6.4.2.3 Actor_State / Partner_State bits
ST_ACTIVITY = 0x01       # 1 = Active LACP
ST_TIMEOUT = 0x02        # 1 = Short Timeout
ST_AGGREGATION = 0x04
ST_SYNC = 0x08
ST_COLLECTING = 0x10
ST_DISTRIBUTING = 0x20
ST_DEFAULTED = 0x40
ST_EXPIRED = 0x80
_MUX_BITS = ST_SYNC | ST_COLLECTING | ST_DISTRIBUTING
# Fields that identify the remote end (update_Selected, §6.4.9)
_ID_STATE = ST_AGGREGATION


def _flow_key(frame: EthernetFrame) -> bytes:
    parts = [frame.src_mac, frame.dst_mac]
    p = frame.payload
    if isinstance(p, (Ipv4Packet, Ipv6Packet)):
        parts += [str(p.src), str(p.dst)]
        l4 = p.payload
        sp = getattr(l4, "src_port", None)
        dp = getattr(l4, "dst_port", None)
        if sp is not None:
            parts += [str(sp), str(dp)]
    return "|".join(parts).encode()


class LacpPort:
    """Per-member LACP variables (802.1AX-2020 §6.4.7)."""

    __slots__ = ("actor_state", "current_while", "member", "mux", "next_tx", "ntt", "number",
                 "partner", "priority", "rx", "selected", "wait_while")

    def __init__(self, member: Interface, number: int, actor_state: int) -> None:
        self.member = member
        self.number = number
        self.priority = 32768
        self.actor_state = actor_state
        # Partner_Oper: (system_priority, system, key, port_priority, port, port_number, state)
        self.partner = (0, "", "", 0, "", 0, 0)      # Partner_Admin defaults: passive, long timeout
        self.rx = "PORT_DISABLED"
        self.mux = "DETACHED"
        self.selected = "UNSELECTED"
        self.current_while: float | None = None
        self.wait_while: float | None = None
        self.next_tx = 0.0
        self.ntt = False

    @property
    def partner_state(self) -> int:
        return self.partner[6]

    def partner_id(self) -> tuple:
        return self.partner[:3]                    # (sys prio, sys, key)


class LagInterface(Interface):
    """The logical port-channel (Aggregator)."""

    __slots__ = ("_started", "_stopped", "lacp", "max_bundle", "members", "mode", "rate", "system_priority")

    def __init__(
        self,
        name: str,
        device: Device,
        members: list[Interface],
        mode: str = "lacp",
        rate: str = "fast",
        max_bundle: int | None = None,
        system_priority: int = 32768,
    ) -> None:
        if not members:
            raise ValueError("a LAG needs at least one member")
        if mode == "active":
            mode = "lacp"
        if mode not in ("lacp", "passive", "static"):
            raise ValueError(f"unknown LAG mode {mode!r}")
        if rate not in ("fast", "slow"):
            raise ValueError(f"unknown LACP rate {rate!r}")
        # Real LAGs borrow one member's MAC for the logical port.
        super().__init__(name=name, device=device, mac=members[0].mac)
        self.members = members
        self.mode = mode            # "lacp" (active) | "passive" | "static"
        self.rate = rate
        self.max_bundle = max_bundle
        self.system_priority = system_priority
        base = ST_AGGREGATION | (ST_ACTIVITY if mode == "lacp" else 0) | (ST_TIMEOUT if rate == "fast" else 0)
        self.lacp = {m.name: LacpPort(m, i + 1, base) for i, m in enumerate(members)}
        self._started = False
        self._stopped = False
        for m in members:
            m.lag_parent = self

    # ----- membership -------------------------------------------------------
    def _member_alive(self, member: Interface, now: float) -> bool:
        if not member.is_up:
            return False
        if self.mode == "static":
            return True
        return self.lacp[member.name].mux == "COLLECTING_DISTRIBUTING"

    def active_members(self, now: float) -> list[Interface]:
        return [m for m in self.members if self._member_alive(m, now)]

    @property
    def is_up(self) -> bool:  # type: ignore[override]
        return self.enabled and any(m.is_up for m in self.members)

    # ----- egress: hash a member ---------------------------------------------
    def transmit(self, net: Network, frame: EthernetFrame) -> None:  # type: ignore[override]
        active = self.active_members(net.now)
        if not active:
            self.counters.drops_down += 1
            net.record_drop("lag_no_members")
            return
        member = active[zlib.crc32(_flow_key(frame)) % len(active)]
        member.transmit(net, frame)

    # ----- LACP: scheduling ---------------------------------------------------
    def start(self, net: Network) -> None:
        if self._started or self.mode == "static":
            return
        self._started = True
        self._tick(net)

    def dissolve(self) -> None:
        """Console ``no channel-group`` / ``no interface Port-channel``: release the members, stop LACP."""
        self._stopped = True
        for m in self.members:
            if m.lag_parent is self:
                m.lag_parent = None
        self.device.interfaces.pop(self.name, None)

    def _tick(self, net: Network) -> None:
        if self._stopped:
            return
        self._run(net)
        net.scheduler.schedule_after(
            TICK,
            SimEvent(time=0.0, type=EventType.TIMER, handler=lambda _c, _e: self._tick(net),
                     node_id=self.device.node_id),
        )

    def _due(self, deadline: float | None, now: float) -> bool:
        return deadline is not None and now >= deadline - 1e-9

    def _run(self, net: Network) -> None:
        """Evaluate every machine for every port, then transmit what is due."""
        now = net.now
        for p in self.lacp.values():
            self._receive_timers(p, now)
        self._selection()
        for p in self.lacp.values():
            self._mux(p, now)
        for p in self.lacp.values():
            self._transmit(net, p, now)

    # ----- Receive machine (§6.4.12) -------------------------------------------
    def _enter_expired(self, p: LacpPort, now: float) -> None:
        p.rx = "EXPIRED"
        st = (p.partner_state & ~ST_SYNC) | ST_TIMEOUT
        p.partner = (*p.partner[:6], st)
        p.current_while = now + SHORT_TIMEOUT_TIME
        p.actor_state |= ST_EXPIRED

    def _receive_timers(self, p: LacpPort, now: float) -> None:
        up = p.member.is_up and self.device.powered_on
        if not up:
            if p.rx != "PORT_DISABLED":
                p.rx = "PORT_DISABLED"
                p.partner = (*p.partner[:6], p.partner_state & ~ST_SYNC)
                p.current_while = None
            return
        if p.rx == "PORT_DISABLED" or p.rx == "CURRENT" and self._due(p.current_while, now):           # port_enabled && LACP_Enabled
            self._enter_expired(p, now)
        elif p.rx == "EXPIRED" and self._due(p.current_while, now):
            p.rx = "DEFAULTED"                 # update_Default_Selected + recordDefault
            if p.partner[:6] != (0, "", "", 0, "", 0):
                p.selected = "UNSELECTED"
            p.partner = (0, "", "", 0, "", 0, 0)
            p.current_while = None
            p.actor_state = (p.actor_state & ~ST_EXPIRED) | ST_DEFAULTED

    def on_lacp(self, net: Network, member: Interface, pdu: LacpFrame) -> None:
        p = self.lacp.get(member.name)
        if p is None or self.mode == "static" or not self.device.powered_on:
            return
        now = net.now
        if p.rx == "PORT_DISABLED":
            self._enter_expired(p, now)
        rcv = (pdu.system_priority, pdu.system, pdu.key, pdu.port_priority, pdu.port, pdu.port_number)
        # update_Selected: the remote identity changed -> reselect
        if rcv != p.partner[:6] or (pdu.state & _ID_STATE) != (p.partner_state & _ID_STATE):
            p.selected = "UNSELECTED"
        mine = (self.system_priority, self.device.node_id, self.name, p.priority, member.name, p.number)
        echoed = (pdu.partner_system_priority, pdu.partner_system, pdu.partner_key,
                  pdu.partner_port_priority, pdu.partner_port, pdu.partner_port_number)
        # update_NTT: the partner's view of us is stale
        cmp = ST_ACTIVITY | ST_TIMEOUT | ST_SYNC | ST_AGGREGATION
        if echoed != mine or (pdu.partner_state & cmp) != (p.actor_state & cmp):
            p.ntt = True
        # recordPDU: Partner Sync only when it has our current info and says in-sync
        state = pdu.state & ~ST_SYNC
        if (echoed == mine and (pdu.partner_state & ST_AGGREGATION) == (p.actor_state & ST_AGGREGATION)
                and pdu.state & ST_SYNC):
            state |= ST_SYNC
        p.partner = (*rcv, state)
        p.rx = "CURRENT"
        p.actor_state &= ~(ST_EXPIRED | ST_DEFAULTED)
        p.current_while = now + (SHORT_TIMEOUT_TIME if p.actor_state & ST_TIMEOUT else LONG_TIMEOUT_TIME)
        self._run(net)

    # ----- Selection Logic (§6.4.14) -------------------------------------------
    def _selection(self) -> None:
        ports = list(self.lacp.values())
        # A port flagged UNSELECTED by update_Selected detaches first, reselects next round.
        eligible = [p for p in ports if p.rx in ("CURRENT", "EXPIRED")
                    and p.partner_state & ST_AGGREGATION and p.partner[1]
                    and not (p.selected == "UNSELECTED" and p.mux != "DETACHED")]
        attached = [p for p in eligible if p.mux != "DETACHED" and p.selected != "UNSELECTED"]
        anchor = min(attached or eligible, key=lambda p: (p.priority, p.number), default=None)
        lag_id = anchor.partner_id() if anchor else None
        chosen = [p for p in eligible if p.partner_id() == lag_id]
        for p in ports:
            if p not in chosen:
                p.selected = "UNSELECTED"
        if not chosen:
            return
        # The system with the numerically lower (priority, id) controls which ports bundle.
        actor_ctl = (self.system_priority, self.device.node_id) <= (lag_id[0], lag_id[1])
        chosen.sort(key=(lambda p: (p.priority, p.number)) if actor_ctl
                    else (lambda p: (p.partner[3], p.partner[5])))
        limit = self.max_bundle if self.max_bundle is not None else len(chosen)
        for i, p in enumerate(chosen):
            p.selected = "SELECTED" if i < limit else "STANDBY"

    # ----- Mux machine, coupled control (§6.4.15) ----------------------------------
    def _set_mux(self, p: LacpPort, state: str, bits: int) -> None:
        p.mux = state
        p.actor_state = (p.actor_state & ~_MUX_BITS) | bits
        p.ntt = True

    def _mux(self, p: LacpPort, now: float) -> None:
        partner_sync = bool(p.partner_state & ST_SYNC)
        if p.mux == "DETACHED" and p.selected in ("SELECTED", "STANDBY"):
            p.mux, p.wait_while = "WAITING", now + AGGREGATE_WAIT_TIME
        if p.mux == "WAITING":
            if p.selected == "UNSELECTED":
                p.mux, p.wait_while = "DETACHED", None
            elif p.selected == "SELECTED" and self._due(p.wait_while, now):
                p.wait_while = None
                self._set_mux(p, "ATTACHED", ST_SYNC)
        if p.mux == "ATTACHED":
            if p.selected != "SELECTED":
                self._set_mux(p, "DETACHED", 0)
            elif partner_sync:
                self._set_mux(p, "COLLECTING_DISTRIBUTING", _MUX_BITS)
        elif p.mux == "COLLECTING_DISTRIBUTING" and (p.selected != "SELECTED" or not partner_sync):
            self._set_mux(p, "ATTACHED", ST_SYNC)
            if p.selected != "SELECTED":
                self._set_mux(p, "DETACHED", 0)

    # ----- Periodic (§6.4.13) + Transmit (§6.4.16) ------------------------------------
    def _transmit(self, net: Network, p: LacpPort, now: float) -> None:
        if p.rx == "PORT_DISABLED" or not (p.actor_state & ST_ACTIVITY or p.partner_state & ST_ACTIVITY):
            p.ntt = False                          # NO_PERIODIC: nothing is sent
            return
        if self._due(p.next_tx, now):
            p.ntt = True
        if not p.ntt:
            return
        period = FAST_PERIODIC_TIME if p.partner_state & ST_TIMEOUT else SLOW_PERIODIC_TIME
        p.next_tx = now + period
        p.ntt = False
        ps = p.partner
        p.member.transmit(
            net,
            EthernetFrame(
                src_mac=p.member.mac, dst_mac=LACP_MCAST_MAC, ethertype=ETH_SLOW,
                payload=LacpFrame(
                    system=self.device.node_id, key=self.name, port=p.member.name,
                    system_priority=self.system_priority, port_priority=p.priority,
                    port_number=p.number, state=p.actor_state,
                    partner_system_priority=ps[0], partner_system=ps[1], partner_key=ps[2],
                    partner_port_priority=ps[3], partner_port=ps[4], partner_port_number=ps[5],
                    partner_state=ps[6],
                ),
            ),
        )

    # ----- introspection ---------------------------------------------------------
    def brief(self) -> dict:  # type: ignore[override]
        out = super().brief()
        out["lag"] = {
            "mode": self.mode,
            "members": [m.name for m in self.members],
            "active": [m.name for m in self.members if m.lag_parent is self and m.is_up],
        }
        return out

    def status_row(self, now: float) -> dict:
        rows = []
        for m in self.members:
            row = {"name": m.name, "up": m.is_up, "bundled": self._member_alive(m, now)}
            if self.mode != "static":
                p = self.lacp[m.name]
                row.update(rx=p.rx, mux=p.mux, selected=p.selected, actor_state=p.actor_state,
                           partner_system=p.partner[1], partner_key=p.partner[2],
                           partner_state=p.partner_state)
            rows.append(row)
        return {"name": self.name, "mode": self.mode, "rate": self.rate, "members": rows}
