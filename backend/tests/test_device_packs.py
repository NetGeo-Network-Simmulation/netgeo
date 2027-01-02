"""Device library packs (NG-DL-02) — loader, merge into /device-types, enable/disable.

docs/design/15-DEVICE-LIBRARY-PACKS.md §3.4: slice #1 migrated the 3-device
``olt.json`` library file into ``network/devices/packs/olt/``; slice #2
migrated the remaining 8 orphan category files (33 devices) the same way,
retiring ``network/devices/library/`` entirely. These tests cover (a) every
real pack loads and merges correctly, and (b) the generic loader mechanics
(enable/disable, invalid manifest, unknown pack) against a synthetic pack in
a tmp_path so they don't depend on repo content.
"""
from __future__ import annotations

import json
import re

import pytest

from app.api import device_types as dt
from app.services.ifnames import pattern_base
from app.services.modules import blank_node


@pytest.fixture(autouse=True)
def _isolate_user_pack_state(monkeypatch, tmp_path):
    """Never touch ~/.config/netgeo/device-packs or the bundled state file."""
    user = tmp_path / "user-packs"
    monkeypatch.setattr(dt, "_USER_PACKS_DIR", user)
    monkeypatch.setattr(dt, "_USER_PACKS_STATE_FILE", user / "enabled.json")
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", tmp_path / "packs_enabled.json")


# Every real pack under network/devices/packs/ and its expected device_count
# (network/devices/packs/<id>/manifest.json is the source of truth; this list
# just needs to stay in sync so the parametrized test below is meaningful).
_REAL_PACKS = {
    "olt": 13,
    "routers": 22,
    "switches": 35,
    "firewalls": 20,
    "onu": 11,
    "wireless-ap": 12,
    "optical-transport": 7,
    "cell-site": 14,
    "servers": 15,
    "passive": 6,
    "power": 23,
}


def test_real_olt_pack_is_enabled_by_default_and_merges_into_device_types():
    packs = dt.list_packs()
    olt = next((p for p in packs if p["id"] == "olt"), None)
    assert olt is not None, "olt pack manifest not discovered"
    assert olt["enabled"] is True
    assert olt["device_count"] == 13

    devices = dt._load_enabled_pack_devices()
    olt_devices = [d for d in devices if d.id.startswith("olt:")]
    assert len(olt_devices) == 13
    ids = {d.id for d in olt_devices}
    assert ids == {
        "olt:huawei-ma5800-x7-chassis",
        "olt:huawei-ma5800-x2",
        "olt:zte-zxa10-c620",
        "olt:nokia-lightspan-fx-olt",
        "olt:vsol-v5600x7",
        "olt:cdata-fd1700s",
        "olt:bdcom-gp3600-8cgp",
        "olt:dzs-velocity-v14",
        "olt:adtran-sdx-6320",
        "olt:calix-axos-e7-2",
        "olt:raisecom-iscom6860",
        "olt:raisecom-iscom6800e-7",
        "olt:iskratel-lumia-t14",
    }
    huawei = next(d for d in olt_devices if d.id == "olt:huawei-ma5800-x7-chassis")
    assert huawei.category == "fiber"
    assert huawei.icon == "olt"
    assert huawei.builtin is True
    assert huawei.power_watts_idle is None  # Huawei publishes no chassis draw
    assert huawei.power_watts_max is None
    assert huawei.snmp_oids == dt._IF_MIB_OIDS

    x2 = next(d for d in olt_devices if d.id == "olt:huawei-ma5800-x2")
    # the X2 ports are its default assembly (2 x H901MPSC, H901GPHF, H901TWED), a representative one: see default_assembly
    assert [(p["pattern"], p["count"]) for p in x2.ports] == [
        ("gpon0/1/{n}", 16), ("xgs0/2/{n}", 8), ("10ge0/3/{n}", 4), ("10ge0/4/{n}", 4)]
    assert [s["id"] for s in x2.slots] == ["svc1", "svc2", "ctl1", "ctl2", "psu1", "fan1"]
    assert x2.physical == {
        "ru": 2,
        "form_factor": "olt-chassis-2u",
        "width_mm": 442,
        "depth_mm": 268.7,
        "height_mm": 88.1,
        "width_with_iec_ears_mm": 482.6,
        "width_with_etsi_ears_mm": 535,
        "weight_max_kg": 9.4,
        "rack_ears": "IEC 482.6mm / ETSI 535mm optional",
    }

    dzs = next(d for d in olt_devices if d.id == "olt:dzs-velocity-v14")
    assert dzs.sku == "V-CHASSIS-V14"
    assert dzs.power_watts_idle == 92
    assert dzs.physical == {
        "ru": 14,
        "form_factor": "19-inch indoor modular chassis",
        "width_mm": 441,
        "depth_mm": 280,
        "height_mm": 622,
        "service_slots": 14,
        "fabric_slots": 2,
        "management_slots": 2,
    }
    assert len(dzs.slots) == 18
    assert [slot["id"] for slot in dzs.slots[:2]] == ["mgmt1", "mgmt2"]
    assert [slot["id"] for slot in dzs.slots if slot["group"] == "service"] == [f"svc{i}" for i in range(1, 15)]
    assert [slot["id"] for slot in dzs.slots if slot["group"] == "fabric"] == ["fabric-a", "fabric-b"]
    assert olt["assets"]["chassis-dzs-velocity-v14"]["body"] == "/3d/brands/dzs/velocity-v14.glb"

    iskratel = next(d for d in olt_devices if d.id == "olt:iskratel-lumia-t14")
    assert iskratel.sku == "Lumia T14"
    assert iskratel.physical == {
        "ru": 13,
        "form_factor": "19-inch / ETSI 300 indoor modular chassis",
        "width_mm": 482.6,
        "depth_mm": 290,
        "height_mm": 578,
        "total_slots": 14,
        "service_slots": 13,
        "central_slots": 1,
    }
    assert len(iskratel.slots) == 14
    assert [slot["id"] for slot in iskratel.slots[6:8]] == ["central-a", "central-b-or-svc7"]
    assert olt["assets"]["chassis-iskratel-lumia-t14"]["body"] == "/3d/brands/iskratel/lumia-t14.glb"

    raisecom = next(d for d in olt_devices if d.id == "olt:raisecom-iscom6800e-7")
    assert raisecom.sku == "ISCOM6800E-7"
    assert raisecom.physical == {
        "ru": 6,
        "form_factor": "rack-mounted modular OLT",
        "width_mm": 442,
        "depth_mm": 242.7,
        "height_mm": 263.9,
        "total_slots": 13,
        "service_slots": 7,
        "control_slots": 2,
        "psu_slots": 2,
        "fan_trays": 1,
    }
    assert len(raisecom.slots) == 13
    assert [slot["id"] for slot in raisecom.slots if slot["group"] == "service"] == [f"svc{i}" for i in range(1, 8)]
    assert [slot["id"] for slot in raisecom.slots if slot["group"] == "control"] == ["ctrl1", "ctrl2"]
    assert [slot["id"] for slot in raisecom.slots if slot["group"] == "power"] == ["psu1", "psu2"]
    assert olt["assets"]["chassis-raisecom-iscom6800e-7"]["body"] == "/3d/brands/raisecom/iscom6800e-7.glb"

    calix = next(d for d in olt_devices if d.id == "olt:calix-axos-e7-2")
    assert calix.sku == "100-06029"
    assert calix.physical == {
        "ru": 1,
        "form_factor": "19-inch 1RU modular shelf",
        "total_slots": 2,
        "service_slots": 2,
        "included_blank_cards": 1,
    }
    assert [slot["id"] for slot in calix.slots] == ["lc1", "lc2"]
    # No legacy 100-01449 dimensions may leak into current BEAD SKU 100-06029.
    assert not {"width_mm", "height_mm", "depth_mm"} & calix.physical.keys()
    assert "chassis-calix-axos-e7-2" not in olt["assets"]


def test_ma5800_x2_uses_only_primary_per_field_provenance():
    source = json.loads((dt._PACKS_DIR / "olt" / "devices" / "olt.json").read_text(encoding="utf-8"))
    x2 = next(item for item in source["devices"] if item["id"] == "huawei-ma5800-x2")
    fields = x2["field_provenance"]
    assert {item["status"] for item in fields.values()} <= {"V", "V(2nd)", "UNVERIFIED"}
    assert all(item["source"].startswith(("https://e.huawei.com/", "https://e-file.huawei.com/"))
               for item in fields.values())
    assert fields["card_layout"]["status"] == "V"
    assert fields["leds"]["status"] == "UNVERIFIED"
    manifest = next(pack for pack in dt.list_packs() if pack["id"] == "olt")
    assert manifest["assets"]["chassis-huawei-ma5800-x2"]["body"] == (
        "/3d/brands/huawei/ma5800-x2.glb"
    )


