"""Pydantic v2 schemas — the API contract.

These mirror MASTER_SPEC §4 exactly and are kept in lock-step with:
  * the engine model      (`engine/model.py`)
  * the frontend types     (`frontend/src/api/types.ts`)
  * the PostgreSQL schema  (`infra/db/schema.sql`)

Field names MUST match across all four. `extra="forbid"` is deliberate
(security hardening — see security/hardening-guide.md §4: reject unknown fields).
"""
from __future__ import annotations

import re
from contextvars import ContextVar
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# Set only while loading stored state: unknown fields (written by a newer release) are dropped
# instead of rejected, so a rollback does not make the whole store unreadable (audit #6).
IGNORE_UNKNOWN_FIELDS: ContextVar[bool] = ContextVar("netgeo_ignore_unknown_fields", default=False)


# Names/descriptions end up in state.json, exports and reports: bound them (RC18 L6).
# No control characters: a newline in a name would inject a line into CLI/config exports (R19-18).
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def _heal_stored_name(v):
    # Records saved before RC18/RC19 may hold long or control-char names; heal them on load
    # instead of hiding the record. API input stays strict.
    if isinstance(v, str) and IGNORE_UNKNOWN_FIELDS.get():
        return _CTRL.sub(" ", v)[:200]
    return v


Name = Annotated[str, BeforeValidator(_heal_stored_name), StringConstraints(max_length=200, pattern=r"^[^\x00-\x1f\x7f]*$")]
# A device name is exported as the config `hostname`: letters, digits, dot, hyphen, underscore and spaces (pack names), not markup.
NodeName = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")]
Text = Annotated[str, BeforeValidator(lambda v: v[:4000] if isinstance(v, str) and IGNORE_UNKNOWN_FIELDS.get() else v), StringConstraints(max_length=4000)]


class _Base(BaseModel):
    # validate_default: enum defaults must coerce to their string values just
    # like explicit input — otherwise `status: LinkStatus = LinkStatus.up`
    # stays an Enum member and `str(field) == "up"` comparisons silently fail.
    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True
    )

    @model_validator(mode="before")
    @classmethod
    def _drop_unknown_when_loading(cls, data):
        if isinstance(data, dict) and IGNORE_UNKNOWN_FIELDS.get():
            return {k: v for k, v in data.items() if k in cls.model_fields}
        return data


# --- enumerations (identical to schema.sql ENUMs) ---------------------------
class NodeKind(str, Enum):
    router = "router"
    switch = "switch"
    host = "host"
    ap = "ap"
    cpe = "cpe"   # Customer Premises Equipment — wireless client (map deploy)
    olt = "olt"
    firewall = "firewall"
    server = "server"
    # Bridge to the real world — a GNS3-style "cloud" node bound to a host
    # ethernet adapter so the topology can reach the LAN / internet. The chosen
    # adapter + bridge mode live in ``Node.intent["uplink"]``
    # (see app/services/netbridge.py and app/api/system.py).
    cloud = "cloud"


class Nos(str, Enum):
    forgeos = "forgeos"
    ios = "ios"
    iosxr = "iosxr"
    nxos = "nxos"
    junos = "junos"
    eos = "eos"
    routeros = "routeros"
    vyos = "vyos"
    sros = "sros"
    # Nokia SR Linux (NOT SR OS). Emulated only through a user-supplied image (BYOI, eula class).
    srl = "srl"
    frr = "frr"
    vrp = "vrp"
    # ZTE ZXROS/ROSng (routers, switches). Shape-level only: no image, no oracle (research/zte-nos-products-2026-10-18).
    zxr_os = "zxr-os"
    # Open vSwitch L2 switch. Real only as an emulated node (mode=emul, kind=switch);
    # in pure-sim it is just a label on the ordinary sim Switch, like every other NOS.
    ovs = "ovs"
    # BIRD routing daemon. Real only as an emulated router (mode=emul, kind=router);
    # in pure-sim it is a label on the ordinary sim router, like frr.
    bird = "bird"


class NodeMode(str, Enum):
    sim = "sim"
    emul = "emul"


class NodeStatus(str, Enum):
    stopped = "stopped"
    booting = "booting"
    running = "running"
    degraded = "degraded"
    error = "error"


class IfaceType(str, Enum):
    eth = "eth"
    sfp = "sfp"
    sfp28 = "sfp28"
    qsfp = "qsfp"
    gpon = "gpon"
    wifi = "wifi"


class LinkType(str, Enum):
    copper = "copper"
    fiber = "fiber"
    wireless = "wireless"
    virtual = "virtual"


class LinkStatus(str, Enum):
    up = "up"
    down = "down"
    admin_down = "admin_down"
    # Physically errored: the run brought it down (e.g. cable over max length,
    # NG-PH-03) rather than an operator. Distinct from admin_down so the UI can
    # explain *why* — a teachable failure, not a config choice.
    errored = "errored"
    unknown = "unknown"


class AnnotationKind(str, Enum):
    rectangle = "rectangle"
    ellipse = "ellipse"
    text = "text"


class AnnotationColor(str, Enum):
    """Theme-token identifiers only; the frontend resolves these to its palette."""

    neutral = "neutral"
    accent = "accent"
    success = "success"
    warning = "warning"
    danger = "danger"
    info = "info"


class AnnotationFontSize(str, Enum):
    small = "small"
    medium = "medium"
    large = "large"


class ConfigFormat(str, Enum):
    cli = "cli"
    netconf = "netconf"
    yaml = "yaml"


# --- core resources ---------------------------------------------------------
class Interface(_Base):
    id: str
    node_id: str
    name: Name
    type: IfaceType = IfaceType.eth
    ip: list[str] = Field(default_factory=list)
    mac: str | None = None
    speed: int = 1000          # Mbps
    mtu: int = 1500
    peer_link_id: str | None = None
    # Device console P5 (docs/design/stitch-html/clay/device-console): per-port
    # admin state and PoE delivery, editable from the console's Port Settings
    # tab via the existing generic node PATCH (interfaces: [...]), same pattern
    # links.py already uses for peer_link_id — no new endpoint needed.
    admin_enabled: bool = True
    poe_enabled: bool = False
    # Modules (network/devices/packs/MODULES.md): id of the slot whose installed
    # module owns this port (None = fixed chassis port), and the licence name that
    # must be activated before the port may pass traffic (None = ungated).
    module_ref: str | None = None
    license_gate: str | None = None


class Radio(_Base):
    """Wireless radio/antenna parameters for map-based RF planning.

    Mirrors ``engine.wireless.Radio``. Present only on wireless-capable nodes
    (kind ``ap``/``host`` placed on the map); ``None`` for wired infrastructure.
    """

    tx_power_dbm: float = 20.0
    frequency_ghz: float = 5.8
    antenna_gain_dbi: float = 14.0
    bandwidth_mhz: float = 20.0
    rx_sensitivity_dbm: float = -85.0
    misc_loss_db: float = 2.0
    max_range_m: float | None = None
    # Antenna height above ground level, metres (NG-N3.1). ``Node.mount.height_agl_m`` wins where it is recorded.
    height_agl_m: float = 6.0
    # Sector antenna: compass bearing of its beam; None == it radiates all round, and the widths and tilt say nothing.
    azimuth_deg: float | None = Field(None, ge=0, lt=360)
    beamwidth_deg: float = Field(65.0, gt=0, le=360)      # -3 dB, horizontal
    beamwidth_v_deg: float = Field(10.0, gt=0, le=180)    # -3 dB, vertical
    downtilt_deg: float = Field(0.0, ge=-30, le=60)       # below the horizon


class InstalledModule(_Base):
    """One pluggable part installed on a node (MODULES.md): either a slot module
    (``slot_id`` set) or a transceiver/DAC/AOC in a cage port (``port`` set)."""

    part: str
    slot_id: str | None = None
    port: str | None = None            # interface name of the cage
    occupies: list[str] = Field(default_factory=list)   # every slot id used (consumes > 1)
    licenses: list[str] = Field(default_factory=list)   # activated licence names
    prev_speed: int | None = None      # cage interface speed to restore on removal (Mbps)


