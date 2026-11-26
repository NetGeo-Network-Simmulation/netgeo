"""RC15 N-13: auto-rack displays pack watts but never turns a missing value into zero watts."""
import json
from pathlib import Path

from app.api.device_types import device_index
from app.api.device_types import _device_json_to_type
from app.models import Node, Rack
from app.services.auto_rack import plan, rack_placement_refusal

PACKS = Path(__file__).resolve().parents[2] / "network" / "devices" / "packs"


def test_auto_rack_uses_pack_watts_and_marks_missing_figures_not_published():
    devices = device_index()
    ids = (
        "power:eaton-9px3000irt2u",
        "switches:celestica-ds5000",
        "switches:celestica-es1500-48",
        "routers:mikrotik-e50ug",
    )
    nodes = [
        Node(
            id=f"n{i}",
            project_id="p",
            name=f"n{i}",
            kind="switch" if devices[did].icon == "ups" else devices[did].icon,
            device_type_id=did,
        )
        for i, did in enumerate(ids)
    ]
    preview = plan(nodes, [Rack(id="r1", project_id="p", name="R1", ru_height=42)], devices, {})
    rows = {row["node_id"]: row for row in preview["placements"]}

    for i in range(3):
        assert rows[f"n{i}"]["watts"] == 0
        assert rows[f"n{i}"]["power_w"] is None
        assert rows[f"n{i}"]["power_status"] == "not-published"
    assert rows["n3"]["watts"] == 10
    assert rows["n3"]["power_w"] == 10
    assert preview["racks"][0]["power_w"] == 10


def test_wall_and_outdoor_pack_devices_are_refused_for_rack_placement():
    for pack, did in (("wireless-ap", "mikrotik-cap-ax-wifi6"), ("cell-site", "mikrotik-ltap-lte7-fwa")):
        doc = json.loads((PACKS / pack / "devices" / f"{pack}.json").read_text(encoding="utf-8"))
        raw = next(device for device in doc["devices"] if device["id"] == did)
        device = _device_json_to_type(pack, raw)
        refusal = rack_placement_refusal(device, "pack")
        assert refusal is not None
        assert "not rack equipment" in refusal
        assert (device.physical or {})["form_factor"] in refusal
