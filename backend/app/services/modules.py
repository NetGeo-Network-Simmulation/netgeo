"""Module / transceiver / FRU install rules (network/devices/packs/MODULES.md).

Pure and deterministic: every function takes the device (a ``DeviceType``), the
module catalogue and the node's installed list explicitly and returns new
values, so the rules are testable without the pack loader or the store. The API
layer (``app/api/modules.py``) loads the catalogue, calls these, and persists the
result with a single ``update_node`` (state.json is written atomically there).

Installed module ports become real ``Interface`` entries on the node, so the
topology, config-gen and emulation see them with no further wiring.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.exceptions.base import AppException
from app.models import InstalledModule, Interface, Node
from app.services.device_pack_archive import CAGE_MODULES, SLOT_WIDTHS
from app.services.ifnames import pattern_base
from app.utils.ids import new_id

if TYPE_CHECKING:  # pragma: no cover
    from app.api.device_types import DeviceType


class ModuleError(AppException):
    """Install/remove refused. ``code`` is machine-readable (MODULES.md section 3)."""

    def __init__(self, code: str, message: str, status_code: int = 422):
        super().__init__(message, code=code, status_code=status_code)


class ModuleType(BaseModel):
    """A catalogue entry (``modules/*.json``). Extra descriptive keys pass through."""

    model_config = ConfigDict(extra="allow")

    part: str
    display_name: str = ""
    vendor: str = ""
    category: str
    form_factor: str | None = None
    width: str = "full"
    consumes: int = 1
    lanes: int | None = None               # PCIe lanes of a card (optical lanes, informational, for cage modules)
    speed_mbps: int | None = None          # cage modules
    airflow: str | None = None             # fans
    input: Literal["ac", "dc", "hvdc", "ac-hvdc"] | None = None
    inlet_type: Literal[
        "iec-c14", "iec-c16", "iec-c20", "iec-c22", "dc-ring-lug", "dc-fork-lug",
        "dc-two-hole-lug", "dc-terminal-block", "dc-plug", "dc-dsub", "anderson",
    ] | None = None
    input_voltage: dict | None = None
    ports: list[dict] = Field(default_factory=list)
    power: dict | None = None
    battery: dict | None = None            # battery-module: chemistry, nominal_v, strings (MODULES.md "Power sources")
    power_source: dict | None = None       # power-module: kind, rated_w, efficiency_points
    compatible_hosts: list[str] = Field(default_factory=list)
    incompatible_hosts: list[str] = Field(default_factory=list)
    field_provenance: dict = Field(default_factory=dict)
    pack_id: str | None = None


Catalog = dict[str, ModuleType]

# What each cage family physically takes (step-down). Keys/values are cage tokens.
CAGE_ACCEPTS: dict[str, frozenset[str]] = {
    "sfp": frozenset({"sfp"}),
    "sfp+": frozenset({"sfp+", "sfp"}),
    "sfp28": frozenset({"sfp28", "sfp+", "sfp"}),
    "sfp56": frozenset({"sfp56", "sfp28", "sfp+", "sfp"}),
    "qsfp+": frozenset({"qsfp+"}),
    "qsfp28": frozenset({"qsfp28", "qsfp+"}),
    "qsfp56": frozenset({"qsfp56", "qsfp28", "qsfp+"}),
    "qsfp112": frozenset({"qsfp112", "qsfp56", "qsfp28", "qsfp+"}),
    "qsfp-dd": frozenset({"qsfp-dd", "qsfp56", "qsfp28", "qsfp+"}),
    "osfp": frozenset({"osfp"}),
    "xfp": frozenset({"xfp"}),
}

# Interface.type is the small legacy IfaceType enum; map pack port types onto it.
_NOT_DATA_PORTS = {"console", "usb", "serial", "mini-dp", "voice", "hdmi", "vga"}
_IFACE_TYPE = {"eth": "eth", "sfp": "sfp", "sfp+": "sfp", "sfp28": "sfp28", "qsfp": "qsfp",
               "gpon": "gpon", "wifi": "wifi"}


# --- host / port helpers -----------------------------------------------------
def host_matches(ref: str, device: DeviceType) -> bool:
    kind, _, value = ref.partition(":")
    if ref == "*":
        return True
    if kind == "device":
        return value in (device.id, device.id.split(":", 1)[-1])
    if kind == "vendor":
        return (device.vendor or "").lower() == value.lower()
    if kind == "slot_type":
        return any(s.get("slot_type") == value for s in device.slots or [])
    return False


def check_host(device: DeviceType, module: ModuleType) -> None:
    if any(host_matches(r, device) for r in module.incompatible_hosts):
        raise ModuleError("host_incompatible", f"{module.part} is not supported on {device.name}")
    if module.compatible_hosts and not any(host_matches(r, device) for r in module.compatible_hosts):
        raise ModuleError("host_incompatible", f"{module.part} is not listed for {device.name}")
    have, want = (device.battery or {}).get("nominal_v"), (module.battery or {}).get("nominal_v")
    if module.category == "battery-module" and have and want and have != want:
        raise ModuleError("battery_voltage_mismatch", f"{module.part} is {want} V, {device.name} runs a {have} V string")


def port_names(port: dict, prefix: str) -> list[str]:
    """Interface names of one ``ports[]`` entry; ``{slot}`` -> prefix, ``{n}`` -> base..base+count-1."""
    pattern = port["pattern"].replace("{slot}", prefix)
    if "{n}" not in pattern:
        return [pattern] * (int(port.get("count") or 1) == 1)
    base = int(port.get("base", 0))
    return [pattern.replace("{n}", str(base + i)) for i in range(int(port.get("count") or 1))]


def _pattern_regex(pattern: str) -> re.Pattern:
    return re.compile(r"\d+".join(re.escape(part) for part in pattern.split("{n}")))


def cage_family(port: dict) -> str | None:
    """Cage family of a port def: explicit ``cage``, else derived from the merged legacy
    ``type`` (``sfp`` / ``qsfp`` cover several generations, so speed decides)."""
    if port.get("cage"):
        return port["cage"]
    kind, speed = port.get("type"), int(port.get("speed_mbps") or 0)
    if kind in ("sfp+", "sfp28", "xfp"):
        return kind
    if kind == "sfp":
        return "sfp+" if speed >= 10000 else "sfp"
    if kind == "qsfp":
        return "qsfp+" if speed <= 40000 else "qsfp28" if speed <= 100000 else "qsfp-dd"
    return None


def _slot_prefix(slot: dict) -> str:
    return slot.get("name_prefix") or slot["id"]


def _slot(device: DeviceType, slot_id: str) -> dict:
    for slot in device.slots or []:
        if slot["id"] == slot_id:
            return slot
    raise ModuleError("unknown_slot", f"{device.name} has no slot '{slot_id}'", 404)


def expand_module_ports(module: ModuleType, slot: dict) -> list[dict]:
    """Concrete ports a module provides in ``slot``: name, iface type, speed, cage, licence."""
    out = []
    prefix = _slot_prefix(slot)
    for port in module.ports:
        for name in port_names(port, prefix):
            out.append({"name": name, "type": port.get("type", "eth"),
                        "speed_mbps": int(port.get("speed_mbps") or 1000),
                        "cage": cage_family(port), "license": port.get("license")})
    return out


# --- defaults / occupancy ----------------------------------------------------
def _chain(device: DeviceType, slot: dict, count: int) -> list[str]:
    """``count`` adjacent slot ids starting at ``slot`` (same slot_type + group, declaration order)."""
    same = [s for s in device.slots or []
            if s["slot_type"] == slot["slot_type"] and s.get("group") == slot.get("group")]
    ids = [s["id"] for s in same]
    start = ids.index(slot["id"])
    return ids[start:start + count]


def default_installed(device: DeviceType, catalog: Catalog) -> list[InstalledModule]:
    out = []
    for slot in device.slots or []:
        part = slot.get("default_module")
        if part and part in catalog:
            out.append(InstalledModule(part=part, slot_id=slot["id"],
                                       occupies=_chain(device, slot, catalog[part].consumes)))
    return out


def effective_installed(node: Node, device: DeviceType | None, catalog: Catalog) -> list[InstalledModule]:
    if node.installed_modules is not None:
        return list(node.installed_modules)
    return default_installed(device, catalog) if device else []


def _occupied(installed: list[InstalledModule]) -> dict[str, InstalledModule]:
    return {sid: rec for rec in installed if rec.slot_id for sid in (rec.occupies or [rec.slot_id])}


def adopt_defaults(node: Node, device: DeviceType, catalog: Catalog) -> Node:
    """First touch: record the default modules and stamp ``module_ref`` on the interfaces they own."""
    if node.installed_modules is not None:
        return node
    records = default_installed(device, catalog)
    stamp: dict[str, str] = {}
    for rec in records:
        for port in expand_module_ports(catalog[rec.part], _slot(device, rec.slot_id)):
            stamp[port["name"]] = rec.slot_id
    ifaces = [i.model_copy(update={"module_ref": stamp[i.name]}) if i.name in stamp and not i.module_ref else i
              for i in node.interfaces]
    return node.model_copy(update={"installed_modules": records, "interfaces": ifaces})


# --- hot swap ----------------------------------------------------------------
def slot_hot_swap(device: DeviceType | None, slot_id: str) -> bool | str:
    """``True`` / ``False`` when the pack states it for this slot (vendor evidence), else ``"unknown"``."""
    slot = next((s for s in (device.slots if device else None) or [] if s["id"] == slot_id), None)
    value = (slot or {}).get("hot_swappable", "unknown")
    return value if isinstance(value, bool) else "unknown"


def check_hot_swap(node: Node, device: DeviceType | None, slot_id: str) -> list[str]:
    """Module change in ``slot_id``: refuse on a powered-on node when the slot is known not to be
    hot-swappable; return a warning when it is unknown (allowed, never inferred), nothing otherwise."""
    if node.power_state != "on":
        return []
    state = slot_hot_swap(device, slot_id)
    if state is False:
        raise ModuleError("not_hot_swappable",
                          f"slot '{slot_id}' is not hot-swappable; power {node.name} off first", 409)
    return [f"slot '{slot_id}' hot-swap capability is not verified; {node.name} is powered on"] if state == "unknown" else []


# --- slot install / remove ---------------------------------------------------
def check_slot_install(device: DeviceType, slot: dict, module: ModuleType,
                       installed: list[InstalledModule]) -> list[str]:
    """Raise ``ModuleError`` unless ``module`` fits ``slot``; returns the slot ids it would occupy."""
    check_host(device, module)
    if module.category not in slot["accepts"]:
        raise ModuleError("wrong_category", f"slot '{slot['id']}' takes {', '.join(slot['accepts'])}, not {module.category}")
    if module.form_factor and slot.get("form_factor") and module.form_factor.lower() != slot["form_factor"].lower():
        raise ModuleError("form_factor_mismatch",
                          f"{module.part} is {module.form_factor}, slot '{slot['id']}' is {slot['form_factor']}")
    if SLOT_WIDTHS[module.width] > SLOT_WIDTHS[slot.get("width", "full")]:
        raise ModuleError("width_mismatch", f"{module.part} is {module.width}-width, slot '{slot['id']}' is {slot.get('width', 'full')}")
    if module.lanes and slot.get("lanes") and module.lanes > slot["lanes"]:
        raise ModuleError("lanes_exceeded", f"{module.part} needs x{module.lanes}, slot '{slot['id']}' is x{slot['lanes']}")
    span = _chain(device, slot, module.consumes)
    if len(span) < module.consumes:
        raise ModuleError("consumes_unavailable",
                          f"{module.part} needs {module.consumes} adjacent {slot['slot_type']} slots from '{slot['id']}'")
    taken = _occupied(installed)
    busy = [sid for sid in span if sid in taken]
    if busy:
        raise ModuleError("slot_occupied", f"slot '{busy[0]}' already holds {taken[busy[0]].part}", 409)
    return span


def pick_slot(device: DeviceType, module: ModuleType, installed: list[InstalledModule]) -> dict:
    """First free slot that takes ``module`` (auto-placement when the caller names no slot)."""
    check_host(device, module)
    candidates = [s for s in device.slots or [] if module.category in s["accepts"]]
    for slot in candidates:
        try:
            check_slot_install(device, slot, module, installed)
            return slot
        except ModuleError:
            continue
    if not candidates:
        raise ModuleError("wrong_category", f"{device.name} has no slot for {module.category}")
    code = "psu_bays_full" if module.category == "psu" else "no_free_slot"
    raise ModuleError(code, f"no free {module.category} slot for {module.part} on {device.name}", 409)


def install_module(node: Node, device: DeviceType, catalog: Catalog, part: str,
                   slot_id: str | None = None, licenses: list[str] | None = None) -> Node:
    """Return ``node`` with ``part`` installed (and its ports materialised)."""
    module = catalog.get(part)
    if module is None or module.category in CAGE_MODULES:
        raise ModuleError("unknown_module" if module is None else "wrong_category",
                          f"'{part}' is not a slot module" if module else f"unknown module '{part}'",
                          404 if module is None else 422)
    node = adopt_defaults(node, device, catalog)
    installed = list(node.installed_modules or [])
    slot = _slot(device, slot_id) if slot_id else pick_slot(device, module, installed)
    span = check_slot_install(device, slot, module, installed)
    check_hot_swap(node, device, slot["id"])
    ports = expand_module_ports(module, slot)
    have = {i.name for i in node.interfaces}
    clash = next((p["name"] for p in ports if p["name"] in have), None)
    if clash:
        raise ModuleError("interface_name_conflict", f"interface '{clash}' already exists on {node.name}", 409)
    licenses = licenses or []
    new = [Interface(id=new_id(), node_id=node.id, name=p["name"], type=_IFACE_TYPE.get(p["type"], "eth"),
                     speed=p["speed_mbps"], module_ref=slot["id"], license_gate=p["license"],
                     admin_enabled=not p["license"] or p["license"] in licenses)
           for p in ports]
    record = InstalledModule(part=part, slot_id=slot["id"], occupies=span, licenses=licenses)
    return node.model_copy(update={"installed_modules": installed + [record],
                                   "interfaces": list(node.interfaces) + new})


def remove_module(node: Node, device: DeviceType | None, catalog: Catalog,
                  slot_id: str, cabled: set[str]) -> Node:
    """Return ``node`` without the module in ``slot_id`` (any of its occupied slots)."""
    if device is not None:
        node = adopt_defaults(node, device, catalog)
    installed = list(node.installed_modules or [])
    record = _occupied(installed).get(slot_id)
    if record is None:
        raise ModuleError("not_installed", f"slot '{slot_id}' is empty", 404)
    check_hot_swap(node, device, record.slot_id)
    owned = [i for i in node.interfaces if i.module_ref == record.slot_id]
    used = next((i.name for i in owned if i.peer_link_id or i.id in cabled), None)
    if used:
        raise ModuleError("ports_in_use", f"interface '{used}' is cabled; remove its link first", 409)
    gone = {i.name for i in owned}
    # transceivers sitting in the removed module's cages go with them
    installed = [r for r in installed if r is not record and not (r.port and r.port in gone)]
    return node.model_copy(update={"installed_modules": installed,
                                   "interfaces": [i for i in node.interfaces if i.module_ref != record.slot_id]})


# --- transceivers ------------------------------------------------------------
def fixed_port(device: DeviceType | None, name: str) -> dict | None:
    """Chassis (non-module) port group of ``device`` that interface ``name`` belongs to."""
    for port in (device.ports if device else None) or []:
        pat = port.get("pattern") or port.get("name") or ""
        if _pattern_regex(pat).fullmatch(name):
            return port
    return None


def resolve_port(node: Node, device: DeviceType | None, catalog: Catalog, name: str) -> dict | None:
    """Port definition (type, speed_mbps, cage) behind interface ``name``, from its owner."""
    iface = next((i for i in node.interfaces if i.name == name), None)
    if iface is None:
        return None
    if iface.module_ref:
        rec = next((r for r in node.installed_modules or [] if r.slot_id == iface.module_ref), None)
        mod = catalog.get(rec.part) if rec else None
        if mod and device:
            return next((p for p in expand_module_ports(mod, _slot(device, rec.slot_id)) if p["name"] == name), None)
        return None
    port = fixed_port(device, name)
    return {**port, "cage": cage_family(port)} if port else None


def check_cage(node: Node, device: DeviceType, catalog: Catalog, port: str, module: ModuleType) -> dict:
    """Raise unless ``module`` fits the cage behind interface ``port``; returns the port def."""
    check_host(device, module)
    if not any(i.name == port for i in node.interfaces):
        raise ModuleError("unknown_port", f"{node.name} has no interface '{port}'", 404)
    pdef = resolve_port(node, device, catalog, port)
    family = pdef and (pdef.get("cage") or cage_family(pdef))
    if not family:
        raise ModuleError("not_a_cage", f"interface '{port}' is not a pluggable cage")
    if module.form_factor not in CAGE_ACCEPTS[family]:
        raise ModuleError("cage_mismatch", f"{module.part} ({module.form_factor}) does not fit a {family} cage")
    if (module.speed_mbps or 0) > int(pdef.get("speed_mbps") or 0):
        raise ModuleError("speed_exceeds_cage",
                          f"{module.part} runs {module.speed_mbps} Mbps, the cage is rated {pdef.get('speed_mbps')} Mbps")
    return pdef


def install_transceiver(node: Node, device: DeviceType, catalog: Catalog, part: str, port: str) -> Node:
    module = catalog.get(part)
    if module is None:
        raise ModuleError("unknown_module", f"unknown module '{part}'", 404)
    if module.category not in CAGE_MODULES:
        raise ModuleError("wrong_category", f"'{part}' is a {module.category}, not a transceiver/DAC/AOC")
    node = adopt_defaults(node, device, catalog)
    installed = list(node.installed_modules or [])
    check_cage(node, device, catalog, port, module)
    if any(r.port == port for r in installed):
        raise ModuleError("port_occupied", f"cage '{port}' already holds a transceiver", 409)
    prev = next(i.speed for i in node.interfaces if i.name == port)
    ifaces = [i.model_copy(update={"speed": module.speed_mbps}) if i.name == port else i for i in node.interfaces]
    return node.model_copy(update={"installed_modules": installed + [InstalledModule(part=part, port=port, prev_speed=prev)],
                                   "interfaces": ifaces})


def remove_transceiver(node: Node, device: DeviceType | None, catalog: Catalog, port: str) -> Node:
    if device is not None:
        node = adopt_defaults(node, device, catalog)
    installed = list(node.installed_modules or [])
    record = next((r for r in installed if r.port == port), None)
    if record is None:
        raise ModuleError("not_installed", f"cage '{port}' is empty", 404)
    ifaces = [i.model_copy(update={"speed": record.prev_speed}) if i.name == port and record.prev_speed else i
              for i in node.interfaces]
    return node.model_copy(update={"installed_modules": [r for r in installed if r is not record], "interfaces": ifaces})


# --- queries (UI) ------------------------------------------------------------
def blank_node(device: DeviceType, catalog: Catalog | None = None) -> Node:
    """A node-shaped stand-in for a bare device type (library view): the chassis ports as interfaces
    and every slot empty, so the node-scoped rules above apply unchanged without a real node.
    With ``catalog`` (fresh node creation) slots flagged ``nm`` also contribute their default module's ports."""
    ifaces: list[Interface] = []
    nm_ports = [p for sl in device.slots or [] if sl.get("nm") and catalog and sl.get("default_module") in catalog
                for p in expand_module_ports(catalog[sl["default_module"]], sl)]
    for port in [*(device.ports or []), *({"pattern": p["name"], "type": p["type"], "speed_mbps": p["speed_mbps"]} for p in nm_ports)]:
        pattern = port.get("pattern") or port.get("name")
        if port.get("type") in _NOT_DATA_PORTS:  # console/usb are not interfaces of the node
            continue
        for name in port_names({**port, "pattern": pattern, "base": int(port.get("base", pattern_base(pattern)))}, "") if pattern else []:
            ifaces.append(Interface(id=f"{device.id}/{name}", node_id=device.id, name=name,
                                    type=_IFACE_TYPE.get(port.get("type", "eth"), "eth"),
                                    speed=int(port.get("speed_mbps") or 1000)))
    return Node(id=device.id, project_id="", name=device.name, device_type_id=device.id,
                interfaces=ifaces, installed_modules=[])



def compatible_modules(node: Node, device: DeviceType, catalog: Catalog, *, slot_id: str | None = None,
                       port: str | None = None, include_incompatible: bool = False) -> list[dict]:
    """Catalogue entries that fit ``slot_id`` or cage ``port`` (``{module, ok, code?}`` rows)."""
    node = adopt_defaults(node, device, catalog)
    installed = list(node.installed_modules or [])
    rows = []
    for module in sorted(catalog.values(), key=lambda m: m.part):
        try:
            if port is not None:
                if module.category not in CAGE_MODULES:
                    continue
                check_cage(node, device, catalog, port, module)
            else:
                if module.category in CAGE_MODULES:
                    continue
                check_slot_install(device, _slot(device, slot_id), module, installed)
            rows.append({"module": module, "ok": True})
        except ModuleError as exc:
            if exc.code in ("unknown_slot", "unknown_port"):
                raise
            if include_incompatible and exc.code != "wrong_category":
                rows.append({"module": module, "ok": False, "code": exc.code, "reason": exc.message})
    return rows


def power_health(node: Node, device: DeviceType | None, catalog: Catalog) -> dict:
    """Power verdict from the installed PSUs/fans: 0 PSUs -> ``no_power``, 1 of >=2 bays -> ``not_redundant``,
    else ``ok`` (``n/a`` for a chassis with no PSU bay). Fans warn only when the pack declares ``required_fans``."""
    slots = (device.slots if device else None) or []
    installed = effective_installed(node, device, catalog)
    count = lambda cat: sum(1 for r in installed if r.slot_id and (catalog.get(r.part) and catalog[r.part].category == cat))
    bays, psus = sum(1 for s in slots if "psu" in s["accepts"]), count("psu")
    psu = "n/a" if not bays else "no_power" if not psus else "not_redundant" if psus < 2 <= bays else "ok"
    need = int(device.required_fans or 0) if device else 0
    fans = count("fan")
    warnings = ([f"No PSU installed: {node.name} has no power"] if psu == "no_power" else
                [f"Not redundant: 1 of {bays} PSUs installed"] if psu == "not_redundant" else [])
    if need and fans < need:
        warnings.append(f"Thermal warning: {fans} of {need} required fans installed")
    return {"psu_bays": bays, "psu_installed": psus, "psu_state": psu, "fans_installed": fans, "fans_required": need or None,
            "powered": psu != "no_power", "thermal_warning": bool(need and fans < need), "warnings": warnings}


def node_state(node: Node, device: DeviceType | None, catalog: Catalog) -> dict:
    """Slots (with occupant), cages (with transceiver) and warnings for the module UI."""
    if device is None:
        return {"slots": [], "cages": [], "installed_modules": [], "warnings": []}
    node = adopt_defaults(node, device, catalog)
    installed = list(node.installed_modules or [])
    taken = _occupied(installed)
    slots, warnings = [], []
    for slot in device.slots or []:
        rec = taken.get(slot["id"])
        row = {**slot, "state": "empty", "part": None, "consumed_by": None,
               "hot_swappable": slot_hot_swap(device, slot["id"])}
        if rec:
            row.update(part=rec.part, state="installed" if rec.slot_id == slot["id"] else "consumed",
                       consumed_by=None if rec.slot_id == slot["id"] else rec.slot_id)
            row["missing_from_catalog"] = rec.part not in catalog
        elif slot.get("must_be_filled"):
            warnings.append(f"slot '{slot['id']}' must be filled" + (f" (install {slot['blank_part']})" if slot.get("blank_part") else ""))
        slots.append(row)
    by_port = {r.port: r for r in installed if r.port}
    cages = []
    for iface in node.interfaces:
        pdef = resolve_port(node, device, catalog, iface.name)
        family = pdef and (pdef.get("cage") or cage_family(pdef))
        if family:
            rec = by_port.get(iface.name)
            cages.append({"port": iface.name, "cage": family, "speed_mbps": iface.speed,
                          "max_speed_mbps": pdef.get("speed_mbps"), "part": rec.part if rec else None})
    health = power_health(node, device, catalog)
    return {"slots": slots, "cages": cages, "installed_modules": installed,
            "warnings": warnings + health["warnings"], "power": health}
