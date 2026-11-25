"""Seed module catalogue + slot data from the M1/T1/S1 research, against the real packs."""
from __future__ import annotations

import json

import pytest

from app.api import device_types as dt
from app.api.modules import load_catalog
from app.models import Interface, Node, Rack
from app.services.device_pack_archive import CAGE_FAMILIES
from app.services.modules import (
    ModuleError,
    check_slot_install,
    compatible_modules,
    install_module,
    install_transceiver,
    node_state,
    port_names,
    remove_module,
)
from app.services.modules import expand_module_ports
from app.services.rack_power import rack_power

DEVICES = {d.id: d for d in dt._load_enabled_pack_devices()}
CAT = load_catalog()


def dev(short):
    return next(d for i, d in DEVICES.items() if i.endswith(":" + short))


def build(short, bases=None):
    """A node as the palette would create it: one interface per pack port."""
    d = dev(short)
    ifaces = []
    nm = [{"pattern": q["name"], "type": q["type"], "speed_mbps": q["speed_mbps"]}  # `nm`-flagged slots add their default module's ports
          for s in d.slots or [] if s.get("nm") for q in expand_module_ports(CAT[s["default_module"]], s)]
    for p in [*(d.ports or []), *nm]:
        if p.get("type") in ("console", "usb", "mini-dp") or not p.get("pattern"):
            continue
        for name in port_names({**p, "base": (bases or {}).get(p["pattern"], 0)}, ""):
            ifaces.append(Interface(id=f"{short}-{len(ifaces)}", node_id="n1", name=name, type="eth" if p["type"] == "eth" else "sfp",
                                    speed=p.get("speed_mbps") or 1000))
    return Node(id="n1", project_id="p", name=short, device_type_id=d.id, interfaces=ifaces, rack_id="r1", ru_start=1)


def code(fn, *a, **kw):
    with pytest.raises(ModuleError) as exc:
        fn(*a, **kw)
    return exc.value.code


def inst(node, short, part, slot=None, **kw):
    return install_module(node, dev(short), CAT, part, slot, **kw)


def xc(node, short, part, port):
    return install_transceiver(node, dev(short), CAT, part, port)


# --- catalogue consistency ---------------------------------------------------------
def test_catalogue_is_loaded_and_self_consistent():
    assert len(CAT) >= 40 and CAT["C-NIM-WAN-2X"].pack_id == "modules"
    for m in CAT.values():
        for ref in m.compatible_hosts + m.incompatible_hosts:
            if ref.startswith("device:"):
                assert any(i.endswith(":" + ref.split(":")[-1]) for i in DEVICES), (m.part, ref)
        assert all(e["status"] in ("V", "UNVERIFIED") for e in m.field_provenance.values()), m.part
        if m.category in ("transceiver", "dac", "aoc"):
            assert m.form_factor in CAGE_FAMILIES and m.pmd


def test_every_default_module_exists_and_fits_its_slot():
    for d in DEVICES.values():
        for slot in d.slots or []:
            part = slot.get("default_module")
            if part:
                assert part in CAT, (d.id, part)
                assert check_slot_install(d, slot, CAT[part], []) == [slot["id"]], (d.id, slot["id"])


def test_no_made_up_100g_dr4_name():
    assert not [m.part for m in CAT.values() if "DR4" in (getattr(m, "pmd", "") or "")]
    assert CAT["QSFP-100G-DR"].pmd == "100GBASE-DR" and CAT["QSFP-100G-DR"].lanes == 1


def test_mikrotik_k79_rack_kit_is_catalogued_for_rb5009():
    kit = CAT["K-79"]
    assert kit.category == "rack-accessory"
    assert kit.compatible_hosts == ["device:mikrotik-rb5009ug-s-in"]
    manifest = json.loads((dt._PACKS_DIR / "modules/manifest.json").read_text(encoding="utf-8"))
    assert manifest["assets"]["module:K-79"]["body"] == "/3d/brands/mikrotik/k79-rackmount.glb"