def test_s5735_v2_pack_entry_has_per_field_provenance_and_exact_envelope():
    source = json.loads((dt._PACKS_DIR / "switches" / "devices" / "switches.json").read_text(encoding="utf-8"))
    entry = next(item for item in source["devices"] if item["id"] == "huawei-s5735-l48t4s-a-v2")
    fields = entry["field_provenance"]
    assert {item["status"] for item in fields.values()} <= {"V", "V(2nd)", "UNVERIFIED"}
    assert all(item["source"].startswith(("https://support.huawei.com/", "https://e.huawei.com/"))
               for item in fields.values())
    for name in ("led_order", "fan_position", "rack_ears"):
        assert fields[name]["status"] == "UNVERIFIED"
    for name in ("port_pitch_and_offsets", "port_ordinal_to_cell_mapping", "sfp_port_numbers"):
        assert fields[name]["status"] == "V"
    assert fields["port_numbering_rule"]["status"] == "V"
    assert [(p["type"], p["count"]) for p in entry["ports"]] == [("eth", 48), ("sfp", 4)]

    device = next(d for d in dt._load_enabled_pack_devices()
                  if d.id == "switches:huawei-s5735-l48t4s-a-v2")
    assert device.vendor == "Huawei"
    assert (device.physical["ru"], device.physical["width_mm"], device.physical["depth_mm"],
            device.physical["height_mm"]) == (1, 442, 220, 43.6)
    assert device.physical["pluggable_psu"] is False
    manifest = next(pack for pack in dt.list_packs() if pack["id"] == "switches")
    assert manifest["assets"]["chassis-huawei-s5735-l48t4s-a-v2"]["body"] == (
        "/3d/brands/huawei/s5735-l48t4s-a-v2.glb"
    )


# Labelled-axis V envelopes converted to generic-panel Blender GLBs (batch C1).
_SWITCH_CONVERSIONS = [
    ("tplink-omada-sg3428x", "TP-Link", ("https://static.tp-link.com/", "https://www.omadanetworks.com/"),
     (440, 180, 44), [("eth", 24), ("sfp+", 4)], "chassis-tplink-omada-sg3428x",
     "/3d/brands/tp-link/omada-sg3428x.glb", ("port_panel_side", "led_names_and_order", "rack_ears")),
    ("alliedtelesis-x230-28gp", "Allied Telesis", ("https://www.alliedtelesis.com/",),
     (440, 290, 44), [("eth", 24), ("sfp", 4)], "chassis-alliedtelesis-x230-28gp",
     "/3d/brands/allied-telesis/x230-28gp.glb", ("port_panel_side", "led_names_and_order", "rack_ears")),
    ("fs-s5860-48sc", "FS.com", ("https://img-en.fs.com/",),
     (442, 387, 44), [("sfp+", 48), ("qsfp", 8), ("eth", 1)], "chassis-fs-s5860-48sc",
     "/3d/brands/fs-com/s5860-48sc.glb", ("port_panel_side", "led_names_and_order", "rack_ears")),
]


@pytest.mark.parametrize(
    "device_id,vendor,hosts,dims,ports,asset,body,unverified", _SWITCH_CONVERSIONS,
)
def test_converted_switch_has_per_field_provenance_and_exact_envelope(
    device_id, vendor, hosts, dims, ports, asset, body, unverified,
):
    source = json.loads((dt._PACKS_DIR / "switches" / "devices" / "switches.json").read_text(encoding="utf-8"))
    entry = next(item for item in source["devices"] if item["id"] == device_id)
    fields = entry["field_provenance"]
    assert {item["status"] for item in fields.values()} <= {"V", "V(2nd)", "UNVERIFIED"}
    assert all(item["source"].startswith(hosts) for item in fields.values())
    assert fields["dimensions"]["status"] == "V"
    for name in unverified:
        assert fields[name]["status"] == "UNVERIFIED"
    assert [(p["type"], p["count"]) for p in entry["ports"]] == ports

    device = next(d for d in dt._load_enabled_pack_devices() if d.id == f"switches:{device_id}")
    assert device.vendor == vendor
    assert (device.physical["ru"], device.physical["width_mm"], device.physical["depth_mm"],
            device.physical["height_mm"]) == (1, *dims)
    manifest = next(pack for pack in dt.list_packs() if pack["id"] == "switches")
    assert manifest["assets"][asset]["body"] == body
    assert vendor.lower() in manifest["rights_note"].lower()
    assert any(item.get("scope") == device_id for item in manifest["provenance"])


def test_every_pack_field_provenance_uses_known_status_and_https_for_verified():
    entries = [
        (device["id"], name, item)
        for path in dt._PACKS_DIR.glob("*/devices/*.json")
        for device in json.loads(path.read_text(encoding="utf-8"))["devices"]
        for name, item in device.get("field_provenance", {}).items()
    ]
    assert entries
    assert all(item["status"] in {"V", "V(2nd)", "UNVERIFIED"} for _, _, item in entries)
    assert all(item["source"].startswith("https://") for _, _, item in entries if item["status"] == "V")
    switches = json.loads((dt._PACKS_DIR / "switches" / "devices" / "switches.json").read_text(encoding="utf-8"))
    assert sum("field_provenance" in device for device in switches["devices"]) >= 8


def _all_pack_devices():
    return {
        device["id"]: device
        for path in dt._PACKS_DIR.glob("*/devices/*.json")
        for device in json.loads(path.read_text(encoding="utf-8"))["devices"]
    }


def test_every_multi_port_pack_pattern_expands_to_distinct_names():
    devices = _all_pack_devices()
    for device_id, device in devices.items():
        for port in device.get("ports", []):
            count = int(port.get("count") or 1)
            if count <= 1:
                continue
            pattern = port["pattern"]
            assert "{n}" in pattern, (device_id, pattern, count)
            base = int(port.get("base", pattern_base(pattern)))
            names = [pattern.format(n=base + i) for i in range(count)]
            assert len(set(names)) == count, (device_id, pattern, names)

    for device_id, device in devices.items():  # two port groups must not produce the same interface name
        names = [i.name for i in blank_node(dt._device_json_to_type("x", device)).interfaces]
        assert len(set(names)) == len(names), (device_id, sorted({n for n in names if names.count(n) > 1})[:4])

    udm = dt._device_json_to_type("routers", devices["ubiquiti-udm-pro"])
    assert [iface.name for iface in blank_node(udm).interfaces] == [
        *(f"LAN{i}" for i in range(1, 9)), "WAN", "SFP+LAN", "SFP+WAN",
    ]


def test_pack_batch7_values_assets_and_primary_provenance():
    devices = _all_pack_devices()
    expected = {
        "netberg-aurora-830": ((1, 440, 650, 44), [("qsfp", 32, 400000), ("sfp+", 2, 10000), ("sfp+", 2, 10000), ("eth", 2, 1000)]),
        "ruckus-icx7850-32q": ((1, 440, 444.5, 43.7), [("qsfp", 32, 100000)]),
        "draytek-vigorswitch-q2200x": ((1, 440, 205, 44), [("eth", 16, 2500), ("sfp+", 4, 10000)]),
        "watchguard-firebox-m695": ((1, 310, 440, 44), [("eth", 12, 2500), ("eth", 2, 10000), ("sfp", 4, 1000), ("sfp+", 4, 10000)]),
        "ruckus-r770": ((0, 233, 233, 59), [("eth", 1, 10000), ("eth", 1, 1000)]),
        "moxa-edr-g9010-vpn-2mgsfp": ((0, 58, 105, 135), [("eth", 8, 1000), ("sfp", 2, 2500)]),
        "ericsson-router-6671": ((1, 444, 250, 44), [("sfp28", 12, 25000), ("sfp+", 4, 10000), ("sfp", 4, 1000)]),
    }
    for device_id, (physical, ports) in expected.items():
        device = devices[device_id]
        assert (device["physical"]["ru"], device["physical"]["width_mm"],
                device["physical"]["depth_mm"], device["physical"]["height_mm"]) == physical
        assert [(p["type"], p["count"], p["speed_mbps"]) for p in device["ports"]] == ports
        assert all(item["source"].startswith("https://") for item in device["field_provenance"].values())
        assert {item["status"] for item in device["field_provenance"].values()} <= {"V", "V(2nd)", "UNVERIFIED"}

    manifests = {pack["id"]: pack for pack in dt.list_packs()}
    assets = {
        "switches": ("chassis-netberg-aurora830", "chassis-ruckus-icx7850-32q", "chassis-draytek-q2200x"),
        "firewalls": ("chassis-watchguard-m695", "chassis-moxa-edr-g9010"),
        "wireless-ap": ("chassis-ruckus-r770",),
        "routers": ("chassis-ericsson-router6671",),
    }
    for pack_id, families in assets.items():
        manifest = manifests[pack_id]
        assert all(family in manifest["assets"] for family in families)
    assert "draytek" in manifests["switches"]["rights_note"].lower()
    assert "moxa" in manifests["firewalls"]["rights_note"].lower()
    assert "ruckus" in manifests["wireless-ap"]["rights_note"].lower()
    assert "ericsson" in manifests["routers"]["rights_note"].lower()


