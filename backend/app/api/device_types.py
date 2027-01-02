"""Device-type registry endpoints.

Provides a catalog of known device types (AP, CPE, Tower, Switch, Router, …)
that the frontend map-mode uses to populate node-creation palettes and set
sensible defaults. Built-in types are read-only; operators may extend the
registry with custom entries at runtime.

Endpoints
---------
GET    /api/device-types              — list all device types (built-in + pack + custom)
POST   /api/device-types              — add a custom device type
DELETE /api/device-types/{id}         — remove a custom device type (built-ins protected)
POST   /api/device-types/upload-iso   — parse ISO 9660 image and register device type
GET    /api/device-packs              — list device library packs (id, enabled, device_count)
POST   /api/device-packs/{id}/enable  — enable a pack (its devices join GET /device-types)
POST   /api/device-packs/{id}/disable — disable a pack (its devices disappear, no restart)

Device library packs (NG-DL-02 / docs/design/15-DEVICE-LIBRARY-PACKS.md)
--------------------------------------------------------------------------
A pack is a folder under ``network/devices/packs/<pack-id>/`` holding a
``manifest.json`` plus ``devices/*.json`` (schema ``netgeo.device.v2`` —
additive extension of the existing ``netgeo.device.v1`` library schema with
optional ``snmp_oids``/``layout``/``rf``). Packs are scanned and their device
JSON parsed on demand, no import-time filesystem walk, no plugin engine:
enable/disable is just an entry in ``network/devices/packs_enabled.json`` and
takes effect on the next request (:func:`_per_pack_state`).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import struct
import sys
import tempfile
import threading
import time
import zipfile
from functools import lru_cache, wraps
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.services.device_pack_archive import MAX_ARCHIVE, install_archive, validate_glb
from app.store import get_repo
from app.utils.ids import new_id

router = APIRouter(tags=["device-types"])
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class DeviceType(BaseModel):
    id: str
    name: str
    category: str = Field(
        default="custom",
        description="Logical group: wireless, wired, infrastructure, custom, …",
    )
    icon: str | None = Field(
        default=None,
        description="Icon identifier used by the frontend (e.g. 'ap', 'tower')",
    )
    description: str = ""
    builtin: bool = Field(default=False, description="True for read-only built-in types")
    # C-4/Rack#3: optional power + monitoring metadata. Backward-compatible —
    # older catalog entries without these fields remain valid.
    power_watts_idle: float | None = Field(
        default=None, description="Typical idle power draw in watts"
    )
    power_watts_max: float | None = Field(
        default=None, description="Maximum rated power draw in watts"
    )
    # Device console (docs/design/stitch-html/clay/device-console): the PoE
    # budget available to *connected* devices — distinct from this chassis's
    # own typical/max draw above. None when the pack's vendor datasheet never
    # published one (e.g. non-PoE switches) — the console must show "PoE
    # unavailable" for those, never a fabricated number.
    poe_budget_w: float | None = Field(
        default=None, description="Total PoE wattage this device can deliver to connected ports"
    )
    snmp_oids: dict[str, str] | None = Field(
        default=None, description="Named SNMP OIDs for monitoring this device type"
    )
    # Rack faceplate identity (N4): pass-through of the pack JSON's `vendor` /
    # `ports` / `physical` verbatim — no sub-schema, the port shape already
    # varies per pack (poe, pon_standard, band, …) and nothing here validates
    # it beyond "is it there". None for _BUILTIN/custom entries that never had
    # this data; the frontend falls back to its own heuristic in that case.
    vendor: str | None = Field(default=None, description="Manufacturer, from the pack JSON")
    sku: str | None = Field(default=None, description="Exact vendor orderable SKU when the pack publishes one")
    ports: list[dict] | None = Field(
        default=None, description="Port families straight from the pack JSON's ports[]"
    )
    physical: dict | None = Field(
        default=None, description="Rack-unit height / form factor straight from the pack JSON"
    )
    chassis_asset: str | None = Field(default=None, description="Pack-scoped visual asset family")
    nos: list[str] | None = Field(default=None, description="NOS keys the pack device runs, straight from the pack JSON")
    device_class: str | None = Field(
        default=None,
        description="Passive-infrastructure class from the pack JSON's `class` "
                    "(patch-panel-copper, patch-panel-fiber, pdu, cable-manager)",
    )
    # Modular devices (network/devices/packs/MODULES.md): pass-through of the pack
    # JSON's `slots[]` (NIM/line-card/PCIe/OCP/PSU/fan bays). None for fixed-config
    # devices and for the legacy dict-shaped `slots` map.
    slots: list[dict] | None = Field(
        default=None, description="Pluggable slots straight from the pack JSON's slots[]"
    )
    required_fans: int | None = Field(default=None, description="Fans the chassis needs to stay cool; fewer installed -> thermal warning (pack-declared only)")
    # Devices whose PSU is NOT a modelled bay (fixed internal, external adapter, PoE, shelf feed): the pack JSON's `power_supply`
    # note, verbatim ({kind, count, input, rated_w, redundant, note}). None for modular devices and when the pack has none.
    power_supply: dict | None = Field(
        default=None, description="Pack JSON power_supply note for non-modular PSUs (MODULES.md section 2)"
    )
    # Power equipment (MODULES.md "Power sources"): UPS / PDU / ATS / rectifier plant / inverter data, verbatim from the
    # pack JSON. A device with `power_source` gets category "power". None for everything else.
    power_source: dict | None = Field(default=None, description="Pack JSON power_source block (kind, ratings, efficiency, connectors)")
    battery: dict | None = Field(default=None, description="Pack JSON battery block (chemistry, runtime_table, ebm rules)")
    # Load sharing across the device's power supplies (PWR-2a): "1+1" | "active-active" | "active-standby" | "n+1". None = the pack
    # does not say, the feed graph assumes active-active.
    psu_policy: str | None = Field(default=None, description="Pack JSON psu_policy (how several PSUs share the load)")
    # Provenance status ("V" | "UNVERIFIED") of the power figures above, from the
    # pack's field_provenance — the rack power budget never counts UNVERIFIED watts.
    power_provenance: dict[str, str] | None = Field(
        default=None, description="{'typical_w': status, 'max_w': status} when the pack records it"
    )


    size_estimated: bool = Field(default=False, description="The size is not from the maker: kept only to draw the model")
    generic: bool = Field(default=False, description="Vendor-neutral stand-in, not a product: no size, weight or draw")

    # Library facets (UX-BE, UI-1 gaps) — typed, derived from the pack data, never guessed.
    # evidence_tier: V = every provenance field is vendor-primary, Unverified = none is,
    # Mixed = some are or any is secondary (V(2nd)); Core = built-in/custom, no pack provenance.
    evidence_tier: Literal["V", "Mixed", "Unverified", "Core"] = "Core"
    # "unknown" unless the pack states it (`lifecycle_status` backed by a V `field_provenance.lifecycle`).
    lifecycle_status: Literal["current", "eos", "unknown"] = "unknown"
    # 3D model fidelity: verified = dimensions/inventory and positions measured from an official image;
    # spec-verified = dimensions/inventory from the SKU page and positions from a measured same-family sibling.
    fidelity: Literal["preview", "verified", "spec-verified"] = "preview"
    # C-3D13d: how a verified port layout was confirmed (vendor figure, or >=2 independent third-party sources); badge stays "verified"
    verification_tier: Literal["vendor", "third-party"] = "vendor"
    placement: Literal["indoor", "outdoor"] = "indoor"
    # Multilayer switch (pack tags l3 / l3-lite / layer3, or an *-l3 subcategory): the sim forwards IP on its routed ports.
    l3_capable: bool = False


class DeviceTypeCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    category: str = "custom"
    icon: str | None = None
    description: str = ""


# ---------------------------------------------------------------------------
# Built-in catalog  (immutable; returned in every GET response)
# ---------------------------------------------------------------------------

# Generic IF-MIB / RFC1213 OIDs, standard across vendors — enough for basic
# up/down + traffic polling without a per-vendor MIB library.
_IF_MIB_OIDS = {
    "sysUpTime": "1.3.6.1.2.1.1.3.0",
    "ifOperStatus": "1.3.6.1.2.1.2.2.1.8",
    "ifHCInOctets": "1.3.6.1.2.1.31.1.1.1.6",
}

# A built-in type names a kind of device, not a product: nobody publishes its draw, so it states none.
_BUILTIN: list[DeviceType] = [
    DeviceType(id="builtin-ap",      name="Access Point",   category="wireless",        icon="ap",      description="802.11 wireless access point",                builtin=True, snmp_oids=_IF_MIB_OIDS),
    DeviceType(id="builtin-cpe",     name="CPE",            category="wireless",        icon="cpe",     description="Customer-premises equipment (wireless)",       builtin=True, snmp_oids=_IF_MIB_OIDS),
    DeviceType(id="builtin-tower",   name="Tower",          category="wireless",        icon="tower",   description="Cellular / backhaul tower",                   builtin=True, snmp_oids=_IF_MIB_OIDS, placement="outdoor"),
    DeviceType(id="builtin-switch",  name="Switch",         category="wired",           icon="switch",  description="Layer-2 Ethernet switch",                     builtin=True, snmp_oids=_IF_MIB_OIDS),
    DeviceType(id="builtin-router",  name="Router",         category="wired",           icon="router",  description="Layer-3 IP router",                           builtin=True, snmp_oids=_IF_MIB_OIDS),
    DeviceType(id="builtin-olt",     name="OLT",            category="fiber",           icon="olt",     description="Optical Line Terminal (PON/GPON headend)",    builtin=True, snmp_oids=_IF_MIB_OIDS),
    DeviceType(id="builtin-onu",     name="ONU/ONT",        category="fiber",           icon="onu",     description="Optical Network Unit / Terminal (subscriber)", builtin=True, snmp_oids=_IF_MIB_OIDS),
    DeviceType(id="builtin-fw",      name="Firewall",       category="security",        icon="fw",      description="Stateful packet-filter / NGFW",               builtin=True, snmp_oids=_IF_MIB_OIDS),
    DeviceType(id="builtin-server",  name="Server",         category="infrastructure",  icon="server",  description="Physical or virtual server",                  builtin=True, snmp_oids=_IF_MIB_OIDS),
    DeviceType(id="builtin-cloud",   name="Cloud / Internet", category="infrastructure", icon="cloud",  description="Internet gateway / cloud-uplink node",        builtin=True),
]

# Runtime-mutable store for operator-added custom types
_custom: dict[str, DeviceType] = {}


# ---------------------------------------------------------------------------
# Device library packs (drop-in JSON folders, see module docstring)
# ---------------------------------------------------------------------------

# Data-centre leaf/spine/ToR and campus-core roles are L3 platforms (Arista 7050, Nexus 9300, QFX5120 ...) (N-02).
_L3_ROLES = {"leaf", "spine", "dc-tor", "datacenter-spine", "datacenter-core", "campus-core"}

# repo-root/network/devices  (backend/app/api/ -> ../../../network/devices)
_DEVICES_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3])) / "network" / "devices"
_PACKS_DIR = _DEVICES_DIR / "packs"
_PACKS_STATE_FILE = _DEVICES_DIR / "packs_enabled.json"
_USER_PACKS_DIR = Path(os.environ.get("NETGEO_USER_PACKS_DIR") or "~/.config/netgeo/device-packs").expanduser()
_USER_PACKS_STATE_FILE = _USER_PACKS_DIR / "enabled.json"
_GLB_KINDS = {"chassis-glb", "rackmount-accessory-glb", "module-glb"}
_PACKS_LOCK = threading.RLock()  # One process owns the in-memory repository and pack state.

# node.kind -> DeviceType.category, matching the styling _BUILTIN already uses.
# Unknown kinds fall back to the kind string itself — the frontend's category
# color map defaults unknown values to a neutral color, so this never breaks
# rendering.
_KIND_CATEGORY = {
    "router": "wired", "switch": "wired", "ap": "wireless",
    "olt": "fiber", "onu": "fiber",
    "firewall": "security", "server": "infrastructure", "cloud": "infrastructure",
    "patch": "passive", "odf": "passive", "duct": "passive", "pdu": "passive",
}


def _iter_pack_manifests() -> list[tuple[Path, dict]]:
    """Scan ``packs/*/manifest.json``, skipping unreadable/invalid ones."""
    found: list[tuple[Path, dict]] = []
    for manifest_path in sorted(_PACKS_DIR.glob("*/manifest.json")) + sorted(_USER_PACKS_DIR.glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("device pack %s: invalid manifest.json: %s", manifest_path.parent.name, exc)
            continue
        manifest.setdefault("id", manifest_path.parent.name)
        if any(m["id"] == manifest["id"] for _, m in found):  # a stale user copy must not shadow/duplicate the shipped pack (install refuses this id too)
            logger.warning("device pack %s: id %r already shipped, ignoring the user copy", manifest_path.parent, manifest["id"])
            continue
        found.append((manifest_path.parent, manifest))
    return found


