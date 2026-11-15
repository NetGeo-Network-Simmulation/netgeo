"""QoS class model for the netstack egress pipeline.

Five classes. Strict-priority drain order (``DRAIN_ORDER``): NC, EF, AF, BE, LE.
Default mapping follows RFC 4594 (§1.4.4 PHB/DSCP table) as updated by RFC 8622
(Lower-Effort per-hop behaviour, LE = DSCP 1, below Default/BE):
  NC — CS6 (48), CS7 (56): network control, its own class (RFC 4594 §3.1),
       never shares a queue with EF.
  EF — EF (46), VOICE-ADMIT (44), CS5 (40) signaling
  AF — AF1x/2x/3x/4x, CS2 (16), CS3 (24), CS4 (32)
  BE — DSCP 0 and any codepoint RFC 4594 does not define (Default PHB)
  LE — DSCP 1 (RFC 8622) and CS1 (8, its legacy use per RFC 4594 §2.3 /
       RFC 8622 §1): scavenger, strictly below BE.
Setting ``ef_min_dscp`` / ``af_min_dscp`` explicitly selects the old
operator-defined threshold split (EF/AF/BE only).

When QosConfig.enabled is False the classify() function maps to exactly the
same two-bucket behaviour that existed before this module (EF≡prio threshold 40,
everything else BE, shared depth 64 via QosConfig defaults) so all existing tests
pass bit-for-bit — the disabled-path parity gate (E-3 acceptance criterion).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Any


class QosClass(IntEnum):
    EF = 0   # Expedited Forwarding
    AF = 1   # Assured Forwarding
    BE = 2   # Best Effort / Default
    NC = 3   # Network Control (CS6/CS7), RFC 4594
    LE = 4   # Lower Effort, RFC 8622


_CLASS_NAME = ("EF", "AF", "BE", "NC", "LE")
N_CLASSES = len(_CLASS_NAME)
DRAIN_ORDER = (QosClass.NC, QosClass.EF, QosClass.AF, QosClass.BE, QosClass.LE)

_NC = {48, 56}
_EF = {40, 44, 46}
_LE = {1, 8}
_AF = {10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 34, 36, 38}


@dataclass(slots=True)
class QosConfig:
    enabled: bool = False
    # None = RFC 4594/8622 table; an int selects the legacy threshold split.
    ef_min_dscp: int | None = None
    af_min_dscp: int | None = None
    depth_per_class: int = 32  # tail-drop per class when enabled
    # Token-bucket policing, per class (EF/AF/BE), bits/sec; None = unmetered.
    # Only checked when enabled=True — same gate as the per-class depth check.
    # NC/LE (index 3/4) are not policed.
    police_bps: tuple = (None, None, None)
    police_burst_bytes: int = 8192  # shared bucket depth (~5-6 full-size frames)
    # Egress shaper: single-rate token bucket for the whole interface, applied
    # after strict-priority selection and before serialization (§A3). Unlike
    # the policer above it never drops — a frame without enough tokens waits.
    # None = unshaped (default; disabled-path parity, works whether or not
    # QoS classes are enabled).
    shaper_bps: float | None = None
    shaper_burst_bytes: int = 8192  # Bc; Tc = shaper_burst_bytes*8/shaper_bps


def classify(dscp: int, cfg: QosConfig) -> QosClass:
    """Map a DSCP value to a QosClass.

    Disabled path: replicates the legacy two-queue split exactly —
    dscp >= 40 → EF (was _queue_prio), else → BE (was _queue_be), AF never
    returned.  This keeps the disabled-path behaviour bit-for-bit identical
    to pre-QoS code so replay hashes of old labs are unchanged.
    """
    if not cfg.enabled:
        return QosClass.EF if dscp >= (40 if cfg.ef_min_dscp is None else cfg.ef_min_dscp) else QosClass.BE
    if cfg.ef_min_dscp is not None:  # operator-defined threshold split
        if dscp >= cfg.ef_min_dscp:
            return QosClass.EF
        return QosClass.AF if dscp >= (cfg.af_min_dscp or 0) else QosClass.BE
    if dscp in _NC:
        return QosClass.NC
    if dscp in _EF:
        return QosClass.EF
    if dscp in _LE:
        return QosClass.LE
    return QosClass.AF if dscp in _AF else QosClass.BE


def class_name(cls: QosClass) -> str:
    """Return the string name for a QosClass."""
    return _CLASS_NAME[int(cls)]


def apply_marking(rules: list[dict], pkt: Any) -> None:
    """Mutate pkt.dscp according to the first matching rule.

    Rule shape: {"match": {"proto": "udp", "dst_port": 5060, ...}, "set_dscp": 46}
    Supported match keys: proto (string name), dst_port (int), src_port (int).
    Only Ipv4Packet/Ipv6Packet are touched; other payloads are silently skipped.
    Called on router ingress BEFORE egress enqueue (§2.3).
    """
    if not rules:
        return
    # Only IP packets carry DSCP — duck-type: must have a .dscp field.
    if not hasattr(pkt, "dscp"):
        return
    for rule in rules:
        match = rule.get("match") or {}
        set_dscp = rule.get("set_dscp")
        if set_dscp is None:
            continue
        if not _rule_matches(match, pkt):
            continue
        pkt.dscp = int(set_dscp)
        return  # first match wins


def _rule_matches(match: dict, pkt: Any) -> bool:
    if "proto" in match and pkt.proto_name != match["proto"]:
        return False
    l4 = getattr(pkt, "payload", None)
    if "dst_port" in match and getattr(l4, "dst_port", None) != match["dst_port"]:
        return False
    return "src_port" not in match or getattr(l4, "src_port", None) == match["src_port"]