# --- Cisco C8235-E-G2: NIM slot ----------------------------------------------------
def test_c8235_nim_catalogue_and_ports():
    node = build("cisco-c8235-e-g2-access")
    state = node_state(node, dev("cisco-c8235-e-g2-access"), CAT)
    assert {s["id"]: s["slot_type"] for s in state["slots"]} == {"nim0": "nim", "pim0": "pim"}
    rows = compatible_modules(node, dev("cisco-c8235-e-g2-access"), CAT, slot_id="nim0")
    parts = {r["module"].part for r in rows}
    assert parts == {"C-NIM-WAN-2X", "C-NIM-WAN-4S", "C-NIM-1M", "C-NIM-8T", "NIM-2T", "NIM-4T"}    # 6 NIMs, no 8300-only C-NIM-1X
    assert compatible_modules(node, dev("cisco-c8235-e-g2-access"), CAT, slot_id="pim0") == []       # no V PIM data
    out = inst(node, "cisco-c8235-e-g2-access", "C-NIM-8T", "nim0")
    added = [i.name for i in out.interfaces if i.module_ref == "nim0"]
    assert added == [f"GigabitEthernet0/1/{n}" for n in range(8)]
    assert code(inst, node, "cisco-c8235-e-g2-access", "C-NIM-1X", "nim0") == "host_incompatible"   # 8300 series only
    two = inst(node, "cisco-c8235-e-g2-access", "C-NIM-WAN-2X", "nim0")
    assert [i.name for i in two.interfaces if i.module_ref] == ["TenGigabitEthernet0/1/0", "TenGigabitEthernet0/1/1"]
    # the NIM's SFP+ cage takes a 10G optic; the chassis' own SFP+ (legacy "sfp" + explicit cage) takes one too
    with_optic = xc(two, "cisco-c8235-e-g2-access", "SFP-10G-SR-S", "TenGigabitEthernet0/1/0")
    assert with_optic.installed_modules[-1].port == "TenGigabitEthernet0/1/0"
    assert xc(node, "cisco-c8235-e-g2-access", "GLC-SX-MMD", "GigabitEthernet0/0/0-sfp").installed_modules[-1].part == "GLC-SX-MMD"


# --- Cisco C9300-48P: network module, PSU and fan ---------------------------------
def test_c9300_default_assembly_swap_and_psu_bays():
    short = "cisco-c9300-48p-access"
    node = build(short, {"GigabitEthernet1/0/{n}": 1, "TenGigabitEthernet1/1/{n}": 1})
    d = dev(short)
    st = {s["id"]: s for s in node_state(node, d, CAT)["slots"]}
    assert (st["nm"]["part"], st["psu1"]["part"], st["psu2"]["state"], st["fan3"]["part"]) == ("C9300-NM-8X", "PWR-C1-715WAC-P", "empty", "FAN-T2")
    assert code(inst, node, short, "C9300-NM-2Q", "nm") == "slot_occupied"
    blank = remove_module(node, d, CAT, "nm", set())
    assert not [i for i in blank.interfaces if i.name.startswith("TenGigabitEthernet")]            # the 8 default uplinks left with the module
    assert any("'nm' must be filled" in w for w in node_state(blank, d, CAT)["warnings"])
    q = inst(blank, short, "C9300-NM-2Q", "nm")
    assert [i.name for i in q.interfaces if i.module_ref == "nm"] == ["FortyGigabitEthernet1/1/1", "FortyGigabitEthernet1/1/2"]
    assert code(inst, q, short, "C9300-NM-8X", "nm") == "slot_occupied"
    assert {r["module"].part for r in compatible_modules(blank, d, CAT, slot_id="nm")} == {
        "C9300-NM-4G", "C9300-NM-8X", "C9300-NM-2Q", "C9300-NM-2Y", "C9300-NM-BLANK"}             # no C9300X-NM-* in the catalogue
    assert code(inst, node, short, "PWR-C1-715WAC-P", "nm") == "wrong_category"
    two = inst(node, short, "PWR-C1-715WAC-P")                                                       # auto-placed in the empty bay
    assert two.installed_modules[-1].slot_id == "psu2"
    assert code(inst, two, short, "PWR-C1-715WAC-P") == "psu_bays_full"
    assert code(inst, node, short, "JPSU-650W-AC-AO") == "host_incompatible"                         # Juniper PSU, not for this chassis
    # the NM-8X SFP+ ports take generic (MikroTik) and Cisco-coded optics alike
    assert xc(node, short, "S+85DLC03D", "TenGigabitEthernet1/1/1").installed_modules[-1].part == "S+85DLC03D"
    stepped = xc(node, short, "SFP-10G-SR-S", "TenGigabitEthernet1/1/2")
    assert next(i for i in stepped.interfaces if i.name == "TenGigabitEthernet1/1/2").speed == 10000


