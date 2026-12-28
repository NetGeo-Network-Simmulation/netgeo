"""Validation and staged installation of removable device packs."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
import zipfile
from itertools import pairwise
from pathlib import Path

from app.core.config import APP_VERSION
from app.services.power_source import PSU_POLICIES

_ID = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
_TYPES = {"core", "vendor", "accessory", "nos"}
_PORT_TYPES = {"eth", "sfp", "sfp+", "sfp28", "qsfp", "wifi", "gpon", "serial", "console", "xfp", "voice",
               # passive rack infrastructure (passive pack)
               "lc", "fiber-port", "c13", "c20",
               # auxiliary front/rear connectors (firewall/server packs)
               "usb", "vga", "mini-dp"}
# --- slots / modules (network/devices/packs/MODULES.md) ------------------------
_SLOT_ID = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+/=-]{0,63}$")
_HOST_REF = re.compile(r"^(?:\*|device:[a-z0-9-]+(?::[a-z0-9-]+)?|slot_type:[a-z0-9-]+|vendor:\S.*)$")
SLOT_WIDTHS = {"half": 1, "full": 2, "double": 4}
_SLOT_POSITIONS = {"front", "rear", "top", "side", "internal"}
MODULE_CATEGORIES = {"nim", "hwic", "pim", "sm", "netmodule", "linecard", "rsp", "mpa", "pon-board",
                     "nic-pcie", "nic-ocp", "transceiver", "dac", "aoc", "psu", "fan", "blank",
                     # Catalogue/visual accessories. These are not slot-installable modules; their
                     # compatibility and exact SKU facts still belong in the same pack inventory.
                     "cable-accessory", "rack-accessory",
                     # power equipment (PWR-1): battery cartridge/EBM, rectifier/power module, network-management card
                     "battery-module", "power-module", "nmc"}
CAGE_MODULES = {"transceiver", "dac", "aoc"}
CAGE_FAMILIES = {"sfp", "sfp+", "sfp28", "sfp56", "qsfp+", "qsfp28", "qsfp56", "qsfp112", "qsfp-dd", "osfp", "xfp"}
_PROVENANCE_STATUS = {"V", "UNVERIFIED"}
# --- power-source schema v1 (MODULES.md "Power sources") ---------------------------------------------------------
POWER_KINDS = {"ups", "pdu", "ats", "rectifier-plant", "inverter", "battery", "dc-pdu"}
POWER_MODULE_KINDS = {"ups", "rectifier", "inverter"}
UPS_TOPOLOGIES = {"VFD", "VI", "VFI"}                      # IEC 62040-3 classification
BATTERY_CHEMISTRIES = {"vrla-agm", "vrla-gel", "lfp", "nmc", "nizn", "other"}
_DEVICE_STATUS = _PROVENANCE_STATUS | {"V(2nd)"}
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_UNPACKED = 128 * 1024 * 1024


_SAFE_SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._+-]*")
_WINDOWS_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.IGNORECASE)


def _safe_path(name: str) -> bool:
    """Archive member names: plain segments only. The allow-list excludes ``:``
    (NTFS alternate data streams, drive letters), backslashes, control and
    non-ASCII characters; Windows device names and trailing dots are refused."""
    return bool(name) and all(
        _SAFE_SEGMENT.fullmatch(part) and not part.endswith(".") and not _WINDOWS_RESERVED.match(part)
        for part in name.split("/")
    )


def _check_ports(ports: object, bad, *, module: bool = False) -> None:
    if not isinstance(ports, list):
        bad("ports must be a list")
        return
    for port in ports:
        if not isinstance(port, dict):
            bad("port must be an object")
            continue
        if not (port.get("pattern") or port.get("name")):
            bad("port without pattern/name")
        if port.get("type") and (not isinstance(port["type"], str) or port["type"] not in _PORT_TYPES):
            bad(f"unknown port type '{port['type']}'")
        if "count" in port and (not isinstance(port["count"], int) or isinstance(port["count"], bool) or port["count"] < 1):
            bad(f"bad port count {port.get('count')!r}")
        if port.get("cage") is not None and port["cage"] not in CAGE_FAMILIES:
            bad(f"unknown cage family {port['cage']!r}")
        if port.get("auto_mdix") is not None and not isinstance(port["auto_mdix"], bool):
            bad(f"auto_mdix must be true/false, got {port['auto_mdix']!r}")
        if module:
            if not isinstance(port.get("pattern"), str):
                bad("module port needs a pattern")
            if "base" in port and (not isinstance(port["base"], int) or isinstance(port["base"], bool) or port["base"] < 0):
                bad(f"bad port base {port['base']!r}")
            if port.get("license") is not None and not (isinstance(port["license"], str) and port["license"].strip()):
                bad("port license must be a non-empty string")


def _positive(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _check_slots(dev: dict, bad) -> None:
    """Optional ``slots[]`` on a device (additive; absent = fixed-config device)."""
    slots = dev.get("slots")
    if slots is None or isinstance(slots, dict):
        return  # absent, or the legacy ad hoc slot map (huawei-ma5800-x2) - ignored
    if not isinstance(slots, list):
        bad("slots must be a list")
        return
    seen: set[str] = set()
    for slot in slots:
        if not isinstance(slot, dict):
            bad("slot must be an object")
            continue
        sid = slot.get("id")
        if not isinstance(sid, str) or not _SLOT_ID.fullmatch(sid):
            bad(f"invalid slot id {sid!r}")
        elif sid in seen:
            bad(f"duplicate slot id '{sid}'")
        else:
            seen.add(sid)
        if not isinstance(slot.get("slot_type"), str) or not slot["slot_type"].strip():
            bad(f"slot '{sid}': slot_type required")
        if slot.get("width", "full") not in SLOT_WIDTHS:
            bad(f"slot '{sid}': bad width {slot.get('width')!r}")
        if slot.get("position") is not None and slot["position"] not in _SLOT_POSITIONS:
            bad(f"slot '{sid}': bad position {slot['position']!r}")
        accepts = slot.get("accepts")
        if (not isinstance(accepts, list) or not accepts
                or any(a not in MODULE_CATEGORIES for a in accepts)):
            bad(f"slot '{sid}': accepts must be a non-empty list of module categories")
        for key in ("name_prefix", "form_factor", "group", "default_module", "blank_part"):
            if key in slot and not (isinstance(slot[key], str) and slot[key].strip()):
                bad(f"slot '{sid}': {key} must be a non-empty string")
        if "lanes" in slot and not (isinstance(slot["lanes"], int) and not isinstance(slot["lanes"], bool) and slot["lanes"] > 0):
            bad(f"slot '{sid}': lanes must be int > 0")
        if "must_be_filled" in slot and not isinstance(slot["must_be_filled"], bool):
            bad(f"slot '{sid}': must_be_filled must be bool")
        hot = slot.get("hot_swappable", "unknown")
        if not (isinstance(hot, bool) or hot == "unknown"):
            bad(f"slot '{sid}': hot_swappable must be true, false or 'unknown'")


PSU_INPUTS = {"ac", "dc", "hvdc", "ac-hvdc"}


def _unverified_power(module: dict) -> bool:
    entry = (module.get("field_provenance") or {}).get("power")
    return isinstance(entry, dict) and entry.get("status") == "UNVERIFIED"


def _unverified(owner: dict, key: str) -> bool:
    entry = (owner.get("field_provenance") or {}).get(key)
    return isinstance(entry, dict) and entry.get("status") == "UNVERIFIED"


def _num(value: object, *, lo: float = 0, hi: float | None = None) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool) and value > lo
            and (hi is None or value <= hi))


def _check_power_source(ps: object, bad, *, kinds: set[str]) -> None:
    """Optional ``power_source`` block (device or power-module): kind, topology, ratings, efficiency points, connectors."""
    if not isinstance(ps, dict):
        bad("power_source must be an object")
        return
    if ps.get("kind") not in kinds:
        bad(f"power_source.kind must be one of {sorted(kinds)}")
    if ps.get("topology_iec62040_3") is not None and ps["topology_iec62040_3"] not in UPS_TOPOLOGIES:
        bad(f"power_source.topology_iec62040_3 must be one of {sorted(UPS_TOPOLOGIES)}")
    for key in ("rated_va", "rated_w", "heat_btu_h"):
        if ps.get(key) is not None and not _num(ps[key]):
            bad(f"power_source.{key} must be > 0 or null")
    if ps.get("idle_loss_w") is not None and not _num(ps["idle_loss_w"], lo=-1e-9):
        bad("power_source.idle_loss_w must be >= 0 or null")
    if ps.get("pf_out") is not None and not _num(ps["pf_out"], hi=1):
        bad("power_source.pf_out must be in (0, 1]")
    for key in ("phases_in", "phases_out"):
        if ps.get(key) is not None and ps[key] not in (1, 3):
            bad(f"power_source.{key} must be 1 or 3")
    points = ps.get("efficiency_points")
    if points is not None:
        if not isinstance(points, list) or not points:
            bad("power_source.efficiency_points must be a non-empty list")
        else:
            for pt in points:
                # a vendor "up to X %" has no load: load_pct is null and basis is "peak"
                peak = isinstance(pt, dict) and pt.get("load_pct") is None and pt.get("basis") == "peak"
                if not (isinstance(pt, dict) and (peak or _num(pt.get("load_pct"), lo=-1e-9, hi=200)) and _num(pt.get("eta"), hi=1)):
                    bad(f"bad efficiency point {pt!r} (load_pct 0..200 or null with basis peak, eta in (0,1])")
    banks = ps.get("banks")
    bank_ids: set[str] = set()
    if banks is not None:
        if not isinstance(banks, list):
            bad("power_source.banks must be a list")
        else:
            for bank in banks:
                if not (isinstance(bank, dict) and isinstance(bank.get("id"), str) and _num(bank.get("breaker_a"))):
                    bad(f"bad bank {bank!r} (id, breaker_a)")
                else:
                    bank_ids.add(bank["id"])
    for key in ("inlets", "outlets"):
        rows = ps.get(key)
        if rows is None:
            continue
        if not isinstance(rows, list):
            bad(f"power_source.{key} must be a list")
            continue
        for row in rows:
            if not (isinstance(row, dict) and isinstance(row.get("type"), str) and row["type"].strip()
                    and isinstance(row.get("count"), int) and not isinstance(row["count"], bool) and row["count"] >= 1):
                bad(f"bad {key} row {row!r} (type, count >= 1)")
                continue
            if row.get("rating_a") is not None and not _num(row["rating_a"]):
                bad(f"{key} rating_a must be > 0")
            if row.get("bank") is not None and row["bank"] not in bank_ids:
                bad(f"{key} bank {row['bank']!r} is not declared in banks[]")


def _check_battery(owner: dict, bad) -> None:
    """Optional ``battery`` block (UPS device or battery-module): chemistry, string, vendor runtime table, EBM rules."""
    b = owner.get("battery")
    if not isinstance(b, dict):
        bad("battery must be an object")
        return
    if b.get("chemistry") not in BATTERY_CHEMISTRIES:
        bad(f"battery.chemistry must be one of {sorted(BATTERY_CHEMISTRIES)}")
    if b.get("nominal_v") is None:
        if not _unverified(owner, "battery"):
            bad("battery.nominal_v is null only together with field_provenance.battery UNVERIFIED")
    elif not _num(b["nominal_v"]):
        bad("battery.nominal_v must be > 0")
    for key in ("ah", "design_life_y", "recharge_h_to_90", "charge_w", "low_batt_warn_min"):
        if b.get(key) is not None and not _num(b[key]):
            bad(f"battery.{key} must be > 0")
    if b.get("strings") is not None and not (isinstance(b["strings"], int) and not isinstance(b["strings"], bool)
                                             and b["strings"] >= 1):
        bad("battery.strings must be int >= 1")
    table = b.get("runtime_table")
    if table is not None:
        if not isinstance(table, dict) or not table:
            bad("battery.runtime_table must be {ebm_count: [[load_pct, minutes], ...]}")
        else:
            for count, rows in table.items():
                ok = (isinstance(count, str) and count.isdigit() and isinstance(rows, list) and len(rows) >= 2
                      and all(isinstance(r, list) and len(r) == 2 and _num(r[0], hi=200) and _num(r[1]) for r in rows))
                if ok:
                    loads, mins = [r[0] for r in rows], [r[1] for r in rows]
                    ok = loads == sorted(set(loads)) and all(a >= c for a, c in pairwise(mins))
                if not ok:
                    bad(f"battery.runtime_table[{count!r}] needs >= 2 rows, load_pct strictly rising, minutes not rising")
    ebm = b.get("ebm")
    if ebm is not None:
        if not (isinstance(ebm, dict) and isinstance(ebm.get("pn"), list) and ebm["pn"]
                and all(isinstance(x, str) and _PART.fullmatch(x) for x in ebm["pn"])
                and isinstance(ebm.get("max"), int) and not isinstance(ebm["max"], bool) and ebm["max"] >= 1):
            bad("battery.ebm needs pn[] (part numbers) and max >= 1")
        elif isinstance(owner.get("slots"), list):
            n = sum(1 for s in owner["slots"] if isinstance(s, dict) and s.get("slot_type") == "ebm")
            if n != ebm["max"]:
                bad(f"battery.ebm.max {ebm['max']} != {n} slots of slot_type 'ebm'")


def _check_hosts(module: dict, bad) -> None:
    for key in ("compatible_hosts", "incompatible_hosts"):
        refs = module.get(key)
        if refs is None:
            continue
        if not isinstance(refs, list) or any(not isinstance(r, str) or not _HOST_REF.fullmatch(r) for r in refs):
            bad(f"{key} must be a list of 'device:<id>' | 'slot_type:<t>' | 'vendor:<v>' | '*'")


def check_module(pack_id: str, fname: str, module: object, findings: list[str]) -> None:
    """Structural checks for one ``modules/*.json`` entry (MODULES.md)."""
    label = module.get("part", "?") if isinstance(module, dict) else "?"
    def bad(message: str) -> None:
        findings.append(f"{pack_id}/{fname}: module {label}: {message}")
    if not isinstance(module, dict):
        bad("module must be an object")
        return
    if not isinstance(module.get("part"), str) or not _PART.fullmatch(module["part"]):
        bad("invalid part number")
    for key in ("display_name", "vendor"):
        if not isinstance(module.get(key), str) or not module[key].strip():
            bad(f"missing required field '{key}'")
    category = module.get("category")
    if category not in MODULE_CATEGORIES:
        bad(f"unknown category {category!r}")
    if module.get("width", "full") not in SLOT_WIDTHS:
        bad(f"bad width {module.get('width')!r}")
    if "consumes" in module and not (isinstance(module["consumes"], int) and not isinstance(module["consumes"], bool)
                                     and 1 <= module["consumes"] <= 8):
        bad("consumes must be int 1..8")
    if "form_factor" in module and not (isinstance(module["form_factor"], str) and module["form_factor"].strip()):
        bad("form_factor must be a non-empty string")
    _check_ports(module.get("ports", []), bad, module=True)
    if category in CAGE_MODULES:
        if module.get("form_factor") not in CAGE_FAMILIES:
            bad("transceiver form_factor must be a cage family")
        if not _positive(module.get("speed_mbps")):
            bad("transceiver speed_mbps required")
        if module.get("ports"):
            bad("transceivers do not provide ports")
    power = module.get("power")
    if power is not None:
        if not isinstance(power, dict):
            bad("power must be an object")
        else:
            for key in ("typical_w", "max_w", "rated_w"):
                if power.get(key) is not None and not _positive(power[key]):
                    bad(f"power.{key} must be > 0 or null")
            if category == "psu" and not _positive(power.get("rated_w")) and not (
                    "rated_w" in power and _unverified_power(module)):
                # a rating the vendor does not publish is an explicit null with UNVERIFIED power provenance, never a guess
                bad("psu needs power.rated_w")
            if power.get("efficiency") is not None and not (isinstance(power["efficiency"], (int, float))
                                                            and 0 < power["efficiency"] <= 1):
                bad("power.efficiency must be in (0, 1]")
    elif category == "psu":
        bad("psu needs power.rated_w")
    if module.get("airflow") is not None and module["airflow"] not in ("front-to-back", "back-to-front", "side"):
        bad("airflow must be front-to-back | back-to-front | side")
    if module.get("input") is not None and module["input"] not in PSU_INPUTS:
        bad(f"input must be one of {sorted(PSU_INPUTS)}")
    _check_hosts(module, bad)
    if category == "battery-module":
        _check_battery(module, bad)
    elif module.get("battery") is not None:
        bad("battery block belongs on battery-module")
    if category == "power-module":
        if module.get("power_source") is None:
            bad("power-module needs a power_source block")
        else:
            _check_power_source(module["power_source"], bad, kinds=POWER_MODULE_KINDS)
    elif module.get("power_source") is not None:
        bad("power_source block belongs on power-module")
    provenance = module.get("field_provenance")
    if not isinstance(provenance, dict) or not provenance:
        bad("field_provenance required")
    else:
        for field, entry in provenance.items():
            if (not isinstance(entry, dict) or entry.get("status") not in _PROVENANCE_STATUS
                    or not isinstance(entry.get("source"), str) or not entry["source"].strip()):
                bad(f"field_provenance.{field} needs status V|UNVERIFIED and a source")


def validate_module_documents(pack_id: str, documents: dict[str, bytes], declared_count: object) -> set[str]:
    """Validate ``modules/*.json``; returns the part numbers. ``declared_count`` is
    the manifest's optional ``module_count`` (None = not declared)."""
    findings: list[str] = []
    parts: set[str] = set()
    count = 0
    for name, raw in documents.items():
        try:
            data = json.loads(raw)
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise ValueError(f"Unreadable module JSON: {name}") from exc
        if not isinstance(data, dict) or data.get("$schema") != "netgeo.modules.v1":
            raise ValueError(f"Invalid module schema: {name}")
        modules = data.get("modules")
        if not isinstance(modules, list) or not modules:
            raise ValueError(f"Empty module list: {name}")
        for module in modules:
            check_module(pack_id, name, module, findings)
            if isinstance(module, dict) and isinstance(module.get("part"), str):
                if module["part"] in parts:
                    findings.append(f"Duplicate module part: {module['part']}")
                parts.add(module["part"])
            count += 1
    if findings:
        raise ValueError("; ".join(findings))
    if declared_count is not None and (not isinstance(declared_count, int) or isinstance(declared_count, bool)
                                       or declared_count != count):
        raise ValueError(f"module_count {declared_count!r} != actual {count}")
    return parts


def check_device(pack_id: str, fname: str, dev: object, findings: list[str]) -> None:
    """Canonical device v2 structural checks, shared with repo-pack validation."""
    label = dev.get("id", "?") if isinstance(dev, dict) else "?"
    def bad(message: str) -> None:
        findings.append(f"{pack_id}/{fname}: {label}: {message}")
    if not isinstance(dev, dict):
        bad("device must be an object")
        return
    for key in ("id", "display_name", "vendor", "kind"):
        if not isinstance(dev.get(key), str) or not dev[key].strip():
            bad(f"missing required field '{key}'")
    if isinstance(dev.get("id"), str) and not _ID.fullmatch(dev["id"]):
        bad("invalid stable device id")
    if dev.get("pack_id", pack_id) != pack_id:
        bad("mismatched pack id")
    _check_ports(dev.get("ports", []), bad)
    _check_slots(dev, bad)
    if dev.get("lifecycle_status") is not None:
        if dev["lifecycle_status"] not in ("current", "eos"):
            bad(f"lifecycle_status must be 'current' or 'eos', got {dev['lifecycle_status']!r}")
        elif ((dev.get("field_provenance") or {}).get("lifecycle") or {}).get("status") != "V":
            bad("lifecycle_status needs field_provenance.lifecycle with status V")
    if dev.get("fidelity") not in (None, "preview", "verified", "spec-verified"):
        bad(f"fidelity must be 'preview', 'verified' or 'spec-verified', got {dev['fidelity']!r}")
    if dev.get("verification_tier") not in (None, "vendor", "third-party"):
        bad(f"verification_tier must be 'vendor' or 'third-party', got {dev['verification_tier']!r}")
    chassis = dev.get("chassis")
    if chassis is not None:
        if not isinstance(chassis, dict) or not isinstance(chassis.get("ru"), int) or chassis["ru"] < 0:
            bad("chassis.ru must be int >= 0")
        if isinstance(chassis, dict):
            for key in ("watts", "weight_kg"):
                if key in chassis and not (isinstance(chassis[key], (int, float)) and chassis[key] > 0):
                    bad(f"chassis.{key} must be > 0")
    if dev.get("psu_policy") is not None and dev["psu_policy"] not in PSU_POLICIES:
        bad(f"psu_policy must be one of {', '.join(PSU_POLICIES)}, got {dev['psu_policy']!r}")
    if dev.get("power_source") is not None:
        _check_power_source(dev["power_source"], bad, kinds=POWER_KINDS)
        entry = (dev.get("field_provenance") or {}).get("power_source")
        if not (isinstance(entry, dict) and entry.get("status") in _DEVICE_STATUS and entry.get("source")):
            bad("power_source needs field_provenance.power_source (status V|V(2nd)|UNVERIFIED and a source)")
    if dev.get("battery") is not None:
        _check_battery(dev, bad)
    rf = dev.get("rf")
    if rf is not None:
        rows = rf.get("mcs_table") if isinstance(rf, dict) else None
        if not isinstance(rows, list) or not rows:
            bad("rf block without mcs_table")
        else:
            for row in rows:
                if not isinstance(row, dict) or not all(key in row for key in ("mcs", "snr_db", "mbps")):
                    bad(f"incomplete mcs_table row {row!r}")
    optical = dev.get("optical_budget")
    if optical is not None:
        tx = optical.get("tx_dbm") if isinstance(optical, dict) else None
        if not (isinstance(tx, list) and len(tx) == 2 and all(isinstance(n, (int, float)) for n in tx) and tx[0] <= tx[1]):
            bad("optical_budget.tx_dbm must be [lo, hi]")
        if not isinstance(optical, dict) or "rx_sensitivity_dbm" not in optical:
            bad("optical_budget block without rx_sensitivity_dbm")


def validate_device_documents(pack_id: str, documents: dict[str, bytes], declared_count: object,
                              *, allow_empty: bool = False) -> set[str]:
    if not documents and not allow_empty:
        raise ValueError("Pack must contain devices/*.json")
    findings: list[str] = []
    ids: set[str] = set()
    count = 0
    for name, raw in documents.items():
        try:
            data = json.loads(raw)
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise ValueError(f"Unreadable device JSON: {name}") from exc
        if not isinstance(data, dict) or data.get("$schema") not in ("netgeo.device.v1", "netgeo.device.v2"):
            raise ValueError(f"Invalid device schema: {name}")
        if data.get("pack_id", pack_id) != pack_id:
            raise ValueError(f"Mismatched pack id: {name}")
        devices = data.get("devices")
        if not isinstance(devices, list) or not devices:
            raise ValueError(f"Empty device list: {name}")
        for dev in devices:
            check_device(pack_id, name, dev, findings)
            if isinstance(dev, dict) and isinstance(dev.get("id"), str):
                if dev["id"] in ids:
                    findings.append(f"Duplicate device id: {dev['id']}")
                ids.add(dev["id"])
            count += 1
    if findings:
        raise ValueError("; ".join(findings))
    if not isinstance(declared_count, int) or isinstance(declared_count, bool) or declared_count != count:
        raise ValueError(f"device_count {declared_count!r} != actual {count}")
    return ids


_MESHOPT = ("EXT_meshopt_compression", "KHR_meshopt_compression")
_WEBP = "EXT_texture_webp"


def validate_glb(raw: bytes, name: str) -> None:
    def invalid(reason: str) -> None:
        raise ValueError(f"Invalid GLB {reason}: {name}")

    def array(doc: dict, key: str) -> list:
        value = doc.get(key, [])
        if not isinstance(value, list):
            invalid(key)
        return value

    def index(value: object, values: list, label: str) -> int:
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value < len(values):
            invalid(label)
        return value

    if len(raw) < 20 or raw[:4] != b"glTF":
        invalid("header")
    version, total = struct.unpack_from("<II", raw, 4)
    if version != 2 or total != len(raw):
        invalid("version/length")
    chunk_length, chunk_type = struct.unpack_from("<I4s", raw, 12)
    if chunk_type != b"JSON" or chunk_length == 0 or 20 + chunk_length > len(raw):
        invalid("JSON chunk")
    cursor = 20 + chunk_length
    if chunk_length % 4 or cursor % 4:
        invalid("JSON chunk alignment")
    bin_length = 0
    if cursor < total:
        if cursor + 8 > total:
            invalid("BIN chunk")
        bin_length, bin_type = struct.unpack_from("<I4s", raw, cursor)
        if bin_type != b"BIN\x00" or bin_length % 4 or cursor + 8 + bin_length != total:
            invalid("BIN chunk")
    try:
        metadata = json.loads(raw[20:20 + chunk_length])
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError(f"Invalid GLB JSON: {name}") from exc
    if not isinstance(metadata, dict) or not isinstance(metadata.get("asset"), dict) or metadata["asset"].get("version") != "2.0":
        invalid("asset metadata")
    # A chassis must be self-contained: GLTFLoader must never fetch resources
    # from a URI embedded in an otherwise valid-looking binary container.
    pending: list[object] = [metadata]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            if "uri" in value:
                invalid("external URI")
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    # The frontend loader always sets MeshoptDecoder, and every browser engine we run in decodes WebP.
    required = metadata.get("extensionsRequired") or []
    if (not isinstance(required, list) or any(item not in (*_MESHOPT, _WEBP) for item in required)
            or any(metadata.get(key) for key in ("animations", "skins", "cameras"))):
        invalid("unsupported chassis feature")

    scenes = array(metadata, "scenes")
    nodes = array(metadata, "nodes")
    meshes = array(metadata, "meshes")
    accessors = array(metadata, "accessors")
    views = array(metadata, "bufferViews")
    buffers = array(metadata, "buffers")
    # Buffer 0 is the embedded BIN chunk. A second buffer is only meshopt's virtual
    # (decoded-size) fallback: it has no data, so views may reference it for size only.
    if not 1 <= len(buffers) <= 2 or not all(isinstance(item, dict) for item in buffers):
        invalid("embedded buffer")
    sizes = [item.get("byteLength") for item in buffers]
    if any(not isinstance(size, int) or isinstance(size, bool) or size <= 0 for size in sizes):
        invalid("buffer length")
    buffer_size = sizes[0]
    if buffer_size > bin_length or bin_length - buffer_size > 3:
        invalid("buffer length")

    def in_bounds(view: dict, limit: int) -> bool:
        offset, size = view.get("byteOffset", 0), view.get("byteLength")
        return (isinstance(offset, int) and not isinstance(offset, bool) and offset >= 0
                and isinstance(size, int) and not isinstance(size, bool) and size > 0
                and offset + size <= limit)

    for view in views:
        if not isinstance(view, dict) or view.get("buffer") not in range(len(buffers)) or isinstance(view["buffer"], bool):
            invalid("buffer view")
        if not in_bounds(view, sizes[view["buffer"]]):
            invalid("buffer view bounds")
        extensions = view.get("extensions", {})
        if not isinstance(extensions, dict) or any(key not in _MESHOPT for key in extensions):
            invalid("buffer view extension")
        for compressed in extensions.values():
            if not isinstance(compressed, dict) or compressed.get("buffer") != 0 or not in_bounds(compressed, buffer_size):
                invalid("meshopt buffer view")
    component_sizes = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
    component_counts = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
    for accessor in accessors:
        if not isinstance(accessor, dict) or "sparse" in accessor:
            invalid("accessor")
        view = views[index(accessor.get("bufferView"), views, "accessor buffer view")]
        if (not isinstance(accessor.get("count"), int) or isinstance(accessor["count"], bool) or accessor["count"] <= 0
                or accessor.get("componentType") not in component_sizes
                or accessor.get("type") not in component_counts):
            invalid("accessor metadata")
        element_size = component_sizes[accessor["componentType"]] * component_counts[accessor["type"]]
        stride = view.get("byteStride", element_size)
        offset = accessor.get("byteOffset", 0)
        if (not isinstance(stride, int) or isinstance(stride, bool) or stride < element_size
                or not isinstance(offset, int) or isinstance(offset, bool) or offset < 0
                or offset + (accessor["count"] - 1) * stride + element_size > view["byteLength"]):
            invalid("accessor bounds")
    images = array(metadata, "images")
    for image in images:
        if not isinstance(image, dict) or "bufferView" not in image:
            invalid("embedded image")
        index(image["bufferView"], views, "image buffer view")
        if image.get("mimeType") not in ("image/png", "image/jpeg", "image/webp"):
            invalid("image mime type")
    samplers = array(metadata, "samplers")
    textures = array(metadata, "textures")
    for texture in textures:
        if not isinstance(texture, dict):
            invalid("texture")
        webp = (texture.get("extensions") or {}).get(_WEBP)
        index(webp.get("source") if isinstance(webp, dict) else texture.get("source"), images, "texture source")
        if "sampler" in texture:
            index(texture["sampler"], samplers, "texture sampler")
    for material in array(metadata, "materials"):
        if not isinstance(material, dict):
            invalid("material")
        pbr = material.get("pbrMetallicRoughness", {})
        if not isinstance(pbr, dict):
            invalid("PBR material")
        for owner, keys in ((pbr, ("baseColorTexture", "metallicRoughnessTexture")),
                            (material, ("normalTexture", "occlusionTexture", "emissiveTexture"))):
            for key in keys:
                if key in owner:
                    texture = owner[key]
                    if not isinstance(texture, dict):
                        invalid("material texture")
                    index(texture.get("index"), textures, "material texture index")
    if not scenes or not nodes or not meshes:
        invalid("renderable scene")
    scene = scenes[index(metadata.get("scene", 0), scenes, "scene index")]
    if not isinstance(scene, dict) or not isinstance(scene.get("nodes"), list):
        invalid("scene nodes")
    renderable = False
    visiting: set[int] = set()
    visited: set[int] = set()
    def visit(node_id: int) -> None:
        nonlocal renderable
        if node_id in visiting:
            invalid("node cycle")
        if node_id in visited:
            return
        visiting.add(node_id)
        node = nodes[node_id]
        if not isinstance(node, dict):
            invalid("node")
        if "mesh" in node:
            mesh = meshes[index(node["mesh"], meshes, "mesh index")]
            if not isinstance(mesh, dict) or not isinstance(mesh.get("primitives"), list):
                invalid("mesh primitives")
            for primitive in mesh["primitives"]:
                if not isinstance(primitive, dict) or not isinstance(primitive.get("attributes"), dict):
                    invalid("primitive")
                if "targets" in primitive or "extensions" in primitive:
                    invalid("unsupported primitive feature")
                for accessor_id in primitive["attributes"].values():
                    index(accessor_id, accessors, "attribute accessor")
                if "indices" in primitive:
                    indexed = accessors[index(primitive["indices"], accessors, "index accessor")]
                    if indexed["type"] != "SCALAR" or indexed["componentType"] not in (5121, 5123, 5125) or indexed["count"] < 3:
                        invalid("index accessor metadata")
                if "material" in primitive:
                    index(primitive["material"], array(metadata, "materials"), "material index")
                position = primitive["attributes"].get("POSITION")
                if (position is not None and primitive.get("mode", 4) in (4, 5, 6)
                        and accessors[index(position, accessors, "POSITION accessor")]["type"] == "VEC3"
                        and accessors[position]["componentType"] == 5126
                        and accessors[position]["count"] >= 3):
                    renderable = True
        children = node.get("children", [])
        if not isinstance(children, list):
            invalid("node children")
        for child in children:
            visit(index(child, nodes, "child node index"))
        visiting.remove(node_id)
        visited.add(node_id)
    try:
        for root in scene["nodes"]:
            visit(index(root, nodes, "root node index"))
    except RecursionError:
        invalid("node depth")
    if not renderable:
        invalid("renderable mesh")


def validate_manifest(manifest: dict, files: dict[str, tuple[int, str]],
                      documents: dict[str, bytes], asset_bytes: dict[str, bytes]) -> None:
    """Raise ValueError for malformed metadata or undeclared/tampered bytes."""
    if manifest.get("schema") != "netgeo.pack.v1":
        raise ValueError("Unsupported pack manifest schema")
    pack_id = manifest.get("id")
    if not isinstance(pack_id, str) or not _ID.fullmatch(pack_id):
        raise ValueError("Invalid pack id")
    if manifest.get("type") not in _TYPES or not _VERSION.fullmatch(str(manifest.get("version", ""))):
        raise ValueError("Invalid pack type or version")
    if not isinstance(manifest.get("name"), str) or not manifest["name"].strip():
        raise ValueError("Pack name required")
    if manifest.get("enabled_by_default", False) is not False:
        raise ValueError("Removable packs must start disabled")
    compatibility = manifest.get("app_compatibility")
    if not isinstance(compatibility, dict) or not _VERSION.fullmatch(str(compatibility.get("min", ""))):
        raise ValueError("Minimum app version required")
    app = tuple(map(int, APP_VERSION.split(".")[:3]))
    minimum = tuple(map(int, compatibility["min"].split(".")))
    maximum_raw = compatibility.get("max")
    if maximum_raw is not None and not _VERSION.fullmatch(str(maximum_raw)):
        raise ValueError("Invalid maximum app version")
    if app < minimum or (maximum_raw and app > tuple(map(int, maximum_raw.split(".")))):
        raise ValueError("Pack incompatible with this app version")
    dependencies = manifest.get("dependencies")
    if not isinstance(dependencies, list) or any(not isinstance(d, str) or not _ID.fullmatch(d) for d in dependencies):
        raise ValueError("Invalid dependencies")
    if len(dependencies) != len(set(dependencies)) or pack_id in dependencies:
        raise ValueError("Duplicate or self dependency")
    provenance = manifest.get("provenance")
    licenses = manifest.get("licenses")
    if not isinstance(provenance, list) or not provenance or any(
        not isinstance(p, dict) or not isinstance(p.get("source"), str) or not p["source"].strip()
        for p in provenance
    ):
        raise ValueError("Provenance entries required")
    if not isinstance(licenses, list) or not licenses or any(
        not isinstance(p, dict) or not isinstance(p.get("name"), str) or not p["name"].strip()
        for p in licenses
    ):
        raise ValueError("License entries required")
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Declared files required")
    declared: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise TypeError("Invalid file declaration")
        name = entry.get("path")
        if not isinstance(name, str) or not _safe_path(name) or name == "manifest.json" or name in declared:
            raise ValueError("Unsafe or duplicate file path")
        if not isinstance(entry.get("size"), int) or isinstance(entry["size"], bool) or entry["size"] < 0:
            raise ValueError("Invalid file size")
        if not isinstance(entry.get("sha256"), str) or not _HASH.fullmatch(entry["sha256"]):
            raise ValueError("Invalid SHA256")
        if files.get(name) != (entry["size"], entry["sha256"]):
            raise ValueError(f"File checksum/size mismatch: {name}")
        declared.add(name)
    if set(files) != declared:
        raise ValueError("Archive contains undeclared files")
    module_docs = {k: v for k, v in documents.items() if k.startswith("modules/")}
    device_docs = {k: v for k, v in documents.items() if k not in module_docs}
    ids = validate_device_documents(pack_id, device_docs, manifest.get("device_count"),
                                    allow_empty=bool(module_docs))
    parts: set[str] = set()
    if module_docs:
        parts = validate_module_documents(pack_id, module_docs, manifest.get("module_count"))
    elif manifest.get("module_count") not in (None, 0):
        raise ValueError("module_count declared but pack has no modules/*.json")
    assets = manifest.get("assets", [])
    if not isinstance(assets, list):
        raise TypeError("Invalid assets")
    pending_logo = any(isinstance(asset, dict) and asset.get("trademark_pending") is True for asset in assets)
    rights_note = manifest.get("rights_note", "")
    logo_notice = ("includes a vendor logo", "permission is pending", "not licensed under Apache-2.0")
    if pending_logo != all(text in rights_note for text in logo_notice):
        raise ValueError("trademark_pending assets require the vendor-logo rights notice")
    bound: set[tuple[str, str]] = set()
    for asset in assets:
        if not isinstance(asset, dict):
            raise TypeError("Invalid asset")
        if not isinstance(asset.get("trademark_pending", False), bool):
            raise TypeError("Invalid trademark_pending flag")
        kind, path = asset.get("kind"), asset.get("path")
        # kind -> (binding field, valid owners, archive folder)
        field, owners, folder = {"chassis-glb": ("device_id", ids, "assets/"),
                                 "rackmount-accessory-glb": ("device_id", ids, "assets/accessories/"),
                                 "module-glb": ("part", parts, "assets/modules/")}.get(kind, (None, set(), ""))
        owner = asset.get(field) if field else None
        if field is None or owner not in owners or (kind, owner) in bound:
            raise ValueError("Invalid asset kind or device binding")
        if not isinstance(path, str) or not path.startswith(folder) or not path.endswith(".glb") or path not in declared:
            raise ValueError("Invalid GLB asset path")
        validate_glb(asset_bytes[path], path)
        bound.add((kind, owner))


def install_archive(source: Path, destination: Path, installed_ids: set[str]) -> dict:
    """Install ZIP atomically; destination is the app-managed user pack root."""
    if source.stat().st_size > MAX_ARCHIVE:
        raise ValueError("Archive exceeds size limit")
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as archive:
        infos = archive.infolist()
        if len(infos) > 256 or sum(info.file_size for info in infos) > MAX_UNPACKED:
            raise ValueError("Archive exceeds extraction limit")
        names = [i.filename for i in infos]
        if len(names) != len(set(names)) or "manifest.json" not in names:
            raise ValueError("Duplicate entry or missing manifest")
        if any(i.is_dir() or not _safe_path(i.filename) or (i.external_attr >> 16) & 0o170000 not in (0, 0o100000) for i in infos):
            raise ValueError("Unsafe archive entry")
        manifest = json.loads(archive.read("manifest.json"))
        if not isinstance(manifest, dict):
            raise TypeError("Invalid manifest")
        files = {}
        documents: dict[str, bytes] = {}
        asset_bytes: dict[str, bytes] = {}
        asset_paths = {entry.get("path") for entry in manifest.get("assets", []) if isinstance(entry, dict)}
        for info in infos:
            if info.filename == "manifest.json":
                continue
            digest = hashlib.sha256()
            with archive.open(info) as stream:
                collect = (info.filename.startswith(("devices/", "modules/")) and info.filename.endswith(".json")
                           or info.filename in asset_paths)
                chunks = [] if collect else None
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
                    if chunks is not None:
                        chunks.append(chunk)
            files[info.filename] = (info.file_size, digest.hexdigest())
            if chunks is not None:
                if info.filename in asset_paths:
                    asset_bytes[info.filename] = b"".join(chunks)
                else:
                    documents[info.filename] = b"".join(chunks)
        validate_manifest(manifest, files, documents, asset_bytes)
        pack_id = manifest["id"]
        if pack_id in installed_ids or (destination / pack_id).exists():
            raise ValueError("Pack id already installed")
        if missing := set(manifest["dependencies"]) - installed_ids:
            raise ValueError(f"Missing dependencies: {', '.join(sorted(missing))}")
        stage = Path(tempfile.mkdtemp(prefix=".pack-", dir=destination))
        try:
            for info in infos:
                target = stage / info.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as reader, target.open("wb") as writer:
                    shutil.copyfileobj(reader, writer)
            os.replace(stage, destination / pack_id)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    return manifest