_DECIDED_2026_10_10 = {
    "ericsson-baseband-6648-gnb", "mikrotik-ltap-lte7-fwa", "paloalto-pa3410-ngfw", "fortinet-fortigate-120g-utm",
    "paloalto-pa5550-dc-ngfw", "draytek-vigor-3912", "barracuda-cloudgen-f400c", "huawei-ma5800-x7-chassis", "zte-zxa10-c620",
    "nokia-lightspan-fx-olt", "raisecom-iscom6860", "iskratel-lumia-t14", "fiberhome-sfu-onu", "ciena-6500-dwdm",
    "nokia-1830-pss-roadm", "smartoptics-dcp-m-mux", "ekinops-ekinops360-c200hc", "juniper-mx204-edge",
    "mikrotik-ccr2004-1g-12s-2xs", "huawei-ne40e-edge", "aruba-2930f-access", "cisco-c9500-distribution",
    "arista-7050sx3-48yc8c-leaf", "arista-7050cx3-32c-spine", "nvidia-sn5600-spine-400g", "mikrotik-crs326-l3",
    "juniper-qfx5120-48y", "cisco-c9166-wifi6e", "ubiquiti-u7-pro-wifi7", "mikrotik-cap-ax-wifi6",
    "hikvision-ds-3wap622e-si",
}


def test_no_decided_pack_device_still_awaits_a_data_decision():
    devices = _all_pack_devices()
    assert _DECIDED_2026_10_10 <= devices.keys()
    pending = [
        (device_id, name)
        for device_id, device in devices.items()
        if device_id in _DECIDED_2026_10_10
        for name, item in device.get("field_provenance", {}).items()
        if "awaiting data decision" in item.get("note", "")
    ]
    assert pending == []


def test_ericsson_baseband_6648_is_the_exact_indoor_sku_not_a_fake_radio_sector():
    devices = dt._load_enabled_pack_devices()
    bb = next(d for d in devices if d.id == "cell-site:ericsson-baseband-6648-gnb")
    assert bb.sku == "KDU 137 0015/11"
    assert bb.physical == {
        "ru": 1,
        "form_factor": "19-inch indoor baseband unit",
        "width_mm": 483,
        "height_mm": 44,
        "depth_mm": 352,
        "depth_with_protrusions_mm": 383,
        "weight_max_kg": None,
        "fan_trays": 1,
    }
    assert [(p["pattern"], p["count"], p["type"], p["speed_mbps"]) for p in bb.ports] == [
        ("radio-if-{n}", 12, "sfp28", 25000),
        ("tn-idl-sfp-{n}", 3, "sfp28", 25000),
        ("tn-idl-qsfp-{n}", 1, "qsfp", 100000),
        ("tn-e-{n}", 1, "eth", 1000),
        ("lmt-{n}", 1, "eth", 1000),
    ]
    source = json.loads((dt._PACKS_DIR / "cell-site" / "devices" / "cell-site.json").read_text(encoding="utf-8"))
    raw = next(item for item in source["devices"] if item["id"] == "ericsson-baseband-6648-gnb")
    assert "radio" not in raw
    manifest = next(pack for pack in dt.list_packs() if pack["id"] == "cell-site")
    assert manifest["assets"]["chassis-ericsson-baseband-6648"]["body"] == "/3d/brands/ericsson/baseband-6648.glb"


def test_end_of_sale_skus_stay_out_of_every_pack():
    gone = {
        "paloalto-pa3220-ngfw", "paloalto-pa5450-dc-ngfw", "fortinet-fortigate-100f-utm", "draytek-vigor-3910",
        "cisco-isr4331-access", "arista-7050sx3-leaf", "arista-7060cx-spine", "watchguard-firebox-m370",
        "sonicwall-nsa-2700", "stormshield-sn2100", "netberg-aurora-610", "ruckus-icx7150-48p", "mikrotik-ltap-fwa",
        "inspur-nf5280m5", "qct-quantagrid-d52bq-2u", "wiwynn-sv300g3",
        "supermicro-sys-111c-nr", "gigabyte-r263-s30-aah2",
        "zte-c320-pizzabox", "nokia-isam-fx-olt", "barracuda-cloudgen-f400",
    }
    assert gone.isdisjoint(_all_pack_devices())


def test_batch3_successor_values_match_their_provenance():
    devices = _all_pack_devices()

    def ports(device_id):
        return [(p["pattern"], p["count"], p["type"], p["speed_mbps"]) for p in devices[device_id]["ports"]]

    def status(device_id, field):
        return devices[device_id]["field_provenance"][field]["status"]

    expected = {  # id: (ru, typical_w, max_w, ports)
        "cisco-c8235-e-g2-access": (1, 34.2, None, [
            ("TwoPointFiveGigE0/0/{n}", 2, "eth", 2500), ("GigabitEthernet0/0/{n}-sfp", 2, "sfp", 10000)]),
        "arista-7050sx3-48yc8c-leaf": (1, 119, 290, [
            ("Ethernet{n}", 48, "sfp28", 25000), ("Ethernet{n}/uplink", 8, "qsfp", 100000)]),
        "arista-7050cx3-32c-spine": (1, 165, 334, [
            ("Ethernet{n}", 32, "qsfp", 100000), ("Ethernet{n}/sfpplus", 2, "sfp", 10000)]),
        "watchguard-firebox-m395": (1, None, None, [
            ("eth{n}", 12, "eth", 2500), ("sfp-{n}", 2, "sfp", 1000), ("sfpplus-{n}", 2, "sfp", 10000)]),
        "sonicwall-nsa-2800": (1, None, 52.8, [
            ("x{n}", 16, "eth", 1000), ("x{n}-sfpplus", 3, "sfp28", 10000)]),
        "stormshield-sn2200": (1, None, None, [("eth{n}", 2, "eth", 2500)]),
        "netberg-aurora-615": (1, 300, 480, [
            ("sfp28-{n}", 48, "sfp28", 25000), ("qsfp28-{n}", 8, "qsfp", 100000), ("mgmt-eth0", 1, "eth", 1000)]),
        "ruckus-icx8200-48p": (1, 49, 451, [
            ("eth{n}", 48, "eth", 1000), ("sfp28-{n}", 4, "sfp28", 25000), ("mgmt-eth0", 1, "eth", 1000)]),
        "mikrotik-ltap-lte7-fwa": (0, None, 24, [
            ("lte1", 1, "wifi", 300), ("wlan{n}", 1, "wifi", 300), ("ether{n}", 1, "eth", 1000)]),
    }
    for device_id, (ru, typical, max_w, port_list) in expected.items():
        device = devices[device_id]
        assert device["physical"]["ru"] == ru, device_id
        assert status(device_id, "ru") == "V", device_id
        assert (device["power"]["typical_w"], device["power"]["max_w"]) == (typical, max_w), device_id
        assert ports(device_id) == port_list, device_id
        assert status(device_id, "port_inventory") == "V", device_id
        # a null watt figure must be marked UNVERIFIED, never silently absent
        for field, value in (("power_typical_w", typical), ("power_max_w", max_w)):
            if value is None:
                assert status(device_id, field) == "UNVERIFIED", (device_id, field)
    # LtAP LTE7: the 8 W typical is a pack value the vendor does not publish
    assert status("mikrotik-ltap-lte7-fwa", "power_typical_w") == "UNVERIFIED"
    assert status("mikrotik-ltap-lte7-fwa", "power_max_w") == "V"
    # max_w is maximum device draw: a PSU output rating is not, so it stays UNVERIFIED
    for device_id in ("watchguard-firebox-m395", "cisco-c8235-e-g2-access"):
        assert status(device_id, "power_max_w") == "UNVERIFIED", device_id
    assert devices["ruckus-icx8200-48p"]["power"]["poe_budget_w"] == 370


