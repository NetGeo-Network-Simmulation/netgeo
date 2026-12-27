"""Default FRUs use the chassis bay's horizontal axes and stay inside its anchor envelope."""
from __future__ import annotations

import importlib.util
import json
import math
import re
import struct
from pathlib import Path

import pytest

from tests.test_flagship_3d import _pack_device

ROOT = Path(__file__).resolve().parents[2]
BUNDLES = ROOT / "network" / "devices" / "bundles"
PUBLIC = ROOT / "frontend" / "public"
TOL_MM = 2.0

_triage_path = ROOT / "tools" / "blender" / "glb_triage.py"
_triage_spec = importlib.util.spec_from_file_location("module_seating_triage", _triage_path)
triage = importlib.util.module_from_spec(_triage_spec)
_triage_spec.loader.exec_module(triage)
SPECS = triage.spec_by_glb()

BLANK_FALLBACK = {
    "olt:huawei-ma5800-x7-chassis": "MA5800-X7-BLANK",
    "olt:huawei-ma5800-x2": "MA5800-X2-BLANK",
}
REPORTED_VERIFIED = (
    "switches:cisco-c9500-distribution",
    "switches:cisco-n9k-c93180yc-fx3-leaf",
    "routers:cisco-c8235-e-g2-access",
    "routers:cisco-asr9006-core",
    "switches:huawei-s5735-l48t4s-a-v2",
    "olt:huawei-ma5800-x7-chassis",
    "olt:huawei-ma5800-x2",
    "routers:mikrotik-rb5009ug-s-in",
)


def _gltf(path: Path) -> dict:
    raw = path.read_bytes()
    return json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])


def _bundle_assets() -> tuple[dict[str, dict], dict[str, dict], set[str]]:
    devices, modules, placeholders = {}, {}, set()
    for path in BUNDLES.glob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        assets = doc.get("assets") or {}
        devices.update(assets.get("devices") or {})
        modules.update(assets.get("modules") or {})
        placeholders.update((doc.get("asset_status") or {}).keys())
    return devices, modules, placeholders


DEVICE_ASSETS, MODULE_ASSETS, PLACEHOLDERS = _bundle_assets()


def _mul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _node_matrix(node: dict) -> list[list[float]]:
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    sx, sy, sz = node.get("scale", (1, 1, 1))
    tx, ty, tz = node.get("translation", (0, 0, 0))
    r = (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )
    return [
        [r[0][0] * sx, r[0][1] * sy, r[0][2] * sz, tx],
        [r[1][0] * sx, r[1][1] * sy, r[1][2] * sz, ty],
        [r[2][0] * sx, r[2][1] * sy, r[2][2] * sz, tz],
        [0, 0, 0, 1],
    ]


def _transform(matrix: list[list[float]], point: tuple[float, float, float]) -> tuple[float, ...]:
    return tuple(sum(matrix[i][j] * (*point, 1)[j] for j in range(4)) for i in range(3))


def _bounds(doc: dict) -> tuple[list[float], list[float]]:
    nodes = doc["nodes"]
    points: list[tuple[float, ...]] = []

    def visit(index: int, parent: list[list[float]]) -> None:
        node = nodes[index]
        world = _mul(parent, _node_matrix(node))
        if "mesh" in node:
            for primitive in doc["meshes"][node["mesh"]]["primitives"]:
                accessor = doc["accessors"][primitive["attributes"]["POSITION"]]
                lo, hi = accessor["min"], accessor["max"]
                points.extend(
                    _transform(world, (x, y, z))
                    for x in (lo[0], hi[0])
                    for y in (lo[1], hi[1])
                    for z in (lo[2], hi[2])
                )
        for child in node.get("children", ()):
            visit(child, world)

    identity = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    for root in doc["scenes"][0]["nodes"]:
        visit(root, identity)
    return (
        [min(point[i] for point in points) for i in range(3)],
        [max(point[i] for point in points) for i in range(3)],
    )


#: Parts with a modelled handle or latch, which stands out of the bay as on the real thing (tools/blender/fru_modules.py).
HANDLED = set(re.findall(r"^    '([\w-]+)': \((?:psu|fan)", (ROOT / "tools/blender/fru_modules.py").read_text(encoding="utf-8"), re.MULTILINE))