def _load_pack_overrides() -> dict[str, bool]:
    """Explicit enable/disable overrides on top of each manifest's default."""
    overrides = {}
    for path in (_PACKS_STATE_FILE, _USER_PACKS_STATE_FILE):
        if path.exists():
            try:
                values = json.loads(path.read_text(encoding="utf-8")).get("overrides", {})
                if path == _USER_PACKS_STATE_FILE:
                    values = {key: value for key, value in values.items()
                              if (_USER_PACKS_DIR / key / "manifest.json").is_file()
                              or (_PACKS_DIR / key / "manifest.json").is_file()}
                overrides.update(values)
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("%s: unreadable, ignoring overrides: %s", path, exc)
    return overrides


def _save_pack_overrides(overrides: dict[str, bool], path: Path | None = None) -> None:
    from app.services.panel import invalidate_catalog

    invalidate_catalog()  # the panel-state catalog caches the enabled packs
    with _PACKS_LOCK:
        path = path or _USER_PACKS_STATE_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=f".{path.name}.",
                                             suffix=".tmp", dir=path.parent, delete=False) as output:
                temporary = Path(output.name)
                output.write(json.dumps({"overrides": overrides}, indent=2) + "\n")
                output.flush()
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _pack_enabled(pack_id: str, manifest: dict, overrides: dict[str, bool]) -> bool:
    return overrides.get(pack_id, bool(manifest.get("enabled_by_default", False)))