def test_batch4_successor_and_new_skus_match_their_provenance():
    devices = _all_pack_devices()

    def ports(device_id):
        return [(p["pattern"], p["count"], p["type"], p["speed_mbps"])
                for p in devices[device_id]["ports"] if "speed_mbps" in p]

    def aux(device_id):  # speedless connectors (usb, mini-dp)
        return [(p["pattern"], p["count"], p["type"]) for p in devices[device_id]["ports"] if "speed_mbps" not in p]

    def status(device_id, field):
        return devices[device_id]["field_provenance"][field]["status"]

    expected = {  # id: (ru, typical_w, max_w, psu, ports with speed, speedless ports)
        "supermicro-sys-112c-tn": (1, None, None, "2x1000W redundant 1+1 Titanium",
                                   [("bmc0", 1, "eth", 1000)], [("usb{n}", 3, "usb"), ("mdp0", 1, "mini-dp")]),
        "gigabyte-r264-s30-aav1": (2, None, None, "2x1600W redundant 1+1 Titanium",
                                   [("lan0", 1, "eth", 1000), ("mlan0", 1, "eth", 1000)],
                                   [("usb{n}", 4, "usb"), ("mdp0", 1, "mini-dp")]),
        "moxa-mds-g4028-l3-4xgs": (3, None, 57.5, None,
                                   [("ge{n}", 24, "eth", 1000), ("xge{n}", 4, "sfp+", 10000)], []),
        "h3c-s6530x-48y8c": (1, None, 227, None,
                             [("Twenty-FiveGigE1/0/{n}", 48, "sfp28", 25000),
                              ("HundredGigE1/0/{n}", 8, "qsfp", 100000),
                              ("M-GigabitEthernet0/0/0", 1, "eth", 1000)], []),
        "netapp-aff-a90": (4, 2434, 3209, None,
                           [("mgmt-a", 1, "eth", 1000), ("mgmt-b", 1, "eth", 1000),
                            ("cluster-ha-{n}", 4, "qsfp", 100000)], []),
        "ibm-flashsystem-5600": (1, None, None, "2x1500W redundant", [("iscsi{n}", 4, "sfp28", 25000)], []),
    }
    for device_id, (ru, typical, max_w, psu, port_list, aux_list) in expected.items():
        device = devices[device_id]
        assert device["physical"]["ru"] == ru, device_id
        assert (device["power"]["typical_w"], device["power"]["max_w"]) == (typical, max_w), device_id
        if psu:
            assert device["power"]["psu"] == psu, device_id
        assert ports(device_id) == port_list, device_id
        assert aux(device_id) == aux_list, device_id
        assert status(device_id, "power") == "V", device_id
    # rack height: V via the "rack_units" field where the vendor states it, else via the V dimensions
    for device_id in ("supermicro-sys-112c-tn", "gigabyte-r264-s30-aav1"):
        assert status(device_id, "rack_units") == "V", device_id
    for device_id in ("h3c-s6530x-48y8c", "netapp-aff-a90", "ibm-flashsystem-5600"):
        assert status(device_id, "dimensions") == "V", device_id
    # Moxa states no RU: 3U is an inference and must stay marked as such
    assert status("moxa-mds-g4028-l3-4xgs", "rack_units") == "UNVERIFIED"
    assert status("moxa-mds-g4028-l3-4xgs", "module_mix") == "UNVERIFIED"
    assert status("moxa-mds-g4028-l3-4xgs", "port_inventory") == "V"
    # IBM port population is configurable, so the 4x25GbE pack figure is a marked representative
    assert status("ibm-flashsystem-5600", "port_inventory") == "UNVERIFIED"
    assert status("h3c-s6530x-48y8c", "port_inventory") == "V"
    assert status("h3c-s6530x-48y8c", "interface_names") == "UNVERIFIED"
    for device_id in ("supermicro-sys-112c-tn", "gigabyte-r264-s30-aav1"):
        assert status(device_id, "port_inventory") == "V", device_id
        assert status(device_id, "exact_offsets") == "UNVERIFIED", device_id
        assert status(device_id, "brand_art") == "UNVERIFIED", device_id
    assert status("supermicro-sys-112c-tn", "leds") == "UNVERIFIED"
    assert status("gigabyte-r264-s30-aav1", "leds") == "V"
    for device_id in ("moxa-mds-g4028-l3-4xgs", "h3c-s6530x-48y8c", "netapp-aff-a90", "ibm-flashsystem-5600"):
        assert status(device_id, "panel_offsets") == "UNVERIFIED", device_id
    # a null watt figure is marked UNVERIFIED per field; IBM's None W is a measured example, not typical
    for device_id, (_ru, typical, max_w, *_rest) in expected.items():
        for field, value in (("power_typical_w", typical), ("power_max_w", max_w)):
            if value is None or device_id == "ibm-flashsystem-5600" and field == "power_typical_w":
                assert status(device_id, field) == "UNVERIFIED", (device_id, field)


def test_batch5_devices_match_primary_source_values():
    devices = _all_pack_devices()

    def ports(device_id):
        return [(p["pattern"], p["count"], p["type"], p["speed_mbps"])
                for p in devices[device_id]["ports"]]

    expected = {  # id: (ru, typical_w, max_w, ports)
        "ceragon-ip-50gp": (1, None, None, [
            ("sfp28-{n}", 2, "sfp28", 25000), ("sfpplus-{n}", 6, "sfp+", 10000),
            ("radio-sfpplus-{n}", 4, "sfp+", 10000)]),
        "radwin-jet-duo-5ghz": (0, None, 55, [
            ("wan-poe0", 1, "eth", 1000), ("wan-sfp0", 1, "sfp", 1000)]),
        "tarana-g2-base-node": (0, 420, 460, [
            ("data-sfp{n}", 2, "sfp+", 10000), ("data-eth0", 1, "eth", 1000),
            ("mgmt-eth0", 1, "eth", 1000)]),
        "mimosa-b6x-backhaul": (0, None, 30, [
            ("fiber-sfpplus{n}", 2, "sfp+", 10000), ("eth0", 1, "eth", 1000)]),
        "sangfor-athena-nsf-7500a-i": (2, None, 860, [
            ("ge-{n}", 8, "eth", 1000), ("sfp-{n}", 8, "sfp", 1000),
            ("sfpplus-{n}", 8, "sfp+", 10000), ("mgmt-eth0", 1, "eth", 1000),
            ("console0", 1, "console", None)]),
    }
    for device_id, (ru, typical, max_w, port_list) in expected.items():
        device = devices[device_id]
        assert device["physical"]["ru"] == ru, device_id
        assert (device["power"]["typical_w"], device["power"]["max_w"]) == (typical, max_w), device_id
        assert ports(device_id) == port_list, device_id
        assert device["field_provenance"]["port_inventory"]["status"] == "V", device_id

    assert devices["ceragon-ip-50gp"]["field_provenance"]["dimensions"]["status"] == "UNVERIFIED"
    for device_id in ("radwin-jet-duo-5ghz", "mimosa-b6x-backhaul", "sangfor-athena-nsf-7500a-i"):
        assert devices[device_id]["field_provenance"]["power_typical_w"]["status"] == "UNVERIFIED"
    for device_id in ("radwin-jet-duo-5ghz", "tarana-g2-base-node", "mimosa-b6x-backhaul",
                      "sangfor-athena-nsf-7500a-i"):
        assert devices[device_id]["field_provenance"]["power_max_w"]["status"] == "V"