class NodeMount(_Base):
    """How an outdoor node without a rack is physically installed (outdoor
    placement vocabulary, keputusan Surya 2026-09-06). Only meaningful when
    ``Node.rack_id`` is ``None`` — a racked device's mounting is the rack
    itself. ``type`` mirrors the non-rackmount `physical.form_factor` values
    already used in device packs (`pole-mount`→pole, `wall-mount`→wall,
    `strand-mount`→strand, `ceiling-mount`→ceiling), plus `ground` for a
    ground-level outdoor cabinet/pedestal with no vertical structure. Purely
    descriptive — no engine or rendering code reads this yet (that's a later
    slice); it exists so the placement can be recorded today.
    """

    type: Literal["pole", "wall", "strand", "ground", "ceiling"]
    height_agl_m: float | None = None


PowerState = Literal["on", "off"]
HostOS = Literal["linux", "windows"]


class NodePower(_Base):
    state: PowerState


class VmConfig(_Base):
    """The virtual machine behind a ``mode="emul"`` node (QEMU or Dynamips, user's own image).
    ``image`` is a BYOI registry row id, never a path, so a project export carries no file location."""

    kind: str = Field(max_length=32)  # engine.emulation.vm_kinds.VM_KINDS
    image: str | None = Field(default=None, max_length=64)
    ram_mb: int = Field(ge=32, le=131072)
    vcpus: int = Field(default=1, ge=1, le=64)
    nic_model: Literal["virtio-net-pci", "e1000", "vmxnet3", "rtl8139"] = "virtio-net-pci"
    nics: int = Field(default=4, ge=0, le=16)
    disk_bus: Literal["virtio", "ide", "sata"] = "virtio"
    # Dynamips only
    chassis: str | None = Field(default=None, max_length=16)
    slots: list[str | None] = Field(default_factory=list, max_length=7)
    wics: list[str] = Field(default_factory=list, max_length=3)
    idle_pc: str | None = None

    @model_validator(mode="after")
    def _known(self):
        from engine.emulation.vm_kinds import VM_KINDS, dynamips_layout, valid_idle_pc

        if self.kind not in VM_KINDS:
            raise ValueError(f"unknown VM kind {self.kind!r}")
        if VM_KINDS[self.kind].engine == "dynamips":
            dynamips_layout(self.kind, self.chassis, self.slots, self.wics)
        if self.idle_pc is not None and not valid_idle_pc(self.idle_pc):
            raise ValueError("idle-PC must look like 0x60a1b2c3")
        return self


class Node(_Base):
    id: str
    project_id: str
    name: Name
    kind: NodeKind = NodeKind.router
    nos: Nos = Nos.forgeos
    # Hardware variant of the NOS, as containerlab's `type`: for srl the chassis (ixr-d3l, ixr-6e, ...,
    # engine.emulation.kinds.SRL_CHASSIS). None = the NOS default. Decides which config the box accepts.
    nos_type: str | None = None
    # Operating system of a host/server node (simulated shell); other kinds ignore it. Old projects load as linux.
    os: HostOS = "linux"
    mode: NodeMode = NodeMode.sim
    x: float = 0.0
    y: float = 0.0
    # Geographic position for map mode (WGS84). ``None`` => canvas-only node.
    lat: float | None = None
    lon: float | None = None
    radio: Radio | None = None
    interfaces: list[Interface] = Field(default_factory=list)
    config_ref: str | None = None
    status: NodeStatus = NodeStatus.stopped
    # Physical placement (NG-PH-01): rack + rack-unit span; None = unplaced.
    rack_id: str | None = None
    ru_start: int | None = None
    ru_span: int = 1
    # Owning site (NG-PH-01). Source of truth for site membership — set it from
    # rack.site_id whenever the node is placed into a rack, so a node in a rack
    # can never disagree with the rack's own site. Settable directly too, for
    # outdoor nodes (tower/pole) deployed on the map without a rack.
    site_id: str | None = None
    # extension fields used by the ForgeOS compiler (see config-gen/forgeos/schema.md)
    intent: dict | None = None
    # Which /api/device-types entry this node was created from (e.g.
    # "switches:cisco-c9300-48p-access"), so the rack faceplate can render
    # real port data instead of guessing from nos/kind (N4). Display metadata
    # only — never read by the sim engine (determinism contract untouched).
    # None for hand-built/legacy nodes; old topologies load fine without it.
    device_type_id: str | None = None
    # Outdoor placement (no rack) description — pole/wall/strand/ground/
    # ceiling + install height. None for every node today (rack-mounted or
    # plain map/canvas placement); existing nodes predate this field and
    # load as None.
    mount: NodeMount | None = None
    # Real NOS in a virtual machine; used only with mode="emul". None = simulated or container node.
    vm: VmConfig | None = None
    # Installed slot modules + cage transceivers. None = never touched, the
    # device's `default_module` slots apply (services/modules.py); [] = explicitly
    # empty. Written by the modules API and by an undo of a delete (NodeCreate); NodeUpdate omits it.
    installed_modules: list[InstalledModule] | None = None
    # Chassis power (C7-A). Toggled with POST /nodes/{id}/power; only the module install/remove
    # rules read it today (hot-swap check) — the simulator ignores it.
    power_state: PowerState = "on"
    # Front-panel UID/locator LED (panel-state API); toggled by POST .../panel-action {"button":"uid"}.
    uid_led: bool = False


# Node fields that never change lab behaviour: canvas/map/rack placement, runtime status, config pointer.
# Lab fingerprints skip them so tidying the canvas does not rebuild a lab (audit #4).
NODE_UI_ONLY_FIELDS = frozenset(
    {"x", "y", "lat", "lon", "status", "rack_id", "ru_start", "ru_span", "site_id", "mount", "config_ref", "uid_led"}
)


class NodeCreate(_Base):
    # Undo of a delete recreates the node under its old id so links, history and panels still resolve (F-07).
    id: UUID | None = None
    project_id: str
    name: Name  # a pack node's catalog title is sanitised by the endpoint; any other name is checked there against NodeName
    kind: NodeKind = NodeKind.router
    nos: Nos = Nos.forgeos
    nos_type: str | None = None
    os: HostOS = "linux"
    mode: NodeMode = NodeMode.sim
    x: float = 0.0
    y: float = 0.0
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    radio: Radio | None = None
    interfaces: list[Interface] = Field(default_factory=list)
    site_id: str | None = None
    intent: dict | None = None
    device_type_id: str | None = None
    mount: NodeMount | None = None
    vm: VmConfig | None = None
    # Undo of a delete also brings back what was plugged in and the power switch.
    installed_modules: list[InstalledModule] | None = None
    power_state: PowerState = "on"
    seed_ports: bool = False  # palette router/switch without a device type: start with the generic 8x1G + 4xSFP+ + 2xQSFP28 port set


class NodeUpdate(_Base):
    name: NodeName | None = None
    nos: Nos | None = None
    nos_type: str | None = None
    os: HostOS | None = None
    mode: NodeMode | None = None
    x: float | None = None
    y: float | None = None
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    radio: Radio | None = None
    status: NodeStatus | None = None
    interfaces: list[Interface] | None = None
    rack_id: str | None = None
    ru_start: int | None = None
    ru_span: int | None = None
    site_id: str | None = None
    intent: dict | None = None
    device_type_id: str | None = None
    mount: NodeMount | None = None
    vm: VmConfig | None = None


class Link(_Base):
    id: str
    project_id: str
    a_iface: str
    b_iface: str
    type: LinkType = LinkType.virtual
    bandwidth: int = 1000      # Mbps
    delay: float = 1.0         # ms one-way; the console reports the round trip
    loss: float = 0.0          # 0..1 drop probability
    mtu: int = 1500
    status: LinkStatus = LinkStatus.up


