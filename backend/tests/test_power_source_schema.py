"""Power-source schema v1 (MODULES.md "Power sources"): validator + EBM compatibility rules, on synthetic data."""
from __future__ import annotations

import copy

import pytest

from app.api.device_types import DeviceType
from app.models import Node
from app.services.device_pack_archive import check_device, check_module
from app.services.modules import ModuleError, ModuleType, install_module

SRC = "https://example.test/datasheet.pdf"
PROV = {"status": "V", "source": SRC}
EBM_PART = "EBM-72"

UPS = {
    "id": "acme-ups", "display_name": "Acme UPS", "vendor": "Acme", "kind": "ups",
    "power_source": {
        "kind": "ups", "topology_iec62040_3": "VFI", "rated_va": 3000, "rated_w": 3000, "pf_out": 1.0,
        "phases_in": 1, "phases_out": 1, "idle_loss_w": None,
        "efficiency_points": [{"load_pct": 100, "eta": 0.94, "basis": "peak"}],
        "banks": [{"id": "b1", "breaker_a": 16}],
        "inlets": [{"type": "iec-c20", "count": 1, "rating_a": 16}],
        "outlets": [{"type": "iec-c13", "count": 6, "rating_a": 10, "bank": "b1"}],
    },
    "battery": {
        "chemistry": "vrla-agm", "nominal_v": 72, "ah": 9, "strings": 1, "hot_swap": True,
        "runtime_table": {"0": [[50, 10.0], [100, 3.0]], "1": [[50, 40.0], [100, 15.0]]},
        "ebm": {"pn": [EBM_PART], "max": 2},
    },
    "slots": [{"id": f"ebm{i}", "slot_type": "ebm", "accepts": ["battery-module"]} for i in (1, 2)],
    "field_provenance": {"power_source": PROV, "battery": PROV},
}


def device_findings(dev):
    out: list[str] = []
    check_device("power", "x.json", dev, out)
    return out


def module_findings(mod):
    out: list[str] = []
    check_module("power", "x.json", mod, out)
    return out


def edited(base, path, value):
    """Deep copy of ``base`` with ``path`` (dotted) set; ``value`` of KeyError-sentinel deletes the key."""
    out = copy.deepcopy(base)
    *head, last = path.split(".")
    node = out
    for key in head:
        node = node[key]
    if value is KeyError:
        del node[last]
    else:
        node[last] = value
    return out


def test_good_ups_validates_and_old_devices_are_untouched():
    assert device_findings(UPS) == []
    assert device_findings({"id": "plain", "display_name": "P", "vendor": "A", "kind": "switch"}) == []


@pytest.mark.parametrize("path,value,fragment", [
    ("power_source.kind", "genset", "power_source.kind"),
    ("power_source.topology_iec62040_3", "online", "topology"),
    ("power_source.rated_w", -5, "rated_w"),
    ("power_source.pf_out", 1.2, "pf_out"),
    ("power_source.phases_in", 2, "phases_in"),
    ("power_source.efficiency_points", [{"load_pct": 50, "eta": 1.5}], "efficiency point"),
    ("power_source.outlets", [{"type": "iec-c13", "count": 6, "bank": "nope"}], "not declared in banks"),
    ("power_source.inlets", [{"type": "", "count": 1}], "inlets row"),
    ("battery.chemistry", "alkaline", "chemistry"),
    ("battery.nominal_v", None, "UNVERIFIED"),
    ("battery.strings", 0, "strings"),
    ("battery.runtime_table", {"0": [[50, 10.0]]}, "runtime_table"),
    ("battery.runtime_table", {"0": [[100, 3.0], [50, 10.0]]}, "runtime_table"),
    ("battery.runtime_table", {"0": [[50, 3.0], [100, 10.0]]}, "runtime_table"),
    ("battery.ebm", {"pn": [EBM_PART], "max": 5}, "!= 2 slots"),
    ("battery.ebm", {"pn": [], "max": 2}, "pn[]"),
    ("field_provenance.power_source", {"status": "guess", "source": SRC}, "field_provenance.power_source"),
])
def test_bad_power_source_or_battery_is_rejected(path, value, fragment):
    findings = device_findings(edited(UPS, path, value))
    assert any(fragment in f for f in findings), findings