def test_batch6_successor_and_renamed_skus_match_their_provenance():
    devices = _all_pack_devices()

    def ports(device_id):
        return [(p["pattern"], p["count"], p["type"], p["speed_mbps"]) for p in devices[device_id]["ports"]]

    def status(device_id, field):
        return devices[device_id]["field_provenance"][field]["status"]

    # ZTE C620 replaces the end-of-sale C320 named in ZTE's EOM notice
    c620 = devices["zte-zxa10-c620"]
    assert c620["display_name"].startswith("ZTE ZXA10 C620")
    assert c620["field_provenance"]["model_replacement"]["source"].startswith("https://support.zte.com.cn/")
    assert ports("zte-zxa10-c620") == [        # the default assembly: 2 GPON subscriber cards + 2 SPUF cards x 4 uplinks
        ("gpon-svc1/{n}", 16, "gpon", 2488), ("gpon-svc2/{n}", 16, "gpon", 2488),
        ("uplink-ctl1/{n}", 4, "sfp", 10000), ("uplink-ctl2/{n}", 4, "sfp", 10000)]
    assert c620["physical"] == {
        "ru": 2, "form_factor": "olt-chassis-2u", "width_mm": 482.6, "depth_mm": 283.5,
        "height_mm": 88.1, "weight_empty_kg": 3.93, "weight_max_kg": 13, "service_slots": 2}
    assert (c620["power"]["typical_w"], c620["power"]["max_w"]) == (None, None)
    assert c620["power"]["max_current_a"] == {"dc": 15, "ac": 8}
    assert c620["ftth"]["max_pon_ports"] == 32 and c620["ftth"]["max_subscribers_estimate"] == 2048
    for field in ("dimensions", "ru", "weight", "pon_ports", "uplink_ports_per_card", "input_current_voltage"):
        assert status("zte-zxa10-c620", field) == "V", field
        assert c620["field_provenance"][field]["source"].startswith("https://www.zte.com.cn/")
    # only a retailer states two control cards, so those fields are secondary only: UNVERIFIED
    for field in ("control_card_count", "port_inventory", "psu", "slots", "psu_slots", "psu_default",
                  "power_typical_w", "power_max_w", "slot_layout"):
        assert status("zte-zxa10-c620", field) == "UNVERIFIED", field

    nokia = devices["nokia-lightspan-fx-olt"]
    assert "Lightspan FX" in nokia["display_name"] and "ISAM" in nokia["display_name"]
    assert nokia["field_provenance"]["model_name"]["status"] == "V"
    assert nokia["field_provenance"]["model_name"]["source"].startswith("https://www.nokia.com/")

    # F400C: Product Overview v6.3 hardware facts p.33 (standard model)
    f400c = devices["barracuda-cloudgen-f400c"]
    assert f400c["display_name"].endswith("F400C")
    assert ports("barracuda-cloudgen-f400c") == [
        ("eth{n}", 8, "eth", 1000), ("sfp{n}", 4, "sfp", 1000), ("sfpplus{n}", 2, "sfp+", 10000),
        ("usb{n}", 2, "usb", None), ("console0", 1, "console", None)]
    assert (f400c["power"]["typical_w"], f400c["power"]["max_w"]) == (None, 192)
    assert f400c["power"]["psu"].startswith("single internal")
    assert (f400c["physical"]["ru"], f400c["physical"]["width_mm"], f400c["physical"]["depth_mm"],
            f400c["physical"]["height_mm"]) == (1, 440, 440, 44)
    for field in ("ru", "dimensions", "port_inventory", "power_max_w", "psu"):
        assert status("barracuda-cloudgen-f400c", field) == "V", field
    assert status("barracuda-cloudgen-f400c", "power_typical_w") == "UNVERIFIED"

    # ASR 9006: chassis kept, only the power-bundle notes name the current V2 PIDs
    asr = devices["cisco-asr9006-core"]
    assert asr["physical"]["ru"] == 10
    bundle = asr["field_provenance"]["power_bundle"]
    assert bundle["status"] == "V" and "eos-eol-notice-c51-731882" in bundle["source"]
    for pid in ("ASR-9006-AC-V2", "ASR-9006-DC-V2"):
        assert pid in bundle["note"] and pid in asr["datasheet_note"]
    assert "ASR-9006-AC-V2" in asr["field_provenance"]["power_max_w"]["note"]

    olt = next(pack for pack in dt.list_packs() if pack["id"] == "olt")
    assert olt["assets"]["chassis-zte-zxa10-c620"]["body"] == "/3d/brands/zte/zxa10-c620.glb"
    assert (dt._PACKS_DIR.parent.parent.parent / "frontend/public/3d/brands/zte/zxa10-c620.glb").is_file()
    assert any(item.get("scope") == "zte-zxa10-c620" for item in olt["provenance"])
    assert any(item.get("scope") == "nokia-lightspan-fx-olt" for item in olt["provenance"])
    firewalls = next(pack for pack in dt.list_packs() if pack["id"] == "firewalls")
    assert "barracuda" in firewalls["rights_note"].lower()
    assert any(item.get("scope") == "barracuda-cloudgen-f400c" for item in firewalls["provenance"])
    assert "zte" in olt["rights_note"].lower() and "nokia" in olt["rights_note"].lower()


def test_pack_values_corrected_to_primary_sources_2026_10_10():
    devices = _all_pack_devices()

    def ports(device_id):
        return [(p["pattern"], p["count"], p["type"], p["speed_mbps"]) for p in devices[device_id]["ports"]]

    pa = devices["paloalto-pa3410-ngfw"]
    assert pa["physical"]["ru"] == 1
    assert (pa["power"]["typical_w"], pa["power"]["max_w"]) == (133, 170)
    assert ports("paloalto-pa3410-ngfw") == [
        ("ethernet1/{n}", 12, "eth", 10000),
        ("ethernet1/sfpplus{n}", 10, "sfp", 10000),
        ("ethernet1/sfp28-{n}", 4, "sfp28", 25000),
    ]
    pa5 = devices["paloalto-pa5550-dc-ngfw"]
    assert pa5["physical"]["ru"] == 3
    assert (pa5["power"]["typical_w"], pa5["power"]["max_w"]) == (2100, 3100)
    assert ports("paloalto-pa5550-dc-ngfw") == [
        ("ethernet1/{n}", 16, "sfp28", 25000),
        ("ethernet1/qsfp{n}", 16, "qsfp", 100000),
        ("ethernet1/qsfpdd{n}", 4, "qsfp", 400000),
    ]
    fg = devices["fortinet-fortigate-120g-utm"]
    assert fg["physical"]["ru"] == 1
    assert (fg["power"]["typical_w"], fg["power"]["max_w"]) == (38, 40)
    assert ports("fortinet-fortigate-120g-utm") == [
        ("port{n}", 16, "eth", 1000),
        ("port-sfp{n}", 8, "sfp", 1000),
        ("x{n}", 4, "sfp", 10000),
    ]
    # Vigor 3912: 45 mm is not a literal 1U and the page never says "1U", so RU stays UNVERIFIED;
    # only the maximum power is published, so typical is null rather than guessed.
    dray = devices["draytek-vigor-3912"]
    assert dray["field_provenance"]["ru"]["status"] == "UNVERIFIED"
    assert dray["power"]["typical_w"] is None and dray["power"]["max_w"] == 35
    assert dray["field_provenance"]["power_typical_w"]["status"] == "UNVERIFIED"
    assert [(p["type"], p["count"], p["speed_mbps"]) for p in dray["ports"]] == [
        ("sfp", 2, 10000), ("eth", 2, 2500), ("eth", 4, 1000), ("eth", 4, 1000),
    ]
    assert ports("mikrotik-ccr2004-1g-12s-2xs")[-1] == ("sfp28-{n}", 2, "sfp28", 25000)
    assert ports("nvidia-sn5600-spine-400g") == [
        ("swp{n}", 64, "qsfp", 800000),
        ("swp65", 1, "sfp28", 25000),
    ]
    assert devices["nvidia-sn5600-spine-400g"]["power"]["typical_w"] == 940
    assert [p["count"] for p in devices["mikrotik-cap-ax-wifi6"]["ports"] if p["type"] == "eth"] == [1, 1]
    for device_id in ("cisco-c9166-wifi6e", "ubiquiti-u7-pro-wifi7"):
        assert next(p for p in devices[device_id]["ports"] if p["pattern"] == "eth0")["type"] == "eth"
    # source gives only a maximum below the old typical -> typical removed, not guessed
    for device_id, max_w in (("huawei-ne40e-edge", 309), ("fiberhome-sfu-onu", 2.6)):
        power = devices[device_id]["power"]
        assert power["typical_w"] is None and power["max_w"] == max_w
        assert devices[device_id]["field_provenance"]["power_typical_w"]["status"] == "UNVERIFIED"
    huawei_ont = devices["huawei-eg8145x6-ont"]
    assert huawei_ont["display_name"] == "Huawei OptiXstar EG8145X6-10 (ONT GPON, Wi-Fi 6)"
    assert (huawei_ont["power"]["typical_w"], huawei_ont["power"]["max_w"]) == (6, 18)
    assert tuple(huawei_ont["physical"][key] for key in ("ru", "width_mm", "depth_mm", "height_mm", "weight_kg")) == (
        0, 195, 125, 35, 0.372,
    )
    assert [(p["pattern"], p["count"], p["type"], p.get("speed_mbps")) for p in huawei_ont["ports"]] == [
        ("pon0", 1, "gpon", 2488),
        ("lan{n}", 4, "eth", 1000),
        ("wlan{n}", 1, "wifi", None),
        ("fxs0", 1, "voice", None),
        ("usb0", 1, "usb", None),
    ]
    askey = devices["askey-rtf6105vw"]
    assert [(p["pattern"], p["count"], p["type"], p.get("speed_mbps")) for p in askey["ports"]] == [
        ("pon0", 1, "gpon", 9953),
        ("lan{n}", 4, "eth", 1000),
        ("lan25g0", 1, "eth", 2500),
        ("wlan{n}", 1, "wifi", None),
        ("fxs0", 1, "voice", None),
    ]
    assert askey["power"]["typical_w"] is None and askey["power"]["max_w"] is None
    assert askey["field_provenance"]["port_inventory"]["status"] == "V"
    assert askey["field_provenance"]["power_max_w"]["status"] == "UNVERIFIED"
    # model ambiguity resolved by naming the documented shelf
    assert devices["ciena-6500-dwdm"]["physical"]["ru"] == 13 and "D14" in devices["ciena-6500-dwdm"]["display_name"]
    assert devices["nokia-1830-pss-roadm"]["physical"]["ru"] == 14 and "PSS-32" in devices["nokia-1830-pss-roadm"]["display_name"]
    dcp = devices["smartoptics-dcp-m-mux"]
    assert (dcp["power"]["typical_w"], dcp["power"]["max_w"]) == (45, 65)
    assert [p["count"] for p in dcp["ports"] if p["role"] == "dwdm-client"] == [8]
    # The exact 6U base chassis is ISCOM6860-10; the former 13U conflict was
    # the larger ISCOM6800 platform being conflated with this distinct SKU.
    raisecom = devices["raisecom-iscom6860"]
    assert raisecom["sku"] == "ISCOM6860-10"
    assert tuple(raisecom["physical"][key] for key in ("ru", "width_mm", "height_mm", "depth_mm")) == (
        6, 443, 266, 237,
    )
    assert (raisecom["power"]["max_w"], raisecom["physical"]["weight_max_kg"]) == (900, 22.2)
    assert raisecom["field_provenance"]["chassis_dimensions"]["status"] == "V"