# --- MikroTik CCR2116: SFP+ cages with S+ optics ----------------------------------
def test_ccr2116_cages_and_mikrotik_optics():
    short = "mikrotik-ccr2116-12g-4splus"
    node = build(short, {"ether{n}": 1, "sfp-sfpplus{n}": 1})
    cages = [c["port"] for c in node_state(node, dev(short), CAT)["cages"]]
    assert cages == [f"sfp-sfpplus{n}" for n in range(1, 5)]
    out = xc(node, short, "S+85DLC03D", "sfp-sfpplus1")
    out = xc(out, short, "S-85DLC05D", "sfp-sfpplus2")                                               # 1G SX steps the cage down
    assert [i.speed for i in out.interfaces if i.name.startswith("sfp-")] == [10000, 1000, 10000, 10000]
    assert code(xc, node, short, "XQ+85MP01D", "sfp-sfpplus1") == "cage_mismatch"                    # QSFP28 part in an SFP+ cage
    assert code(xc, node, short, "XS+DA0001", "sfp-sfpplus1") == "cage_mismatch"                     # SFP28 DAC
    assert code(xc, node, short, "SFP-10G-SR-S", "sfp-sfpplus1") == "host_incompatible"              # Cisco-coded
    assert code(xc, node, short, "S+85DLC03D", "ether1") == "not_a_cage"
    assert code(inst, node, short, "JPSU-650W-AC-AO") == "host_incompatible"                         # Juniper PSU, not for a CCR
    assert {r["module"].part for r in compatible_modules(node, dev(short), CAT, port="sfp-sfpplus1")} >= {
        "S+85DLC03D", "S+31DLC10D", "S-85DLC05D", "S-31DLC20D", "S+RJ10"}
    copper = CAT["S+RJ10"]
    assert copper.power == {"typical_w": 2.7, "max_w": None}
    assert copper.reach_m == {"cat6": 30}
    assert copper.field_provenance["power"]["status"] == "V"
    assert copper.field_provenance["reach"]["status"] == "V"
    assert copper.field_provenance["cooling"]["status"] == "V"
    assert copper.mechanical == {
        "body_standard": "SFF-8432 Rev 5.2a",
        "body_width_mm": 13.55,
        "body_height_mm": 8.55,
        "positive_stop_to_rear_mm": 47.5,
        "service_nose": "authored from the official product image; no vendor dimensions published",
    }
    assert copper.field_provenance["mechanical_body"]["status"] == "V"
    assert copper.field_provenance["visual_nose"]["status"] == "UNVERIFIED"


# --- Juniper EX4400: hot-swappable extension modules -------------------------
def test_ex4400_extension_modules_keep_real_skus_and_visual_boundary():
    short = "juniper-ex4400-48p"
    node = build(short)
    expected = {
        "EX4400-EM-4S": (4, "sfp+", 0.09),
        "EX4400-EM-4Y": (4, "sfp28", 0.13),
        "EX4400-EM-1C": (1, "qsfp28", 0.12),
    }
    for part, (count, cage, weight) in expected.items():
        module = CAT[part]
        installed = inst(node, short, part, "em")
        assert installed.installed_modules[-1].part == part
        assert module.ports[0]["count"] == count
        assert module.ports[0]["cage"] == cage
        assert module.hot_swap is True
        assert module.weight_kg == weight
        assert module.installed_host_depth_mm == 440.7
        assert module.visual_envelope == {
            "width_mm": 74,
            "height_mm": 32,
            "depth_mm": 55,
            "basis": "authored to fit the NetGeo EX4400 extension-module bay; not a Juniper-published module envelope",
        }
        assert module.field_provenance["hot_swap"]["status"] == "V"
        assert module.field_provenance["installed_host_depth"]["status"] == "V"
        assert module.field_provenance["visual_layout"]["status"] == "V"
        assert module.field_provenance["visual_envelope"]["status"] == "UNVERIFIED"