class LinkCreate(_Base):
    id: UUID | None = None  # undo/redo restores a deleted link under its old id (F-07)
    project_id: str
    a_iface: str
    b_iface: str
    type: LinkType = LinkType.virtual
    bandwidth: int = Field(1000, ge=1, le=800_000)
    delay: float = Field(1.0, ge=0, le=10_000)         # ms one-way; keep API-created links realistic too
    loss: float = Field(0.0, ge=0, le=1)
    mtu: int = Field(1500, ge=68, le=65_535)
    status: LinkStatus = LinkStatus.up


class LinkUpdate(_Base):
    # Re-port (UX-BE): moving an end to another interface keeps the Link id and its Cable.
    a_iface: str | None = None
    b_iface: str | None = None
    bandwidth: int | None = Field(None, ge=1, le=800_000)
    delay: float | None = Field(None, ge=0, le=10_000)
    loss: float | None = Field(None, ge=0, le=1)
    mtu: int | None = Field(None, ge=68, le=65_535)
    status: LinkStatus | None = None


class Annotation(_Base):
    """A decorative canvas object, deliberately separate from the network graph."""

    id: str = Field(min_length=1, max_length=64)
    kind: AnnotationKind
    x: float = Field(ge=-100_000, le=100_000)
    y: float = Field(ge=-100_000, le=100_000)
    width: float = Field(ge=40, le=10_000)
    height: float = Field(ge=24, le=10_000)
    label: str = Field(default="", max_length=160)
    color: AnnotationColor = AnnotationColor.neutral
    font_size: AnnotationFontSize = AnnotationFontSize.medium


class AnnotationsUpdate(_Base):
    annotations: list[Annotation] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def _unique_ids(self):
        ids = [item.id for item in self.annotations]
        if len(ids) != len(set(ids)):
            raise ValueError("annotation ids must be unique")
        return self


class Project(_Base):
    id: str
    name: Name
    description: Text = ""
    version: int = 1
    created_at: datetime = Field(default_factory=_now)
    # NG-SIM-08 / N-1: "pure-sim" (default, backward compatible with every
    # existing project) | "pure-emul" | "mixed". Drives seek/grading-exact
    # capability gating once emulation lands (see engine/emulation/kinds.py).
    mode: Literal["pure-sim", "pure-emul", "mixed"] = "pure-sim"
    # Project-owned canvas decoration. Missing on old projects -> empty list.
    annotations: list[Annotation] = Field(default_factory=list)


def derive_project_mode(nodes: list[Node]) -> Literal["pure-sim", "pure-emul", "mixed"]:
    """N-6b: ``Project.mode`` reflects reality instead of a stale default —
    all nodes ``sim`` -> "pure-sim", all ``emul`` -> "pure-emul", both present
    -> "mixed". An empty project has nothing to contradict "pure-sim" (the
    backward-compatible default every existing project already carries), so
    it stays "pure-sim" rather than inventing a fourth state."""
    modes = {n.mode for n in nodes}
    if not modes or modes == {NodeMode.sim}:
        return "pure-sim"
    if modes == {NodeMode.emul}:
        return "pure-emul"
    return "mixed"


def project_capabilities(mode: str) -> dict[str, bool]:
    """Single source of truth for mode-gated features (NG-N6): both
    time-travel /seek (journal replay needs one deterministic DES kernel) and
    exact grading are only valid for "pure-sim". Every consumer (the /seek
    guard, grading.grade(), the project/lab-status responses) calls this
    instead of re-deriving the mode check.

    Deliberately *not* a field/computed_field on :class:`Project` — that field
    round-trips through ``Project(**dict)`` in archive export/import and state
    persistence, both of which reject unknown keys (``extra="forbid"``); a
    plain function sidesteps that entirely."""
    exact = mode == "pure-sim"
    return {"seek": exact, "grading_exact": exact}


class ProjectCreate(_Base):
    name: Name
    description: Text = ""


# --- physical plant (NG-PH-01/02) -------------------------------------------


class CableMedia(str, Enum):
    """Physical media types (NG-PH-02). Each has a max length + per-metre
    propagation latency in :mod:`app.services.physical`."""

    cat5e = "cat5e"
    cat6 = "cat6"
    cat6a = "cat6a"
    mmf_om3 = "mmf_om3"
    mmf_om4 = "mmf_om4"
    smf_os2 = "smf_os2"
    dac = "dac"
    coax = "coax"
    gpon_drop = "gpon_drop"
    aoc = "aoc"        # active optical cable (UX-BE C7-B)
    serial = "serial"  # RS-232 console/serial run


# How a copper run is pinned out (C7-D). None = unplanned/unknown, never a default.
# ``rollover`` is console-only (validated in app/api/physical.py).
CableWiring = Literal["straight", "crossover", "rollover"]

# Physical form of an outdoor structure (taxonomy research, tower-structure-
# taxonomy.md). Three values only — each confirmed by both FCC Form 854
# structure codes (MTOWER/LTOWER/GTOWER) and two independent Indonesian Perda
# kota (Surakarta, Probolinggo): a single unjointed pole, a self-supporting
# jointed-frame tower, and a guyed structure held by anchor cables.
# Deliberately NOT in this enum: "rooftop"/"ground" (FCC models rooftop as a
# Building+X combination, not its own structure code — see `mount_location`
# below) and "camouflage" (Perda Surakarta explicitly calls it a "jenis lain",
# orthogonal to these three forms — see `camouflage` below). Also deliberately
# NOT here: TIA-222 Structure Class I/II/III — that classifies wind/seismic
# load by service consequence, not physical form (a monopole and a lattice
# tower can both be any class), so it does not belong in a form taxonomy.
StructureType = Literal["monopole", "self-supporting-lattice", "guyed-mast"]


# Mains outlets on the rack PDUs of a site, by national standard: CEE 7/3 (Type F: Indonesia, Germany...), IEC C13/C19 rack PDU,
# BS 1363 (Type G), NEMA 5-15 (Type B), AS/NZS 3112 (Type I).
OutletStandard = Literal["cee7", "iec", "bs1363", "nema5", "as3112"]


class RoomItem(_Base):
    """Free-standing equipment around the rack row. ``x``/``z`` is the middle of its footprint in metres, the row at 0/0 facing +z."""

    id: str = Field(min_length=1, max_length=64)
    kind: Literal["cooler", "inrow", "ups", "battery", "genset", "ats"]
    x: float = Field(ge=-50, le=50)
    z: float = Field(ge=-50, le=50)
    turn: Literal[0, 90, 180, 270] = 0
    # Coolers: net sensible capacity at the room's own conditions; None == the datasheet figure, where it states one.
    capacity_w: float | None = Field(None, gt=0)
    on: bool = True
    setpoint_c: float = Field(22.0, ge=10, le=35)       # coolers
    model: str | None = Field(None, max_length=80)      # id in network/devices/room_equipment.json; None == the default of its kind


class RoomRow(_Base):
    """A row of racks standing side by side, its middle at ``z`` metres from the middle of the room. ``turn`` 0 faces +z, 180 faces -z."""

    id: str = Field(min_length=1, max_length=64)
    z: float = Field(0, ge=-30, le=30)
    turn: Literal[0, 180] = 0


class RoomMount(_Base):
    """A device of the topology that hangs on the ceiling or on a wall of the room: access points, ONTs, small routers. ``x``/``z`` in metres
    from the middle of the room; ``turn`` is the way a wall faces (0: the back wall, looking at +z), ``up`` the height on that wall."""

    id: str = Field(min_length=1, max_length=64)   # the node
    on: Literal["ceiling", "wall"]
    x: float = Field(ge=-30, le=30)
    z: float = Field(ge=-30, le=30)
    turn: Literal[0, 90, 180, 270] = 0
    up: float = Field(1.5, ge=0.1, le=12)