def test_rb5009_pack_has_nine_network_ports_and_k79_mount():
    rb = next(d for d in dt._load_enabled_pack_devices()
              if d.id == "routers:mikrotik-rb5009ug-s-in")
    assert sum(port["count"] for port in rb.ports) == 9
    assert [port["speed_mbps"] for port in rb.ports] == [10000, 2500] + [1000] * 7
    assert "K-79" in rb.physical["form_factor"]


def test_passive_devices_have_class_and_ru_matches_height():
    devices = [d for d in dt._load_enabled_pack_devices() if d.id.startswith("passive:")]
    assert {d.device_class for d in devices} == {
        "patch-panel-copper", "patch-panel-fiber", "pdu", "cable-manager",
    }
    for d in devices:
        assert d.category == "passive" and d.device_class
        # 1U = 44.45 mm; vendors round or shave a little, so allow 3.5 mm.
        assert abs(d.physical["height_mm"] - d.physical["ru"] * 44.45) <= 3.5, d.id
        # a PDU's delivery capacity must not leak into its own power draw
        assert d.power_watts_max is None


@pytest.mark.parametrize("pack_id,expected_count", sorted(_REAL_PACKS.items()))
def test_real_pack_manifest_and_devices_match_expected_count(pack_id, expected_count):
    packs = {p["id"]: p for p in dt.list_packs()}
    assert pack_id in packs, f"{pack_id} pack manifest not discovered"
    manifest = packs[pack_id]
    assert manifest["enabled"] is True
    assert manifest["device_count"] == expected_count

    devices = [d for d in dt._load_enabled_pack_devices() if d.id.startswith(f"{pack_id}:")]
    assert len(devices) == expected_count
    for d in devices:
        assert d.builtin is True
        assert d.snmp_oids == dt._IF_MIB_OIDS  # falls back when the JSON omits it


async def test_get_device_types_includes_enabled_pack_devices(client):
    resp = await client.get("/api/device-types")
    assert resp.status_code == 200
    ids = {d["id"] for d in resp.json()}
    assert "olt:zte-zxa10-c620" in ids
    assert "routers:cisco-asr9006-core" in ids
    assert "servers:dell-r760-server" in ids
    # Built-in generic OLT fallback must still be present alongside the pack.
    assert "builtin-olt" in ids


async def test_pack_device_type_carries_vendor_ports_physical(client):
    """N4: the rack faceplate needs real port/physical data, not just
    power/SNMP — _device_json_to_type() must not drop it (backend/app/api/
    device_types.py)."""
    resp = await client.get("/api/device-types")
    by_id = {d["id"]: d for d in resp.json()}
    sw = by_id["switches:cisco-c9300-48p-access"]
    assert sw["vendor"] == "Cisco"
    assert sw["physical"] == {
        "ru": 1, "form_factor": "1U-stackable-19in-rackmount",
        "width_mm": 445, "depth_mm": 449,
        "weight_kg": 7.59,
        "depth_basis": "installed rack depth with the default 715W power supply",
        "height_mm": 44,
    }
    assert sw["ports"], "pack device must carry its ports[] through to the API"
    assert all("type" in p and "count" in p for p in sw["ports"])


async def test_bundled_switches_pack_exposes_c9300_provenance_and_rights_note(client):
    from pathlib import Path

    builder = (Path(__file__).resolve().parents[2] / "scripts/build_c9300_pack.py").read_text(encoding="utf-8")
    packs = {p["id"]: p for p in (await client.get("/api/device-packs")).json()}
    switches = packs["switches"]
    cisco = [p for p in switches["provenance"]
             if p["source"].startswith("https://www.cisco.com/") and p.get("scope") not in ("cisco-n9k-c93180yc-fx3-leaf", "cisco-n9k-c9364d-gx2a-spine")]
    assert len(cisco) == 6
    assert all(p["scope"] == "cisco-c9300-48p-access" and p["source"] in builder for p in cisco)
    assert "does not claim ownership of or relicense these names or facts" in switches["rights_note"]


async def test_every_bundled_pack_rights_note_names_every_vendor(client):
    """Every pack that displays third-party product names carries a trademark notice
    that names each non-Generic vendor (full vendor string, case-insensitive)."""
    import json
    from pathlib import Path

    packs_dir = Path(__file__).resolve().parents[2] / "network/devices/packs"
    packs = (await client.get("/api/device-packs")).json()
    assert {p["id"] for p in packs} >= {d.name for d in packs_dir.iterdir() if d.is_dir()}
    for pack in packs:
        vendors = {
            d["vendor"]
            for f in (packs_dir / pack["id"] / "devices").glob("*.json")
            for d in json.loads(f.read_text(encoding="utf-8"))["devices"]
            if d["vendor"] != "Generic"
        }
        note = (pack["rights_note"] or "").lower()
        assert note, pack["id"]
        assert [v for v in sorted(vendors) if v.lower() not in note] == [], pack["id"]


