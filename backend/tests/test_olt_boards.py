"""OLT board slots and modules: Huawei MA5800-X7/X2, ZTE C620, Nokia Lightspan FX-16, VSOL V5600X7, Raisecom ISCOM6860, Calix E7-2."""
from __future__ import annotations

import json
import re
from collections import Counter

import pytest

from app.api import device_types as dt
from app.api.modules import load_catalog
from app.models import Interface, Node
from app.services.device_pack_archive import check_module
from app.services.modules import (
    ModuleError,
    adopt_defaults,
    cage_family,
    expand_module_ports,
    install_module,
    node_state,
    port_names,
    remove_module,
)

DEVICES = {d.id: d for d in dt._load_enabled_pack_devices()}
CAT = load_catalog()
HOSTS = ["huawei-ma5800-x7-chassis", "huawei-ma5800-x2", "zte-zxa10-c620", "nokia-lightspan-fx-olt",
         "vsol-v5600x7", "raisecom-iscom6860", "calix-axos-e7-2"]
BOARD_FILES = ["huawei-ma5800-boards", "zte-zxa10-c620-boards", "nokia-lightspan-fx-boards", "vsol-v5600x7-boards",
               "raisecom-iscom6860-boards", "calix-axos-e7-2-boards"]
MODULE_DIR = dt._PACKS_DIR / "modules" / "modules"


def dev(short):
    return next(d for i, d in DEVICES.items() if i.endswith(":" + short))


def build(short):
    """A node as the palette creates it: one interface per pack port."""
    d = dev(short)
    ifaces = []
    for p in d.ports or []:
        for name in port_names(p, ""):
            ifaces.append(Interface(id=f"i{len(ifaces)}", node_id="n1", name=name, type=p["type"] if p["type"] in ("eth", "gpon") else "sfp",
                                    speed=p.get("speed_mbps") or 1000))
    return Node(id="n1", project_id="p", name=short, device_type_id=d.id, interfaces=ifaces)


def code(fn, *a, **kw):
    with pytest.raises(ModuleError) as exc:
        fn(*a, **kw)
    return exc.value.code


def inst(node, short, part, slot=None):
    return install_module(node, dev(short), CAT, part, slot)


def names(node, ref=None):
    return [i.name for i in node.interfaces if ref is None or i.module_ref == ref]


# --- slots ---------------------------------------------------------------------------------------------------------
def test_slot_maps_follow_the_vendor_slot_numbers():
    ids = {h: [s["id"] for s in dev(h).slots] for h in HOSTS}
    assert ids["huawei-ma5800-x7-chassis"] == ["gpio", *[f"svc{i}" for i in range(1, 8)], "ctl1", "ctl2", "psu1", "psu2", "fan1"]
    assert ids["huawei-ma5800-x2"] == ["svc1", "svc2", "ctl1", "ctl2", "psu1", "fan1"]
    assert ids["nokia-lightspan-fx-olt"] == [*[f"lt{i}" for i in range(1, 17)], "nta", "ntb", "fan1"]
    assert ids["vsol-v5600x7"] == ["svc1", "svc2", "svc3", "svc4", "csmu1", "csmu2", "svc5", "svc6", "svc7", "exp", "psu1", "fan1"]
    assert ids["raisecom-iscom6860"] == ["smc1", "smc2", *[f"svc{i}" for i in range(1, 8)], "upl", "psu1", "psu2", "fan1"]
    assert ids["zte-zxa10-c620"] == ["svc1", "svc2", "ctl1", "ctl2", "psu1", "psu2", "fan1"]
    assert ids["calix-axos-e7-2"] == ["lc1", "lc2"]
    # the legacy dict slot map of the X2 is gone; its numbers live on as name_prefix (service 1-2, control 3-4, power 0)
    x2 = {s["id"]: s["name_prefix"] for s in dev("huawei-ma5800-x2").slots if "name_prefix" in s}
    assert x2 == {"svc1": "1", "svc2": "2", "ctl1": "3", "ctl2": "4", "psu1": "0"}
    x7 = {s["id"]: s["name_prefix"] for s in dev("huawei-ma5800-x7-chassis").slots if "name_prefix" in s}
    assert (x7["gpio"], x7["svc1"], x7["svc7"], x7["ctl1"], x7["ctl2"], x7["psu1"], x7["psu2"]) == ("0", "1", "7", "8", "9", "10", "11")


def test_every_olt_slot_declares_what_it_takes_and_every_default_fits():
    for h in HOSTS:
        d = dev(h)
        for s in d.slots:
            assert s["accepts"] and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", s["id"]), (h, s["id"])
            part = s.get("default_module")
            if part:
                assert CAT[part].category in s["accepts"], (h, s["id"], part)
                assert part in CAT and any(host.endswith(h) for host in CAT[part].compatible_hosts), (h, part)