def list_packs() -> list[dict]:
    """Every discovered pack's manifest plus its resolved enabled state."""
    overrides = _load_pack_overrides()
    return [
        {**manifest, "enabled": _pack_enabled(manifest["id"], manifest, overrides)}
        for _, manifest in _iter_pack_manifests()
    ]


def _pack_asset_urls(manifest: dict) -> dict[str, dict]:
    """Normalize removable v1 bindings into the existing lazy asset registry."""
    assets = manifest.get("assets", {})
    if isinstance(assets, dict):
        return assets  # bundled/repo pack format
    url = lambda item: f"/api/device-packs/{manifest['id']}/{item['path']}"
    accessory = {a["device_id"]: url(a) for a in assets if a.get("kind") == "rackmount-accessory-glb"}
    return {f"{manifest['id']}:{item['device_id']}":
            {"body": url(item),
             **({"rackmountAccessory": accessory[item["device_id"]]} if item["device_id"] in accessory else {}),
             **({"trademark_pending": True} if item.get("trademark_pending") else {})}
            for item in assets if item.get("kind") == "chassis-glb"}


def _module_asset_urls(manifest: dict) -> dict[str, str]:
    """part number -> URL of the module GLB an installed pack serves (empty for bundled-format packs)."""
    assets = manifest.get("assets", {})
    if isinstance(assets, dict):
        return {}
    return {a["part"]: f"/api/device-packs/{manifest['id']}/{a['path']}" for a in assets if a.get("kind") == "module-glb"}


