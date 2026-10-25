"""Generate network/devices/bundles/<vendor>.json (netgeo.vendor-bundle.v1) from the category packs.

Mechanical: references, assets, rights and families come from the packs via
scripts/vendor_inventory.scan(); only nos_registry.json is hand-maintained.
Output is deterministic (sorted keys and lists, LF). Stale or orphan bundle files are removed.

Usage: python scripts/gen_vendor_bundles.py [--check]   (--check exits 1 on drift, writes nothing)
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vendor_inventory as inv

sys.path.insert(0, str(inv.ROOT / "backend"))
from app.services.configgen import _TEMPLATE_MAP  # noqa: E402
from engine.netstack.cli.dialects import for_nos  # noqa: E402

BUNDLE_VERSION = "0.1.0"  # VB-0: manifests only, nothing built yet
REGISTRY = inv.BUNDLES / "nos_registry.json"
NOT_BUNDLES = {"schema.json", "nos_registry.json"}
NO_GLB = "no chassis GLB is registered for this device in the pack manifests or frontend bootAssets.ts"
# Precise placeholder reasons (device ref -> reason) where the generic NO_GLB would mislead. GLB-VB4, 2026-10-25.
WHY_PLACEHOLDER = {
    "routers:vyos-virtual-router": "virtual device: VyOS runs as a software router image (form_factor virtual), so there is no physical chassis to model",
    "onu:askey-rtf6105vw": "no verified chassis dimensions: Askey publishes no mm figures and four search routes found none (pack chassisMm UNVERIFIED)",
    "olt:calix-axos-e7-2": "no verified chassis dimensions: the E7-2 shelf scales from 1RU to 10RU and its chassis datasheet is login-gated (chassisMm UNVERIFIED)",
    "olt:dzs-velocity-v14": "no verified chassis dimensions: the vendor label 622 x 441 x 280 mm (W x H x D) is inconsistent with 14U (chassisMm omitted)",
    "olt:iskratel-lumia-t14": "no verified chassis dimensions: the 482.6 mm width is the 19 in label (possibly the faceplate) and depth comes only from a series leaflet (chassisMm omitted)",
    "olt:raisecom-iscom6860": "no verified chassis dimensions: 443 x 237 x 266 mm (Rel_02, secondary) contradicts the newest primary datasheet Rel_04 (13U, 440 x 233 x 578.5 mm), chassis_dimensions UNVERIFIED",
    "cell-site:ericsson-baseband-6648-gnb": "no verified chassis dimensions: 1RU / 352 mm depth appears only in a reseller-hosted description and ericsson.com publishes no 6648 figure (ru UNVERIFIED)",
    "cell-site:parallel-wireless-crossfire-x2ru": "no verified chassis dimensions: the FCC manual gives no mm figures or mounting type (chassisMm UNVERIFIED)",
}
NO_MODULE_GLB = "no module GLB is registered for this part in the modules manifest or frontend moduleAssets.ts"

# Module placeholders with a specific reason (module ref -> reason), GLB-VB4 batch 2, 2026-10-25. A module GLB needs V width,
# height and depth; where the host datasheet/guide checked prints none, the part stays a placeholder (never a neutral guess).
_FRU = "no verified module dimensions: %s publishes no per-module mm figure (only %s)"
_WHY_MODULES = {
    "modules:S+RJ10": "no verified outline: a 10GBASE-T copper SFP+ nose protrudes past the SFF-8432 Table 4-3 length A (10.00 mm recommended maximum) and the MikroTik page prints no mm outline",
    "modules:OS6560-BP-PX": "no verified module dimensions: the OS6560 datasheet prints 4.0 x 7.3 x 18.5 cm without axis labels, so height/width/depth cannot be assigned",
    **{f"modules:{p}": _FRU % ("the Cisco ASR 9000 data sheet", "the part number and the 444.5 mm chassis height")
       for p in ("ASR-9006-FAN", "ASR-9006-FAN-V2", "PWR-2KW-DC-V2", "PWR-3KW-AC-V2")},
    **{f"modules:{p}": _FRU % ("Cisco's Catalyst 9300/9500 documentation read", "chassis sizes; only reseller or Cisco Outlet listings give a figure, which is not V")
       for p in ("PWR-C1-1900WAC-P", "PWR-C1-1900WHV-T", "PWR-C1-715WDC", "C9K-PWR-1600WAC-R", "C9K-PWR-1600WDC-R")},
    **{f"modules:{p}": _FRU % ("the Extreme SLX 9740 hardware guide page", "chassis data")
       for p in ("XN-ACPWR-1600W-F", "XN-ACPWR-1600W-R", "XN-DCPWR-1600W-F", "XN-FAN-003-F", "XN-FAN-003-R")},
    **{f"modules:{p}": _FRU % ("the Juniper EX4400 hardware guide", "chassis depth with and without the module installed")
       for p in ("JPSU-1600-C-AC-AFO", "EX4400-EM-1C", "EX4400-EM-4S", "EX4400-EM-4Y")},
    **{f"modules:{p}": _FRU % ("the Juniper QFX5120 hardware guide", "chassis data")
       for p in ("JPSU-650W-AC-AI", "JPSU-650W-DC-AFI", "QFX5110-FANAFI", "QFX5110-FANAFO")},
    "modules:4XC7A08238": "no verified module dimensions: Lenovo Press LP0781 gives length 167 x height 63 mm but no card thickness, and the PCI Express CEM drawings are members-only",
    **{f"modules:{p}": "no verified module dimensions: the Lenovo reference page prints none and no per-adapter guide with a physical-specifications table was read"
       for p in ("4XC7A62580", "4XC7A81883", "4XC7A08235")},
    "modules:UP1302C-12": _FRU % ("MikroTik", "the host chassis size; the product page read prints no adapter dimensions"),
    **{f"modules:{p}": _FRU % ("the Raisecom ISCOM6860 datasheet", "chassis data") for p in ("RPD2151-48S48", "ISCOM6860-10-FANS381")},
    **{f"modules:{p}": _FRU % ("the SOLiD ALLIANCE nBIU datasheet", "the 19 in unit sizes") for p in ("nMPSU_AC", "nMPSU_DC")},
    **{f"modules:{p}": _FRU % ("the V-SOL V5600X datasheet", "chassis data") for p in ("PDX701", "FX701")},
    **{f"modules:{p}": _FRU % ("the ZTE ZXR10 9900 datasheet", "chassis data")
       for p in ("9900ACPWA", "9900DCPWA", "9900FANB", "9900-SACPWA", "9900-SDCPWA", "9900-SFANA")},
    **{f"modules:{p}": _FRU % ("the ZTE ZXR10 5960 datasheet", "chassis data")
       for p in ("5960-PWR-AC70", "5960-PWR-DC40", "5960-PWR-DC80", "5960H-FAN", "5960M-FAN")},
    "power:BPE72V60ART2U": "no verified module dimensions: the pack dimensions are UNVERIFIED (CyberPower page not read) and the V figures of BP72V60ART2U must not be transferred",
    **{f"power:{p}": "no verified module dimensions: the Vertiv datasheet publishes no module mm figure (pack dimensions UNVERIFIED)"
       for p in ("R48-3000E3B", "I230-1200")},
    "power:DELTA-DPH-POWER-MODULE-20KW": "no verified module dimensions: only the 2U height class is printed, not width or depth (pack dimensions UNVERIFIED)",
    "power:HUAWEI-UPS5000-E-30K-POWER-MODULE": "no verified module dimensions: Huawei publishes no module dimensions (only the 2U height class, pack dimensions UNVERIFIED)",
    "power:9PXEBM72RT": "no verified module dimensions: only the 2U height class and 39.19 kg are published, and the 9PXEBM72RT2U figures must not be transferred",
}


def nos_profile(vendor_id: str, registry: dict) -> object:
    rows = registry["vendors"].get(vendor_id)
    if not rows:
        return "hardware-only"
    return {"targets": [
        {"nos_id": r["nos"], "template_id": _TEMPLATE_MAP[r["nos"]], "dialect_id": for_nos(r["nos"]).name,
         "dialect_level": r["dialect_level"], "oracle_level": r["oracle_level"], "byoi_kind": r["byoi_kind"],
         **({"devices": r["devices"]} if "devices" in r else {})}
        for r in rows]}


def build(data: dict, registry: dict) -> dict[str, dict]:
    manifests, devices, modules = data["manifests"], data["devices"], data["modules"]
    unknown = set(registry["vendors"]) - set(data["vendors"])
    if unknown:
        raise SystemExit(f"nos_registry.json names vendors not in the packs: {sorted(unknown)}")
    out = {}
    for vid, v in data["vendors"].items():
        devs = {r: devices[r] for r in v["devices"]}
        mods = {r: modules[r] for r in v["modules"]}
        families = defaultdict(list)
        for ref, d in devs.items():
            families[d["kind"], d["subcategory"]].append(ref)
        tm = sorted(r for r, d in devs.items() if d["trademark_pending"])
        packs = v["packs"]
        out[vid] = {
            "schema": "netgeo.vendor-bundle.v1",
            "version": BUNDLE_VERSION,
            "vendor": {"id": vid, "name": v["name"], "aliases": v["aliases"]},
            "families": [{"id": f"{k}/{s}" if s else k, "kind": k, "subcategory": s, "devices": refs}
                         for (k, s), refs in sorted(families.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))],
            "devices": v["devices"],
            "modules": v["modules"],
            "assets": {
                "devices": {r: {"chassis": d["chassis"], "glb": d["glb_url"],
                                **({"rackmount_accessory": d["rackmount_accessory"]}
                                   if d["rackmount_accessory"] else {})}
                            for r, d in devs.items() if d["glb"]},
                "modules": {r: {"glb": m["glb"]} for r, m in mods.items() if m["glb"]},
            },
            "asset_status": {
                **{r: {"status": "placeholder", "reason": WHY_PLACEHOLDER.get(r, NO_GLB)} for r, d in devs.items() if not d["glb"]},
                **{r: {"status": "placeholder", "reason": _WHY_MODULES.get(r, NO_MODULE_GLB)} for r, m in mods.items() if not m["glb"]},
            },
            "rights": {
                "rights_note_packs": [p for p in packs if manifests[p].get("rights_note")],
                "rights_note_missing_packs": [p for p in packs if not manifests[p].get("rights_note")],
                "trademark_pending": bool(tm),
                "trademark_pending_assets": tm,
                "logo_profile": "public",
            },
            "nos_profile": nos_profile(vid, registry),
            "signature": None,
        }
    return out


def render(bundle: dict) -> str:
    return json.dumps(bundle, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if the committed bundles drift")
    check = ap.parse_args().check
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    want = {f"{vid}.json": render(b) for vid, b in build(inv.scan(), registry).items()}
    have = {p.name: p.read_text(encoding="utf-8").replace("\r\n", "\n")
            for p in inv.BUNDLES.glob("*.json") if p.name not in NOT_BUNDLES}
    drift = sorted({n for n in want if want[n] != have.get(n)} | (set(have) - set(want)))
    if check:
        for name in drift:
            print(f"DRIFT {name}")
        print(f"{'FAIL' if drift else 'OK'} {len(want)} vendor bundles")
        return 1 if drift else 0
    for name in set(have) - set(want):
        (inv.BUNDLES / name).unlink()
    for name in drift:
        if name in want:
            (inv.BUNDLES / name).write_text(want[name], encoding="utf-8", newline="\n")
    print(f"wrote {len(drift)} of {len(want)} vendor bundles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