# --- Lenovo SR650 V4: PCIe + OCP NICs ---------------------------------------------
def test_lenovo_sr650_v4_nic_slots():
    short = "lenovo-sr650-v4"
    node = build(short)
    d = dev(short)
    assert len([s for s in d.slots if s["slot_type"] == "pcie"]) == 10 and len([s for s in d.slots if s["slot_type"] == "ocp3"]) == 2
    out = inst(node, short, "4XC7A08238", "r2s1")
    assert [i.name for i in out.interfaces if i.module_ref] == ["ensr2s1f0", "ensr2s1f1"]
    assert next(i for i in out.interfaces if i.name == "ensr2s1f0").speed == 25000
    assert code(inst, node, short, "4XC7A81883", "r2s3") == "lanes_exceeded"                         # ConnectX-7 is x16, slot is x8
    assert inst(node, short, "4XC7A62580", "r2s3").installed_modules[-1].slot_id == "r2s3"           # ConnectX-6 Lx is x8
    assert code(inst, node, short, "4XC7A08235", "r2s1") == "wrong_category"                         # OCP card in a PCIe slot
    ocp = inst(node, short, "4XC7A08235", "ocp1")
    assert len([i for i in ocp.interfaces if i.module_ref == "ocp1"]) == 4
    both = inst(ocp, short, "4XC7A81883", "r1s1")
    cx7 = [i for i in both.interfaces if i.module_ref == "r1s1"]
    assert [(i.speed, i.type) for i in cx7] == [(200000, "qsfp")] * 2
    # a DAC fits the SFP28 NIC ports, not the QSFP112 ones
    assert xc(out, short, "XS+DA0001", "ensr2s1f0").installed_modules[-1].part == "XS+DA0001"
    assert code(xc, both, short, "XS+DA0001", "ensr1s1f0") == "cage_mismatch"
    assert code(inst, node, short, "A9K-RSP5-SE") == "host_incompatible"                              # ASR card, not for this server


def test_lenovo_sr650_v4_nics_preserve_exact_partial_mechanics_and_power():
    broadcom_25g = CAT["4XC7A08238"]
    assert broadcom_25g.physical == {"length_mm": 167, "height_mm": 63}
    assert broadcom_25g.field_provenance["dimensions"]["status"] == "V"

    cx6 = CAT["4XC7A62580"]
    assert cx6.physical == {"width_mm": 96, "height_mm": 69}
    assert cx6.power == {"typical_w": 11.53, "max_w": 12.94}
    assert cx6.field_provenance["dimensions"]["status"] == "V"
    assert cx6.field_provenance["power"]["status"] == "V"

    cx7 = CAT["4XC7A81883"]
    assert cx7.power == {"typical_w": 19.3, "max_w": None}
    assert cx7.field_provenance["power"]["status"] == "V"

    broadcom_ocp = CAT["4XC7A08235"]
    assert broadcom_ocp.physical == {"width_mm": 76, "height_mm": 13.5, "depth_mm": 115}
    assert broadcom_ocp.lanes == 4
    assert broadcom_ocp.field_provenance["dimensions"]["status"] == "V"
    assert broadcom_ocp.field_provenance["host_interface"]["status"] == "V"