_OUTDOOR_FORM = re.compile(r"outdoor|pole|mast|strand|radio", re.IGNORECASE)


def _evidence_tier(dev: dict) -> str:
    statuses = {v["status"] for v in (dev.get("field_provenance") or {}).values()
                if isinstance(v, dict) and isinstance(v.get("status"), str)}
    return "V" if statuses == {"V"} else "Unverified" if statuses <= {"UNVERIFIED"} else "Mixed"


def _lifecycle(dev: dict) -> str:
    """Only an explicit pack statement counts. The existing provenance notes were audited: every
    mention of end-of-sale is about a predecessor/other SKU or reads "no end-of-sale notice found",
    which is not a lifecycle statement, so they all stay unknown."""
    status = dev.get("lifecycle_status")
    return status if status in ("current", "eos") else "unknown"


def _placement(dev: dict) -> str:
    form = (dev.get("physical") or {}).get("form_factor") or ""
    return "outdoor" if _OUTDOOR_FORM.search(form) or "outdoor" in (dev.get("tags") or []) else "indoor"


def _device_json_to_type(pack_id: str, dev: dict, manifest: dict | None = None) -> DeviceType:
    kind = dev.get("kind", "custom")
    power = dev.get("power") or {}
    family = f"{pack_id}:{dev['id']}"
    return DeviceType(
        id=f"{pack_id}:{dev['id']}",
        name=dev.get("display_name", dev["id"]),
        category="power" if isinstance(dev.get("power_source"), dict) else _KIND_CATEGORY.get(kind, kind),
        icon=kind,
        description=dev.get("datasheet_note", ""),
        builtin=True,  # read-only, like _BUILTIN — managed via pack enable/disable, not DELETE
        power_watts_idle=power.get("typical_w"),
        power_watts_max=power.get("max_w"),
        poe_budget_w=power.get("poe_budget_w"),
        snmp_oids=dev.get("snmp_oids") or _IF_MIB_OIDS,
        vendor=dev.get("vendor"),
        sku=dev.get("sku"),
        ports=dev.get("ports"),
        nos=dev.get("nos"),
        physical=dev.get("physical"),
        device_class=dev.get("class"),
        chassis_asset=family if manifest and family in _pack_asset_urls(manifest) else None,
        slots=dev["slots"] if isinstance(dev.get("slots"), list) else None,
        required_fans=dev.get("required_fans"),
        power_provenance=_power_provenance(dev),
        power_supply=dev["power_supply"] if isinstance(dev.get("power_supply"), dict) else None,
        evidence_tier=_evidence_tier(dev),
        lifecycle_status=_lifecycle(dev),
        fidelity=dev.get("fidelity") if dev.get("fidelity") in ("verified", "spec-verified") else "preview",
        verification_tier="third-party" if dev.get("verification_tier") == "third-party" else "vendor",
        placement=_placement(dev),
        l3_capable=bool({"l3", "l3-lite", "layer3"} & set(dev.get("tags") or ())) or str(dev.get("subcategory", "")).endswith("l3")
        or str(dev.get("subcategory", "")) in _L3_ROLES,
        power_source=dev["power_source"] if isinstance(dev.get("power_source"), dict) else None,
        battery=dev["battery"] if isinstance(dev.get("battery"), dict) else None,
        psu_policy=dev.get("psu_policy"),
        size_estimated=_size_estimated(dev),
        generic=bool(dev.get("generic")),
    )


def _size_estimated(dev: dict) -> bool:
    physical, prov = dev.get("physical") or {}, dev.get("field_provenance") or {}
    entry = prov.get("dimensions") or prov.get("chassis_dimensions") or prov.get("width_mm") or {}
    return bool(physical.get("width_mm") and entry.get("status") != "V")


def _power_provenance(dev: dict) -> dict[str, str] | None:
    prov = dev.get("field_provenance") or {}
    out = {key: prov[f"power_{key}"]["status"] for key in ("typical_w", "max_w")
           if isinstance(prov.get(f"power_{key}"), dict) and prov[f"power_{key}"].get("status")}
    return out or None


def _per_pack_state(load):
    """Keep the last result of ``load``: one lab build or rack view asks for the catalogue once per device, and parsing
    every pack takes tens of ms. Read again when a pack or the enable state changes, or after 2 s (a file edited in place)."""
    kept: list = []

    @wraps(load)
    def cached():
        paths = (_DEVICES_DIR, _PACKS_DIR, _USER_PACKS_DIR, _PACKS_STATE_FILE, _USER_PACKS_STATE_FILE)
        state = [(p, p.stat().st_mtime_ns if p.exists() else None) for p in paths] + [_load_enabled_pack_devices]  # the loader too: tests swap it
        if not kept or kept[0] != state or time.monotonic() - kept[1] > 2:
            kept[:] = [state, time.monotonic(), load()]
        return kept[2]

    return cached