# --- default assembly == pack ports -----------------------------------------------------------------------------
def expected_ports(short):
    """(name, type, speed, cage) for every port of the default boards, in slot order."""
    d = dev(short)
    rows = []
    for s in d.slots:
        if s.get("default_module"):
            rows += [(p["name"], p["type"], p["speed_mbps"], p["cage"]) for p in expand_module_ports(CAT[s["default_module"]], s)]
    return rows


@pytest.mark.parametrize("short", HOSTS)
def test_pack_ports_are_the_ports_of_the_default_boards(short):
    d = dev(short)
    pack = [(n, p["type"], int(p.get("speed_mbps") or 1000), p.get("cage") or cage_family(p))
            for p in d.ports for n in port_names(p, "")]
    assert pack == expected_ports(short)
    # first touch stamps every default-board interface with its slot, nothing else
    node = adopt_defaults(build(short), d, CAT)
    stamped = {i.name: i.module_ref for i in node.interfaces if i.module_ref}
    assert set(stamped) == {row[0] for row in expected_ports(short)} and len(node.interfaces) == len(pack)


def test_default_assembly_totals():
    def totals(short):
        return Counter(i.type for i in build(short).interfaces), len(build(short).interfaces)
    # X7: GPHF 16 GPON + TWED 8 XGS-PON (both type gpon) + 2 control boards x 4 uplinks
    assert totals("huawei-ma5800-x7-chassis")[1] == 16 + 8 + 8
    assert totals("huawei-ma5800-x2")[1] == 16 + 8 + 8
    assert totals("zte-zxa10-c620")[1] == 32 + 8                 # unchanged from the former pack: 2 GPON cards + 2 x 4 uplinks
    assert totals("nokia-lightspan-fx-olt")[1] == 2 * 16 + 2 * 2
    assert totals("vsol-v5600x7")[1] == 16 + 8 + 1
    # GP16 16 PON + XP2A 2 uplinks + SMCA 1 management interface.
    assert totals("raisecom-iscom6860")[1] == 16 + 2 + 1
    assert totals("calix-axos-e7-2")[1] == 2 * (8 + 4 + 2)       # unchanged: 16 PON + 8 SFP+ + 4 QSFP-DD


def test_raisecom_iscom6860_exact_card_envelopes_and_power():
    expected = {
        "ISCOM6800-SMCA": ((392, 25, 222), 1.1, 72),
        "ISCOM6800-GP16": ((392, 22.5, 222), 1.05, 70),
        "ISCOM6800-XP2A": ((195, 25, 222), 0.41, 13),
    }
    for part, (envelope, weight, max_w) in expected.items():
        module = CAT[part]
        physical = module.model_extra["physical"]
        assert tuple(physical[key] for key in ("width_mm", "height_mm", "depth_mm")) == envelope
        assert module.model_extra["weight_kg"] == weight
        assert module.power["max_w"] == max_w
        assert module.field_provenance["dimensions"]["status"] == "V"
    assert CAT["ISCOM6800-SMCA"].model_extra["hot_swap"] is True


def test_calix_xg801_preserves_current_and_legacy_product_ids_without_transferring_power():
    module = CAT["XG801"]
    assert module.model_extra["part_numbers"] == ["100-05529", "100-06033"]
    assert module.field_provenance["part_number"]["status"] == "V"
    assert module.field_provenance["port_counts"]["status"] == "V"
    assert module.field_provenance["ports"]["status"] == "UNVERIFIED"
    assert module.power == {"typical_w": None, "max_w": None}


# --- install / remove change the interfaces --------------------------------------------------------------------
def test_installing_and_removing_a_pon_board_changes_interfaces_on_the_x7():
    short = "huawei-ma5800-x7-chassis"
    node = build(short)
    before = names(node)
    out = inst(node, short, "H901GPHF", "svc3")
    added = names(out, "svc3")
    assert added == [f"gpon0/3/{n}" for n in range(16)] and len(out.interfaces) == len(before) + 16
    assert all(i.type == "gpon" and i.speed == 2488 for i in out.interfaces if i.module_ref == "svc3")
    back = remove_module(out, dev(short), CAT, "svc3", set())
    assert names(back) == before
    # pulling the default XGS-PON board takes its eight ports with it, a 16-port XGS-PON board brings sixteen
    pulled = remove_module(node, dev(short), CAT, "svc2", set())
    assert not [n for n in names(pulled) if n.startswith("xgs0/2/")] and len(pulled.interfaces) == len(before) - 8
    swapped = inst(pulled, short, "H901XSHF", "svc2")
    assert names(swapped, "svc2") == [f"xgs0/2/{n}" for n in range(16)]
    # control boards own the uplinks: pulling one removes four 10GE ports
    ctl = remove_module(node, dev(short), CAT, "ctl2", set())
    assert not [n for n in names(ctl) if n.startswith("10ge0/9/")] and len(ctl.interfaces) == len(before) - 4
    # the 100GE MPLH board comes with its own port names
    mplh = inst(ctl, short, "HUAWEI-MA5800-MPLH", "ctl2")
    assert names(mplh, "ctl2")[:2] == ["100ge0/9/0", "100ge0/9/1"] and len(names(mplh, "ctl2")) == 12