# --- Juniper MX204: FRUs with airflow, rack budget --------------------------------
def test_mx204_default_frus_and_rack_budget():
    short = "juniper-mx204-edge"
    node = build(short)
    d = dev(short)
    st = {s["id"]: s["part"] for s in node_state(node, d, CAT)["slots"]}
    assert st == {"psu1": "JPSU-650W-AC-AO", "psu2": "JPSU-650W-AC-AO", "fan1": "JNP-FAN-1RU", "fan2": "JNP-FAN-1RU", "fan3": "JNP-FAN-1RU"}
    assert CAT["JNP-FAN-1RU"].airflow == "front-to-back"
    out = rack_power(Rack(id="r1", project_id="p", name="R"), [node], DEVICES, CAT)
    assert (out["totals"]["typical_w"], out["totals"]["max_w"]) == (240.0, 280.0)
    psu = out["nodes"][0]["psu"]
    assert (psu["status"], psu["capacity_w"], psu["two_n"]) == ("redundant", 1300.0, True)
    one = remove_module(node, d, CAT, "psu2", set())
    assert rack_power(Rack(id="r1", project_id="p", name="R"), [one], DEVICES, CAT)["nodes"][0]["psu"]["status"] == "non-redundant"
    blank = inst(one, short, "JNP-PWR-BLNK-1", "psu2")
    assert blank.installed_modules[-1].part == "JNP-PWR-BLNK-1"
    # the et- cages are QSFP28 (accept 40G step-down), the xe- cages SFP+
    assert xc(node, short, "XQ+85MP01D", "et-0/0/0").installed_modules[-1].part == "XQ+85MP01D"
    assert code(xc, node, short, "QSFP-100G-DR", "xe-0/1/0") == "cage_mismatch"


def test_rack_budget_bounds_c9300_max_by_its_psu_and_keeps_typical_unknown():
    short = "cisco-c9300-48p-access"
    out = rack_power(Rack(id="r1", project_id="p", name="R"), [build(short)], DEVICES, CAT)
    # Cisco publishes no whole-switch figure in the pack: the verified 715 W PSU bounds max (RC4 QA F29), typical is not guessed
    assert (out["totals"]["max_w"], out["nodes"][0]["max_basis"]) == (715.0, "psu_rated")
    assert {u["field"] for u in out["unknown"] if u["item"] == dev(short).id} == {"typical_w"}
    assert out["nodes"][0]["psu"]["capacity_w"] == 715.0 and out["nodes"][0]["psu"]["status"] == "unknown"


# --- ASR 9006 / Gigabyte / NE40E data fixes ---------------------------------------
def test_asr9006_models_line_cards_and_rsp_separately():
    d = dev("cisco-asr9006-core")
    assert [s["id"] for s in d.slots if s["slot_type"] == "line-card"] == ["lc0", "lc1", "lc2", "lc3"]
    assert [s["id"] for s in d.slots if s["slot_type"] == "rsp"] == ["rsp0", "rsp1"]
    assert "slots" not in d.physical and (d.physical["line_card_slots"], d.physical["rsp_slots"]) == (4, 2)
    node = build("cisco-asr9006-core")
    out = inst(node, "cisco-asr9006-core", "A9K-24X10GE-1G-SE", "lc3")
    names = [i.name for i in out.interfaces if i.module_ref == "lc3"]
    assert (len(names), names[0], names[-1]) == (24, "TenGigE0/3/0/0", "TenGigE0/3/0/23")
    assert code(inst, node, "cisco-asr9006-core", "A9K-RSP5-SE", "lc0") == "wrong_category"