@_per_pack_state
def _load_enabled_pack_devices() -> list[DeviceType]:
    """Parse ``devices/*.json`` for every currently-enabled pack.

    A disabled pack costs nothing (never parsed).
    """
    overrides = _load_pack_overrides()
    out: list[tuple[bool, str, DeviceType]] = []  # (from a vendor bundle, bare device id, type)
    for pack_dir, manifest in _iter_pack_manifests():
        pack_id = manifest["id"]
        if not _pack_enabled(pack_id, manifest, overrides):
            continue
        for device_file in sorted((pack_dir / "devices").glob("*.json")):
            try:
                data = json.loads(device_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("device pack %s: invalid %s: %s", pack_id, device_file.name, exc)
                continue
            for dev in data.get("devices", []):
                if not dev.get("id") or not dev.get("kind"):
                    logger.warning(
                        "device pack %s: skipping device missing id/kind in %s",
                        pack_id, device_file.name,
                    )
                    continue
                out.append((bool(manifest.get("vendor_bundle")), dev["id"], _device_json_to_type(pack_id, dev, manifest)))
    # Dedupe: a vendor bundle (VB-1) repeats devices of the category packs. A bundle never lists a
    # device id that a non-bundle enabled pack already lists, whatever the load order.
    core = {device_id for bundle, device_id, _ in out if not bundle}
    return [t for bundle, device_id, t in out if not (bundle and device_id in core)]


@lru_cache(maxsize=512)
def _bundle_refs(path: Path, mtime_ns: int) -> tuple[str, tuple[str, ...]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    vendor = doc["vendor"]["id"] if isinstance(doc.get("vendor"), dict) else ""
    return vendor, tuple(doc.get("devices", ()))


def _alias_groups() -> list[frozenset[str]]:
    """Equivalent device ids: ``<pack>:<id>`` (category pack) and ``<vendor>:<id>`` (its vendor bundle).
    Read from the repo bundle manifests and from the index.json of every installed vendor bundle."""
    files = [(f, "") for f in sorted((_DEVICES_DIR / "bundles").glob("*.json")) if f.name not in ("schema.json", "nos_registry.json")]
    files += [(d / "index.json", m["id"]) for d, m in _iter_pack_manifests() if m.get("vendor_bundle")]
    groups = []
    for file, vendor in files:
        try:
            found, refs = _bundle_refs(file, file.stat().st_mtime_ns)
        except (OSError, ValueError, KeyError):
            continue
        groups += [frozenset((ref, f"{vendor or found}:{ref.split(':', 1)[1]}")) for ref in refs if ":" in ref]
    return groups


@_per_pack_state
def device_index() -> dict[str, DeviceType]:
    """Listed pack devices by id, plus the alias of each one: a node saved against ``cisco:<id>`` still
    resolves when the core pack wins the dedupe (and ``<pack>:<id>`` when only the bundle is enabled)."""
    listed = {t.id: t for t in _load_enabled_pack_devices()}
    index = dict(listed)
    for group in _alias_groups():
        live = [listed[i] for i in group if i in listed]
        if len(live) == 1:
            for alias in group:
                index.setdefault(alias, live[0])
    return index


def realias_nodes(nodes: list) -> list:
    """Nodes with `device_type_id` rewritten to the listed id when it is an alias (same device, other namespace)."""
    if not any(n.device_type_id for n in nodes):
        return nodes
    index = device_index()
    return [n.model_copy(update={"device_type_id": index[n.device_type_id].id})
            if n.device_type_id in index and index[n.device_type_id].id != n.device_type_id else n for n in nodes]


@_per_pack_state
def _load_enabled_pack_modules() -> list[dict]:
    """Raw ``modules/*.json`` entries of every enabled pack (MODULES.md), each tagged
    with its ``pack_id``. First definition of a part number wins across packs."""
    overrides = _load_pack_overrides()
    out: list[dict] = []
    seen: set[str] = set()
    for pack_dir, manifest in _iter_pack_manifests():
        if not _pack_enabled(manifest["id"], manifest, overrides):
            continue
        for module_file in sorted((pack_dir / "modules").glob("*.json")):
            try:
                data = json.loads(module_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                logger.warning("device pack %s: invalid %s: %s", manifest["id"], module_file.name, exc)
                continue
            for module in data.get("modules", []):
                if isinstance(module, dict) and module.get("part") and module["part"] not in seen:
                    seen.add(module["part"])
                    out.append({**module, "pack_id": manifest["id"]})
    return out


class DevicePackAsset(BaseModel):
    body: str
    rackmountAccessory: str | None = None
    trademark_pending: bool = False


class DevicePack(BaseModel):
    id: str
    name: str
    version: str = "0.0.0"
    categories: list[str] = []
    device_count: int = 0
    module_count: int = 0   # modules/*.json entries (MODULES.md)
    enabled_by_default: bool = False
    source_note: str = ""
    enabled: bool
    type: str | None = None
    app_compatibility: dict | None = None
    dependencies: list[str] = []
    provenance: list[dict] = []
    licenses: list[dict] = []
    rights_note: str | None = None
    assets: dict[str, DevicePackAsset] = {}
    module_assets: dict[str, str] = {}  # part -> GLB URL, served only while the pack is enabled
    removable: bool = False
    summary: str = ""  # generated from licenses/assets (never hand-written, so it cannot go stale)


def pack_summary(manifest: dict) -> str:
    lic = " + ".join(dict.fromkeys(l["name"] for l in manifest.get("licenses", []) if l.get("name"))) or "license unspecified"
    assets = manifest.get("assets") or []
    pending = any(isinstance(a, dict) and a.get("trademark_pending") for a in (assets.values() if isinstance(assets, dict) else assets))
    return f"{lic} · Geometry by NetGeo from official datasheets · " + ("vendor logo meshes excluded from the license" if pending else "no vendor logos")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/device-types", response_model=list[DeviceType])
async def list_device_types() -> list[DeviceType]:
    """Return all device types: built-ins, then enabled pack devices, then custom."""
    return _BUILTIN + _load_enabled_pack_devices() + list(_custom.values())


@router.get("/device-packs", response_model=list[DevicePack])
async def list_device_packs() -> list[DevicePack]:
    """List every discovered device library pack and its enabled state."""
    overrides = _load_pack_overrides()
    return [DevicePack(**{**manifest, "assets": _pack_asset_urls(manifest), "module_assets": _module_asset_urls(manifest),
                          "summary": pack_summary(manifest), "enabled": _pack_enabled(manifest["id"], manifest, overrides),
                          "removable": pack_dir.is_relative_to(_USER_PACKS_DIR)})
            for pack_dir, manifest in _iter_pack_manifests()]


@router.post("/device-packs/install", response_model=DevicePack, status_code=status.HTTP_201_CREATED)
async def install_device_pack(file: Annotated[UploadFile, File()]) -> DevicePack:
    with tempfile.TemporaryDirectory() as folder:  # Windows cannot reopen a NamedTemporaryFile that is still open
        archive = Path(folder) / "pack.zip"
        size = 0
        with archive.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_ARCHIVE:
                    raise HTTPException(413, "Pack archive exceeds size limit")
                out.write(chunk)
        try:
            with _PACKS_LOCK:
                manifest = install_archive(archive, _USER_PACKS_DIR,
                                           {p["id"] for _, p in _iter_pack_manifests()})
        except (ValueError, TypeError, OSError, zipfile.BadZipFile, UnicodeError, RecursionError) as exc:
            raise HTTPException(400, str(exc)) from exc
    return DevicePack(**{**manifest, "assets": _pack_asset_urls(manifest), "module_assets": _module_asset_urls(manifest),
                         "summary": pack_summary(manifest), "enabled": False, "removable": True})


@router.delete("/device-packs/{pack_id}")
async def uninstall_device_pack(pack_id: str) -> dict:
    with _PACKS_LOCK:
        return _uninstall_device_pack(pack_id)


def _uninstall_device_pack(pack_id: str) -> dict:
    manifests = {m["id"]: (path, m) for path, m in _iter_pack_manifests()}
    if pack_id not in manifests:
        raise HTTPException(404, "Device pack not found")
    path, _ = manifests[pack_id]
    if not path.is_relative_to(_USER_PACKS_DIR):
        raise HTTPException(403, "Bundled packs cannot be uninstalled")
    dependents = [m["id"] for _, m in manifests.values() if pack_id in m.get("dependencies", [])]
    if dependents:
        raise HTTPException(409, f"Required by packs: {', '.join(dependents)}")
    # The current store is MemoryRepository, which reloads saved state.json on
    # startup. This guards all nodes loaded in this process, including persisted
    # projects; a future PostgreSQL repository needs its own reference query.
    repo = get_repo()
    if any(node.device_type_id and node.device_type_id.startswith(pack_id + ":")
           for node in repo._nodes.values()):
        raise HTTPException(409, "Saved projects reference this pack; remove or change those devices first")
    shutil.rmtree(path)
    overrides = _load_pack_overrides()
    overrides.pop(pack_id, None)
    _save_pack_overrides(overrides)
    return {"deleted": pack_id}


@router.get("/device-packs/module-assets", response_model=dict[str, str])
async def device_module_assets() -> dict[str, str]:
    """part -> GLB URL for every module GLB of an installed, enabled pack (the lookup that stands in for
    the frontend's static MODULE_ASSET_URLS). Disabling a pack drops its parts here and 404s the URLs."""
    overrides = _load_pack_overrides()
    return {part: url for path, manifest in _iter_pack_manifests()
            if path.is_relative_to(_USER_PACKS_DIR) and _pack_enabled(manifest["id"], manifest, overrides)
            for part, url in _module_asset_urls(manifest).items()}


@router.get("/device-packs/{pack_id}/assets/{asset_path:path}")
async def device_pack_asset(pack_id: str, asset_path: str) -> Response:
    for path, manifest in _iter_pack_manifests():
        if (manifest["id"] == pack_id and path.is_relative_to(_USER_PACKS_DIR)
                and _pack_enabled(pack_id, manifest, _load_pack_overrides())):
            declared = {entry["path"]: entry for entry in manifest.get("files", [])}
            relative = "assets/" + asset_path
            assets = manifest.get("assets", [])
            if (isinstance(assets, list) and any(a.get("kind") in _GLB_KINDS and a.get("path") == relative for a in assets)
                    and relative in declared and (path / relative).is_file()):
                raw = (path / relative).read_bytes()
                entry = declared[relative]
                if len(raw) == entry["size"] and hashlib.sha256(raw).hexdigest() == entry["sha256"]:
                    try:
                        validate_glb(raw, relative)
                    except ValueError:
                        pass
                    else:
                        return Response(raw, media_type="model/gltf-binary")
    raise HTTPException(404, "Pack asset not found")


@router.post("/device-packs/{pack_id}/enable", response_model=DevicePack)
async def enable_device_pack(pack_id: str) -> DevicePack:
    return _set_pack_enabled(pack_id, True)


@router.post("/device-packs/{pack_id}/disable", response_model=DevicePack)
async def disable_device_pack(pack_id: str) -> DevicePack:
    return _set_pack_enabled(pack_id, False)


def _set_pack_enabled(pack_id: str, enabled: bool) -> DevicePack:
    with _PACKS_LOCK:
        return _set_pack_enabled_locked(pack_id, enabled)


def _set_pack_enabled_locked(pack_id: str, enabled: bool) -> DevicePack:
    manifests = {m["id"]: m for _, m in _iter_pack_manifests()}
    if pack_id not in manifests:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Device pack '{pack_id}' not found.")
    if enabled:
        missing = [dep for dep in manifests[pack_id].get("dependencies", [])
                   if dep not in manifests or not _pack_enabled(dep, manifests[dep], _load_pack_overrides())]
        if missing:
            raise HTTPException(409, f"Enable dependencies first: {', '.join(missing)}")
    else:
        dependents = [m["id"] for m in manifests.values()
                      if pack_id in m.get("dependencies", []) and _pack_enabled(m["id"], m, _load_pack_overrides())]
        if dependents:
            raise HTTPException(409, f"Disable dependent packs first: {', '.join(dependents)}")
    overrides = _load_pack_overrides()
    overrides[pack_id] = enabled
    path = _USER_PACKS_STATE_FILE if (_USER_PACKS_DIR / pack_id).exists() else _PACKS_STATE_FILE
    try:
        _save_pack_overrides(overrides, path)
    except PermissionError:
        # System RPM packs live under root-owned /opt; keep the user's override writable.
        _save_pack_overrides(overrides, _USER_PACKS_STATE_FILE)
    return DevicePack(**{**manifests[pack_id], "assets": _pack_asset_urls(manifests[pack_id]),
                          "module_assets": _module_asset_urls(manifests[pack_id]), "enabled": enabled,
                          "removable": (_USER_PACKS_DIR / pack_id).exists()})


@router.post("/device-types", response_model=DeviceType, status_code=status.HTTP_201_CREATED)
async def create_device_type(body: DeviceTypeCreate) -> DeviceType:
    """Register a new custom device type.

    The name must be unique across built-ins and existing custom types.
    """
    all_names = {dt.name.lower() for dt in _BUILTIN} | {dt.name.lower() for dt in _custom.values()}
    if body.name.lower() in all_names:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A device type named '{body.name}' already exists.",
        )
    dt = DeviceType(
        id=new_id(),
        name=body.name,
        category=body.category,
        icon=body.icon,
        description=body.description,
        builtin=False,
    )
    _custom[dt.id] = dt
    return dt


@router.delete("/device-types/{device_type_id}", status_code=status.HTTP_200_OK)
async def delete_device_type(device_type_id: str) -> dict:
    """Delete a custom device type.

    Built-in types cannot be deleted (returns 403).
    Non-existent IDs return 404.
    """
    # Check built-ins first
    if any(dt.id == device_type_id for dt in _BUILTIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Built-in device types cannot be deleted.",
        )
    if device_type_id not in _custom:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Device type '{device_type_id}' not found.",
        )
    del _custom[device_type_id]
    return {"deleted": device_type_id}


# ---------------------------------------------------------------------------
# ISO 9660 upload — parse label, size, architecture and register device type
# ---------------------------------------------------------------------------

class ISODeviceType(BaseModel):
    """Metadata extracted from an ISO 9660 image."""
    id:            str
    name:          str
    label:         str   = Field(description="ISO 9660 Volume Identifier")
    system_id:     str   = Field(description="ISO 9660 System Identifier field")
    architecture:  str   = Field(description="Inferred CPU architecture (x86_64, arm64, …)")
    size_bytes:    int   = Field(description="Declared image size in bytes")
    size_mb:       float = Field(description="Image size in megabytes (rounded 2 dp)")
    category:      str   = "iso"
    builtin:       bool  = False


# ISO 9660 Primary Volume Descriptor layout
# Absolute file offsets (sector 16 = byte 32768, each sector = 2048 bytes)
_PVD_OFFSET       = 32768   # byte offset of Primary Volume Descriptor in ISO
_PVD_TYPE_OFFSET  = 0       # relative offset: descriptor type (1 byte)
_PVD_ID_OFFSET    = 1       # relative: standard identifier "CD001" (5 bytes)
_PVD_SYS_ID_OFF   = 8       # relative: system identifier (32 bytes)
_PVD_VOL_ID_OFF   = 40      # relative: volume identifier / label (32 bytes)
_PVD_SPACE_OFF    = 80      # relative: volume space size LE+BE (8 bytes)
_PVD_BLOCK_SZ_OFF = 128     # relative: logical block size LE+BE (4 bytes)
_PVD_TYPE_PRIMARY = 1

_MIN_ISO_SIZE = _PVD_OFFSET + 512  # must have at least enough bytes to read PVD


def _parse_iso_9660(data: bytes) -> dict:
    """Extract label, size, and architecture from raw ISO 9660 bytes.

    Reads the Primary Volume Descriptor at byte offset 32768 (sector 16).

    Args:
        data: Raw bytes of the ISO image (at least 33280 bytes required).

    Returns:
        Dict with keys: label, system_id, architecture, size_bytes, size_mb.

    Raises:
        ValueError: If the data is too short or not a valid ISO 9660 image.
    """
    if len(data) < _MIN_ISO_SIZE:
        raise ValueError(
            f"File too small to be a valid ISO 9660 image "
            f"(got {len(data)} bytes, need ≥ {_MIN_ISO_SIZE})"
        )

    pvd = data[_PVD_OFFSET:]

    # Verify PVD signature
    pvd_type = pvd[_PVD_TYPE_OFFSET]
    std_id   = pvd[_PVD_ID_OFFSET: _PVD_ID_OFFSET + 5].decode("ascii", errors="replace")
    if pvd_type != _PVD_TYPE_PRIMARY or std_id != "CD001":
        raise ValueError(
            f"Not a valid ISO 9660 Primary Volume Descriptor "
            f"(type={pvd_type:#x}, id={std_id!r})"
        )

    # System Identifier (32 bytes, a-characters, space-padded)
    system_id = pvd[_PVD_SYS_ID_OFF: _PVD_SYS_ID_OFF + 32].decode(
        "ascii", errors="replace"
    ).strip()

    # Volume Identifier / Label (32 bytes, d-characters, space-padded)
    volume_id = pvd[_PVD_VOL_ID_OFF: _PVD_VOL_ID_OFF + 32].decode(
        "ascii", errors="replace"
    ).strip()

    # Volume Space Size: little-endian 4 bytes at offset 80
    volume_space_size_le = struct.unpack_from("<I", pvd, _PVD_SPACE_OFF)[0]

    # Logical Block Size: little-endian 2 bytes at offset 128
    logical_block_size = struct.unpack_from("<H", pvd, _PVD_BLOCK_SZ_OFF)[0]
    if logical_block_size == 0:
        logical_block_size = 2048  # ISO 9660 standard default

    size_bytes = volume_space_size_le * logical_block_size

    # Infer architecture from system identifier and volume label heuristics
    architecture = _infer_architecture(system_id, volume_id)

    return {
        "label":        volume_id or "UNKNOWN",
        "system_id":    system_id or "",
        "architecture": architecture,
        "size_bytes":   size_bytes,
        "size_mb":      round(size_bytes / (1024 * 1024), 2),
    }


_ARCH_KEYWORDS: list[tuple[list[str], str]] = [
    (["x86_64", "amd64", "x64", "64-bit"],              "x86_64"),
    (["i386", "i686", "x86", "32-bit"],                  "x86"),
    (["arm64", "aarch64", "armv8"],                       "arm64"),
    (["armv7", "armhf", "arm32"],                         "armv7"),
    (["mips64", "mips"],                                  "mips"),
    (["riscv64", "riscv"],                                "riscv64"),
    (["ppc64le", "powerpc", "ppc"],                       "ppc64le"),
    (["s390x"],                                           "s390x"),
]


def _infer_architecture(system_id: str, volume_id: str) -> str:
    """Best-effort architecture inference from ISO identifier strings."""
    combined = (system_id + " " + volume_id).lower()
    for keywords, arch in _ARCH_KEYWORDS:
        for kw in keywords:
            if kw in combined:
                return arch
    return "unknown"


@router.post(
    "/device-types/upload-iso",
    response_model=ISODeviceType,
    status_code=status.HTTP_201_CREATED,
    summary="Upload ISO image and register device type",
    description=(
        "Parse an ISO 9660 disc image (multipart/form-data), extract the "
        "volume label, declared size, and inferred CPU architecture from the "
        "Primary Volume Descriptor, then register the result as a custom "
        "device type in the registry."
    ),
)
async def upload_iso_device_type(
    file: Annotated[UploadFile, File(description="ISO 9660 disc image (.iso)")],
) -> ISODeviceType:
    """Parse ISO 9660 header and register device type from disc image.

    Reads up to the first 2 MB of the file (enough to cover the PVD at
    byte 32 768 plus margin). Registers the extracted metadata as a custom
    device type named after the volume label.

    Returns 400 if the file is not a valid ISO 9660 image.
    Returns 409 if a device type with the same label already exists.
    """
    # Read enough bytes to cover the PVD (sector 16 + slack)
    raw = await file.read(2 * 1024 * 1024)  # 2 MB cap

    try:
        meta = _parse_iso_9660(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid ISO 9660 image: {exc}",
        ) from exc

    label = meta["label"]
    name = label.replace("_", " ").replace("-", " ").title()

    # Collision check against built-ins and existing custom types
    all_names = {dt.name.lower() for dt in _BUILTIN} | {
        dt.name.lower() for dt in _custom.values()
    }
    if name.lower() in all_names:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A device type named '{name}' (from ISO label '{label}') already exists.",
        )

    device_id = new_id()
    iso_dt = ISODeviceType(
        id=device_id,
        name=name,
        label=label,
        system_id=meta["system_id"],
        architecture=meta["architecture"],
        size_bytes=meta["size_bytes"],
        size_mb=meta["size_mb"],
        category="iso",
        builtin=False,
    )

    # Also store a plain DeviceType entry so it appears in the main listing
    _custom[device_id] = DeviceType(
        id=device_id,
        name=name,
        category="iso",
        icon="server",
        description=(
            f"ISO: {label} | arch={meta['architecture']} | "
            f"size={meta['size_mb']} MiB"
        ),
        builtin=False,
    )

    return iso_dt
