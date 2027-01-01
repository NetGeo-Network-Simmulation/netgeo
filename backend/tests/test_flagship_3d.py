"""C-3D13 fidelity gate: verified/spec-verified 3D devices carry evidence and GLB hooks that match the pack.

Every other pack device must stay `preview`. Spec-verified devices must name the measured same-family template that
supplied their port positions. The GLB is read as plain glTF JSON (no bpy / three needed)."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from app.api import device_types as dt
from app.services.device_pack_archive import check_device
from app.services.panel import BUTTONS, buttons_for, has_screen

ROOT = Path(__file__).resolve().parents[2]
PACKS = ROOT / "network" / "devices" / "packs"
GLBS = ROOT / "frontend" / "public" / "3d" / "brands"
EVIDENCE = ROOT / "network" / "devices" / "evidence"

# pack id -> (GLB, expected btn_ actions, expected extra PSU depth in mm that the seated module adds beyond the bare chassis GLB)
FLAGSHIP = {
    "routers:mikrotik-ccr2116-12g-4splus": ("mikrotik/ccr2116-12g-4splus.glb", {"reset", "mode"}, 0),
    "routers:mikrotik-ccr2004-1g-12s-2xs": ("mikrotik/ccr2004-1g-12s-2xs.glb", {"reset"}, 0),
    "routers:mikrotik-hex-rb750gr3": ("mikrotik/hex-rb750gr3.glb", set(), 0),
    "routers:mikrotik-rb5009ug-s-in": ("mikrotik/rb5009ug-s-in.glb", set(), 0),
    "routers:ubiquiti-udm-pro": ("ubiquiti/udm-pro.glb", {"reset"}, 0),
    "routers:juniper-mx204-edge": ("juniper/mx204.glb", set(), 0),
    "switches:cisco-c9300-48p-access": ("cisco/c9300-48p-nm8x.glb", {"mode"}, 40),
    "power:eaton-9px3000irt2u": ("eaton/9px3000irt2u.glb", {"power", "up", "down", "ok", "esc"}, 0),
    # S3 (7 Nov): order and offsets measured on official images => verified, except where the image could not be obtained
    "firewalls:paloalto-pa3410-ngfw": ("paloalto/pa-3410.glb", set(), 0),
    "firewalls:paloalto-pa5550-dc-ngfw": ("paloalto/pa-5550.glb", set(), 0),
    "firewalls:fortinet-fortigate-120g-utm": ("fortinet/fg-120g.glb", set(), 0),
    "switches:ale-os6560-p48x4": ("ale/os6560-p48x4.glb", set(), 0),
    "switches:ubiquiti-usw-pro-48": ("ubiquiti/usw-pro-48.glb", set(), 0),
    # S3 servers (7 Nov): SR650 V4 verified (official Lenovo Press figures); DL380 Gen12 preview (hpe.com unreachable)
    "servers:lenovo-sr650-v4": ("lenovo/sr650-v4.glb", set(), 0),
    "servers:hpe-dl380-gen12-8sff": ("hpe/dl380-gen12-8sff.glb", {"power"}, 0),
    # C-3D13c substitute (8 Nov): official labelled front+rear brochure photos measured
    "switches:mikrotik-crs326-l3": ("mikrotik/crs326-24s-2q.glb", {"reset"}, 0),
    # Batch 1 (25 Nov): hooks and positions measured on labelled vendor panels.
    "firewalls:fortinet-fortigate-900g-ngfw": ("fortinet/fg-900g.glb", set(), 0),
    "firewalls:fortinet-fortigate-700g-ngfw": ("fortinet/fg-700g.glb", {"unknown"}, 0),
    "firewalls:fortinet-fortigate-200g-ngfw": ("fortinet/fg-200g.glb", {"unknown"}, 0),
    "firewalls:paloalto-pa560-ngfw": ("paloalto/pa-560.glb", set(), 0),
    "switches:netgear-m4300-52g-poe-plus": ("netgear/m4300-52g-poe-plus.glb", set(), 0),
    "switches:juniper-ex4400-48p": ("juniper/ex4400-48p.glb", set(), 0),
    "routers:ufispace-s9600-72xc": ("ufispace/s9600-72xc.glb", set(), 0),
    "switches:celestica-es1500-48": ("celestica/es1500-48.glb", set(), 0),
    "switches:celestica-ds5000": ("celestica/ds5000.glb", set(), 0),
    # Batch 3 (25 Nov): MikroTik non-flagship SKUs verified on their own official panel images.
    "routers:mikrotik-e50ug": ("mikrotik/e50ug.glb", {"reset", "mode"}, 0),
    "cell-site:mikrotik-ltap-lte7-fwa": ("mikrotik/ltap-lte7-kit.glb", {"reset"}, 0),
    "wireless-ap:mikrotik-cap-ax-wifi6": ("mikrotik/cap-ax.glb", {"reset"}, 0),
    # Batch 4 (26 Nov): Cisco and Huawei panels measured on official product images.
    "switches:cisco-c9500-distribution": ("cisco/c9500-32c.glb", set(), 0),
    "switches:cisco-n9k-c93180yc-fx3-leaf": ("cisco/n93180yc-fx3.glb", set(), 0),
    "routers:cisco-c8235-e-g2-access": ("cisco/c8235-e-g2.glb", {"reset"}, 0),
    "wireless-ap:cisco-c9166-wifi6e": ("cisco/c9166.glb", {"reset"}, 0),
    "routers:cisco-asr9006-core": ("cisco/asr9006.glb", set(), 0),
    "switches:huawei-s5735-l48t4s-a-v2": ("huawei/s5735-l48t4s-a-v2.glb", {"mode", "pnp"}, 0),
    "olt:huawei-ma5800-x7-chassis": ("huawei/ma5800-x7.glb", set(), 0),
    "olt:huawei-ma5800-x2": ("huawei/ma5800-x2.glb", set(), 0),
}

# Pack key -> (measured same-family template sibling, why its panel geometry transfers).
# These devices stay outside FLAGSHIP: their SKU datasheet is authoritative for dimensions and inventory,
# while only the documented sibling layout supplies positions.
SPEC_VERIFIED: dict[str, tuple[str, str]] = {}


def _pack_device(key: str) -> dict:
    pack, dev_id = key.split(":")
    for path in sorted((PACKS / pack / "devices").glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        devices = doc["devices"] if isinstance(doc, dict) else doc
        for dev in devices:
            if dev["id"] == dev_id:
                return dev
    raise KeyError(f"{key} is not in the {pack} pack")


def _glb(rel: str) -> dict:
    raw = (GLBS / rel).read_bytes()
    return json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])


def _nodes(rel: str) -> dict[str, dict]:
    return {n["name"]: n.get("extras", {}) for n in _glb(rel)["nodes"] if "name" in n}


def _pack_ifnames(dev: dict) -> list[str]:
    out: list[str] = []
    for p in dev.get("ports", []):
        pattern, count, base = p["pattern"], p.get("count", 1), p.get("base", 1)
        out += [pattern.format(n=base + i) for i in range(count)] if "{n}" in pattern else [pattern] * count
    return out


@pytest.mark.parametrize("key", FLAGSHIP)
def test_ports_and_hooks_match_pack(key):
    glb, _, _ = FLAGSHIP[key]
    nodes, dev = _nodes(glb), _pack_device(key)
    ports = sorted((n for name, n in nodes.items() if name.startswith("port_")), key=lambda e: e["ordinal"])
    # GLB port count and order == pack interface order
    expected = _pack_ifnames(dev)  # C9300: NM ports (Te1/1/1-8) live in the module GLB, not the chassis
    assert [p["ifname"] for p in ports] == expected
    assert [p["ordinal"] for p in ports] == list(range(1, len(ports) + 1))
    for p in ports:
        pid = f"{p['ordinal']:03d}"
        assert nodes[f"port_{pid}"] is p
        if p.get("virtual") or p.get("slot") or p.get("role") == "console":  # non-physical / module / serial port
            continue
        assert f"led_p{pid}_link" in nodes
        assert (f"led_p{pid}_act" in nodes) == (p["type"] == "rj45")
    # LED indices are unique (the shader addresses LED i from a data texture)
    idx = [e["led_index"] for name, e in nodes.items() if name.startswith("led_")]
    assert len(idx) == len(set(idx))


@pytest.mark.parametrize("key", FLAGSHIP)
def test_buttons_and_sys_leds(key):
    glb, actions, _ = FLAGSHIP[key]
    nodes = _nodes(glb)
    assert {e["action"] for name, e in nodes.items() if name.startswith("btn_")} == actions
    pack = dt.device_index()[key]
    # every control that is drawn does something: `unknown` and `pnp` only say what they are
    assert actions - {"unknown", "pnp"} <= set(buttons_for(pack)) <= set(BUTTONS)
    assert ("scr_main" not in nodes) or has_screen(pack)
    if key.startswith(("routers:mikrotik-ccr2116", "switches:cisco")):
        assert [n for n in nodes if n.startswith("led_sys_")]


@pytest.mark.parametrize("key", FLAGSHIP)
def test_module_anchors_match_pack(key):
    glb, _, _ = FLAGSHIP[key]
    nodes, dev = _nodes(glb), _pack_device(key)
    slots = dev.get("slots") or []
    psu = sum(s["slot_type"] == "psu" for s in slots)  # CCR2004 PSU size/hot-swap unpublished: no anchors
    assert len([n for n in nodes if n.startswith("psu_bay_")]) == psu
    assert len([n for n in nodes if n.startswith("fan_bay_")]) == sum(s["slot_type"] == "fan" for s in slots)
    other = {f"slot_{s['id']}" for s in slots if s["slot_type"] not in ("psu", "fan")}
    assert {n for n in nodes if n.startswith("slot_")} == other


def test_eaton_power_connectors_and_screen():
    nodes, dev = _nodes(FLAGSHIP["power:eaton-9px3000irt2u"][0]), _pack_device("power:eaton-9px3000irt2u")
    outs = [e["type"] for n, e in sorted(nodes.items()) if n.startswith("outlet_")]
    assert outs == [f"iec-{o['type'].split('-')[1]}" for o in dev["power_source"]["outlets"] for _ in range(o["count"])]
    assert [e["type"] for n, e in nodes.items() if n.startswith("inlet_")] == ["iec-c20"]
    assert nodes["scr_main"]["kind"] == "lcm"


def test_udm_pro_has_eight_front_rj45_hooks_at_evidence_positions():
    doc = _glb(FLAGSHIP["routers:ubiquiti-udm-pro"][0])
    ports = sorted(
        (n for n in doc["nodes"] if n.get("name", "").startswith("port_") and n.get("extras", {}).get("ifname", "").startswith("LAN")),
        key=lambda n: n["extras"]["ordinal"],
    )
    assert len(ports) == 8
    expected = [
        (float(x) / 1000, float(z) / 1000)
        for x in (-95.6, -79.7, -64.1, -48.2)
        for z in (6.8, -6.8)
    ]
    for port, (x, y) in zip(ports, expected):
        assert port["extras"]["plane"] == "front"
        assert abs(port["translation"][0] - x) <= 0.0015
        assert abs(port["translation"][1] - y) <= 0.0015


@pytest.mark.parametrize("key", FLAGSHIP)
def test_glb_depth_matches_pack(key):
    """Chassis bbox (accessor min/max, metres) vs the pack's V dimensions; the C9300 pack depth is the assembled one (bare chassis + PSU)."""
    glb, _, extra = FLAGSHIP[key]
    doc, phys = _glb(glb), _pack_device(key)["physical"]
    if "depth_mm" not in phys:  # ALE OS6560: pack carries no chassis dimensions
        pytest.skip("pack has no V depth")
    pos = [doc["accessors"][p["attributes"]["POSITION"]] for m in doc["meshes"] for p in m["primitives"]]
    lo = [min(a["min"][i] for a in pos) for i in range(3)]
    hi = [max(a["max"][i] for a in pos) for i in range(3)]
    height, depth = (hi[1] - lo[1]) * 1000, (hi[2] - lo[2]) * 1000
    assert abs(height - phys["height_mm"]) < 1.0
    assert abs(depth + extra - phys["depth_mm"]) < 1.5


