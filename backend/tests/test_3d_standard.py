"""The standard every device model meets (tools/blender/FIDELITY.md, "The standard every device meets"), over all packed devices.

Geometry is meshopt-compressed, so the test reads what plain glTF JSON holds: nodes, extras, accessor bounds and image headers. What
needs the geometry (how deep a connector is, what is on the rear, the atlas scale) the builder writes into the extras.
ALLOW lists what still fails; it may only shrink: an entry that passes fails the test."""
from __future__ import annotations

import json
import struct
from functools import cache

import pytest

from tests.test_flagship_3d import _pack_ifnames
from tests.test_module_seating import DEVICE_ASSETS, PUBLIC, _bounds, triage

DEVICES = triage.pack_devices()
FLAT_KINDS = {"ap", "host", "odf", "patch", "duct", "pdu", "dc-pdu", "ats", "battery"}  # no rack rear to speak of
TOL_MM, MAX_BYTES, MAX_TOTAL = 3.0, 1_500_000, 35_000_000

# pack `inlet_type` -> the inlet the model draws for it, where the names differ
INLETS = {t: t for t in ("iec-c14", "iec-c20", "dc-plug")} | {"dc-ring-lug": "dc-terminal", "dc-two-hole-lug": "dc-studs"}

NO_ATLAS = "a build_assets.py model of plain materials, no printed face"
FEW = "the maker's pages in the pack state no more parts for the rear"
ALLOW: dict[str, dict[str, str]] = {
    "cell-site:ericsson-baseband-6648-gnb": {"envelope": "352 mm is the body; its cable bracket reaches 383 mm in Ericsson's data"},
    "firewalls:barracuda-cloudgen-f400c": {"rear": FEW},
    "olt:huawei-ma5800-x2": {"rear": FEW},
    "olt:iskratel-lumia-t14": {"ports": "two SFP uplinks of the pack are not in the maker's leaflet"},
    "olt:vsol-v5600x7": {"rear": FEW},
    "optical-transport:nokia-1830-pss-roadm": {"rear": FEW},
    "optical-transport:padtec-combiner-10g-odu-xc": {"rear": FEW},
    "passive:corning-cch-01u": {"atlas": NO_ATLAS},
    "passive:hubersuhner-lisa-1u-right": {"atlas": NO_ATLAS},
    "passive:panduit-dp246x88tgy": {"atlas": NO_ATLAS},
    "passive:panduit-dp48688tgy": {"atlas": NO_ATLAS},
    "passive:panduit-wmpfse": {"atlas": NO_ATLAS},
    "passive:rittal-pdu-7955-255": {"atlas": NO_ATLAS},
    "power:delta-dps-2900b-48-3": {"rear": FEW},
    "power:delta-modulon-dph-80k": {"atlas": "a floor cabinet with one name on it, 1.5 px/mm"},
    "power:huawei-dcdu-12b": {"atlas": NO_ATLAS, "envelope": "breakers and terminals stand before the 65 mm body; the pack figure is a reseller's"},
    "power:huawei-ups5000-e-120k-fm": {"atlas": "a floor cabinet with one name on it, 1.5 px/mm"},
    "power:pylontech-us2000c": {"atlas": NO_ATLAS},
    "power:vertiv-netsure-inverter-cassette": {"rear": FEW},
    "power:vertiv-pss4850-23gv": {"rear": FEW},
    "routers:draytek-vigor-3912": {"rear": FEW},
    "routers:mikrotik-ccr2004-1g-12s-2xs": {"rear": FEW},
    "routers:nokia-7750-sr-1se-edge": {"rear": FEW},
    "servers:hitachi-vsp-one-block": {"rear": FEW},
    "switches:alliedtelesis-x230-28gp": {"rear": FEW},
    "switches:aruba-2930f-access": {"rear": FEW},
    "switches:cisco-c9300-48p-access": {"envelope": "the pack depth includes the power supply, which is a module"},
    "switches:draytek-vigorswitch-q2200x": {"rear": FEW},
    "switches:huawei-s5735-l48t4s-a-v2": {"rear": FEW},
    "switches:juniper-qfx5120-48y": {"ports": "the pack counts et-0/0/1..48 and et-0/0/48..55; Juniper numbers them 0..55"},
    "switches:ruckus-icx8200-48p": {"rear": FEW},
    "switches:ubiquiti-usw-pro-48": {"rear": FEW},
}


@cache
def _glb(rel: str) -> tuple[dict, bytes]:
    raw = (PUBLIC / rel.lstrip("/")).read_bytes()
    size = struct.unpack_from("<I", raw, 12)[0]
    return json.loads(raw[20:20 + size]), raw[28 + size:]


def _webp_width(doc: dict, blob: bytes, image: int) -> int:
    view = doc["bufferViews"][doc["images"][image]["bufferView"]]
    at = blob[view.get("byteOffset", 0):]
    assert at[12:16] == b"VP8L", "not a lossless WebP"
    return (struct.unpack_from("<I", at, 21)[0] & 0x3FFF) + 1


