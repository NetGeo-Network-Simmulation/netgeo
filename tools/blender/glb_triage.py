"""Shape triage for every device chassis GLB (no Blender needed: reads the glTF JSON chunk only).

For each bundled device -> GLB it prints the pack fidelity grade, triangle and primitive counts, and which interaction
features are missing against the pack: port hooks (``port_NNN`` vs the pack's data ports), LEDs (``led_*`` nodes or the
``leds`` quad mesh), FRU anchors (``psu_bay_*``/``fan_bay_*`` when the pack has PSU/fan slots) and real vent geometry
(``vent_geo``/``ventslots`` in the fidelity_spec SKU, or a node named ``vent``; atlas-painted vents do not count, and a
legacy build_assets.py model reports ``vent?``). The ``weak`` score ranks the least readable
shapes first: missing features plus a low-detail penalty.

    python3 tools/blender/glb_triage.py [--top N] [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "frontend" / "public"
PASSIVE = {"odf", "patch", "duct"}
SEALED = {"ap", "pdu"}  # sealed ceiling APs and fanless rack PDUs: no vents to model
NON_DATA = {"console", "usb", "usb-a", "usb-c", "micro-usb", "mini-dp", "serial", "hdmi", "vga", "voice", "power"}


def gltf_json(path: Path) -> dict:
    with path.open("rb") as handle:
        head = handle.read(20)
        if head[:4] != b"glTF":
            raise ValueError(f"{path} is not a binary glTF")
        length = struct.unpack("<I", head[12:16])[0]
        return json.loads(handle.read(length))


def stats(doc: dict) -> dict:
    acc = doc.get("accessors", [])
    tris = prims = 0
    for mesh in doc.get("meshes", []):
        for prim in mesh["primitives"]:
            prims += 1
            idx = prim.get("indices")
            tris += (acc[idx]["count"] if idx is not None else acc[prim["attributes"]["POSITION"]]["count"]) // 3
    names = [n.get("name", "") for n in doc.get("nodes", [])]
    labels = names + [m.get("name", "") for m in doc.get("meshes", [])] + [m.get("name", "") for m in doc.get("materials", [])]
    return {
        "tris": tris, "prims": prims,
        "ports": sum(1 for n in names if re.fullmatch(r"port_\d+", n)),
        "leds": sum(1 for n in names if n.startswith("led_")) + (1 if "leds" in names else 0)
        + sum(1 for label in labels if "-led-" in label),
        "psu_bays": sum(1 for n in names if n.startswith(("psu_bay", "slot_psu"))),
        "fan_bays": sum(1 for n in names if n.startswith(("fan_bay", "slot_fan"))),
        "module_slots": sum(1 for n in names if n.startswith("slot_")),
        "vent_named": any("vent" in label.lower() for label in labels),
    }


def spec_by_glb() -> dict[str, dict]:
    """GLB path -> its fidelity_spec SKU dict (pure data), via the BUILDERS table text in fidelity_devices.py."""
    sys.path.insert(0, str(Path(__file__).parent))
    import fidelity_spec as spec  # no bpy
    src = (Path(__file__).parent / "fidelity_devices.py").read_text(encoding="utf-8")
    out = {}
    for key, parts in re.findall(r"'([\w.-]+)': \([^\n]*?os\.path\.join\(([^)]*)\)\)", src):
        path = "/3d/" + "/".join(re.findall(r"'([^']+)'", parts))
        if key in spec.SKUS:
            try:
                out[path] = spec.SKUS[key]()
            except Exception as error:  # noqa: BLE001 - a spec that needs build-time context just stays unknown
                print(f"[triage] {key}: spec unavailable ({error})", file=sys.stderr)
    return out


def has_static_leds(sku: dict) -> bool:
    """Painted (unhooked) LEDs / displays the fidelity builder bakes into the detail mesh."""
    items = [i for side in ("extras", "fparts", "rparts") for i in sku.get(side) or [] if isinstance(i, (list, tuple)) and i]
    return bool(sku.get("top_led") or sku.get("cabinet") or sku.get("round") or sku.get("light_bar")) or any(
        str(i[0]).startswith("led") or i[0] == "lcd" for i in items)


def has_vent_geo(sku: dict) -> bool:
    items = [i for side in ("front", "rear", "top", "fparts", "rparts") for i in sku.get(side) or [] if isinstance(i, (list, tuple)) and i]
    return bool(sku.get("vent_geo") or sku.get("top_slots") or sku.get("front_fins") or sku.get("outdoor")
                or (sku.get("cabinet") or {}).get("louvres")) or any(i[0] in ("ventslots", "vent-hex", "vent_hex", "zigzag") for i in items)


def pack_devices() -> dict[str, dict]:
    out = {}
    for path in (ROOT / "network" / "devices" / "packs").glob("*/devices/*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else data.get("devices", [])
        pack = path.parent.parent.name
        for dev in items:
            if isinstance(dev, dict) and "id" in dev:
                out[f"{pack}:{dev['id']}"] = dev
    return out


def rows() -> list[dict]:
    devices = pack_devices()
    specs = spec_by_glb()
    seen, out = set(), []
    for bundle in sorted((ROOT / "network" / "devices" / "bundles").glob("*.json")):
        assets = json.loads(bundle.read_text(encoding="utf-8")).get("assets", {}).get("devices", {})
        for dev_id, asset in sorted(assets.items()):
            glb = PUBLIC / asset["glb"].lstrip("/")
            if not glb.exists() or dev_id in seen:
                continue
            seen.add(dev_id)
            dev = devices.get(dev_id, {})
            s = stats(gltf_json(glb))
            sku = specs.get(asset["glb"])
            want_ports = sum(int(p.get("count") or 1) for p in dev.get("ports") or [] if str(p.get("type", "")).lower() not in NON_DATA)
            slots = dev.get("slots") or []
            want_psu = any("psu" in (s_.get("accepts") or []) for s_ in slots)
            want_fan = any("fan" in (s_.get("accepts") or []) for s_ in slots)
            # modular chassis: the app mounts the pack's default boards/PSUs/fans at its slot anchors, so judge the assembly
            mod_tris = 0
            if s["module_slots"] or s["psu_bays"] or s["fan_bays"]:
                for slot in slots:
                    part = slot.get("default_module")
                    glb_mod = PUBLIC / "3d" / "modules" / f"{str(part).lower()}.glb"
                    if part and glb_mod.exists():
                        mod_tris += stats(gltf_json(glb_mod))["tris"]
            s["assembled_tris"] = s["tris"] + mod_tris
            boards = mod_tris > 0  # mounted boards carry the status LEDs
            fan_mod = any("fan" in (sl.get("accepts") or []) and sl.get("default_module") for sl in slots)
            missing = []
            if want_ports and s["ports"] == 0 and s["module_slots"]:
                pass  # modular chassis: ports arrive with the line cards mounted at its slot_* anchors
            elif want_ports and s["ports"] == 0:
                missing.append("ports")
            elif want_ports and s["ports"] < want_ports:
                missing.append(f"ports {s['ports']}/{want_ports}")
            kind = dev.get("kind", "?")
            passive = kind in PASSIVE
            if s["leds"] == 0 and not passive and not boards and not (sku and has_static_leds(sku)):
                missing.append("leds")
            if want_psu and not s["psu_bays"]:
                missing.append("psu-anchor")
            if want_fan and not s["fan_bays"]:
                missing.append("fan-anchor")
            s["vent_geo"] = s.pop("vent_named") or (has_vent_geo(sku) if sku else None)
            if passive or kind in SEALED or fan_mod:  # fan_mod: the mounted fan tray is the airflow path
                pass  # passive panels and sealed ceiling APs have no ventilation to model
            elif s["vent_geo"] is False:
                missing.append("vent-geo")
            elif s["vent_geo"] is None:
                missing.append("vent?")
            low_detail = 2 if s["assembled_tris"] < 800 else 1 if s["assembled_tris"] < 1600 else 0
            out.append({
                "device": dev_id, "glb": asset["glb"], "kind": dev.get("kind", "?"), "fidelity": dev.get("fidelity", "preview"),
                **s, "want_ports": want_ports, "missing": missing,
                "weak": len(missing) + low_detail + (1 if s["prims"] <= 2 else 0),
            })
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--top", type=int, default=0, help="only the N weakest")
    ap.add_argument("--json", help="also write all rows to this file")
    args = ap.parse_args()
    table = sorted(rows(), key=lambda r: (-r["weak"], r["tris"], r["device"]))
    if args.json:
        Path(args.json).write_text(json.dumps(table, indent=1) + "\n", encoding="utf-8")
    shown = table[: args.top] if args.top else table
    print(f"{'weak':>4} {'fidelity':9} {'kind':10} {'tris':>6} {'+mods':>6} {'prim':>4} {'ports':>9}  device / missing")
    for r in shown:
        print(f"{r['weak']:>4} {r['fidelity']:9} {r['kind'][:10]:10} {r['tris']:>6} {r['assembled_tris']:>6} {r['prims']:>4} "
              f"{r['ports']:>4}/{r['want_ports']:<4}  "
              f"{r['device']}  [{', '.join(r['missing']) or 'ok'}]")
    print(f"{len(table)} device GLBs; weak>=4: {sum(r['weak'] >= 4 for r in table)}")


if __name__ == "__main__":
    main()