def test_asr9006_ports_come_from_line_cards_not_fixed_examples():
    d = dev("cisco-asr9006-core")
    # pack ports = default assembly only: lc0 24 x 10GE + two RSP5 mgmt ports per RSP; the old 100GE/400GE examples are gone
    assert [(p["pattern"], p["count"]) for p in d.ports] == [("TenGigE0/0/0/{n}", 24), ("MgmtEth0/RSP0/CPU0/{n}", 2), ("MgmtEth0/RSP1/CPU0/{n}", 2)]
    defaults = {s["id"]: s["default_module"] for s in d.slots if s.get("default_module")}
    assert defaults == {"lc0": "A9K-24X10GE-1G-SE", "rsp0": "A9K-RSP5-SE", "rsp1": "A9K-RSP5-SE"}
    assert all(CAT[p].field_provenance["ports"]["status"] == "V" for p in set(defaults.values()))
    node = build("cisco-asr9006-core")
    assert len(node.interfaces) == 28
    # a default-assembly node: lc0 is occupied until its card is pulled
    assert code(inst, node, "cisco-asr9006-core", "A9K-4X100GE-QSFP28", "lc0") == "slot_occupied"
    # lc1/lc2 take cards with no name conflict; lc0 does too once the default card is removed
    node = inst(node, "cisco-asr9006-core", "A9K-4X100GE-QSFP28", "lc1")
    node = inst(node, "cisco-asr9006-core", "A9K-24X10GE-1G-SE", "lc2")
    node = remove_module(node, dev("cisco-asr9006-core"), CAT, "lc0", set())
    assert not any(i.name.startswith("TenGigE0/0/0/") for i in node.interfaces)
    node = inst(node, "cisco-asr9006-core", "A9K-4X100GE-QSFP28", "lc0")
    got = {i.name for i in node.interfaces if i.module_ref in ("lc0", "lc1", "lc2")}
    assert "HundredGigE0/0/0/3" in got and "HundredGigE0/1/0/0" in got and "TenGigE0/2/0/23" in got
    assert {"MgmtEth0/RSP0/CPU0/0", "MgmtEth0/RSP1/CPU0/1"} <= {i.name for i in node.interfaces if i.module_ref in ("rsp0", "rsp1")}


def test_gigabyte_r264_has_two_ocp_slots_per_the_manual():
    raw = json.loads((dt._PACKS_DIR / "servers/devices/servers.json").read_text(encoding="utf-8"))
    gb = next(x for x in raw["devices"] if x["id"] == "gigabyte-r264-s30-aav1")
    assert gb["physical"]["ocp3_slots"] == 2
    entry = gb["field_provenance"]["ocp3_slots"]
    assert entry["status"] == "V" and "server_manual_e_R264-S30-AAV1" in entry["source"]


def test_ne40e_variant_is_flagged_unverified():
    raw = json.loads((dt._PACKS_DIR / "routers/devices/routers.json").read_text(encoding="utf-8"))
    ne = next(x for x in raw["devices"] if x["id"] == "huawei-ne40e-edge")
    note = ne["field_provenance"]["port_inventory"]
    assert note["status"] == "UNVERIFIED" and "M2K-B" in note["note"]


def test_c9300_accessory_catalog_keeps_exact_stock_and_coil_facts():
    expected = {
        "STACK-T1-50CM": (0.5, 41, None, False),
        "STACK-T1-1M": (1.0, 41, 132, True),
        "STACK-T1-3M": (3.0, 82, 182, True),
        "CAB-SPWR-30CM": (0.3, None, None, False),
        "CAB-SPWR-150CM": (1.5, None, None, True),
    }
    for part, (length, bend, coil, loop) in expected.items():
        module = CAT[part]
        assert module.category == "cable-accessory"
        assert module.length_m == length
        assert getattr(module, "minimum_bend_radius_mm", None) == bend
        assert getattr(module, "minimum_coiled_diameter_mm", None) == coil
        assert module.service_loop_allowed is loop
        assert module.compatible_hosts == ["device:cisco-c9300-48p-access"]
        assert module.field_provenance["visual_geometry"]["status"] == "UNVERIFIED"
    assert {CAT[p].category for p in ("ACC-KIT-T1", "4PT-KIT-T2")} == {"rack-accessory"}

    manifest = json.loads((dt._PACKS_DIR / "modules/manifest.json").read_text(encoding="utf-8"))
    assert {f"module:{part}" for part in expected} <= set(manifest["assets"])


async def test_module_types_api_serves_the_seed(client):
    rows = (await client.get("/api/module-types", params={"category": "netmodule"})).json()
    assert {"C9300-NM-4G", "C9300-NM-8X", "C9300-NM-2Q", "C9300-NM-2Y"} <= {
        r["part"] for r in rows
    }
    packs = (await client.get("/api/device-packs")).json()
    assert next(p for p in packs if p["id"] == "modules")["module_count"] == sum(m.pack_id == "modules" for m in CAT.values())
    types = (await client.get("/api/device-types")).json()
    assert next(s["id"] for s in next(t for t in types if t["id"].endswith("cisco-c9300-48p-access"))["slots"]) == "nm"
