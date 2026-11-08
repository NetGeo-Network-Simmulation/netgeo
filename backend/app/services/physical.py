"""Physical plant model (NG-PH-02/03).

The logical topology says *what connects to what*; the physical plant says *how
long the wire is and what it's made of*. Cable length feeds propagation delay,
and a run that exceeds a media's rated max length degrades the link to
``errored`` — the same teachable failure Packet Tracer shows when a student
runs 120 m of Cat6 (rated 100 m).

Everything here is a pure, deterministic function of the topology, so it slots
in at a single seam (``store.topology()``) and every downstream consumer — the
canvas view, the sim kernel, the lab CLI — sees the same physically-resolved
links without any of them knowing this module exists.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace

from app.models import Cable, CableMedia, Interface, LinkStatus, Node, Topology
from app.services.modules import cage_family, fixed_port


@dataclass(frozen=True)
class MediaSpec:
    """Rated limits for a cable medium.

    ``ns_per_m`` is one-way propagation latency per metre (signal velocity):
    ~5.5 ns/m for copper (velocity factor ~0.6c), ~4.9 ns/m for glass
    (n ≈ 1.47). ``max_length_m`` is the standards-based channel limit past
    which the run degrades the link.
    """

    max_length_m: float
    ns_per_m: float


# Standards-based channel limits (teaching values). Copper twisted-pair caps at
# the 100 m TIA channel; multimode at OM3/OM4 10G reach; single-mode at a
# conservative 10 km; DAC/coax/GPON at their typical deployment reach.
CABLE_SPECS: dict[CableMedia, MediaSpec] = {
    CableMedia.cat5e: MediaSpec(max_length_m=100.0, ns_per_m=5.56),
    CableMedia.cat6: MediaSpec(max_length_m=100.0, ns_per_m=5.56),
    CableMedia.cat6a: MediaSpec(max_length_m=100.0, ns_per_m=5.56),
    CableMedia.mmf_om3: MediaSpec(max_length_m=300.0, ns_per_m=4.90),
    CableMedia.mmf_om4: MediaSpec(max_length_m=400.0, ns_per_m=4.90),
    CableMedia.smf_os2: MediaSpec(max_length_m=10_000.0, ns_per_m=4.90),
    CableMedia.dac: MediaSpec(max_length_m=10.0, ns_per_m=4.30),
    CableMedia.coax: MediaSpec(max_length_m=500.0, ns_per_m=4.55),
    CableMedia.gpon_drop: MediaSpec(max_length_m=20_000.0, ns_per_m=4.90),
    # Teaching values like the rest: AOC 100 m (10G multimode-class reach),
    # RS-232 15 m (the classic serial limit), copper/glass velocity as above.
    CableMedia.aoc: MediaSpec(max_length_m=100.0, ns_per_m=4.90),
    CableMedia.serial: MediaSpec(max_length_m=15.0, ns_per_m=5.56),
}

_COPPER = {CableMedia.cat5e, CableMedia.cat6, CableMedia.cat6a}
_CONSOLE_NAME = re.compile(r"^(console|con)(\d|[-_/ ]|$)", re.IGNORECASE)


def pack_devices() -> dict:
    """Enabled pack devices by id. Lazy import: ``app.api.device_types`` imports the store,
    which imports this module. Re-parses the packs, so call it only when a verdict needs it."""
    from app.api.device_types import device_index
    return device_index()


def is_console_port(node: Node, iface: Interface, devices: dict) -> bool:
    """A pack port group typed/roled ``console``, else a console-looking interface name."""
    port = fixed_port(devices.get(node.device_type_id or ""), iface.name)
    if port and "console" in (port.get("type"), port.get("role")):
        return True
    return bool(_CONSOLE_NAME.match(iface.name))


# Which media each Interface.type takes (mirrors frontend/src/lib/cablePorts.ts).
_OPTICAL = {CableMedia.mmf_om3, CableMedia.mmf_om4, CableMedia.smf_os2, CableMedia.dac, CableMedia.aoc}
_MEDIA_BY_PORT: dict[str, set[CableMedia]] = {
    "eth": _COPPER | {CableMedia.coax},
    "sfp": _OPTICAL, "sfp28": _OPTICAL, "qsfp": _OPTICAL,
    "gpon": {CableMedia.gpon_drop, CableMedia.smf_os2},
    "wifi": set(),
}
_CAGES_BY_HEAD = {"sfp": {"sfp", "sfp+", "sfp28", "sfp56"},
                   "qsfp": {"qsfp+", "qsfp28", "qsfp56", "qsfp112", "qsfp-dd"}}
_CAGE_BY_IFACE = {"sfp": "sfp+", "sfp28": "sfp28", "qsfp": "qsfp28"}  # when no pack port group says


def port_cable_error(cable: Cable, end: int, node: Node, iface: Interface, devices: dict) -> tuple[str, str] | None:
    """``(code, reason)`` when ``cable`` cannot terminate on ``iface`` (end 0 = a, 1 = b), else None."""
    console = is_console_port(node, iface, devices)
    allowed = _MEDIA_BY_PORT.get(iface.type, set()) | ({CableMedia.serial} if console else set())
    if cable.media not in allowed:
        return ("media_port_mismatch", f"{node.name}:{iface.name} is a {iface.type} port and does not take {cable.media} cable")
    head = cable.transceivers[end]
    family = head.head_family.split("-", 1)[0] if head and "-" in head.head_family else None
    if family in _CAGES_BY_HEAD:
        port = fixed_port(devices.get(node.device_type_id or ""), iface.name)
        cage = (cage_family(port) if port else None) or _CAGE_BY_IFACE.get(iface.type)
        if cage not in _CAGES_BY_HEAD[family]:
            return ("cage_mismatch", f"{node.name}:{iface.name} has no {family} cage for the {head.head_family} head on this cable")
    return None


# One-way propagation delay per metre, in milliseconds (schema Link.delay unit).
_NS_TO_MS = 1e-6


@dataclass(frozen=True)
class LinkPhysical:
    """The physical verdict for one logical link."""

    total_length_m: float
    added_delay_ms: float
    over_length: bool
    # media of the run that blew its length budget, for a human-readable reason
    over_media: CableMedia | None = None
    # auto-MDIX verdict (C7-D): "down" | "unknown" | None (fine / not applicable)
    mdix: str | None = None
    mdix_message: str | None = None


def link_effects(cables: list[Cable]) -> LinkPhysical:
    """Fold one link's cable runs into a propagation delay + over-length verdict."""
    total_len = 0.0
    delay_ms = 0.0
    over = False
    over_media: CableMedia | None = None
    for c in cables:
        spec = CABLE_SPECS[c.media]
        total_len += c.length_m
        delay_ms += c.length_m * spec.ns_per_m * _NS_TO_MS
        if c.length_m > spec.max_length_m:
            over = True
            over_media = over_media or c.media
    return LinkPhysical(
        total_length_m=round(total_len, 3),
        added_delay_ms=round(delay_ms, 6),
        over_length=over,
        over_media=over_media,
    )