def _identity_rotation(node: dict) -> bool:
    return math.isclose(abs(node.get("rotation", (0, 0, 0, 1))[3]), 1.0, abs_tol=1e-6)


def _spec_envelope(sku: dict | None, dev: dict, slot_id: str) -> tuple[float, float, float]:
    assert sku is not None
    for module_slot in sku.get("module_slots", ()):
        if module_slot[0] == slot_id:
            return module_slot[3], module_slot[4], 120.0
    if slot_id.startswith("psu"):
        w, h = sku.get("psu_wh", (68, 34))
    elif slot_id.startswith("fan"):
        w, h = sku.get("fan_wh", (44, 34))
    else:
        raise AssertionError(f"no source envelope for slot {slot_id}")
    return w, h, dev["physical"]["depth_mm"]


@pytest.mark.parametrize("key", REPORTED_VERIFIED)
def test_default_modules_fit_their_anchor_envelopes(key: str) -> None:
    dev = _pack_device(key)
    chassis_rel = DEVICE_ASSETS[key]["glb"]
    chassis_doc = _gltf(PUBLIC / chassis_rel.lstrip("/"))
    chassis_nodes = {node.get("name"): node for node in chassis_doc["nodes"]}
    sku = SPECS.get(chassis_rel)

    for slot in dev.get("slots") or ():
        part = slot.get("default_module")
        if not part and not slot["id"].startswith(("psu", "fan")):
            part = BLANK_FALLBACK.get(key)
        if not part:
            continue
        anchor_name = (
            f"psu_bay_{slot['id'][3:]}" if slot["id"].startswith("psu")
            else f"fan_bay_{slot['id'][3:]}" if slot["id"].startswith("fan")
            else f"slot_{slot['id']}"
        )
        anchor = chassis_nodes[anchor_name]
        module_asset = MODULE_ASSETS.get(f"modules:{part}")
        module_rel = (module_asset or {}).get("glb") or f"/3d/modules/{part.lower()}.glb"
        module_path = PUBLIC / module_rel.lstrip("/")
        if not module_path.exists():
            assert f"modules:{part}" in PLACEHOLDERS, f"{key} {slot['id']} has no GLB or placeholder status"
            continue

        module_doc = _gltf(module_path)
        assert _identity_rotation(anchor), (key, slot["id"], "bay anchor is rotated")
        for node in module_doc["nodes"]:
            if "mesh" in node and "label" not in node.get("name", ""):
                assert _identity_rotation(node), (key, slot["id"], node.get("name"), "module mesh is rotated")

        scale = anchor.get("scale", (1, 1, 1))
        lo, hi = _bounds(module_doc)
        lo = [lo[i] * scale[i] * 1000 for i in range(3)]
        hi = [hi[i] * scale[i] * 1000 for i in range(3)]
        size = [hi[i] - lo[i] for i in range(3)]
        extras = anchor.get("extras") or {}
        if {"w_mm", "h_mm", "depth_mm"} <= extras.keys():
            envelope = (extras["w_mm"], extras["h_mm"], extras["depth_mm"])
            exact_depth = "blank" not in part.lower()
        else:
            envelope = _spec_envelope(sku, dev, slot["id"])
            exact_depth = False

        assert abs(size[0] - envelope[0]) <= TOL_MM, (key, slot["id"], part, size, envelope)
        assert abs(size[1] - envelope[1]) <= TOL_MM, (key, slot["id"], part, size, envelope)
        if exact_depth:
            assert abs(size[2] - envelope[2]) <= TOL_MM, (key, slot["id"], part, size, envelope)
        else:
            assert 0 < size[2] <= envelope[2] + TOL_MM, (key, slot["id"], part, size, envelope)

        assert abs((lo[0] + hi[0]) / 2) <= TOL_MM
        assert abs((lo[1] + hi[1]) / 2) <= TOL_MM
        plane = extras.get("plane", "rear" if anchor["translation"][2] < 0 else "front")
        proud = 20.0 if part.lower() in HANDLED else TOL_MM
        if plane == "front":
            assert -TOL_MM <= hi[2] <= proud and lo[2] < -1.0, (key, slot["id"], part, lo, hi)
        else:
            assert -proud <= lo[2] <= TOL_MM and hi[2] > 1.0, (key, slot["id"], part, lo, hi)