class SiteRoom(_Base):
    width_m: float = Field(ge=1.8, le=60)
    depth_m: float = Field(ge=1.8, le=60)
    height_m: float = Field(2.7, ge=2, le=12)
    walls: bool = True
    mains: bool = True   # False: play out a utility failure
    outage_min: float = Field(0, ge=0, le=100000)   # how far into that failure we look
    dark: list[str] = Field(default_factory=list, max_length=5000)   # nodes this room took down; set by the server
    items: list[RoomItem] = Field(default_factory=list, max_length=64)
    mounts: list[RoomMount] = Field(default_factory=list, max_length=500)
    rows: list[RoomRow] = Field(default_factory=list, max_length=20)   # empty == one row in the middle
    floor_tile: str | None = Field(None, max_length=80)   # id in room_equipment.json "floor_tiles": the ones in front of the racks
    rev: int | None = Field(None, ge=0)   # counts saves; a save that names an older one is refused, so nobody overwrites another's work


class Site(_Base):
    """A building/location that holds racks (NG-PH-01).

    ``lat``/``lon`` are optional so pre-geo projects keep loading; a site
    without coordinates simply never renders on the map.
    """

    id: str
    project_id: str
    name: Name
    region: str = ""
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    # Physical classification of the site itself (outdoor placement
    # vocabulary, keputusan Surya 2026-09-06 §3). Named `structure_type`, not
    # `site_type`, precisely to avoid colliding with the *already existing*
    # "Tower" concept elsewhere (Node kind='ap' + intent.map_role=='tower',
    # RF planning on the map — see app/services/wireless.py — a completely
    # different entity; leave it untouched). Locked to `StructureType` above
    # per the taxonomy research pass (netgeo-plan-outdoor-placement.md §4/§9,
    # tower-structure-taxonomy.md). None == every site today (unchanged
    # behaviour); existing sites predate this field and load as None.
    structure_type: StructureType | None = None
    # Where the structure sits — a placement, not a structure form (FCC models
    # rooftop as Building+antenna/mast/pole/tower, not a form code; Perda
    # Probolinggo Pasal 8(1) separates "green field" vs "roof top" the same
    # way). Kept as a separate field rather than folded into `structure_type`.
    mount_location: Literal["ground", "rooftop"] | None = None
    # Design treatment applied on top of a monopole/lattice/guyed structure to
    # blend it into its surroundings (Perda Surakarta Pasal 1(15): "Menara
    # Kamuflase" is explicitly a "jenis lain", not a fourth structure form) —
    # hence a boolean flag here, not a `structure_type` value.
    camouflage: bool = False
    # Structure height, metres AGL. Deliberately no per-type range/validation
    # (e.g. "monopole 15-60m") — the taxonomy research found no authoritative
    # standard/regulator source for such ranges, only vendor marketing blogs,
    # which the project's sourcing rules exclude as fact (tower-structure-
    # taxonomy.md §7). Free number, no bucketing.
    height_agl_m: float | None = None
    # None == not chosen: the plant view then draws Indonesian (CEE 7) outlets.
    outlet_standard: OutletStandard | None = None
    room: SiteRoom | None = None


# Enclosure look for the 2.5D physical-plant view (NG-PH3D P1). Keep this list
# in sync with the `RACK_SPECS` keys in frontend/src/lib/three/rack3d.ts — that
# file is the single source for what each profile looks like; this is only the
# backend's validation of which keys are legal to persist.
#
# "outdoor-nema" datasheet: Rittal TS 8 Type 3R weatherproof cabinet, SKU
# 8608548, 600x800x2000mm (rittal.com product page, V) — see the matching
# RACK_SPECS['outdoor-nema'] entry in rack3d.ts, kept in lock-step here.
RackEnclosureProfile = Literal[
    "apc", "apc-wide", "apc-open4", "dell", "hpe", "vertiv", "vertiv-wide", "eaton", "rittal", "cpi", "outdoor-nema"
]
RackPowerDomain = Literal["ac", "dc", "mixed"]


class Rack(_Base):
    """An RU-gridded rack inside a site (NG-PH-01). Devices are placed into it
    via ``Node.rack_id`` / ``ru_start`` / ``ru_span``."""

    id: str
    project_id: str
    site_id: str | None = None
    name: Name
    ru_height: int = 42
    # Enclosure profile for the 2.5D view (NG-PH3D P1). None => renderer picks
    # a generic default; existing racks predate this field and load as None.
    enclosure_profile: RackEnclosureProfile | None = None
    # Facility ceilings for auto-rack (UX-BE). None = no ceiling. Heat is the dissipated
    # wattage (every electrical watt ends up as heat); BTU/h = W x 3.412.
    power_capacity_w: float | None = Field(None, gt=0)
    heat_capacity_w: float | None = Field(None, gt=0)
    # Electrical distribution inside this rack. AC is the v1.3 default; a
    # DC plant placed in the rack upgrades the effective domain to DC.
    power_domain: RackPowerDomain = "ac"
    # ``RoomRow.id`` of the row it stands in; None or a row that is gone == the first one.
    row_id: str | None = Field(None, max_length=64)
    # DC breakers standing in this rack that are not in their normal position (a wired one is on, a spare one off), by what they
    # feed: ``load:<node>:<psu>``, ``node:<distribution unit>``, ``rack:<rack>:<side>``, ``battery:<rectifier>``, ``spare:<unit>:<n>``.
    breakers: dict[str, bool] = Field(default_factory=dict, max_length=400)
    unfed: list[str] = Field(default_factory=list, max_length=500)   # nodes of this rack that open breakers took down; set by the server


class BreakerThrow(_Base):
    circuit: str = Field(pattern=r"^(load|node|rack|battery|spare):[\w.:\-]{1,150}$")
    on: bool


class CableTransceiver(_Base):
    vendor: str = "generic"
    sku: str = "generic"
    connector: Literal["generic", "rj45", "lc-duplex", "mpo"] = "generic"
    head_family: Literal[
        "generic", "rj45", "lc", "mpo", "sfp-lc", "sfp-dac", "sfp-rj45",
        "qsfp-dac", "qsfp-lc", "qsfp-mpo",
    ] = "generic"


CableDressing = Literal["auto", "left", "right", "loose"]


class Cable(_Base):
    """A physical run realizing a logical link (NG-PH-02). ``length_m`` feeds
    propagation delay; exceeding the media's max length degrades the link
    (NG-PH-03)."""

    id: str
    project_id: str
    link_id: str
    media: CableMedia = CableMedia.cat6
    length_m: float = 1.0
    label: str = ""
    # Optional pluggable optics at the two link endpoints.  Old projects have
    # no such data and intentionally deserialize to two unknown/generic ends;
    # device manufacturer is never used as a transceiver-vendor proxy.
    transceivers: tuple[CableTransceiver | None, CableTransceiver | None] = (None, None)
    cable_profile: str | None = None
    stock_length_m: float | None = Field(None, gt=0)
    # How the 3D plant lays it: strapped by the tidy algorithm, to one rack post, or not strapped. None == auto (older projects).
    dressing: CableDressing | None = None
    wiring: CableWiring | None = None


class SiteCreate(_Base):
    project_id: str
    name: Name
    region: str = ""
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    structure_type: StructureType | None = None
    mount_location: Literal["ground", "rooftop"] | None = None
    camouflage: bool = False
    height_agl_m: float | None = None
    outlet_standard: OutletStandard | None = None


class SiteUpdate(_Base):
    """PATCH body — every field optional, only provided keys are applied."""

    name: Name | None = None
    region: str | None = None
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    structure_type: StructureType | None = None
    mount_location: Literal["ground", "rooftop"] | None = None
    camouflage: bool | None = None
    height_agl_m: float | None = None
    outlet_standard: OutletStandard | None = None
    room: SiteRoom | None = None