@dataclass(frozen=True)
class MdixFinding:
    verdict: str  # "down": both ends fixed-polarity | "unknown": cannot tell, link stays up
    message: str


def mdix_findings(topo: Topology) -> dict[str, MdixFinding]:
    """Straight/crossover pin-out vs port polarity on copper runs, keyed by link id (C7-D).

    Polarity comes from the node kind (switch ports are MDI-X, everything else MDI), so a
    straight cable between like ends or a crossover between unlike ends is a mismatch. Either
    end with ``auto_mdix: true`` in its pack port group fixes it; both ``false`` takes the link
    down; anything else is unknown: the link stays up and carries a "cek MDIX" lint. No pack
    data is ever assumed true. ponytail: polarity by node kind only, add a per-port group
    ``mdix_role`` if a pack ever needs a host-side MDI-X NIC."""
    wired = [c for c in topo.cables if c.wiring in ("straight", "crossover") and c.media in _COPPER]
    if not wired:
        return {}
    links = {lk.id: lk for lk in topo.links}
    owner = {i.id: (n, i) for n in topo.nodes for i in n.interfaces}
    devices: dict | None = None
    out: dict[str, MdixFinding] = {}
    for c in wired:
        lk = links.get(c.link_id)
        ends = [owner.get(lk.a_iface), owner.get(lk.b_iface)] if lk else []
        if len(ends) != 2 or None in ends or c.link_id in out:
            continue
        (na, ia), (nb, ib) = ends
        like = (na.kind == "switch") == (nb.kind == "switch")
        if (c.wiring == "straight") != like:
            continue  # pin-out matches the ends
        devices = devices if devices is not None else pack_devices()
        auto = [(fixed_port(devices.get(n.device_type_id or ""), i.name) or {}).get("auto_mdix") for n, i in ends]
        if True in auto:
            continue
        what = f"{c.wiring} cable between {na.name}:{ia.name} and {nb.name}:{ib.name}"
        out[c.link_id] = (
            MdixFinding("down", f"MDIX mismatch: {what}, auto-MDIX disabled on both ports") if auto == [False, False]
            else MdixFinding("unknown", f"cek MDIX: {what}; auto-MDIX support of the ports is not known"))
    return out