# Preview devices (8 Nov 2026): C9300 (NM port order), Eaton (perspective image), OS6560-P48X4 (no front image), DL380 (perspective render).
PREVIEW = {"switches:cisco-c9300-48p-access", "power:eaton-9px3000irt2u", "switches:ale-os6560-p48x4", "servers:hpe-dl380-gen12-8sff"}
VERIFIED = set(FLAGSHIP) - PREVIEW


def test_only_declared_devices_are_verified_or_spec_verified():
    verified = set()
    spec_verified = set()
    for pack in sorted(PACKS.glob("*/devices/*.json")):
        doc = json.loads(pack.read_text(encoding="utf-8"))
        for d in doc["devices"] if isinstance(doc, dict) else doc:
            fidelity = d.get("fidelity", "preview")
            assert fidelity in ("preview", "verified", "spec-verified")
            key = f"{pack.parent.parent.name}:{d['id']}"
            if fidelity == "verified":
                verified.add(key)
            elif fidelity == "spec-verified":
                assert key in SPEC_VERIFIED, f"{key} needs a measured template sibling"
                spec_verified.add(key)
            assert dt._device_json_to_type(pack.parent.parent.name, d).fidelity == d.get("fidelity", "preview")
    assert verified == VERIFIED
    assert spec_verified == set(SPEC_VERIFIED)


