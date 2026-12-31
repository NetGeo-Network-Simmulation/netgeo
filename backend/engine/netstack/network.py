"""The Network — one runnable packet-level lab.

Owns the DES scheduler, the seeded RNG, packet capture, all devices and link
attachments, plus the application-level session tracking for ping and
traceroute. Deterministic: the same topology + seed always produces the same
event sequence (replay = rebuild + rerun).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv6Address, IPv6Interface, ip_address

from engine.events import EventType, SimEvent
from engine.kernel import get_kernel_factory
from engine.netstack.addr import mac_from_int
from engine.netstack.capture import CaptureManager
from engine.netstack.device import Device, Host
from engine.netstack.frames import (
    DnsMessage,
    IcmpMessage,
    Icmpv6Message,
    Ipv4Packet,
    Ipv6Packet,
)
from engine.netstack.iface import Interface, LinkAttachment
from engine.netstack.routing import Router
from engine.netstack.switching import Switch
from engine.scheduler import Scheduler


@dataclass(slots=True)
class PingReport:
    ident: int
    src: str
    dst: str
    sent: int = 0
    received: int = 0
    errors: list[str] = field(default_factory=list)
    rtts_ms: list[float] = field(default_factory=list)
    reply_ttls: list[int] = field(default_factory=list)
    _sent_at: dict[int, float] = field(default_factory=dict)
    done: bool = False

    @property
    def loss_pct(self) -> float:
        if self.sent == 0:
            return 0.0
        return round(100.0 * (self.sent - self.received) / self.sent, 1)

    def as_dict(self) -> dict:
        rtts = self.rtts_ms
        return {
            "src": self.src,
            "dst": self.dst,
            "sent": self.sent,
            "received": self.received,
            "loss_pct": self.loss_pct,
            "rtts_ms": [round(r, 3) for r in rtts],
            "reply_ttls": list(self.reply_ttls),
            "min_ms": round(min(rtts), 3) if rtts else None,
            "avg_ms": round(sum(rtts) / len(rtts), 3) if rtts else None,
            "max_ms": round(max(rtts), 3) if rtts else None,
            "errors": self.errors,
        }


@dataclass(slots=True)
class TracerouteReport:
    ident: int
    src: str
    dst: str
    max_hops: int = 16
    # hop number -> (address, rtt_ms) — filled as replies arrive
    hops: dict[int, tuple[str, float]] = field(default_factory=dict)
    _sent_at: dict[int, float] = field(default_factory=dict)
    reached: bool = False

    def as_dict(self) -> dict:
        rows = []
        last = max(self.hops) if self.hops else 0
        for ttl in range(1, last + 1):
            hop = self.hops.get(ttl)
            rows.append(
                {
                    "hop": ttl,
                    "address": hop[0] if hop else None,
                    "rtt_ms": round(hop[1], 3) if hop else None,
                }
            )
        return {"src": self.src, "dst": self.dst, "reached": self.reached, "hops": rows}


class Network:
    """A built lab: devices + links + the kernel to run them."""

    def __init__(self, seed: int = 0) -> None:
        self.seed = seed
        self.rng = random.Random(seed)
        self.kernel = get_kernel_factory()()
        self.kernel.initialize(lambda _seed: Scheduler(context=self), seed=seed)
        self.scheduler = self.kernel.scheduler  # alias kept for callers (K4/K5 migrate them)
        self.ledger = self.kernel.ledger  # the kernel's Ledger: same feed, one instance
        self.capture = CaptureManager()
        self.devices: dict[str, Device] = {}          # by name
        self.devices_by_id: dict[str, Device] = {}    # by node id
        self.attachments: dict[str, LinkAttachment] = {}
        self.drops: dict[str, int] = {}
        self._mac_counter = 0
        self._xid_counter = 0
        self._frame_counter = 0
        self._ping_ident = 0
        self.pings: dict[int, PingReport] = {}
        self.traceroutes: dict[int, TracerouteReport] = {}
        self.events_log: list[dict] = []               # notable control events
        self._started = False
        self.display_offset = 0.0                       # console clock added after a mid-run rebuild
        # Simulation mode (NG-SIM-01): False = user-stepped; convenience APIs
        # (ping/traceroute/CLI) enqueue their events but do not run the sim.
        self.auto_run = True

    # ----- time ------------------------------------------------------------
    @property
    def now(self) -> float:
        return self.scheduler.now

    # ----- construction -------------------------------------------------------
    def add_device(self, device: Device) -> Device:
        self.devices[device.name] = device
        self.devices_by_id[device.node_id] = device
        return device

    def new_mac(self):
        self._mac_counter += 1
        return mac_from_int(self._mac_counter)

    def add_iface(self, device: Device, name: str, ips: list[str] | None = None) -> Interface:
        """Attach a port. ``ips`` may mix IPv4 and IPv6 CIDR strings —
        they are routed to the right stack by address family."""
        from engine.netstack.addr import parse_ip_interface, parse_ip_interface6

        v4 = [i for i in (ips or []) if ":" not in i]
        v6 = [i for i in (ips or []) if ":" in i]
        iface = Interface(
            name=name,
            device=device,
            mac=self.new_mac(),
            ips=[parse_ip_interface(i) for i in v4],
        )
        iface.ips6 = [parse_ip_interface6(i) for i in v6]
        return device.add_interface(iface)

    def add_subif(self, device: Device, name: str, parent: str, vlan: int | None = None, native: bool = False) -> Interface | None:
        """The 802.1Q sub-interface ``name`` of ``parent``, made when it is not there yet (None: no such parent port)."""
        from engine.netstack.iface import SubInterface

        sub = device.interfaces.get(name)
        if not isinstance(sub, SubInterface):
            if sub is not None or parent not in device.interfaces:
                return None
            sub = device.add_interface(SubInterface(name, device.interfaces[parent]))
        if (sub.vlan, sub.native) != (vlan, native):
            sub.set_vlan(vlan, native)
        return sub

    def connect(
        self,
        link_id: str,
        a: Interface,
        b: Interface,
        bandwidth_bps: float = 1_000_000_000.0,
        delay: float = 0.000_1,
        jitter: float = 0.0,
        loss: float = 0.0,
        mtu: int = 1500,
        up: bool = True,
        kind: str = "copper",
    ) -> LinkAttachment:
        att = LinkAttachment(
            id=link_id,
            a=a,
            b=b,
            bandwidth_bps=bandwidth_bps,
            delay=delay,
            jitter=jitter,
            loss=loss,
            mtu=mtu,
            up=up,
            kind=kind,
        )
        self.attachments[link_id] = att
        return att

    def find_device(self, ref: str) -> Device | None:
        return self.devices.get(ref) or self.devices_by_id.get(ref)

    # ----- lifecycle -----------------------------------------------------------
    def start(self) -> None:
        """Sync derived state and kick off periodic protocol machinery."""
        if self._started:
            return
        self._started = True
        for device in self.devices.values():
            if isinstance(device, Router):
                device.sync_connected_routes()
        from engine.netstack.lag import LagInterface

        for device in self.devices.values():
            if isinstance(device, Switch):
                device.start(self)
            if isinstance(device, Router):
                for proc in device.processes:
                    proc.start(self)
            for iface in device.interfaces.values():
                if isinstance(iface, LagInterface):
                    iface.start(self)   # LACP negotiation
            device.on_start(self)   # RS on SLAAC hosts, periodic RA on routers

    def run(self, until: float | None = None, max_events: int | None = 500_000) -> int:
        """Drain events synchronously. Returns events dispatched."""
        self.start()
        n = self.kernel.step(until=until, max_events=max_events).dispatched
        if until is not None and not self.kernel.pending and self.now < until:
            self.scheduler.now = until  # an idle lab's clock still runs to the horizon; later config starts from there (N-70)
        return n

    def run_for(self, duration: float, max_events: int | None = 500_000) -> int:
        return self.run(until=self.now + duration, max_events=max_events)

    # ----- link/node operations (fault injection) ---------------------------------
    def set_link_state(self, link_id: str, up: bool) -> None:
        att = self.attachments.get(link_id)
        if att is not None:
            att.up = up
            self.log_event("link.up" if up else "link.down", link=link_id)

    def set_device_power(self, ref: str, on: bool) -> None:
        dev = self.find_device(ref)
        if dev is not None:
            was_on = dev.powered_on
            dev.powered_on = on
            self.log_event("device.up" if on else "device.down", device=dev.name)
            if was_on and not on:
                # F47: let processes shed state a power loss invalidates
                # (e.g. VRRP's master claim) — duck-typed, most protocols
                # don't need this hook and just self-heal their tick loop.
                for proc in getattr(dev, "processes", ()):
                    hook = getattr(proc, "on_power_off", None)
                    if hook is not None:
                        hook(self)

    # ----- accounting ----------------------------------------------------------------
    def record_drop(self, reason: str) -> None:
        self.drops[reason] = self.drops.get(reason, 0) + 1

    def log_event(self, kind: str, **data) -> None:
        self.events_log.append({"t": round(self.now, 9), "event": kind, **data})

    def next_xid(self) -> int:
        self._xid_counter += 1
        return self._xid_counter

    def next_frame_id(self) -> int:
        """Per-lab frame ids — deterministic across rebuild/replay."""
        self._frame_counter += 1
        return self._frame_counter

    # ----- ping sessions ----------------------------------------------------------------
    def new_ping_session(self, src: Device, dst: IPv4Address, count: int) -> int:
        self._ping_ident += 1
        self.pings[self._ping_ident] = PingReport(
            ident=self._ping_ident, src=src.name, dst=str(dst)
        )
        return self._ping_ident

    def ping_sent(self, ident: int, seq: int) -> None:
        rep = self.pings.get(ident)
        if rep is not None:
            rep.sent += 1
            rep._sent_at[seq] = self.now
            return
        tr = self.traceroutes.get(ident)
        if tr is not None:
            tr._sent_at[seq] = self.now

    def ping_reply_received(self, device: Device, pkt: Ipv4Packet, icmp: IcmpMessage) -> None:
        rep = self.pings.get(icmp.ident)
        if rep is not None:
            sent_at = rep._sent_at.get(icmp.seq)
            if sent_at is not None:
                rep.received += 1
                rep.rtts_ms.append((self.now - sent_at) * 1000.0)
                rep.reply_ttls.append(int(getattr(pkt, "ttl", getattr(pkt, "hop_limit", 64))))
                if rep.received + len(rep.errors) >= rep.sent:
                    rep.done = True
            return
        tr = self.traceroutes.get(icmp.ident)
        if tr is not None:
            sent_at = tr._sent_at.get(icmp.seq)
            if sent_at is not None:
                tr.hops[icmp.seq] = (str(pkt.src), (self.now - sent_at) * 1000.0)
                tr.reached = True

    def on_icmp(self, device: Device, pkt: Ipv4Packet, icmp: IcmpMessage) -> None:
        """ICMP errors (time-exceeded / unreachable) delivered to a device."""
        kind = "time-exceeded" if icmp.type == 11 else f"unreachable(code={icmp.code})"
        if not self._is_pinger(device, icmp.orig_ident):
            return  # an error about someone else's packet (e.g. an echo reply this router's ACL dropped) is not this ping's
        self._icmp_error_report(
            str(pkt.src), icmp.orig_ident, icmp.orig_seq, icmp.type == 11, kind
        )

    def _is_pinger(self, device: Device, ident: int) -> bool:
        rep = self.pings.get(ident)
        return rep is None or rep.src == device.name

    def on_icmp6(self, device: Device, pkt: Ipv6Packet, icmp: Icmpv6Message) -> None:
        """ICMPv6 errors delivered to a device — mirrors :meth:`on_icmp`."""
        kind = Icmpv6Message.NAMES.get(icmp.type, f"type{icmp.type}")
        if icmp.type == 1:
            kind = f"unreachable(code={icmp.code})"
        if not self._is_pinger(device, icmp.orig_ident):
            return
        self._icmp_error_report(
            str(pkt.src), icmp.orig_ident, icmp.orig_seq, icmp.type == 3, kind
        )

    def _icmp_error_report(
        self, src: str, orig_ident: int, orig_seq: int, time_exceeded: bool, kind: str
    ) -> None:
        if time_exceeded:
            tr = self.traceroutes.get(orig_ident)
            if tr is not None:
                sent_at = tr._sent_at.get(orig_seq)
                if sent_at is not None:
                    tr.hops[orig_seq] = (src, (self.now - sent_at) * 1000.0)
                return
        rep = self.pings.get(orig_ident)
        if rep is not None:
            rep.errors.append(f"{kind} from {src}")
            if rep.received + len(rep.errors) >= rep.sent:
                rep.done = True

    # ----- service callbacks (observability hooks) -----------------------------------------
    def on_dhcp_bound(self, host: Host, iface: Interface, prefix) -> None:
        self.log_event(
            "dhcp.bound", device=host.name, iface=iface.name, address=str(prefix)
        )

    def on_dns_response(self, host: Host, msg: DnsMessage) -> None:
        self.log_event(
            "dns.answer", device=host.name, qname=msg.qname, answer=msg.answer
        )

    def on_slaac_bound(self, host: Host, iface, addr: IPv6Interface) -> None:
        self.log_event(
            "slaac.bound", device=host.name, iface=iface.name, address=str(addr)
        )

    # ----- applications ------------------------------------------------------------------------
    def ping(
        self,
        src_ref: str,
        dst_ip: str | IPv4Address | IPv6Address,
        count: int = 4,
        interval: float = 1.0,
        run_after: bool = True,
        settle: float = 0.0,
        source: IPv4Address | IPv6Address | None = None,
        size: int = 56,
        df: bool = True,
        ttl: int = 64,
    ) -> PingReport:
        """Convenience: ping from a device and (optionally) run the sim until
        done. Dual stack — the destination's address family picks the path."""
        dev = self.find_device(src_ref)
        if dev is None or not isinstance(dev, (Host, Router)):
            raise ValueError(f"unknown or non-IP device: {src_ref}")
        self.start()
        if settle > 0:
            self.run_for(settle)
        ident = _pingable(dev).ping(
            self, ip_address(dst_ip), count=count, interval=interval, source=source, size=size, df=df, ttl=ttl
        )
        if run_after and self.auto_run:
            self.run_for(count * interval + 5.0)
        return self.pings[ident]

    def tcp_connect(
        self,
        src_ref: str,
        dst_ip: str | IPv4Address,
        dst_port: int,
        local_port: int | None = None,
        run_after: bool = True,
        settle: float = 0.0,
    ):
        """Convenience: open a TCP connection from a device and (optionally)
        run the sim until the handshake resolves. Mirrors :meth:`ping`;
        inspect the returned connection's ``.state`` for the result
        (ESTABLISHED, CLOSED after RST, or still SYN_SENT if unreachable)."""
        dev = self.find_device(src_ref)
        if dev is None or not isinstance(dev, (Host, Router)):
            raise ValueError(f"unknown or non-IP device: {src_ref}")
        self.start()
        if settle > 0:
            self.run_for(settle)
        conn = dev.tcp_connect(self, IPv4Address(dst_ip), dst_port, local_port=local_port)
        if run_after and self.auto_run:
            self.run_for(5.0)
        return conn

    def tcp_close(
        self,
        src_ref: str,
        dst_ip: str | IPv4Address,
        dst_port: int | None = None,
        run_after: bool = True,
        settle: float = 0.0,
    ) -> int:
        """Convenience: user-initiated close (RFC 9293 §3.10.4) of one or all
        of a device's connections to a peer. Mirrors :meth:`tcp_connect`;
        returns how many connections it closed."""
        dev = self.find_device(src_ref)
        if dev is None or not isinstance(dev, (Host, Router)):
            raise ValueError(f"unknown or non-IP device: {src_ref}")
        self.start()
        if settle > 0:
            self.run_for(settle)
        closed = dev.tcp_close(self, IPv4Address(dst_ip), dst_port)
        if run_after and self.auto_run:
            self.run_for(5.0)
        return closed

    def traceroute(
        self,
        src_ref: str,
        dst_ip: str | IPv4Address | IPv6Address,
        max_hops: int = 16,
        run_after: bool = True,
        settle: float = 0.0,
    ) -> TracerouteReport:
        dev = self.find_device(src_ref)
        if dev is None or not isinstance(dev, (Host, Router)):
            raise ValueError(f"unknown or non-IP device: {src_ref}")
        self.start()
        if settle > 0:
            self.run_for(settle)
        dst = ip_address(dst_ip)
        self._ping_ident += 1
        ident = self._ping_ident
        tr = TracerouteReport(ident=ident, src=dev.name, dst=str(dst), max_hops=max_hops)
        self.traceroutes[ident] = tr
        pinger = _pingable(dev)
        for ttl in range(1, max_hops + 1):
            self.scheduler.schedule_after(
                (ttl - 1) * 0.2,
                SimEvent(
                    time=0.0,
                    type=EventType.TIMER,
                    handler=lambda _c, _e, t=ttl: pinger._send_echo(
                        self, dst, ident, t, 36, t, None
                    ),
                    node_id=dev.node_id,
                ),
            )
        if run_after and self.auto_run:
            self.run_for(max_hops * 0.2 + 5.0)
            # Trim hops after the destination was reached.
            reached_at = min(
                (ttl for ttl, (addr, _r) in tr.hops.items() if addr == str(dst)),
                default=None,
            )
            if reached_at is not None:
                tr.reached = True
                tr.hops = {t: h for t, h in tr.hops.items() if t <= reached_at}
        return tr

    # ----- reporting -------------------------------------------------------------------------------
    def duplicate_ips(self, dev: Device | None = None) -> list[dict]:
        """IPv4 addresses claimed by two devices on one broadcast domain (IOS ``%IP-4-DUPADDR``, RC23 N-18).

        The domain is walked over cables and bridging switchports. shortcut: VLANs are not separated (every port of a
        switch is one domain) and the check is static (no gratuitous ARP on the wire), upgrade with a VLAN-aware walk."""
        seen: set[tuple[int, int]] = set()
        out: list[dict] = []
        for d in ([dev] if dev is not None else list(self.devices.values())):
            for iface in d.interfaces.values():
                if not iface.ips or iface.attachment is None:
                    continue
                domain, todo, visited = [], [iface.peer()], set()
                while todo:
                    p = todo.pop()
                    if p is None or id(p) in visited:
                        continue
                    visited.add(id(p))
                    pd = p.device
                    if isinstance(pd, Switch) and not (hasattr(pd, "is_routed") and pd.is_routed(p)):
                        todo += [o.peer() for o in pd.interfaces.values() if o is not p and o.attachment is not None]
                    elif p.ips:
                        domain.append(p)
                for ip in iface.ips:
                    for o in domain:
                        if o.device is not d and any(x.ip == ip.ip for x in o.ips) and (key := (id(iface), id(o))) not in seen:
                            seen.add(key)
                            out.append({"ip": str(ip.ip), "device": d.name, "iface": iface.name,
                                        "other_device": o.device.name, "other_iface": o.name, "other_mac": str(o.mac)})
        return out

    def stats(self) -> dict:
        return {
            "devices": len(self.devices),
            "links": len(self.attachments),
            "sim_time": round(self.now, 6),
            "events_dispatched": self.scheduler.dispatched,
            "drops": dict(self.drops),
            "captured_frames": self.capture.total_records,
        }


def _pingable(dev: Device) -> Host:
    """Routers can ping too — they share the Host echo machinery via duck typing."""
    if isinstance(dev, Host):
        return dev
    # Graft the minimal echo-sender onto routers: reuse Host methods unbound.
    if not hasattr(dev, "_send_echo"):
        import types

        dev._send_echo = types.MethodType(Host._send_echo, dev)    # type: ignore[attr-defined]
        dev._send_echo6 = types.MethodType(Host._send_echo6, dev)  # type: ignore[attr-defined]
        dev.ping = types.MethodType(Host.ping, dev)                # type: ignore[attr-defined]
    return dev  # type: ignore[return-value]
