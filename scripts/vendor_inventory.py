"""Vendor inventory over the category packs (VB-0).

Scans network/devices/packs/*/{devices,modules}/*.json, normalises vendor
spellings, resolves GLB coverage and writes the GENERATED report
network/devices/bundles/INVENTORY.md.  scripts/gen_vendor_bundles.py builds on `scan()`.

Usage: python scripts/vendor_inventory.py [--check]   (--check exits 1 if the report is stale)

GLB resolution mirrors the frontend (read-only): device id -> chassis family via
CHASSIS_BY_DEVICE_SLUG, family -> URL via pack manifest `assets` and BRAND_URLS, module part ->
URL via manifest `module:<part>` and MODULE_ASSET_URLS (all in frontend/src/lib/three), then
the file must exist under frontend/public.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKS = ROOT / "network/devices/packs"
BUNDLES = ROOT / "network/devices/bundles"
REPORT = BUNDLES / "INVENTORY.md"
TARGETS = ROOT / "config-gen/targets.yaml"
THREE = ROOT / "frontend/src/lib/three"
PUBLIC = ROOT / "frontend/public"

# Not vendors: generic placeholders (normalised spelling).
NON_VENDORS = {"generic", "netgeo"}
# Normalised spelling -> display name. Only where two spellings are one brand and a case/punctuation
# fold cannot see it: HPE Aruba is a sub-brand of HPE; module packs spell FS.com as "FS".
ALIASES = {"hpearuba": "HPE", "fs": "FS.com"}


def norm(raw: str) -> str:
    return re.sub(r"[^a-z0-9]", "", raw.casefold())


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _ts_block(text: str, start: str) -> str:
    i = text.index(start)
    return text[i:text.index("\n};", i)]


def frontend_maps() -> tuple[dict[str, str], dict[str, dict], dict[str, str]]:
    """(device slug -> chassis family, family -> {body, rackmountAccessory?}, module part -> url)."""
    boot = (THREE / "bootAssets.ts").read_text(encoding="utf-8")
    slugs = dict(re.findall(r"'([^']+)':\s*'(chassis-[^']+)'", _ts_block(boot, "const CHASSIS_BY_DEVICE_SLUG")))
    brand = {}
    for fam, body, acc in re.findall(
            r"'(chassis-[^']+)':\s*\{\s*body:\s*'([^']+)'(?:,\s*rackmountAccessory:\s*'([^']+)')?",
            _ts_block(boot, "const BRAND_URLS")):
        brand[fam] = {"body": body, **({"rackmountAccessory": acc} if acc else {})}
    mods = (THREE / "moduleAssets.ts").read_text(encoding="utf-8")
    modules = dict(re.findall(r"'([^']+)':\s*'(/3d/[^']+)'", _ts_block(mods, "export const MODULE_ASSET_URLS")))
    return slugs, brand, modules


def _glb_exists(url: str | None) -> bool:
    return bool(url) and (PUBLIC / url.lstrip("/")).is_file()


def scan() -> dict:
    """Everything the report and the generator need, deterministic and derived from the packs."""
    manifests = {p.parent.name: _json(p) for p in sorted(PACKS.glob("*/manifest.json"))}
    raw_items: list[tuple[str, str, str, dict]] = []  # (type, pack, ref, item)
    seen: Counter = Counter()
    for pack in manifests:
        for path in sorted((PACKS / pack / "devices").glob("*.json")):
            for dev in _json(path)["devices"]:
                raw_items.append(("device", pack, f"{pack}:{dev['id']}", dev))
        for path in sorted((PACKS / pack / "modules").glob("*.json")):
            for mod in _json(path)["modules"]:
                raw_items.append(("module", pack, f"{pack}:{mod['part']}", mod))
    for kind, _, ref, _ in raw_items:
        seen[kind, ref] += 1
    def key_of(raw: str) -> str:
        k = norm(raw)
        return norm(ALIASES[k]) if k in ALIASES else k

    spellings: dict[str, Counter] = defaultdict(Counter)
    for _, _, _, item in raw_items:
        if norm(item["vendor"]) not in NON_VENDORS:
            spellings[key_of(item["vendor"])][item["vendor"]] += 1
    named = {norm(v): v for v in ALIASES.values()}
    display = {k: named.get(k) or sorted(c, key=lambda s: (-c[s], s))[0] for k, c in spellings.items()}

    slugs, brand, module_urls = frontend_maps()
    registry: dict[str, dict] = {}
    for manifest in manifests.values():
        if isinstance(manifest.get("assets"), dict):
            registry.update({k: dict(v) for k, v in manifest["assets"].items()})
    for fam, entry in brand.items():
        registry[fam] = {**registry.get(fam, {}), **entry}

    vendors: dict[str, dict] = {}
    non_vendor: dict[str, list[str]] = {"devices": [], "modules": []}
    devices: dict[str, dict] = {}
    modules: dict[str, dict] = {}
    for kind, pack, ref, item in raw_items:
        if norm(item["vendor"]) in NON_VENDORS:
            non_vendor[kind + "s"].append(ref)
            continue
        key = key_of(item["vendor"])
        vid = slug(display[key])
        v = vendors.setdefault(vid, {"id": vid, "name": display[key], "spellings": Counter(),
                                     "devices": [], "modules": [], "packs": set()})
        v["spellings"][item["vendor"]] += 1
        v["packs"].add(pack)
        v["devices" if kind == "device" else "modules"].append(ref)
        if kind == "device":
            fam = next((slugs[s] for s in (item["id"], ref) if s in slugs), None)
            entry = registry.get(fam, {}) if fam else {}
            glb = entry.get("body")
            devices[ref] = {
                "vendor": vid, "pack": pack, "id": item["id"], "kind": item["kind"],
                "subcategory": item.get("subcategory"), "nos": sorted(item.get("nos") or []),
                "chassis": fam, "glb": glb if _glb_exists(glb) else None, "glb_url": glb,
                "rackmount_accessory": entry.get("rackmountAccessory"),
                "trademark_pending": bool(entry.get("trademark_pending")),
            }
        else:
            url = registry.get(f"module:{item['part']}", {}).get("body") or module_urls.get(item["part"])
            modules[ref] = {"vendor": vid, "pack": pack, "part": item["part"],
                            "glb": url if _glb_exists(url) else None}
    for v in vendors.values():
        v["devices"].sort()
        v["modules"].sort()
        v["packs"] = sorted(v["packs"])
        v["aliases"] = sorted(s for s in v["spellings"] if s != v["name"])
    return {"manifests": manifests, "vendors": dict(sorted(vendors.items())), "devices": devices,
            "modules": modules, "non_vendor": non_vendor, "duplicates": sorted(k for k, n in seen.items() if n > 1)}


def _targets() -> set[str]:
    return set(re.findall(r"^  ([a-z0-9_-]+):\s*$", TARGETS.read_text(encoding="utf-8").split("\ntargets:\n", 1)[1],
                          re.M))


def render(data: dict) -> str:
    targets = _targets()
    vendors, devices, modules, manifests = data["vendors"], data["devices"], data["modules"], data["manifests"]
    rows, gaps_glb, gaps_rights = [], [], []
    for vid, v in vendors.items():
        devs = [devices[r] for r in v["devices"]]
        have = sum(1 for d in devs if d["glb"])
        miss_rights = [p for p in v["packs"] if not manifests[p].get("rights_note")]
        tm = sum(1 for d in devs if d["trademark_pending"])
        nos = sorted({n for d in devs for n in d["nos"]} - {"forgeos"})
        nos_cell = ", ".join(f"{n}{'*' if n in targets else ''}" for n in nos) or "-"
        mod_glb = sum(1 for r in v["modules"] if modules[r]["glb"])
        rows.append(f"| {vid} | {v['name']} | {len(devs)} | {len(v['modules'])} | "
                    f"{have}/{len(devs)} | {mod_glb}/{len(v['modules'])} | "
                    f"{'MISSING in ' + ','.join(miss_rights) if miss_rights else 'yes'} | {tm} | {nos_cell} |")
        if len(devs) - have:
            gaps_glb.append((len(devs) - have, vid, [d["id"] for d in devs if not d["glb"]]))
        if miss_rights:
            gaps_rights.append((vid, miss_rights))
    n_dev = len(devices)
    n_glb = sum(1 for d in devices.values() if d["glb"])
    out = [
        "# Vendor inventory",
        "",
        "<!-- GENERATED by scripts/vendor_inventory.py - do not edit; `python scripts/vendor_inventory.py` rewrites,",
        "     `--check` fails when stale. -->",
        "",
        f"- Vendors: **{len(vendors)}** (distinct brands after alias normalisation)",
        f"- Vendor devices: {n_dev}; vendor modules: {len(modules)}; "
        f"device GLB coverage {n_glb}/{n_dev}; non-vendor items excluded: "
        f"{len(data['non_vendor']['devices'])} devices, {len(data['non_vendor']['modules'])} modules",
        f"- Packs scanned: {', '.join(manifests)}",
        "",
        "Columns: `GLB` = devices (or modules) whose chassis asset resolves to an existing file; "
        "`rights_note` = every pack holding the vendor carries one; `TM` = devices whose asset is "
        "`trademark_pending`; `NOS` = non-forgeos `nos` ids declared by the vendor's devices, "
        "`*` = the id is a `config-gen/targets.yaml` row.",
        "",
        "| id | name | devices | modules | GLB dev | GLB mod | rights_note | TM | NOS |",
        "|---|---|---:|---:|---:|---:|---|---:|---|",
        *rows,
        "",
        "## Alias decisions",
        "",
        "Spellings fold on case and punctuation; explicit aliases: "
        + "; ".join(f"`{k}` -> {v}" for k, v in sorted(ALIASES.items())) + ".",
        "",
    ]
    out += [f"- **{v['name']}** also spelled: {', '.join(v['aliases'])}" for v in vendors.values() if v["aliases"]]
    out += ["", "Not vendors (excluded): " + ", ".join(sorted(NON_VENDORS)) + ".", "",
            "## Gaps", "", "### Devices without a resolvable chassis GLB", ""]
    out += [f"- {vid} ({n}): {', '.join(ids)}" for n, vid, ids in sorted(gaps_glb, key=lambda g: (-g[0], g[1]))]
    out += ["", "### Packs without `rights_note`", ""]
    out += [f"- {vid}: {', '.join(p)}" for vid, p in gaps_rights] or ["- none"]
    if data["duplicates"]:
        out += ["", "### Duplicate pack entries", ""] + [f"- {k[0]} {k[1]}" for k in data["duplicates"]]
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if INVENTORY.md is stale")
    check = ap.parse_args().check
    text = render(scan())
    if check:
        current = REPORT.read_text(encoding="utf-8").replace("\r\n", "\n") if REPORT.is_file() else None
        if current != text:
            print(f"STALE {REPORT.relative_to(ROOT)}: run python scripts/vendor_inventory.py")
            return 1
        print("OK vendor inventory is current")
        return 0
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