def test_power_source_without_provenance_is_rejected():
    assert any("field_provenance.power_source" in f for f in device_findings(edited(UPS, "field_provenance.power_source", KeyError)))


def test_null_voltage_is_allowed_only_when_declared_unverified():
    unverified = edited(edited(UPS, "battery.nominal_v", None), "field_provenance.battery",
                        {"status": "UNVERIFIED", "source": SRC})
    assert device_findings(unverified) == []


MODULE_PROV = {"field_provenance": {"battery": PROV, "power_source": PROV}}
EBM = {"part": EBM_PART, "display_name": "EBM", "vendor": "Acme", "category": "battery-module",
       "compatible_hosts": ["device:acme-ups"],
       "battery": {"chemistry": "vrla-agm", "nominal_v": 72, "strings": 2}, **MODULE_PROV}
RECT = {"part": "RECT-3500", "display_name": "Rectifier", "vendor": "Acme", "category": "power-module",
        "power_source": {"kind": "rectifier", "rated_w": 3500,
                         "efficiency_points": [{"load_pct": 50, "eta": 0.96}], "idle_loss_w": 11}, **MODULE_PROV}


def test_good_modules_validate():
    assert module_findings(EBM) == [] and module_findings(RECT) == []
    assert module_findings({"part": "NMC", "display_name": "N", "vendor": "A", "category": "nmc",
                            "field_provenance": {"ports": PROV}}) == []


def test_bad_modules_are_rejected():
    assert any("battery" in f for f in module_findings({k: v for k, v in EBM.items() if k != "battery"}))
    assert any("power_source" in f for f in module_findings({k: v for k, v in RECT.items() if k != "power_source"}))
    assert any("power_source.kind" in f for f in module_findings(edited(RECT, "power_source.kind", "plant")))
    assert any("belongs on" in f for f in module_findings({**EBM, "category": "nmc"}))


# --- EBM compatibility rules (exact part number, maximum count, string voltage) ---------------------------------------
def host() -> DeviceType:
    return DeviceType(id="power:acme-ups", name="Acme UPS", vendor="Acme", slots=UPS["slots"], battery=UPS["battery"],
                      power_source=UPS["power_source"])


def node() -> Node:
    return Node(id="n1", project_id="p", name="ups1", device_type_id="power:acme-ups")


def catalog(*modules):
    return {m["part"]: ModuleType.model_validate(m) for m in modules}


def test_matching_ebm_installs_up_to_the_maximum_then_is_refused():
    cat, n = catalog(EBM), node()
    n = install_module(n, host(), cat, EBM_PART)
    n = install_module(n, host(), cat, EBM_PART)
    assert [r.slot_id for r in n.installed_modules] == ["ebm1", "ebm2"]
    with pytest.raises(ModuleError) as over:
        install_module(n, host(), cat, EBM_PART)
    assert over.value.code == "no_free_slot"


def test_wrong_part_number_is_refused_even_with_the_right_voltage():
    other = {**EBM, "part": "EBM-OTHER", "compatible_hosts": ["device:some-other-ups"]}
    with pytest.raises(ModuleError) as err:
        install_module(node(), host(), catalog(other), "EBM-OTHER")
    assert err.value.code == "host_incompatible"


def test_wrong_string_voltage_is_refused():
    wrong = {**EBM, "battery": {**EBM["battery"], "nominal_v": 48}}
    with pytest.raises(ModuleError) as err:
        install_module(node(), host(), catalog(wrong), EBM_PART)
    assert err.value.code == "battery_voltage_mismatch"


def test_battery_module_does_not_fit_a_card_or_psu_slot():
    dev = DeviceType(id="power:acme-ups", name="Acme", vendor="Acme", battery=UPS["battery"],
                     slots=[{"id": "card1", "slot_type": "card-slot", "accepts": ["nmc"]}])
    with pytest.raises(ModuleError) as err:
        install_module(node(), dev, catalog(EBM), EBM_PART, "card1")
    assert err.value.code == "wrong_category"