def test_vsol_swapping_the_default_service_card_swaps_its_ports():
    short = "vsol-v5600x7"
    node = build(short)
    assert names(adopt_defaults(node, dev(short), CAT), "svc1") == [f"gpon0/1/{n}" for n in range(16)]
    swapped = inst(remove_module(node, dev(short), CAT, "svc1", set()), short, "CBXG08C01", "svc1")
    assert names(swapped, "svc1") == [f"combo0/1/{n}" for n in range(8)]
    assert not [n for n in names(swapped) if n.startswith("gpon0/1/")]
    both = inst(swapped, short, "CBG1601", "svc6")                       # slot 8 takes the 16-port GPON card as well
    assert names(both, "svc6") == [f"gpon0/8/{n}" for n in range(16)]


def test_calix_and_nokia_defaults_can_be_cleared_and_refilled():
    short = "calix-axos-e7-2"
    node = remove_module(build(short), dev(short), CAT, "lc2", set())
    assert len(node.interfaces) == 14 and not [n for n in names(node) if "2/" in n]
    assert len(inst(node, short, "XG801", "lc2").interfaces) == 28
    short = "nokia-lightspan-fx-olt"
    out = inst(build(short), short, "FWLT-C", "lt16")
    assert names(out, "lt16") == [f"pon-1/16/{n}" for n in range(16)]
    assert names(out, "nta") == ["100ge-nta/0", "100ge-nta/1"]


# --- a board in the wrong slot is refused ----------------------------------------------------------------------
def test_wrong_board_wrong_slot_is_rejected():
    x7, x2 = "huawei-ma5800-x7-chassis", "huawei-ma5800-x2"
    n7, n2 = build(x7), build(x2)
    assert code(inst, n7, x7, "H901GPHF", "ctl1") == "wrong_category"                # PON board in a control slot
    assert code(inst, n7, x7, "H901MPLA", "svc3") == "wrong_category"                # control board in a service slot
    assert code(inst, n7, x7, "H901CIUA", "svc3") == "form_factor_mismatch"          # universal interface board belongs in slot 0
    assert code(inst, n7, x7, "H901PILA", "svc3") == "wrong_category"                # power board in a service slot
    assert code(inst, n7, x7, "H901MPSC", "ctl1") == "host_incompatible"             # X2 control board on an X7
    assert code(inst, n7, x7, "H901PISA", "psu1") == "host_incompatible"             # X2 power board on an X7
    assert code(inst, n7, x7, "H901FMSA", "fan1") == "host_incompatible"
    assert code(inst, n2, x2, "H901MPLB", "ctl1") == "host_incompatible"             # X7 control board on an X2
    assert code(inst, n2, x2, "H901CIUA", "svc1") == "host_incompatible"             # the X2 has no universal interface slot
    assert code(inst, n7, x7, "H901GPSF", "svc1") == "slot_occupied"                 # GPHF is already there
    assert inst(n7, x7, "H901CIUA", "gpio").installed_modules[-1].slot_id == "gpio"
    assert inst(n2, x2, "H901PISB", "psu1").installed_modules[-1].part == "H901PISB"

    vs = "vsol-v5600x7"
    nv = build(vs)
    assert code(inst, nv, vs, "CBXG08C01", "svc5") == "form_factor_mismatch"         # slot 7: combo card is slots 1-4 only
    assert inst(nv, vs, "CBXG08C01", "svc2").installed_modules[-1].slot_id == "svc2"
    assert inst(nv, vs, "CBG1601", "svc5").installed_modules[-1].slot_id == "svc5"   # GPON card fits 1-4 and 7-9
    assert code(inst, nv, vs, "CBG1601", "csmu2") == "wrong_category"
    assert code(inst, nv, vs, "CSMUX701", "svc2") == "wrong_category"
    assert inst(nv, vs, "CSMUX701", "csmu2").installed_modules[-1].slot_id == "csmu2"
    assert code(inst, nv, vs, "CSMUX701", "csmu1") == "slot_occupied"

    rc = "raisecom-iscom6860"
    nr = build(rc)
    assert code(inst, nr, rc, "ISCOM6800-XP2A", "svc2") == "form_factor_mismatch"      # the 10GE uplink card is slot 10 only
    assert code(inst, remove_module(nr, dev(rc), CAT, "upl", set()), rc, "ISCOM6800-GP16", "upl") == "wrong_category"
    assert code(inst, nr, rc, "ISCOM6800-GP16", "smc2") == "wrong_category"
    assert code(inst, nr, rc, "ISCOM6800-SMCA", "svc2") == "wrong_category"
    assert inst(nr, rc, "ISCOM6800-SMCA", "smc2").installed_modules[-1].slot_id == "smc2"

    zte = "zte-zxa10-c620"
    nz = build(zte)
    assert code(inst, nz, zte, "SPUF", "svc1") == "wrong_category"
    assert code(inst, nz, zte, "H901GPHF", "svc1") == "host_incompatible"            # Huawei board in a ZTE shelf
    assert code(inst, nz, zte, "ZTE-C620-XGSPON16", "svc1") == "slot_occupied"
    one = remove_module(nz, dev(zte), CAT, "svc2", set())
    assert names(inst(one, zte, "ZTE-C620-XGSPON16", "svc2"), "svc2")[:1] == ["gpon-svc2/0"]

    nk = "nokia-lightspan-fx-olt"
    nn = build(nk)
    assert code(inst, nn, nk, "FWLT-C", "nta") == "wrong_category"
    assert code(inst, nn, nk, "FANT-H", "lt3") == "wrong_category"
    assert code(inst, nn, nk, "FANT-F", "nta") == "slot_occupied"

    cx = "calix-axos-e7-2"
    assert code(inst, build(cx), cx, "XG801") == "no_free_slot"                      # both 1RU line-card slots are filled by default
    assert code(inst, build(cx), cx, "FWLT-C", "lc1") == "host_incompatible"


