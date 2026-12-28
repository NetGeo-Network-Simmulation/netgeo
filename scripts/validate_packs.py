"""Validate network/devices/packs/*/devices/*.json against schema v2 (NG-DL-01/02).

Schema v2 is v1 plus optional enrichment blocks — existing v1-derived pack
files stay valid. Structural rules enforced here; also imported by
backend/tests/test_device_packs_schema.py so CI runs it as a test.

v2 optional blocks per device:
    chassis:  {"ru": int>=0, "watts": number>0, "weight_kg": number>0}
    personality: str            # NOS personality id (cli dialect + features)
    rf:       {"mcs_table": [{"mcs": int, "snr_db": num, "mbps": num}, ...]}
    optical_budget: {"tx_dbm": [lo, hi], "rx_sensitivity_dbm": num, "class": str}
    (v1 files already use a free-form "optical" key for DWDM notes — untouched)

Optional `slots[]` per device and `modules/*.json` per pack (schema
netgeo.modules.v1) are validated too — see network/devices/packs/MODULES.md.

Also checks each pack's manifest.json: id present and matching its directory
name, and device_count matching the number of devices actually found under
devices/*.json — cheap, real drift checks for a drop-in-JSON mechanism.

Sourcing rules (R1..R6, `source_findings`): every shipped number comes from its maker's page. The hosts that
count as the maker's own are in network/devices/source_hosts.json; its `known_failures` lists what does not
pass yet and may only shrink (an entry that passes is a finding too).
    R1 a V entry on one of the maker's hosts (or a shared regulator/standards host), and none on another host
    R2 a provenance entry for every size, weight and wattage
    R3 no wattage or weight that is only UNVERIFIED (a size may stay: the model is drawn with it, labelled estimated)
    R4 a vendor-neutral item is marked `generic` and carries no size or watts; a NetGeo design is marked `own_design`
    R5 R1 for room_equipment.json
    R6 a -48 V supply names what its cable ends in (inlet_type), with a provenance entry; so does every other inlet_type

Usage: python3 scripts/validate_packs.py   (exit 1 on findings)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

PACKS = Path(__file__).resolve().parents[1] / "network" / "devices" / "packs"
HOSTS = PACKS.parent / "source_hosts.json"
ROOM = PACKS.parent / "room_equipment.json"
sys.path.insert(0, str(PACKS.parents[2] / "backend"))
from app.services.device_pack_archive import validate_device_documents, validate_module_documents


def _check_manifest(pack_dir: Path, findings: list[str]) -> None:
    manifest_path = pack_dir / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        findings.append(f"{pack_dir.name}/manifest.json: invalid JSON: {exc}")
        return

    if manifest.get("id") != pack_dir.name:
        findings.append(
            f"{pack_dir.name}/manifest.json: id {manifest.get('id')!r} "
            f"!= directory name {pack_dir.name!r}"
        )

    try:
        documents = {str(path.relative_to(pack_dir)): path.read_bytes()
                     for path in sorted((pack_dir / "devices").rglob("*.json"))}
        modules = {str(path.relative_to(pack_dir)): path.read_bytes()
                   for path in sorted((pack_dir / "modules").rglob("*.json"))}
        validate_device_documents(pack_dir.name, documents, manifest.get("device_count"),
                                  allow_empty=bool(modules))
        if modules:
            validate_module_documents(pack_dir.name, modules, manifest.get("module_count"))
    except (ValueError, OSError) as exc:
        findings.append(f"{pack_dir.name}: {exc}")


_DIMS = ("dimensions", "chassis_dimensions")
# number -> provenance keys that may back it, the most specific first
_BACKED_BY = {
    ("physical", "ru"): ("ru", "rack_units", "form_factor", "form_factor_1u"),
    ("physical", "width_mm"): ("width_mm", *_DIMS),
    ("physical", "height_mm"): ("height_mm", *_DIMS),
    ("physical", "depth_mm"): ("depth_mm", *_DIMS),
    ("physical", "weight_kg"): ("weight",),
    ("physical", "weight_max_kg"): ("weight",),
    ("physical", "weight_empty_kg"): ("weight",),
    ("power", "typical_w"): ("power_typical_w", "power", "power_consumption"),
    ("power", "max_w"): ("power_max_w", "power", "power_consumption"),
    ("power", "rated_w"): ("power",),
}


def _allowed(url: str, hosts: list[str]) -> bool:
    """https on one of ``hosts``: a domain (with its subdomains) or, on a shared CDN, ``host/path-prefix``."""
    url = re.sub(r"^https://web\.archive\.org/web/\w+/", "", url)  # an archived copy counts as the page it copies
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and any(
        host == h.split("/")[0] and parts.path.startswith("/" + h.split("/", 1)[1] + "/") if "/" in h
        else host == h or host.endswith("." + h) for h in hosts)


def _item_rules(item: dict, hosts: list[str], module: bool) -> dict[str, str]:
    """rule -> what is wrong, for one device or module."""
    out: dict[str, str] = {}
    provenance = item.get("field_provenance") or {}
    blocks = {name: item.get(name) or {} for name in ("physical", "power")}
    numbers = {(b, k): blocks[b][k] for b, k in _BACKED_BY if blocks[b].get(k)}
    if not module and item["vendor"].casefold() == "generic" or item.get("generic"):
        if not item.get("generic") or numbers.keys() - {("physical", "ru")}:  # the units it takes in a rack are a setting
            out["R4"] = "a vendor-neutral item needs generic: true and may carry no size, weight or watts"
        return out
    if item["vendor"].casefold() == "netgeo" and not item.get("own_design"):
        out["R4"] = "a NetGeo design needs own_design"
    cited = [_allowed(e.get("source") or "", hosts) for e in provenance.values() if e.get("status") == "V"]
    if not any(cited):
        out["R1"] = "no V entry on one of the maker's own hosts (source_hosts.json)"
    elif not all(cited):
        out["R1"] = "a V entry on a host that is not the maker's"
    for (block, key), value in numbers.items():
        entry = next((provenance[k] for k in _BACKED_BY[block, key] if k in provenance), None)
        if entry is None:
            out["R2"] = f"{block}.{key} {value} has no provenance entry"
        elif entry and entry.get("status") != "V" and (block == "power" or key.startswith("weight")):
            out["R3"] = f"{block}.{key} {value} is UNVERIFIED: use null"
    supply = item if module and item.get("category") == "psu" else item.get("power_supply") or {}
    entry = provenance.get("inlet_type" if module else "power_supply_inlet")
    if supply.get("inlet_type") and not entry:
        out["R6"] = "inlet_type has no provenance entry"
    elif supply.get("input") == "dc" and supply.get("kind") != "external-adapter" and not supply.get("inlet_type"):
        out["R6"] = "a DC supply without inlet_type: what does its cable end in?"
    if "weight_g" in blocks["physical"]:
        out["R2"] = "weight_g: the unit is weight_kg"
    if any(p.get("type") == "eth" and (p.get("speed_mbps") or 0) > 10000 for p in item.get("ports") or []):
        out["R2"] = "a port of type 'eth' (RJ45) above 10 Gb/s: name its real connector"
    return out


def source_findings() -> list[str]:
    listed = json.loads(HOSTS.read_text(encoding="utf-8"))
    shared, vendors, known = listed["shared"], listed["vendors"], listed["known_failures"]
    failures: dict[str, dict[str, str]] = {}
    ids: set[str] = set()
    for path in sorted(PACKS.glob("*/*/*.json")):
        document = json.loads(path.read_text(encoding="utf-8"))
        for key, name in (("devices", "id"), ("modules", "part")):
            for item in document.get(key, []):
                ref = f"{path.parents[1].name}:{item[name]}"
                ids.add(ref)
                failures[ref] = _item_rules(item, shared + vendors.get(item["vendor"], []), key == "modules")
    room = json.loads(ROOM.read_text(encoding="utf-8"))
    for product in room["products"]:
        ref, sources = f"room:{product['id']}", product.get("sources") or []
        hosts = shared + vendors.get((product.get("own_design") or {}).get("cell_vendor") or (product.get("own_design") or {}).get("switch_vendor")
                                     or product["vendor"], [])
        failures[ref] = {}
        if product["vendor"] == "NetGeo" and not product.get("own_design"):
            failures[ref]["R4"] = "a NetGeo design needs own_design"
        # a product that is also a pack device is sourced there; an empty url says so
        pack = product.get("device_type") in ids and not failures[product["device_type"]].get("R1")
        if any(not s.get("url") for s in sources) and not pack or not (pack or any(_allowed(s.get("url") or "", hosts) for s in sources)):
            failures[ref]["R5"] = "no source on one of the maker's own hosts (source_hosts.json)"
    tiles = {t["vendor"] for t in room["floor_tiles"]}
    failures["room:floor_tiles"] = {} if all(_allowed(room["floor_tiles_source"]["url"], shared + vendors.get(v, [])) for v in tiles) else {
        "R5": "no source on one of the maker's own hosts"}
    findings = [f"{ref}: {rule}: {why}" for ref, rules in failures.items() for rule, why in rules.items() if rule not in known.get(ref, [])]
    findings += [f"{ref}: {rule} passes now: take it off known_failures in {HOSTS.name}" for ref, rules in known.items()
                 for rule in rules if rule not in failures.get(ref, {})]
    return findings


def validate() -> list[str]:
    findings: list[str] = []
    pack_dirs = sorted(p for p in PACKS.glob("*") if p.is_dir())
    if not pack_dirs:
        return [f"no device packs found under {PACKS}"]
    for pack_dir in pack_dirs:
        _check_manifest(pack_dir, findings)
    return findings or source_findings()


if __name__ == "__main__":
    problems = validate()
    for p in problems:
        print(f"FAIL {p}")
    if not problems:
        print(f"OK — packs valid ({PACKS})")
    sys.exit(1 if problems else 0)
