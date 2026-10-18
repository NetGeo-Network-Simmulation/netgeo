"""Synthetic power devices and builders shared by the PWR-2a tests (no pack data, so every number is hand-checkable)."""
from __future__ import annotations

from app.api.device_types import DeviceType
from app.models import InstalledModule, Node, PowerFeed, Rack
from app.services.modules import ModuleType

PROJECT = "p"
RACK = Rack(id="r1", project_id=PROJECT, name="R1")
RUNTIME = {"runtime_table": {"0": [[10, 80.0], [50, 20.0], [100, 8.0]]}, "strings": 1, "chemistry": "vrla-agm", "nominal_v": 72}


def ups(did="p:ups", rated_w=3000, eta=0.95, idle=20, outlets=None, battery=RUNTIME, inlets=None):
    """UPS with a flat curve (efficiency points at 10 % and 100 % both ``eta``) and ``idle`` W no-load loss."""
    return DeviceType(
        id=did, name=did, category="power", battery=battery,
        power_source={"kind": "ups", "rated_w": rated_w, "idle_loss_w": idle,
                      "efficiency_points": [{"load_pct": 10, "eta": eta}, {"load_pct": 100, "eta": eta}],
                      "inlets": inlets or [{"type": "iec-c20", "count": 1}],
                      "outlets": outlets or [{"type": "iec-c13", "count": 4, "bank": "b1"}, {"type": "iec-c19", "count": 2, "bank": "b2"}],
                      "banks": [{"id": "b1", "breaker_a": 16}, {"id": "b2", "breaker_a": 16}]})


def pdu(did="p:pdu", outlets=None, inlets=None):
    return DeviceType(id=did, name=did, category="power", power_source={
        "kind": "pdu", "inlets": inlets or [{"type": "iec-c20", "count": 1}],
        "outlets": outlets or [{"type": "iec-c13", "count": 4}]})


def ats(did="p:ats"):
    return DeviceType(id=did, name=did, category="power", power_source={
        "kind": "ats", "inlets": [{"type": "iec-c20", "count": 2}], "outlets": [{"type": "iec-c13", "count": 4}]})


def server(did="p:srv", typical=300, max_w=400, psus=2, policy=None):
    slots = [{"id": f"psu{i + 1}", "slot_type": "psu", "accepts": ["psu"]} for i in range(psus)]
    return DeviceType(id=did, name=did, power_watts_idle=typical, power_watts_max=max_w, slots=slots or None, psu_policy=policy,
                      power_provenance={"typical_w": "V", "max_w": "V"})


def part(pn="PSU-1000", rated=1000):
    return ModuleType.model_validate({"part": pn, "category": "psu", "power": {"rated_w": rated},
                                      "field_provenance": {"power": {"status": "V", "source": "x"}}})


CAT = {"PSU-1000": part(), "PSU-300": part("PSU-300", 300)}


def node(nid, did, rack="r1", ru=1, psus=0, part="PSU-1000"):
    inst = [InstalledModule(part=part, slot_id=f"psu{i + 1}", occupies=[f"psu{i + 1}"]) for i in range(psus)] or None
    return Node(id=nid, project_id=PROJECT, name=nid, device_type_id=did, rack_id=rack, ru_start=ru, installed_modules=inst)


def feed(fid, src, dst, side="A", **kw):
    """``src`` is a node id, or ``"utility:NAME"``."""
    ends = {"from_utility": src.split(":", 1)[1]} if src.startswith("utility:") else {"from_node_id": src}
    return PowerFeed(id=fid, project_id=PROJECT, to_node_id=dst, side=side, **ends, **kw)


def devices(*devs):
    return {d.id: d for d in devs}