def test_trademark_pending_assets_have_scoped_logo_rights_notice():
    manifests = [json.loads(path.read_text(encoding="utf-8"))
                 for path in dt._PACKS_DIR.glob("*/manifest.json")]
    pending = [(manifest, asset) for manifest in manifests
               for asset in manifest.get("assets", {}).values()
               if asset.get("trademark_pending")]
    # Every chassis GLB that carries a drawn vendor logo (pilots + R1 + R2 + R3 rollouts).
    assert sorted(key for manifest in manifests for key, asset in manifest.get("assets", {}).items()
                  if asset.get("trademark_pending")) == sorted([
        "chassis-arista-7050cx3-32c", "chassis-arista-7050sx3-48yc8c", "chassis-aruba-2930f",
        "chassis-cisco-n93180yc-fx3", "chassis-cisco-n9364d-gx2a", "chassis-nvidia-dgx-h100", "chassis-nokia-7220-ixr-d3l", "chassis-nokia-7750-sr-1se",
        "chassis-cisco-asr9006", "chassis-cisco-c8235-e-g2", "chassis-cisco-c9166",
        "chassis-cisco-c9300-48p-nm8x", "chassis-cisco-c9500-32c", "chassis-fortinet-fg120g",
        "chassis-huawei-bbu5900", "chassis-huawei-eg8145x6-10", "chassis-huawei-ma5800-x2",
        "chassis-huawei-ma5800-x7", "chassis-huawei-ne40e-m2k", "chassis-huawei-s5735-l48t4s-a-v2",
        "chassis-juniper-mx204", "chassis-juniper-qfx5120-48y", "chassis-mikrotik-cap-ax",
        "chassis-mikrotik-ccr2004", "chassis-mikrotik-ccr2116-12g-4splus",
        "chassis-mikrotik-crs326-24s-2q", "chassis-mikrotik-hex-rb750gr3",
        "chassis-mikrotik-ltap-lte7", "chassis-mikrotik-rb5009-k79", "chassis-nokia-1830-pss32",
        "chassis-nokia-lightspan-fx16", "chassis-paloalto-pa3410", "chassis-paloalto-pa5550",
        "chassis-ruckus-icx7850-32q", "chassis-ubiquiti-u6-pro", "chassis-ubiquiti-u7-pro",
        "chassis-ubiquiti-udm-pro", "chassis-ubiquiti-usw-pro-48", "chassis-zte-f6600p",
        "chassis-zte-zxa10-c620",
        "chassis-dell-r760", "chassis-gigabyte-r264-s30-aav1", "chassis-hitachi-vsp-one-block",
        "chassis-dzs-velocity-v14", "chassis-iskratel-lumia-t14", "chassis-raisecom-iscom6860", "chassis-raisecom-iscom6800e-7",
        "chassis-ibm-flashsystem-5600", "chassis-inspur-nf5280g7", "chassis-lenovo-sr650-v4",
        "chassis-netapp-aff-a90", "chassis-pure-flasharray-x70-r5", "chassis-qct-d55q-2u",
        "chassis-supermicro-sys-112c-tn", "chassis-wiwynn-sv328r",
        "chassis-tplink-omada-er8411", "chassis-tplink-omada-sg3428x", "chassis-netgear-m4300-52g-poe-plus",
        "chassis-dlink-dgs-3630-52pc",
        "chassis-zyxel-xgs4600-52f",
        "chassis-ruckus-icx8200-48p", "chassis-ruckus-r770",
        "chassis-h3c-s6530x-48y8c",
        "chassis-alliedtelesis-x230-28gp",
        "chassis-fs-s5860-48sc",
        "chassis-moxa-mds-g4028-l3-4xgs", "chassis-moxa-edr-g9010",
        "chassis-checkpoint-quantum-spark-1800", "chassis-sophos-xgs-3300",
        "chassis-sonicwall-nsa2800", "chassis-watchguard-m395", "chassis-watchguard-m695",
        "chassis-barracuda-cloudgen-f400c", "chassis-hillstone-sg-6000-a2600-in",
        "chassis-stormshield-sn2200", "chassis-netgate-8200-max",
        "chassis-edgecore-as7726-32x", "chassis-netberg-aurora615",
        "chassis-netberg-aurora830", "chassis-nvidia-sn5600",
        "chassis-ufispace-s9600-72xc", "chassis-ciena-6500-dwdm",
        "chassis-smartoptics-dcp-m-mux", "chassis-padtec-combiner-10g-odu-xc",
        "chassis-ekinops-ekinops360-c200hc", "chassis-fujitsu-1finity-t310",
        "chassis-adtran-fsp3000-cloudconnect-sh1r", "chassis-adtran-sdx-6320",
        "chassis-ceragon-ip-50gp", "chassis-radwin-jet-duo-5ghz", "chassis-ericsson-baseband-6648",
        "chassis-tarana-g2-base-node", "chassis-mimosa-b6x-backhaul",
        "chassis-cambium-xv3-8",
        "chassis-fiberhome-sfu-onu", "chassis-skyworth-gn630v",
        "chassis-glcom-gl-x822u-mtk", "chassis-comtrend-grg-4361",
        "chassis-hitron-nova2208", "chassis-actiontec-xg-99m",
        "chassis-vantiva-fxa530z", "chassis-humax-bgw320-500",
        "chassis-benetel-ran650", "chassis-solid-alliance-nbiu",
        "chassis-airspan-airstrand-2200", "chassis-samsung-mmu-mt6402-48a",
        "chassis-mavenir-b12-4t4r-mr44ea", "chassis-comba-cws-4240-71",
        "chassis-grandstream-gwn7660", "chassis-engenius-ecw230",
        "chassis-araknis-an-520-ap-i", "chassis-hikvision-ds-3wap622e-si",
        "chassis-peplink-ap-one-ax", "chassis-tenda-i27",
        "chassis-ericsson-router6678",
        "chassis-celestica-ds5000", "chassis-celestica-es1500-48",
        "chassis-fortinet-fg700g", "chassis-fortinet-fg200g", "chassis-sonicwall-nssp15700",
        "chassis-juniper-mx301", "chassis-mikrotik-e50ug", "chassis-paloalto-pa560", "chassis-fortinet-fg900g", "chassis-hpe-dl380-gen12",
        "chassis-ale-os6560-p48x4", "chassis-juniper-ex4400-48p", "chassis-zte-zxr10-5960-4m-hc", "chassis-zte-zxr10-5960-56qu-hc", "chassis-zte-zxr10-9904-s", "chassis-zte-zxr10-9908", "chassis-bdcom-gp3600-8cgp", "chassis-cdata-fd1700s", "chassis-vsol-v5600x7", "chassis-extreme-slx-9740-40c", "chassis-cyberpower-pdu81105", "chassis-delta-dps-2900b-48-3", "chassis-eaton-5px1500rtng2", "chassis-eaton-9px3000irt2u", "chassis-eaton-9px3000rt", "chassis-vertiv-geist-vp8886",
        "chassis-vertiv-liebert-gxt5-3000irt2uxl", "chassis-apc-srtl3krm1uic", "chassis-apc-srt5krmxli",
        "chassis-apc-smt3000rmi2uc", "chassis-cyberpower-ol3000ertxl2u", "chassis-cyberpower-ol3000rtxl2u",
        "chassis-raritan-px4-5161-e7m27", "chassis-apc-apdu9941", "chassis-cyberpower-pdu44005",
        "chassis-vertiv-netsure-7100-17k5", "chassis-vertiv-pss4850-23gv", "chassis-vertiv-netsure-inverter-cassette",
        "chassis-delta-modulon-dph-80k", "chassis-huawei-ups5000-e-120k-fm",
    ])
    for manifest, asset in pending:
        assert asset["trademark_pending"] is True
        assert all(text in manifest["rights_note"] for text in (
            "includes a vendor logo", "permission is pending", "not licensed under Apache-2.0",
        ))
    assert all("permission is pending" not in manifest.get("rights_note", "")
               for manifest in manifests if not any(
                   asset.get("trademark_pending") for asset in manifest.get("assets", {}).values()
               ))


_LOGO_NOTICE = ("includes a vendor logo", "permission is pending", "not licensed under Apache-2.0")
_NO_LOGO = re.compile(r"\bno\b[^.;]{0,60}\blogo|logo-free", re.IGNORECASE)  # "no logo", "no vendor mesh, logo, ..."


def _packs():
    """(pack id, manifest) for every bundled pack."""
    return [(path.parent.name, json.loads(path.read_text(encoding="utf-8"))) for path in sorted(dt._PACKS_DIR.glob("*/manifest.json"))]


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def test_rights_note_says_there_is_a_logo_exactly_when_a_pack_ships_one():
    """Both ways: a pack with a trademark_pending logo asset must carry the whole logo notice and must not
    claim "no logo"; a pack without one must not carry the notice (it would describe assets that are not there)."""
    for pack_id, manifest in _packs():
        note = manifest["rights_note"]
        pending = any(a.get("trademark_pending") for a in manifest.get("assets", {}).values())
        if pending:
            assert all(text in note for text in _LOGO_NOTICE), pack_id
            assert not _NO_LOGO.search(note), pack_id
        else:
            assert not any(text in note for text in _LOGO_NOTICE), pack_id


def test_no_provenance_or_brand_art_note_says_no_logo_for_a_chassis_that_has_one():
    """The per-device brand_art note and the pack-level "NetGeo Blender-built <model> chassis" provenance entry
    must not deny the logo of a chassis whose asset is trademark_pending (the asset key is chassis-<device id>;
    a provenance entry is matched by finding every token of that id in its source line)."""
    wrong = []
    for pack_id, manifest in _packs():
        flagged = [k.removeprefix("chassis-") for k, a in manifest.get("assets", {}).items() if a.get("trademark_pending")]
        for entry in manifest.get("provenance", []):
            source = re.sub(r"[^a-z0-9]", "", entry.get("source", "").lower())
            if "Blender-built" in entry.get("source", "") and _NO_LOGO.search(entry.get("note", "")) \
                    and any(all(token in source for token in key.split("-")) for key in flagged):
                wrong.append(f"{pack_id}: {entry['source']}")
        for path in sorted((dt._PACKS_DIR / pack_id / "devices").glob("*.json")):
            doc = json.loads(path.read_text(encoding="utf-8"))
            for device in doc if isinstance(doc, list) else doc.get("devices", [doc]):
                if device.get("id") in flagged and any(_NO_LOGO.search(t) for t in _strings(device.get("field_provenance"))):
                    wrong.append(f"{pack_id}: device {device['id']} field_provenance")
    assert wrong == []


