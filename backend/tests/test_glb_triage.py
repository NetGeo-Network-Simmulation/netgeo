"""tools/blender/glb_triage.py: the shape-triage table reads every bundled device GLB without Blender."""
import importlib.util
import pathlib

_p = pathlib.Path(__file__).resolve().parents[2] / "tools" / "blender" / "glb_triage.py"
_s = importlib.util.spec_from_file_location("glb_triage_t", _p)
triage = importlib.util.module_from_spec(_s)
_s.loader.exec_module(triage)


def test_every_bundled_device_glb_is_measured_and_hooked_skus_are_not_flagged():
    rows = {r["device"]: r for r in triage.rows()}
    assert len(rows) >= 150 and all(r["tris"] > 0 and r["prims"] > 0 for r in rows.values())
    c9300 = rows["switches:cisco-c9300-48p-access"]
    assert c9300["ports"] >= 48 and not [m for m in c9300["missing"] if m.startswith("ports")] and "leds" not in c9300["missing"]
    ups = rows["power:huawei-ups5000-e-120k-fm"]          # RC4 cabinet uplift: real door/rear vent slots
    assert ups["vent_geo"] is True and ups["tris"] > 1000