def plant_report(topo: Topology) -> dict[str, LinkPhysical]:
    """Per-link physical verdicts, keyed by link id (for TD / diagnostics)."""
    by_link: dict[str, list[Cable]] = defaultdict(list)
    for c in topo.cables:
        by_link[c.link_id].append(c)
    found = mdix_findings(topo)
    return {lid: replace(eff, mdix=found[lid].verdict, mdix_message=found[lid].message) if lid in found else eff
            for lid, eff in ((lid, link_effects(cs)) for lid, cs in by_link.items())}


def unracked_nodes_by_site(topo: Topology) -> dict[str, list[Node]]:
    """Nodes with a site but no rack (outdoor placement, keputusan Surya
    2026-09-06 — ``Node.mount``), keyed by ``site_id``.

    The 2.5D elevation view (``plantAdapter.ts``) only ever iterates
    ``topo.racks``, so a node placed directly on a site (no rack) has never
    rendered anywhere and had no UI to edit its ``mount``. This is the read
    side of that gap — a plain per-site listing, not a 3D placement.
    """
    by_site: dict[str, list[Node]] = defaultdict(list)
    for n in topo.nodes:
        if n.rack_id is None and n.site_id is not None:
            by_site[n.site_id].append(n)
    return dict(by_site)


def apply_power(topo: Topology) -> Topology:
    """Copy of ``topo`` where a dead chassis (``power_state == "off"``: switched off, or its last PSU pulled) reads
    ``stopped`` and its links read ``down``. One fold so the topology API, the sim/lab runtime and WS events agree."""
    dead = {n.id for n in topo.nodes if n.power_state == "off"}
    if not dead:
        return topo
    ifaces = {i.id for n in topo.nodes if n.id in dead for i in n.interfaces}
    return topo.model_copy(update={
        "nodes": [n.model_copy(update={"status": "stopped"}) if n.id in dead else n for n in topo.nodes],
        "links": [l.model_copy(update={"status": "down"}) if l.status == LinkStatus.up and {l.a_iface, l.b_iface} & ifaces
                  else l for l in topo.links]})


def apply_physical(topo: Topology) -> Topology:
    """Return a copy of ``topo`` with cable physics folded into its links.

    Adds propagation delay and escalates an ``up`` link to ``errored`` when any
    of its cable runs exceeds the media's rated max length. A link the operator
    already took ``down``/``admin_down`` is left as-is — physics doesn't override
    an explicit human choice. No-op (and no copy) when there are no cables.
    """
    if not topo.cables:
        return topo
    by_link: dict[str, list[Cable]] = defaultdict(list)
    for c in topo.cables:
        by_link[c.link_id].append(c)

    mdix = mdix_findings(topo)
    new_links = []
    for link in topo.links:
        cables = by_link.get(link.id)
        if not cables:
            new_links.append(link)
            continue
        eff = link_effects(cables)
        # ``status`` is a plain string here (models use ``use_enum_values``);
        # keep it a string so every consumer's ``str(status)`` check agrees.
        status = link.status
        if (eff.over_length or (link.id in mdix and mdix[link.id].verdict == "down")) and status == LinkStatus.up:
            status = LinkStatus.errored.value
        new_links.append(
            link.model_copy(
                update={
                    "delay": round(link.delay + eff.added_delay_ms, 6),
                    "status": status,
                }
            )
        )
    return topo.model_copy(update={"links": new_links})