class RackCreate(_Base):
    project_id: str
    site_id: str | None = None
    name: Name
    ru_height: int = Field(42, ge=4, le=60)   # wall boxes of 4U up to the tallest frames sold (58U)
    enclosure_profile: RackEnclosureProfile | None = None
    power_capacity_w: float | None = Field(None, gt=0)
    heat_capacity_w: float | None = Field(None, gt=0)
    power_domain: RackPowerDomain = "ac"
    row_id: str | None = Field(None, max_length=64)


class RackUpdate(_Base):
    """PATCH body — every field optional, only provided keys are applied."""

    name: Name | None = None
    ru_height: int | None = Field(None, ge=4, le=60)
    enclosure_profile: RackEnclosureProfile | None = None
    power_capacity_w: float | None = Field(None, gt=0)
    heat_capacity_w: float | None = Field(None, gt=0)
    power_domain: RackPowerDomain | None = None
    row_id: str | None = Field(None, max_length=64)


class CableCreate(_Base):
    project_id: str
    link_id: str
    media: CableMedia = CableMedia.cat6
    length_m: float = Field(1.0, ge=0)
    label: str = ""
    transceivers: tuple[CableTransceiver | None, CableTransceiver | None] = (None, None)
    cable_profile: str | None = None
    stock_length_m: float | None = Field(None, gt=0)
    dressing: CableDressing | None = None
    wiring: CableWiring | None = None


class CableUpdate(_Base):
    media: CableMedia | None = None
    length_m: float | None = Field(None, ge=0)
    label: str | None = None
    transceivers: tuple[CableTransceiver | None, CableTransceiver | None] | None = None
    cable_profile: str | None = None
    stock_length_m: float | None = Field(None, gt=0)
    dressing: CableDressing | None = None
    wiring: CableWiring | None = None


PowerSide = Literal["A", "B", "C"]   # C: a third, independent source (NVIDIA DGX racks: any two of three carry the load)
PowerPhase = Literal["L1", "L2", "L3", "3P"]


class _FeedEnds(_Base):
    """Shared shape of a power feed and its create body (PWR-2a).

    A feed runs from one outlet of a power device (``from_node_id``) or from a named utility (``from_utility``, e.g. "PLN";
    the grid has no pack device, so it is just a label that identifies the source) into one inlet of a consumer. ``to_psu`` is
    the PSU slot of an IT device (the pack's ``psu`` slots); ``to_inlet`` / ``from_outlet`` are connector types (the pack's
    ``power_source.inlets[].type`` / ``outlets[].type``); ``from_outlet_group`` is the outlet bank id. All of them are optional:
    what is left out is simply not validated (the graph reports the feed's compatibility as ``unverified``).
    """

    from_node_id: str | None = None
    from_utility: str | None = Field(None, min_length=1, max_length=64)
    from_outlet: str | None = None
    from_outlet_group: str | None = None
    to_node_id: str
    to_psu: str | None = None
    to_inlet: str | None = None
    side: PowerSide = "A"
    phase: PowerPhase | None = None
    power_type: Literal["ac", "dc"] | None = None
    circuit_id: str | None = None
    breaker_rating_a: float | None = Field(None, gt=0)
    label: str = ""

    @model_validator(mode="after")
    def _one_source(self):
        if (self.from_node_id is None) == (self.from_utility is None):
            raise ValueError("give exactly one of from_node_id / from_utility")
        if self.from_node_id == self.to_node_id:
            raise ValueError("a device cannot feed itself")
        return self


class PowerFeed(_FeedEnds):
    id: str
    project_id: str


class PowerFeedCreate(_FeedEnds):
    project_id: str


class PowerFeedUpdate(_Base):
    """PATCH body: the ends stay, the wiring details can change."""

    from_outlet: str | None = None
    from_outlet_group: str | None = None
    to_psu: str | None = None
    to_inlet: str | None = None
    side: PowerSide | None = None
    phase: PowerPhase | None = None
    power_type: Literal["ac", "dc"] | None = None
    circuit_id: str | None = None
    breaker_rating_a: float | None = Field(None, gt=0)
    label: str | None = None


class Topology(_Base):
    project: Project
    nodes: list[Node] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)
    # Canvas notes/zones. Kept out of nodes/links so network consumers see the
    # same graph they saw before this feature existed.
    annotations: list[Annotation] = Field(default_factory=list)
    # Physical plant (NG-PH-01/02); empty for purely logical projects.
    sites: list[Site] = Field(default_factory=list)
    racks: list[Rack] = Field(default_factory=list)
    cables: list[Cable] = Field(default_factory=list)


class ScenarioStep(_Base):
    order: int
    action: str
    params: dict = Field(default_factory=dict)


class Scenario(_Base):
    id: str
    project_id: str
    name: Name
    steps: list[ScenarioStep] = Field(default_factory=list)
    expected_outcomes: list[str] = Field(default_factory=list)


class ConfigArtifact(_Base):
    id: str
    node_id: str
    vendor: str
    format: ConfigFormat = ConfigFormat.cli
    content: str
    generated_at: datetime = Field(default_factory=_now)


class GenerateConfigRequest(_Base):
    node_id: str
    vendor: str | None = None     # default: derive from node.nos
    version: str | None = None    # default: the target registry's version for the vendor


class SimulateRequest(_Base):
    project_id: str
    seed: int = 0
    horizon: float | None = None
    realtime: bool = False


# --- education mode (NG-EDU-01/02) ------------------------------------------


class GradeCheckKind(str, Enum):
    """The kinds of assertion the auto-grader (NG-EDU-02) can make over a
    student's live model state."""

    node_exists = "node_exists"       # a device with this name exists
    iface_ip = "iface_ip"             # node/iface carries an expected CIDR
    vlan_present = "vlan_present"      # a vlan id is configured on a node
    ospf_neighbor = "ospf_neighbor"   # node has a full OSPF adjacency (opt. peer)
    ping = "ping"                     # src node reaches dst (ip or node name)


class GradeCheck(_Base):
    """One weighted assertion in an activity's grading tree.

    ``kind`` selects which params matter; the rest are plain optional fields
    (no fancy union — the grader reads only the fields its kind needs).
    """

    kind: GradeCheckKind
    weight: float = 1.0
    label: str | None = None
    node: str | None = None     # subject device name (all kinds except pure ping-by-ip)
    iface: str | None = None    # iface_ip: interface name
    cidr: str | None = None     # iface_ip: expected "10.0.0.1/24"
    vlan: int | None = None     # vlan_present: vlan id
    peer: str | None = None     # ospf_neighbor: optional peer node name
    dst: str | None = None      # ping: destination IP or node name


class Activity(_Base):
    """An education activity (NG-EDU-01): instructions plus a starting network
    and a model answer (both stored as NG-WS-03 archive envelopes), the UI
    elements locked for the student, and the grading checks (NG-EDU-02)."""

    id: str
    name: Name
    instructions: str = ""                          # markdown, multi-step
    initial: dict = Field(default_factory=dict)     # archive envelope
    answer: dict = Field(default_factory=dict)      # archive envelope
    locked_ui: list[str] = Field(default_factory=list)
    checks: list[GradeCheck] = Field(default_factory=list)
    # Timed assessment (NG-EDU-03): optional wall-clock budget in seconds. A
    # graded submission records whether it landed within this limit.
    time_limit_s: int | None = None


class ActivityCreate(_Base):
    name: Name
    instructions: str = ""
    initial: dict = Field(default_factory=dict)
    answer: dict = Field(default_factory=dict)
    locked_ui: list[str] = Field(default_factory=list)
    checks: list[GradeCheck] = Field(default_factory=list)
    time_limit_s: int | None = None


class ActivityUpdate(_Base):
    """PATCH body (#22): only the fields sent are changed; ``time_limit_s: null`` removes the limit."""

    name: Name | None = None
    instructions: str | None = None
    initial: dict | None = None
    answer: dict | None = None
    locked_ui: list[str] | None = None
    checks: list[GradeCheck] | None = None
    time_limit_s: int | None = None


class GradeItem(_Base):
    """One graded check's verdict, with a human-readable reason (the AC)."""

    label: str
    passed: bool
    weight: float
    reason: str