async def test_node_created_with_device_type_id_round_trips_via_api(client):
    """N4: POST /nodes with device_type_id (the device-library create path,
    frontend/src/lib/mapDeploy.ts deployAt()) stores and returns it, and it
    survives a plain PATCH of an unrelated field."""
    pid = (await client.post("/api/projects", json={"name": "p"})).json()["id"]
    resp = await client.post(
        "/api/nodes",
        json={
            "project_id": pid,
            "name": "sw1",
            "kind": "switch",
            "device_type_id": "switches:cisco-c9300-48p-access",
        },
    )
    assert resp.status_code == 201, resp.text
    node = resp.json()
    assert node["device_type_id"] == "switches:cisco-c9300-48p-access"

    got = await client.get(f"/api/nodes/{node['id']}")
    assert got.json()["device_type_id"] == "switches:cisco-c9300-48p-access"

    # PATCHing an unrelated field must not clear it.
    patched = await client.patch(f"/api/nodes/{node['id']}", json={"name": "sw1-renamed"})
    assert patched.json()["device_type_id"] == "switches:cisco-c9300-48p-access"

    # Explicit null clears it (device_type_id is nullable, like intent/site_id).
    cleared = await client.patch(f"/api/nodes/{node['id']}", json={"device_type_id": None})
    assert cleared.json()["device_type_id"] is None


async def test_node_created_without_device_type_id_defaults_to_none(client):
    pid = (await client.post("/api/projects", json={"name": "p"})).json()["id"]
    resp = await client.post(
        "/api/nodes", json={"project_id": pid, "name": "r1", "kind": "router"}
    )
    assert resp.json()["device_type_id"] is None


def test_builtin_device_type_has_no_vendor_ports_physical():
    """_BUILTIN entries never had this data — must stay None, not crash."""
    builtin = next(d for d in dt._BUILTIN if d.id == "builtin-switch")
    assert builtin.vendor is None
    assert builtin.ports is None
    assert builtin.physical is None


async def test_all_pack_device_ids_are_prefixed_and_collision_free(client):
    resp = await client.get("/api/device-types")
    ids = [d["id"] for d in resp.json()]
    assert len(ids) == len(set(ids)), "duplicate device-type ids in /device-types"
    assert len(ids) == len(dt._BUILTIN) + sum(_REAL_PACKS.values())

    builtin_ids = {d.id for d in dt._BUILTIN}
    for pack_id in _REAL_PACKS:
        pack_ids = [i for i in ids if i.startswith(f"{pack_id}:")]
        assert pack_ids, f"no devices found for pack {pack_id}"
        for pid in pack_ids:
            assert pid not in builtin_ids


async def test_disable_then_enable_routers_pack_via_api(client, monkeypatch, tmp_path):
    state_file = tmp_path / "packs_enabled.json"
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", state_file)

    resp = await client.post("/api/device-packs/routers/disable")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False

    resp = await client.get("/api/device-types")
    ids = {d["id"] for d in resp.json()}
    assert "routers:cisco-asr9006-core" not in ids

    resp = await client.post("/api/device-packs/routers/enable")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is True

    resp = await client.get("/api/device-types")
    ids = {d["id"] for d in resp.json()}
    assert "routers:cisco-asr9006-core" in ids


def test_save_pack_overrides_replaces_closed_tempfile_without_residue(tmp_path):
    state_file = tmp_path / "enabled.json"

    dt._save_pack_overrides({"demo": True}, state_file)

    assert json.loads(state_file.read_text(encoding="utf-8")) == {"overrides": {"demo": True}}
    assert list(tmp_path.glob(".enabled.json.*.tmp")) == []


def test_save_pack_overrides_cleans_temp_when_replace_fails(monkeypatch, tmp_path):
    state_file = tmp_path / "enabled.json"
    state_file.write_text('{"overrides": {"demo": false}}\n', encoding="utf-8")

    def fail_replace(_temporary, _target):
        raise PermissionError("replace failed")

    monkeypatch.setattr(dt.Path, "replace", fail_replace)
    with pytest.raises(PermissionError, match="replace failed"):
        dt._save_pack_overrides({"demo": True}, state_file)

    assert json.loads(state_file.read_text(encoding="utf-8")) == {"overrides": {"demo": False}}
    assert list(tmp_path.glob(".enabled.json.*.tmp")) == []


def test_readonly_bundled_pack_override_uses_user_state(monkeypatch, tmp_path):
    bundled_state = tmp_path / "readonly" / "enabled.json"
    user_packs = tmp_path / "user-packs"
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", bundled_state)
    monkeypatch.setattr(dt, "_USER_PACKS_DIR", user_packs)
    monkeypatch.setattr(dt, "_USER_PACKS_STATE_FILE", user_packs / "enabled.json")
    save = dt._save_pack_overrides

    def readonly_save(overrides, path=None):
        if path == bundled_state:
            raise PermissionError("system package is read-only")
        return save(overrides, path)

    monkeypatch.setattr(dt, "_save_pack_overrides", readonly_save)
    dt._set_pack_enabled("routers", False)
    assert dt._load_pack_overrides()["routers"] is False
    assert not bundled_state.exists()


async def test_disable_then_enable_olt_pack_via_api(client, monkeypatch, tmp_path):
    state_file = tmp_path / "packs_enabled.json"
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", state_file)

    resp = await client.post("/api/device-packs/olt/disable")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False

    resp = await client.get("/api/device-types")
    ids = {d["id"] for d in resp.json()}
    assert "olt:zte-zxa10-c620" not in ids

    resp = await client.post("/api/device-packs/olt/enable")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is True

    resp = await client.get("/api/device-types")
    ids = {d["id"] for d in resp.json()}
    assert "olt:zte-zxa10-c620" in ids


async def test_enable_unknown_pack_404s(client):
    resp = await client.post("/api/device-packs/does-not-exist/enable")
    assert resp.status_code == 404


def test_loader_skips_pack_with_invalid_manifest_without_crashing(tmp_path, monkeypatch):
    packs_dir = tmp_path / "packs"
    bad = packs_dir / "broken"
    bad.mkdir(parents=True)
    (bad / "manifest.json").write_text("{not valid json", encoding="utf-8")

    monkeypatch.setattr(dt, "_PACKS_DIR", packs_dir)
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", tmp_path / "packs_enabled.json")

    assert dt.list_packs() == []
    assert dt._load_enabled_pack_devices() == []


def test_loader_skips_device_missing_required_fields(tmp_path, monkeypatch):
    packs_dir = tmp_path / "packs"
    pack = packs_dir / "demo"
    (pack / "devices").mkdir(parents=True)
    (pack / "manifest.json").write_text(
        json.dumps({"id": "demo", "name": "Demo", "enabled_by_default": True}),
        encoding="utf-8",
    )
    (pack / "devices" / "d.json").write_text(
        json.dumps({"devices": [
            {"id": "ok-one", "display_name": "OK One", "kind": "switch"},
            {"display_name": "Missing id", "kind": "switch"},
            {"id": "missing-kind", "display_name": "Missing kind"},
        ]}),
        encoding="utf-8",
    )

    monkeypatch.setattr(dt, "_PACKS_DIR", packs_dir)
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", tmp_path / "packs_enabled.json")

    devices = dt._load_enabled_pack_devices()
    assert [d.id for d in devices] == ["demo:ok-one"]
    assert devices[0].category == "wired"


def test_enable_override_persists_across_calls(tmp_path, monkeypatch):
    packs_dir = tmp_path / "packs"
    pack = packs_dir / "demo"
    (pack / "devices").mkdir(parents=True)
    (pack / "manifest.json").write_text(
        json.dumps({"id": "demo", "name": "Demo", "enabled_by_default": False}),
        encoding="utf-8",
    )
    (pack / "devices" / "d.json").write_text(
        json.dumps({"devices": [{"id": "x", "display_name": "X", "kind": "router"}]}),
        encoding="utf-8",
    )

    state_file = tmp_path / "packs_enabled.json"
    monkeypatch.setattr(dt, "_PACKS_DIR", packs_dir)
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", state_file)

    assert dt._load_enabled_pack_devices() == []  # off by default

    dt._set_pack_enabled("demo", True)
    assert state_file.exists()
    assert [d.id for d in dt._load_enabled_pack_devices()] == ["demo:x"]

    dt._set_pack_enabled("demo", False)
    assert dt._load_enabled_pack_devices() == []


def test_pack_summary_is_generated_and_stale_user_copy_is_ignored(tmp_path):
    from fastapi.testclient import TestClient

    from app.api import device_types as dt
    from app.main import app
    from tests.conftest import make_auth_headers

    stale = dt._USER_PACKS_DIR / "oldmikrotik"
    stale.mkdir(parents=True)
    (stale / "manifest.json").write_text('{"id": "firewalls", "name": "Old", "version": "9.9.9", "device_count": 14}')
    packs = TestClient(app).get("/api/device-packs", headers=make_auth_headers()).json()
    fw = [p for p in packs if p["id"] == "firewalls"]
    assert len(fw) == 1 and fw[0]["version"] == "1.0.0"
    assert fw[0]["summary"].startswith("Apache-2.0 · Geometry by NetGeo from official datasheets")
    assert "PA-5550" not in fw[0]["summary"] and "UNVERIFIED" not in fw[0]["summary"]