def _failures(key: str) -> dict[str, str]:
    """Rule -> what is wrong, for the rules this model breaks."""
    dev, (doc, blob) = DEVICES[key], _glb(DEVICE_ASSETS[key]["glb"])
    nodes = {n["name"]: n.get("extras", {}) for n in doc["nodes"] if "name" in n}
    face = next((n for n in doc["nodes"] if "rear_parts" in n.get("extras", {})), None)
    slots, phys, bad = dev.get("slots") or [], dev["physical"], {}
    boards = any(s.get("default_module") for s in slots if s["slot_type"] not in ("psu", "fan"))
    ports = sorted((e for n, e in nodes.items() if n.startswith("port_")), key=lambda e: e.get("ordinal", 0))
    want = _pack_ifnames(dev)

    # 1 + 2: hooks = pack interfaces in pack order (boards that the app seats bring their own)
    if [p.get("ifname") for p in ports] != want and not (boards and not ports):
        bad["ports"] = f"{len(ports)} hooks for {len(want)} interfaces"
    if any(not {"type", "pack_type", "plane", "ordinal", "ifname"} <= p.keys() for p in ports):
        bad["extras"] = "a port hook without type, pack_type, plane, ordinal or ifname"
    # 3: recessed connectors
    shallow = [p["ifname"] for p in ports if not p.get("virtual") and not p.get("slot") and p.get("type") != "radio" and p.get("recess_mm", 0) < 3]
    if shallow:
        bad["depth"] = f"not recessed: {shallow[:4]}"
    # 4: lights
    if want and dev["kind"] not in FLAT_KINDS - {"ap", "host"} and not (boards and not ports) and not any(n.startswith("led_") for n in nodes):
        bad["leds"] = "no LED node"
    # 5: the rear of a rack unit
    lo, hi = _bounds(doc)
    size = [(b - a) * 1000 for a, b in zip(lo, hi)]
    parts = face["extras"]["rear_parts"] if face else ""
    if phys.get("ru") and size[0] > 430 and dev["kind"] not in FLAT_KINDS and not (face and face["extras"].get("front_access")) \
            and sum(int(p.split(":")[1]) for p in parts.split()) < 4:
        bad["rear"] = parts or "nothing"
    # 6: module anchors
    missing = {f"{s['slot_type']}_bay_{s['id'].removeprefix(s['slot_type'])}" if s["slot_type"] in ("psu", "fan") else f"slot_{s['id']}" for s in slots} - nodes.keys()
    missing = {m for m in missing if f"slot_{m.replace('_bay_', '')}" not in nodes}
    if missing:
        bad["anchors"] = f"no {sorted(missing)[:4]}"
    # 10: power inlets of a supply that is built in, of the kind the pack names
    supply = dev.get("power_supply") or {}
    if phys.get("ru") and supply.get("count") and supply.get("input") in ("ac", "dc", "ac-hvdc") and supply.get("kind") != "external-adapter" and not any(s["slot_type"] == "psu" for s in slots):
        inlets = [e.get("type", "") for n, e in nodes.items() if n.startswith("inlet_")]
        fits = INLETS.get(supply.get("inlet_type"), "dc-" if supply["input"] == "dc" else "iec-")
        if len(inlets) < supply["count"] or not all(t.startswith(fits) for t in inlets):
            bad["inlets"] = f"{inlets} for {supply['count']} x {supply.get('inlet_type') or supply['input']}"
    # 7: legible faces
    if dev["kind"] != "ap":
        if not face:
            bad["atlas"] = "no atlas"
        else:
            prim = doc["meshes"][face["mesh"]]["primitives"][0]
            at = doc["accessors"][prim["attributes"]["POSITION"]]
            texture = doc["textures"][doc["materials"][prim["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"]]
            width = _webp_width(doc, blob, texture["extensions"]["EXT_texture_webp"]["source"])
            scale = face["extras"]["atlas_px_mm"]
            if scale < 4 or width < scale * (at["max"][0] - at["min"][0]) * 1000 * .99:
                bad["atlas"] = f"{scale} px/mm, {width} px wide"
    # 8: envelope
    for name, got in zip(("width_mm", "height_mm", "depth_mm"), size):
        pack = phys.get(name)
        ears = name == "width_mm" and abs(got - 482.6) < 1 and (pack or 0) < 482.6
        if pack and abs(got - pack) > TOL_MM and not ears:
            bad["envelope"] = f"{name} {got:.1f} mm, pack {pack}"
    # 9: weight
    if (PUBLIC / DEVICE_ASSETS[key]["glb"].lstrip("/")).stat().st_size > MAX_BYTES:
        bad["bytes"] = "over 1.5 MB"
    if any(i.get("mimeType") != "image/webp" for i in doc.get("images", [])):
        bad["webp"] = "a texture that is not WebP"
    return bad


@pytest.mark.parametrize("key", sorted(DEVICE_ASSETS))
def test_model_meets_the_standard(key):
    bad, allowed = _failures(key), ALLOW.get(key, {})
    assert {r: why for r, why in bad.items() if r not in allowed} == {}
    assert not allowed.keys() - bad.keys(), f"{key} passes these rules now: take them off ALLOW"


def test_all_models_together_stay_small():
    files = list((PUBLIC / "3d").rglob("*.glb"))
    assert sum(f.stat().st_size for f in files) < MAX_TOTAL


if __name__ == "__main__":  # prints what fails, to write ALLOW from
    for k in sorted(DEVICE_ASSETS):
        if f := _failures(k):
            print(k, f)