class GradeReport(_Base):
    items: list[GradeItem] = Field(default_factory=list)
    score_pct: float = 100.0
    earned_weight: float = 0.0
    total_weight: float = 0.0
    # NG-N6: False when the project's mode has no exact simulation kernel to
    # grade against (checks still ran, but the score is an approximation —
    # never presented as precise without this flag, see Project.capabilities).
    exact: bool = True


class GradeSubmit(_Base):
    """Request body for a graded attempt (NG-EDU-03): grade the ``project_id``
    against the activity and persist the result under ``student``. ``elapsed_s``
    is the student's wall-clock time, checked against the activity time limit."""

    project_id: str
    student: str = ""
    elapsed_s: float | None = None


class GradeResult(_Base):
    """A persisted graded attempt (NG-EDU-03) — a :class:`GradeReport` plus who
    took it, how long it took, and whether that was within the time limit.
    Instructors export these per activity as CSV."""

    id: str
    activity_id: str
    student: str = ""
    score_pct: float = 100.0
    earned_weight: float = 0.0
    total_weight: float = 0.0
    elapsed_s: float | None = None
    within_time: bool | None = None
    graded_at: datetime = Field(default_factory=_now)
    items: list[GradeItem] = Field(default_factory=list)
    exact: bool = True  # NG-N6, see GradeReport.exact


# --- fiber plant / FTTH (NG-FI-01/02/03) ------------------------------------


class FiberKind(str, Enum):
    fiber = "fiber"          # a fiber span: length + attenuation/km
    splitter = "splitter"    # passive 1:N splitter
    splice = "splice"        # fusion splice
    connector = "connector"  # mated connector pair


class GponClass(str, Enum):
    """GPON optical power-budget class → usable loss (dB)."""

    b_plus = "b_plus"   # 28 dB
    c_plus = "c_plus"   # 32 dB
    c2 = "c2"           # 32 dB (kept distinct for labelling)


class FiberElement(_Base):
    """One passive hop in an OLT→ONU path. Loss derives from ``kind`` + params
    (see ``services/fiber.py``); ``loss_db`` overrides the derived value."""

    kind: FiberKind
    length_m: float = 0.0        # fiber only
    atten_db_km: float | None = None  # fiber only; None = G.652.D worst case (see services/fiber.py)
    split_ratio: int = 32        # splitter only (the N in 1:N)
    loss_db: float | None = None  # explicit override for any element
    label: str = ""


class FiberPath(_Base):
    """A GPON distribution path (NG-FI-01): an ordered OLT→ONU chain of passive
    elements, scored against ``gpon_class``'s budget."""

    id: str
    project_id: str
    name: Name
    gpon_class: GponClass = GponClass.c_plus
    elements: list[FiberElement] = Field(default_factory=list)


class FiberPathCreate(_Base):
    project_id: str
    name: Name
    gpon_class: GponClass = GponClass.c_plus
    elements: list[FiberElement] = Field(default_factory=list)


class FiberPathUpdate(_Base):
    name: Name | None = None
    gpon_class: GponClass | None = None
    elements: list[FiberElement] | None = None


class FiberCheck(_Base):
    ok: bool
    reason: str


class LossBudget(_Base):
    """Auto loss budget + GPON sanity checks for one path (NG-FI-02/03)."""

    total_loss_db: float
    budget_db: float
    margin_db: float
    passed: bool
    total_length_m: float
    total_split: int
    checks: list[FiberCheck] = Field(default_factory=list)


class BomItem(_Base):
    """One line of a project bill of materials (NG-FI-04)."""

    category: str
    item: str
    qty: float
    unit: str = ""
    notes: str = ""


# --- wireless / RF planning -------------------------------------------------
class LinkBudgetRequest(_Base):
    """Compute a single point-to-point budget. Either give an explicit
    ``distance_m`` or both endpoint coordinates (then it's derived via
    Haversine)."""

    tx: Radio
    rx: Radio | None = None          # default: symmetric (rx == tx)
    distance_m: float | None = None
    a_lat: float | None = None
    a_lon: float | None = None
    b_lat: float | None = None
    b_lon: float | None = None
    rain_rate_mm_hr: float = 0.0     # ITU-R P.838 rain fade (0 = clear sky)


class LinkBudgetResult(_Base):
    distance_m: float
    fspl_db: float
    rssi_dbm: float
    margin_db: float
    noise_floor_dbm: float
    snr_db: float
    quality: str
    feasible: bool


class WirelessLink(_Base):
    """A planned wireless association between two geo-placed nodes."""

    a_id: str
    b_id: str
    distance_m: float
    fspl_db: float
    rssi_dbm: float
    margin_db: float
    noise_floor_dbm: float
    snr_db: float
    quality: str
    feasible: bool


class CoverageCircle(_Base):
    """Coverage footprint of a serving node, for map rendering."""

    node_id: str
    lat: float
    lon: float
    radius_m: float


class WirelessPlanResult(_Base):
    project_id: str
    links: list[WirelessLink] = Field(default_factory=list)
    coverage: list[CoverageCircle] = Field(default_factory=list)


class CoverageResult(_Base):
    node_id: str
    radius_m: float


# --- propagation model registry (NG-RF-01) ---------------------------------
class PropagationParam(_Base):
    """One tunable parameter a propagation model exposes."""

    name: Name
    default: object
    description: Text = ""
    options: list[str] = Field(default_factory=list)


class PropagationModelInfo(_Base):
    """Registry metadata for a single propagation model."""

    id: str
    name: Name
    freq_min_mhz: float
    freq_max_mhz: float
    dist_min_m: float
    dist_max_m: float
    params: list[PropagationParam] = Field(default_factory=list)
    note: str = ""


class PathLossRequest(_Base):
    """Compute path loss (dB) with a chosen propagation model."""

    # ``model_id`` collides with Pydantic's protected ``model_`` namespace; free
    # it so the field name can match the public API contract.
    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True,
        protected_namespaces=(),
    )

    model_id: str
    distance_m: float = Field(..., gt=0)
    freq_mhz: float = Field(..., gt=0)
    tx_height_m: float = Field(30.0, gt=0)
    rx_height_m: float = Field(1.5, gt=0)
    params: dict[str, object] = Field(default_factory=dict)


class PathLossResult(_Base):
    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True,
        protected_namespaces=(),
    )

    model_id: str
    path_loss_db: float
    distance_m: float
    freq_mhz: float


# --- terrain line-of-sight / Fresnel ---------------------------------------
class ElevationPoint(_Base):
    lat: float
    lon: float
    elevation_m: float
    distance_m: float = 0.0   # distance from the first point along the path


class ElevationProfile(_Base):
    samples: int
    total_distance_m: float
    points: list[ElevationPoint] = Field(default_factory=list)
    # F67: honest terrain provenance. "dem" = real elevation data from the
    # provider; "flat_fallback" = the provider was unreachable and every point
    # was flattened to elevation_m=0 — callers MUST surface this, never treat
    # a flat-fallback result as if it were real terrain.
    terrain_source: Literal["dem", "flat_fallback"] = "dem"


class LosCheckRequest(_Base):
    """Terrain line-of-sight + Fresnel check between two endpoints.

    Supply ``profile`` directly (offline / pre-fetched), or omit it to have the
    server fetch terrain from the elevation provider for the given coordinates.
    """

    a_lat: float = Field(ge=-90, le=90)
    a_lon: float = Field(ge=-180, le=180)
    b_lat: float = Field(ge=-90, le=90)
    b_lon: float = Field(ge=-180, le=180)
    frequency_ghz: float = 5.8
    tx_height_m: float = 10.0
    rx_height_m: float = 5.0
    samples: int = 24
    profile: list[ElevationPoint] | None = None


class LosCheckResult(_Base):
    los_clear: bool
    fresnel_clear: bool
    worst_obstruction_m: float
    min_clearance_ratio: float
    distance_m: float
    k_factor: float = 4.0 / 3.0
    profile: ElevationProfile | None = None