def test_node_state_shows_defaults_and_empty_slots():
    short = "nokia-lightspan-fx-olt"
    st = {s["id"]: s for s in node_state(build(short), dev(short), CAT)["slots"]}
    assert (st["lt1"]["part"], st["lt2"]["part"], st["lt3"]["state"], st["nta"]["part"], st["fan1"]["state"]) == ("FWLT-C", "FWLT-C", "empty", "FANT-H", "empty")


# --- data contract --------------------------------------------------------------------------------------------
def board_modules():
    out = []
    for name in BOARD_FILES:
        doc = json.loads((MODULE_DIR / f"{name}.json").read_text(encoding="utf-8"))
        assert doc["$schema"] == "netgeo.modules.v1"
        out += doc["modules"]
    return out


def test_board_files_validate_and_are_in_the_catalogue():
    mods = board_modules()
    assert len(mods) >= 45 and len({m["part"] for m in mods}) == len(mods)
    findings: list[str] = []
    for m in mods:
        check_module("modules", "olt-boards", m, findings)
        assert m["part"] in CAT and CAT[m["part"]].pack_id == "modules"
    assert findings == []
    manifest = json.loads((dt._PACKS_DIR / "modules" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["module_count"] == sum(m.pack_id == "modules" for m in CAT.values())


def test_board_provenance_is_honest():
    for m in board_modules():
        prov = m["field_provenance"]
        assert all(e["status"] in ("V", "UNVERIFIED") and e["source"].startswith("https://") for e in prov.values()), m["part"]
        assert "part_number" in prov or m["category"] in ("transceiver",), m["part"]
        if m.get("ports"):
            assert "ports" in prov and "port_naming" in prov, m["part"]
        # a NetGeo placeholder id is never presented as a vendor part number
        if m["part"].startswith(("ZTE-C620-", "HUAWEI-MA5800-")):
            assert prov["part_number"]["status"] == "UNVERIFIED" and "placeholder" in prov["part_number"]["note"], m["part"]
        # wattages: a number only where the vendor prints it
        power = m.get("power") or {}
        for key in ("typical_w", "max_w", "rated_w"):
            if power.get(key) is not None:
                assert prov["power"]["status"] == "V", (m["part"], key)


def test_every_pon_port_has_a_speed_and_a_standard():
    for m in board_modules():
        for p in m.get("ports", []):
            if p["type"] == "gpon":
                assert p["speed_mbps"] in (1250, 2488, 9953) and p["pon_standard"], m["part"]
