"""Per-link packet capture — the sim's built-in Wireshark.

Every frame transmitted or received on a link is recorded into a bounded ring
buffer (per link) so the UI can show a live capture inspector without the
memory footprint growing with simulation length.

Recording is lazy: a record keeps a private copy of the frame's header chain
and renders ``info`` / ``layers`` / ``wire`` only when someone reads them.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from operator import attrgetter

from engine.netstack.frames import (
    EthernetFrame,
    IcmpMessage,
    Icmpv6Message,
    Ipv4Packet,
    Ipv6Packet,
    MplsPacket,
    TcpSegment,
    UdpSegment,
    VxlanPacket,
)

# Header types forwarding edits in place (TTL/hop-limit, NAT addresses, ports
# and ICMP ident, DSCP remark, VLAN rewrite) -> (field getter, next-header attribute).
# Slots dataclasses: __slots__ is the field order of the positional __init__.
_HEADERS = {cls: (attrgetter(*cls.__slots__), nxt) for cls, nxt in (
    (EthernetFrame, "payload"), (Ipv4Packet, "payload"), (Ipv6Packet, "payload"),
    (UdpSegment, "payload"), (TcpSegment, "payload"), (MplsPacket, "inner"),
    (VxlanPacket, "inner"), (IcmpMessage, None), (Icmpv6Message, None))}


def snapshot(obj):
    """Copy the mutable header chain; control-plane/app payloads (OSPF, ICMP,
    DNS, ...) are built per send and never edited afterwards, so they are shared."""
    cls = type(obj)
    hdr = _HEADERS.get(cls)
    if hdr is None:
        return obj
    get, nxt = hdr
    c = cls(*get(obj))
    if nxt is not None:
        setattr(c, nxt, snapshot(getattr(c, nxt)))
    if cls is MplsPacket:
        c.labels = list(c.labels)
    return c


@dataclass(slots=True)
class CaptureRecord:
    time: float
    link_id: str
    iface: str            # "<device>:<iface>" the event was observed on
    direction: str        # "tx" | "rx" | "drop"
    frame_id: int
    frame: EthernetFrame  # header snapshot taken at record time
    _info: str | None = None
    _layers: dict | None = None
    _wire: bytes | None = None

    @property
    def size(self) -> int:
        return self.frame.size_bytes

    @property
    def info(self) -> str:
        """Human summary line."""
        if self._info is None:
            self._info = self.frame.summary()
        return self._info

    @property
    def layers(self) -> dict:
        """Structured layer dict for the inspector."""
        if self._layers is None:
            self._layers = self.frame.layers()
        return self._layers

    @property
    def wire(self) -> bytes:
        """Synthesized on-wire bytes (pcapng export, NG-CAP-01)."""
        if self._wire is None:
            from engine.netstack.pcapng import frame_bytes

            try:
                self._wire = frame_bytes(self.frame)
            except Exception:  # noqa: BLE001 - never let export cosmetics break the sim
                self._wire = bytes(self.size)
        return self._wire

    def as_dict(self) -> dict:
        return {
            "t": round(self.time, 9),
            "link_id": self.link_id,
            "iface": self.iface,
            "dir": self.direction,
            "frame_id": self.frame_id,
            "size": self.size,
            "info": self.info,
            "layers": self.layers,
        }


class CaptureManager:
    """Bounded per-link capture buffers."""

    def __init__(self, per_link_limit: int = 2000) -> None:
        self.per_link_limit = per_link_limit
        self._buffers: dict[str, deque[CaptureRecord]] = {}
        self.total_records = 0

    def record(
        self,
        time: float,
        link_id: str,
        iface: str,
        direction: str,
        frame: EthernetFrame,
    ) -> None:
        buf = self._buffers.get(link_id)
        if buf is None:
            buf = deque(maxlen=self.per_link_limit)
            self._buffers[link_id] = buf
        # Snapshot now because forwarding mutates packets in place — TTL/NAT
        # edits after delivery must not rewrite history.
        buf.append(CaptureRecord(time, link_id, iface, direction, frame.id, snapshot(frame)))
        self.total_records += 1

    def records(self, link_id: str | None = None, limit: int = 200) -> list[CaptureRecord]:
        """Latest records, newest last. ``link_id=None`` merges all links."""
        if link_id is not None:
            items: Iterable[CaptureRecord] = self._buffers.get(link_id, ())
            out = list(items)
        else:
            out = [r for buf in self._buffers.values() for r in buf]
            out.sort(key=lambda r: (r.time, r.frame_id))
        return out[-limit:]

    def clear(self) -> None:
        self._buffers.clear()
        self.total_records = 0