@pytest.mark.parametrize("key", SPEC_VERIFIED)
def test_spec_verified_records_template_sibling(key):
    sibling, why = SPEC_VERIFIED[key]
    dev, template = _pack_device(key), _pack_device(sibling)
    assert dev.get("fidelity") == "spec-verified"
    assert dev.get("physical") and template.get("physical")
    text = (EVIDENCE / f"{key.split(':')[1]}.md").read_text(encoding="utf-8")
    assert f"template_sibling: {sibling}" in text
    assert why in text


def test_spec_verified_tier_survives_the_device_type_contract():
    dev = {"id": "same-family-sku", "display_name": "Same-family SKU", "kind": "router",
           "vendor": "Example", "fidelity": "spec-verified"}
    findings: list[str] = []
    check_device("routers", "routers.json", dev, findings)
    assert not findings
    assert dt._device_json_to_type("routers", dev).fidelity == "spec-verified"


@pytest.mark.parametrize("key", FLAGSHIP)
def test_evidence_table_is_tracked_and_complete(key):
    text = (EVIDENCE / f"{key.split(':')[1]}.md").read_text(encoding="utf-8")
    for heading in ("## Chassis", "## Ports", "## PSU, fans and slots", "## Hooks", "## Open items"):
        assert heading in text
    dev = _pack_device(key)
    for p in dev.get("ports", []):  # every pack port group is named (first and last interface) in the table
        names = _pack_ifnames({"ports": [p]})
        assert names[0] in text and names[-1] in text
    assert "V" in text and "UNVERIFIED" in text and "position_source" in text