# --- point-to-point link planner (NG-RF-03 / NG-RF-N2a bidirectional) ------
class PtpRadio(_Base):
    """One side's radio for a bidirectional PtP link (NG-RF-N2a). Any field
    left unset falls back to the request's legacy shared value on that side,
    so an old single-direction request still resolves both directions."""

    tx_power_dbm: float | None = None
    gain_dbi: float | None = None
    bandwidth_mhz: float = Field(20.0, gt=0)
    sensitivity_dbm: float | None = None


class PtpRequest(_Base):
    """Plan a point-to-point link between two endpoints.

    Path loss is computed through the propagation registry (NG-RF-01) so the
    chosen ``model_id`` is honoured. LoS/Fresnel reuse the terrain profile:
    supply ``profile`` for offline/deterministic runs, else the server fetches
    it (degrading to flat terrain if the provider is offline).

    ``radio_a``/``radio_b`` (NG-RF-N2a) give each side its own tx power, gain,
    bandwidth and sensitivity for a bidirectional A->B / B->A budget; omit
    either (or both) to fall back to the legacy ``tx_*``/``rx_*`` fields, which
    is what makes an old single-direction request keep working unchanged."""

    # ``model_id`` collides with Pydantic's protected ``model_`` namespace.
    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True,
        protected_namespaces=(),
    )

    a_lat: float = Field(..., ge=-90, le=90)
    a_lon: float = Field(..., ge=-180, le=180)
    b_lat: float = Field(..., ge=-90, le=90)
    b_lon: float = Field(..., ge=-180, le=180)
    freq_mhz: float = Field(..., gt=0)
    tx_power_dbm: float = 20.0
    tx_gain_dbi: float = 0.0
    rx_gain_dbi: float = 0.0
    misc_loss_db: float = 0.0
    rx_sensitivity_dbm: float = -85.0
    tx_height_m: float = Field(10.0, gt=0)
    rx_height_m: float = Field(5.0, gt=0)
    model_id: str = "fspl"
    params: dict[str, object] = Field(default_factory=dict)
    samples: int = Field(24, ge=2, le=256)
    profile: list[ElevationPoint] | None = None
    radio_a: PtpRadio | None = None
    radio_b: PtpRadio | None = None
    # RF-1: rain rate along the whole path (ITU-R P.838); 0.0 = no rain fade,
    # so an old request without this field budgets identically to before.
    rain_rate_mm_hr: float = Field(0.0, ge=0)


class PtpDirectionResult(_Base):
    """One direction of a bidirectional PtP link budget (NG-RF-N2a). Path loss
    itself is direction-agnostic (see ``PtpResult.path_loss_db``) so only the
    per-side radio terms differ here."""

    tx_power_dbm: float
    eirp_dbm: float
    rssi_dbm: float
    noise_floor_dbm: float       # thermal noise at the receiving side's bandwidth
    snr_db: float
    mcs: int | None              # None = below the lowest MCS floor
    modulation: str | None
    throughput_mbps: float
    fade_margin_db: float        # rssi - receiving side's sensitivity


class PtpResult(_Base):
    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True,
        protected_namespaces=(),
    )

    model_id: str
    distance_m: float
    eirp_dbm: float
    path_loss_db: float
    terrain_loss_db: float = 0.0  # ITU-R P.526 diffraction over the profile (free-space model only), in rssi below
    rain_fade_db: float = 0.0    # RF-1: ITU-R P.838 rain attenuation already
                                 # folded into rssi_dbm/fade_margin_db below
    rssi_dbm: float
    fade_margin_db: float        # rssi - rx sensitivity
    los_clear: bool
    fresnel_clear: bool
    worst_obstruction_m: float
    min_clearance_ratio: float
    verdict: str                 # "clear" | "obstructed"
    link_ok: bool                # rssi >= sensitivity AND 60% Fresnel clear
    profile: ElevationProfile | None = None
    # NG-RF-N2a bidirectional budget; always populated (symmetric radios when
    # radio_a/radio_b were not supplied), additive so old responses still
    # decode with these simply present.
    a_to_b: PtpDirectionResult | None = None
    b_to_a: PtpDirectionResult | None = None
    bearing_a_to_b: float | None = None
    bearing_b_to_a: float | None = None
    # What the radio rules of the country say about it (services/radio_rules.py); empty = nothing to report.
    rule_warnings: list[str] = Field(default_factory=list)


# --- coverage raster (NG-RF-02) --------------------------------------------
class CoverageSite(_Base):
    """One transmitter in a coverage study. Radio fields left ``None`` inherit
    the request's ``technology`` preset."""

    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)
    height_m: float = Field(30.0, gt=0)
    tx_power_dbm: float | None = None
    freq_mhz: float | None = None
    tx_gain_dbi: float | None = None
    # As on ``Radio``: without a bearing the antenna radiates all round.
    azimuth_deg: float | None = Field(None, ge=0, lt=360)
    beamwidth_deg: float = Field(65.0, gt=0, le=360)
    beamwidth_v_deg: float = Field(10.0, gt=0, le=180)
    downtilt_deg: float = Field(0.0, ge=-30, le=60)


class CoverageLegendItem(_Base):
    label: str
    min_dbm: float


class CoverageRasterRequest(_Base):
    """Best-server received-signal raster over a bounding box.

    Supply an explicit bbox (all four ``min/max_lat/lon``) OR
    ``center_lat``/``center_lon`` + ``radius_m`` (bbox derived). The grid is
    ``rows × cols`` cells and is capped at ``MAX_COVERAGE_CELLS`` (see
    ``services.wireless``) so the synchronous compute stays within budget."""

    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True,
        protected_namespaces=(),
    )

    sites: list[CoverageSite] = Field(..., min_length=1)
    technology: str = "wifi_5ghz"
    model_id: str = "fspl"
    params: dict[str, object] = Field(default_factory=dict)
    rows: int = Field(32, ge=1)
    cols: int = Field(32, ge=1)
    # bounding box (give these four ...)
    min_lat: float | None = Field(None, ge=-90, le=90)
    min_lon: float | None = Field(None, ge=-180, le=180)
    max_lat: float | None = Field(None, ge=-90, le=90)
    max_lon: float | None = Field(None, ge=-180, le=180)
    # ... or a centre + radius)
    center_lat: float | None = Field(None, ge=-90, le=90)
    center_lon: float | None = Field(None, ge=-180, le=180)
    radius_m: float | None = Field(None, gt=0)
    rx_gain_dbi: float = 0.0
    misc_loss_db: float = 0.0
    rx_height_m: float = Field(1.5, gt=0)
    # Hills between transmitter and cell cost signal (free-space model only: the empirical ones average the ground in).
    terrain: bool = False


class CoverageRasterResult(_Base):
    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True,
        protected_namespaces=(),
    )

    model_id: str
    technology: str
    rows: int
    cols: int
    bounds: dict[str, float]           # min_lat / min_lon / max_lat / max_lon
    values: list[list[float]]          # best-server dBm, row-major (rows × cols)
    legend: list[CoverageLegendItem] = Field(default_factory=list)
    study_key: str                     # deterministic cache key (same in→same out)
    site_count: int
    terrain_source: Literal["dem", "flat_fallback"] | None = None   # None: the ground was not asked for


# --- point-to-multipoint sector planner (NG-RF-04) -------------------------
class PtmpCpe(_Base):
    """One client radio served by a sector. Give either ``lat``/``lon`` (bearing
    + distance derived from the AP) or explicit ``distance_m`` + ``bearing_deg``."""

    id: str
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    distance_m: float | None = Field(None, gt=0)
    bearing_deg: float | None = Field(None, ge=0, lt=360)
    height_m: float = Field(5.0, gt=0)
    rx_gain_dbi: float = 0.0
    misc_loss_db: float = 0.0


