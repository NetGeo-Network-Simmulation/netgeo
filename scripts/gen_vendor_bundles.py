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
NO_MODULE_GLB = "no module GLB is registered for this part in the modules manifest or frontend moduleAssets.ts"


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
                **{r: {"status": "placeholder", "reason": NO_GLB} for r, d in devs.items() if not d["glb"]},
                **{r: {"status": "placeholder", "reason": NO_MODULE_GLB} for r, m in mods.items() if not m["glb"]},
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