def test_sfp_cage_opening_fits_sff8432_body():
    """The shared builder's SFP opening must clear the V SFF-8432 body (13.55 x 8.55 mm)."""
    import re
    src = (ROOT / "tools" / "blender" / "fidelity.py").read_text(encoding="utf-8")
    w, h = map(float, re.search(r"SFP_OPEN = \(([\d.]+), ([\d.]+)\)", src).groups())
    assert w > 13.55 and h > 8.55
    assert "13.4, 8.5" not in (ROOT / "tools" / "blender" / "fidelity_devices.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("key", FLAGSHIP)
def test_evidence_records_scale_factor_status(key):
    import re
    text = (EVIDENCE / f"{key.split(':')[1]}.md").read_text(encoding="utf-8")
    assert "scale_factor=" in text
    if key in VERIFIED:  # verified devices carry a measured numeric scale_factor and the measurement section
        assert "UNMEASURED" not in text and re.search(r"scale_factor=\d+(?:\.\d+)? mm/px", text)
        assert "## Measurement (official images" in text
    else:
        assert "UNMEASURED" in text and "## Measurement attempt" in text


@pytest.mark.parametrize("name", ["zte-zxa10-c620"])
def test_olt_evidence_present_and_preview(name):
    """The ZTE OLT stays preview; measured Huawei OLTs are covered by FLAGSHIP."""
    text = (EVIDENCE / f"{name}.md").read_text(encoding="utf-8")
    for heading in ("## Chassis", "## Ports", "## PSU, fans and slots", "## Hooks", "## Open items", "## Measurement attempt"):
        assert heading in text
    assert "`fidelity: preview`" in text and "UNMEASURED" in text
    dev = _pack_device(f"olt:{name}")
    assert dev.get("fidelity", "preview") == "preview"
    for p in dev["ports"]:
        names = _pack_ifnames({"ports": [p]})
        assert names[0] in text and names[-1] in text