class PtmpRequest(_Base):
    """Plan one AP sector serving a set of CPEs (NG-RF-04). Per CPE: in-beam test
    (bearing within azimuth ± beamwidth/2), path loss via the registry, RSSI, an
    MCS from the documented RSSI ladder, and a PHY throughput."""

    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True,
        protected_namespaces=(),
    )

    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)
    height_m: float = Field(30.0, gt=0)
    azimuth_deg: float = Field(..., ge=0, lt=360)     # sector boresight
    beamwidth_deg: float = Field(..., gt=0, le=360)   # full -3 dB width
    downtilt_deg: float = 0.0                         # informational (not modelled)
    freq_mhz: float = Field(..., gt=0)
    bandwidth_mhz: float = Field(20.0, gt=0)
    tx_power_dbm: float = 23.0
    tx_gain_dbi: float = 16.0
    rx_sensitivity_dbm: float = -85.0
    model_id: str = "fspl"
    technology: str | None = None                     # "lte" -> TS 36.213 CQI table; else 802.11 ladder
    params: dict[str, object] = Field(default_factory=dict)
    cpes: list[PtmpCpe] = Field(..., min_length=1)


class PtmpCpeResult(_Base):
    cpe_id: str
    distance_m: float
    bearing_deg: float
    in_beam: bool
    path_loss_db: float
    rssi_dbm: float
    mcs: int | None                    # None = below the lowest MCS floor
    modulation: str | None
    throughput_mbps: float
    served: bool                       # in beam AND rssi ≥ sensitivity AND has an MCS


class PtmpResult(_Base):
    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True,
        protected_namespaces=(),
    )

    model_id: str
    azimuth_deg: float
    beamwidth_deg: float
    freq_mhz: float
    bandwidth_mhz: float
    cpes: list[PtmpCpeResult] = Field(default_factory=list)
    served_count: int
    # sum_phy = contention-free sum of served PHY rates (upper bound); airtime_fair
    # = mean served rate (equal-airtime share of one shared sector medium).
    sum_phy_mbps: float
    airtime_fair_mbps: float
    # What the radio rules of the country say about it (services/radio_rules.py); empty = nothing to report.
    rule_warnings: list[str] = Field(default_factory=list)


# --- auto product selection (NG-RF-05) -------------------------------------
class RadioCandidate(_Base):
    """A candidate radio (a symmetric pair uses the same model both ends). The
    device-types library carries no RF/price specs, so candidates are supplied by
    the caller; wiring specs into that library is a follow-up."""

    name: Name
    tx_power_dbm: float
    antenna_gain_dbi: float
    rx_sensitivity_dbm: float
    cost: float = Field(..., gt=0)     # currency-agnostic; ranks margin-per-cost
    bandwidth_mhz: float = Field(20.0, gt=0)


class ProductSelectRequest(_Base):
    """Rank candidate radio pairs for a required distance + target throughput
    (NG-RF-05). Best link-margin-per-cost first; pass/fail vs the target."""

    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True,
        protected_namespaces=(),
    )

    distance_m: float = Field(..., gt=0)
    freq_mhz: float = Field(..., gt=0)
    target_throughput_mbps: float = Field(..., ge=0)
    model_id: str = "fspl"
    params: dict[str, object] = Field(default_factory=dict)
    tx_height_m: float = Field(30.0, gt=0)
    rx_height_m: float = Field(5.0, gt=0)
    misc_loss_db: float = 0.0
    # Where the link stands, so the radio rules of that country can be checked; without it nothing is said about them.
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    candidates: list[RadioCandidate] = Field(..., min_length=1)


class ProductSelectItem(_Base):
    name: Name
    rssi_dbm: float
    margin_db: float                   # rssi - rx sensitivity
    predicted_throughput_mbps: float
    cost: float
    margin_per_cost: float
    link_closes: bool                  # margin ≥ 0 and an MCS is usable
    meets_target: bool                 # link_closes AND throughput ≥ target
    rule_warnings: list[str] = Field(default_factory=list)   # services/radio_rules.py


class ProductSelectResult(_Base):
    model_config = ConfigDict(
        extra="forbid", use_enum_values=True, validate_default=True,
        protected_namespaces=(),
    )

    distance_m: float
    freq_mhz: float
    target_throughput_mbps: float
    ranked: list[ProductSelectItem] = Field(default_factory=list)


# --- RF study persistence (R4 cross-cutting) --------------------------------

class RfStudyKind(str, Enum):
    coverage = "coverage"
    ptp = "ptp"
    ptmp = "ptmp"
    product_select = "product_select"


class RfStudy(_Base):
    """A saved RF study: the request plus its *computed result*, snapshotted at
    save time. PtP's budget depends on a live elevation-service fetch that can
    drift or go offline later, so re-opening a study must return the stored
    result verbatim (no recompute) for it to "re-open identically"."""

    id: str
    project_id: str
    kind: RfStudyKind
    name: Name = ""
    request: dict = Field(default_factory=dict)
    result: dict = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_now)


class RfStudyCreate(_Base):
    project_id: str
    kind: RfStudyKind
    name: Name = ""
    request: dict = Field(default_factory=dict)
    result: dict = Field(default_factory=dict)


# --- digital twin: drift-diff (NG-TW-03) ------------------------------------

class ImportSnapshot(_Base):
    """Raw config text as imported, keyed by node — one snapshot per node (latest wins)."""

    id: str
    node_id: str
    project_id: str
    vendor: str           # key into configimport.PARSERS
    text: str             # raw config as imported (size-capped at import boundary)
    imported_at: datetime = Field(default_factory=_now)


class DriftReport(_Base):
    """Canonical diff between the last-imported snapshot and the node's current intent."""

    node_id: str
    node_name: str
    has_snapshot: bool
    drifted: bool         # diff non-empty
    diff: str             # unified diff, "" when clean or no snapshot
    imported_at: datetime | None


# --- digital twin: saved what-if scenarios (NG-TW-05) ----------------------

class WhatIfMutation(_Base):
    kind: Literal["link_down", "link_up", "node_down", "node_up"]
    target_id: str


class WhatIfProbe(_Base):
    src: str   # node id
    dst: str   # node id


class WhatIfScenarioCreate(_Base):
    name: Name
    mutations: list[WhatIfMutation] = Field(default_factory=list, max_length=200)
    probes: list[WhatIfProbe] = Field(min_length=1, max_length=50)


class WhatIfScenario(WhatIfScenarioCreate):
    """A named set of link/node up-down changes, re-run on demand against the current twin."""

    id: str
    project_id: str
    created_at: datetime = Field(default_factory=_now)


class WhatIfProbeResult(_Base):
    src: str
    dst: str
    before: bool
    after: bool
    verdict: Literal["unchanged", "broken", "restored", "rerouted"]
    path_before: list[str] = Field(default_factory=list)
    path_after: list[str] = Field(default_factory=list)


class WhatIfRun(_Base):
    """One run's result; returned to the caller, not stored."""

    scenario_id: str
    ran_at: datetime = Field(default_factory=_now)
    results: list[WhatIfProbeResult] = Field(default_factory=list)


# --- digital twin: reported telemetry (NG-TW-04) ----------------------------

_Ref = Annotated[str, StringConstraints(min_length=1, max_length=200)]
_Bps = Annotated[float, Field(ge=0, le=1e15, allow_inf_nan=False)]


class TelemetrySampleIn(_Base):
    """One pushed reading; ``node`` is a node id or name, ``interface`` the port name."""

    node: _Ref
    interface: _Ref
    oper_status: Literal["up", "down"]
    in_bps: _Bps | None = None
    out_bps: _Bps | None = None
    ts: datetime | None = None


class TelemetrySample(_Base):
    """The latest reading of one interface (one per interface, newest ``ts`` wins)."""

    iface_id: str
    project_id: str
    node_id: str
    oper_status: Literal["up", "down"]
    in_bps: float | None = None
    out_bps: float | None = None
    ts: datetime

