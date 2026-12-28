# Slots, modules and FRUs (device packs)

Real devices are not fixed port lists: a Catalyst 8200 takes NIMs, a C9300 takes
a network module and two PSUs, an OLT takes PON boards, a server takes PCIe/OCP
NICs, and every SFP cage takes a transceiver. This document is the pack-format
contract for that. Everything here is **additive**: a device without `slots[]`
and a pack without `modules/` stay valid and behave exactly as before.

Validator: `backend/app/services/device_pack_archive.py` (`check_device`,
`check_module`, `validate_module_documents`), also run by
`scripts/validate_packs.py` and the removable-pack installer. The first also checks that every shipped size, weight and
wattage names its maker's page (rules R1-R5 in its docstring, hosts in `network/devices/source_hosts.json`).
Runtime rules: `backend/app/services/modules.py`. Rack budget:
`backend/app/services/rack_power.py`.

Provenance rule (same as devices): each module field that is a vendor fact is
`V` (vendor primary source) or `UNVERIFIED`; nothing is guessed. A wattage that
is not published is `null`, never an estimate.

## 1. `slots[]` on a device

```json
"slots": [
  {"id": "nim0", "slot_type": "nim", "width": "full", "position": "front",
   "accepts": ["nim"], "form_factor": "NIM", "name_prefix": "0/1"},
  {"id": "psu1", "slot_type": "psu", "accepts": ["psu"], "position": "rear",
   "group": "power", "default_module": "PWR-C1-715WAC-P"},
  {"id": "nm", "slot_type": "network-module", "accepts": ["netmodule", "blank"],
   "form_factor": "C9300-NM", "name_prefix": "1/1", "must_be_filled": true,
   "blank_part": "C9300-NM-BLANK", "default_module": "C9300-NM-8X"}
]
```

| field | meaning |
|---|---|
| `id` | stable key, `^[a-z][a-z0-9_-]{0,31}$`, unique per device |
| `slot_type` | family token (`nim`, `sm`, `line-card`, `rsp`, `network-module`, `psu`, `fan`, `pcie`, `ocp3`, `pon-board` ...). Adjacency for multi-slot cards is "next slot of the same `slot_type` and `group`, in declaration order" |
| `width` | `half` / `full` / `double` (1 / 2 / 4 units; default `full`). A module must not be wider than its slot |
| `position` | `front` / `rear` / `top` / `side` / `internal` (display hint) |
| `accepts[]` | module categories the slot takes (section 2) |
| `form_factor` | mechanical token (`NIM`, `C9300-NM`, `pcie`, `ocp3`). When both slot and module set it, they must be equal |
| `lanes` | electrical PCIe lanes; a module with more `lanes` is rejected |
| `name_prefix` | text substituted for `{slot}` in module port patterns (`0/1`, `1/1`, `0/2/0`) |
| `group` | free grouping label (`power`, riser id); also scopes multi-slot adjacency |
| `default_module` | part shipped in the slot (default assembly); see "defaults" below |
| `must_be_filled`, `blank_part` | the slot needs a filler; the node state reports a warning while empty |

Legacy: a `slots` that is a JSON object (the old `huawei-ma5800-x2` slot map) is
ignored; only a list is the new model.

**Defaults.** A node's `installed_modules` is `null` until the modules API first
touches it. While `null`, the device's `default_module` slots count as installed
(power budget, state view). The first install/remove materialises them and
stamps `module_ref` on the interfaces that default module owns (matched by name),
so swapping the default module removes exactly its ports.

## 2. Module packs: `modules/*.json`

A pack may carry `modules/*.json` (schema `netgeo.modules.v1`) next to, or
instead of, `devices/*.json`. The manifest may declare `module_count` (checked
against the files). A modules-only pack has `device_count: 0`. Module part
numbers are unique across the enabled packs; the first pack wins.

```json
{"$schema": "netgeo.modules.v1", "modules": [ {
  "part": "C-NIM-WAN-2X", "display_name": "...", "vendor": "Cisco",
  "category": "nim", "form_factor": "NIM", "width": "full", "consumes": 1,
  "ports": [{"pattern": "TenGigabitEthernet{slot}/{n}", "base": 0, "count": 2,
             "type": "sfp+", "speed_mbps": 10000}],
  "power": {"typical_w": null, "max_w": null},
  "compatible_hosts": ["device:cisco-c8235-e-g2-access"],
  "incompatible_hosts": [],
  "field_provenance": {"ports": {"status": "V", "source": "https://..."}}
}]}
```

Categories: `nim hwic pim sm netmodule linecard rsp mpa pon-board nic-pcie nic-ocp
transceiver dac aoc psu fan blank cable-accessory rack-accessory battery-module
power-module nmc` (the last three are power equipment, see "Power sources").

`cable-accessory` and `rack-accessory` are catalogue/visual entries, not parts
that can be installed into a device `slot`. They let a real orderable cable or
rack kit carry compatibility, provenance and a dedicated visual asset without
pretending that it contributes interfaces. Cable route/electrical topology and
stack-member behaviour remain separate runtime concerns.

* `consumes` (default 1): number of adjacent slots the card occupies
  (SM-X-72FXS = 2 SM slots; HWIC-D = 2 EHWIC slots).
* `ports[]`: like device ports plus `base` (first `{n}`, default 0), `cage`
  (explicit cage family) and `license` (see below). `{slot}` becomes the slot's
  `name_prefix` (its `id` when none). These ports become real node interfaces.
* `compatible_hosts` / `incompatible_hosts`: `device:<id>` or
  `device:<pack>:<id>`, `slot_type:<t>`, `vendor:<name>`, `*`. Empty compatible
  list = any host. Incompatible wins. This is how "C-NIM-1X is 8300-series only"
  and "Cisco optics are Cisco-coded" are stated.
* License-gated ports: a port entry with `"license": "<name>"` is created
  admin-disabled with `license_gate` set until that name is in the install's
  `licenses[]`.
* `power`: `{typical_w, max_w}`, both nullable; PSUs use `rated_w`
  (+ optional `efficiency` 0..1 when the vendor publishes it). Provenance key is
  `power`.

### Copper ports: `auto_mdix`

A device `ports[]` group may carry `auto_mdix: true|false` (UX-BE, C7-D). Absent means unknown, and
**no pack sets it today**: it needs a vendor statement (V), never an assumption. The link evaluation in
`app/services/physical.py` compares the cable's `wiring` (straight/crossover) with the node kinds (switch
ports are MDI-X, others MDI): a mismatch is harmless if either port has `auto_mdix: true`, takes the link
down when both are `false`, and otherwise leaves it up with a "cek MDIX" lint in `GET /projects/{id}/plant`.

### Cages and transceivers, DAC, AOC (cage modules)

`_PORT_TYPES` stays as it is (`sfp` covers SFP/SFP+, `qsfp` covers QSFP+/28/56/DD);
the exact cage is a **separate `cage` field** on a port (device or module):
`sfp sfp+ sfp28 sfp56 qsfp+ qsfp28 qsfp56 qsfp112 qsfp-dd osfp xfp`. When `cage`
is absent it is derived from the legacy type: `sfp+`/`sfp28`/`xfp` map to
themselves, `sfp` is `sfp+` at >= 10G else `sfp`, `qsfp` is `qsfp+` at <= 40G,
`qsfp28` at <= 100G, else `qsfp-dd`. New data should always write `cage`.

Category `transceiver` / `dac` / `aoc`: `form_factor` is the cage family the part
plugs into, plus `speed_mbps` (max). They provide no ports. Descriptive fields
pass through (T1 taxonomy): `pmd` (IEEE name when one exists, e.g. `10GBASE-SR`,
`100GBASE-DR`; `100G-DR4` is not an IEEE name - the 4 x 25G part is the PSM4
MSA), `pmd_family` (`ieee` / `msa` / `vendor`), `part_numbers[]`, `connector`,
`wavelength_nm`, `reach_m` per fibre class (`om3`, `os2`, ...), `speeds_mbps`,
`dom`, `fec_required`, `host_policy` (`any` / `vendor_coded` / `whitelist`,
informational; enforcement is `compatible_hosts`). Pull-tab / bail / jacket
colours are vendor convention, not standard: they are visual hints only and are
never used by validation.

A cage family accepts (step-down): `sfp`: sfp; `sfp+`: sfp+, sfp; `sfp28`: sfp28,
sfp+, sfp; `sfp56`: sfp56, sfp28, sfp+, sfp; `qsfp+`: qsfp+; `qsfp28`: qsfp28,
qsfp+; `qsfp56`: qsfp56, qsfp28, qsfp+; `qsfp112`: qsfp112, qsfp56, qsfp28, qsfp+;
`qsfp-dd`: qsfp-dd, qsfp56, qsfp28, qsfp+; `osfp`: osfp; `xfp`: xfp. A part faster
than the cage's declared `speed_mbps` is refused. Installing sets the interface
speed to the transceiver speed and removal restores it.

### PSU and fan FRUs

`psu`: `power.rated_w` (required key), optional `power.efficiency` (0..1, only when the vendor prints a
percentage), `input`, `poe_budget_w`. `fan`: optional `airflow`. Both install into slots like any module;
a device with N PSU slots takes at most N PSUs (`psu_bays_full`). Redundancy (N+1 / 2N) is computed by the
rack budget from the installed ratings, not stored.

PSU descriptive fields (all optional except `input` on new data; each has a `field_provenance` entry of the
same name, `power` covers `rated_w` and `efficiency` keeps its own entry):

| field | values / meaning |
|---|---|
| `input` | `ac`, `dc`, `hvdc` or `ac-hvdc` (a single supply taking either mains AC or HVDC). The voltage ranges go in the provenance note |
| `airflow` | `front-to-back` / `back-to-front` / `side`, read as port side to PSU side: cold air entering at the port side is `front-to-back` (Arista F/RED, Juniper AO/AFO, NVIDIA C2P); the reverse is `back-to-front` (Arista R/BLUE, Juniper AI/AFI). The vendor label stays in the provenance note |
| `efficiency_rating` | the published scheme as text (`Platinum`, `Titanium`, `80 PLUS Platinum`); never invented, and `power.efficiency` is only set when a percentage is printed |
| `hot_swap` | `true` / `false`, only when the vendor says so (MikroTik's internal open-frame supplies are `false`) |
| `dimensions_mm` | `{w,h,d}` only when the vendor labels the axes; unlabelled figures go in `dimensions_raw` |
| `part_numbers[]` | secondary vendor codes (Edgecore/Huawei SKUs next to the part used as `part`) |

`rated_w` may be an explicit `null` only together with `field_provenance.power.status: UNVERIFIED` (the
vendor lists the supply but publishes no wattage). The rack budget reports such a supply under `unknown`
(`rated_w`, `unverified`) and does not count it. A wattage is never estimated. A PSU whose vendor does not
print a part number gets a NetGeo placeholder id plus `field_provenance.part_number: UNVERIFIED` explaining it.

**PSU bays on a device.** A device with hot-swappable (or tool-replaceable) supplies lists them as
`slot_type: psu` slots (`accepts: ["psu"]`, plus `"blank"` and `blank_part` when the vendor sells a cover).
Each bay is satisfied in one of three ways, and the test suite enforces it:

1. `default_module`: the supply shipped in the vendor's standard configuration;
2. `blank_part`: no default, the bay ships covered by that blank;
3. neither: the device must carry `field_provenance.psu_default` with status `UNVERIFIED` and a note saying why
   the default is unknown (ships without PSUs, SKU choice, blank part not published).

A blank is never counted as a PSU. When a chassis has several blank-accepting slot types (C9300: uplink module
and PSU), the PSU blank and the PSU slots share a `form_factor` token (`C9300-PSU`) so the uplink slot does not
offer the PSU blank. Device `field_provenance` keys: `psu_slots` (bay count, position, hot-swap), `psu_default`
(shipped population), `fan_slots` (fan module count). `position` is omitted when the vendor does not say where
the bays are.

**Devices without PSU bays** carry a `power_supply` note instead (also exposed by the device API as
`power_supply`): `kind` (`fixed-internal`, `external-adapter`, `poe`, `dc-input`, `integrated-dc`,
`power-over-coax`, `shelf-feed`, `internal-unspecified`, `internal-optional-redundant`,
`hot-swap-bays-unmodelled`), optional `count`, `input`, `rated_w` (only a wattage the vendor prints),
`redundant` and a free `note`, with a `field_provenance.power_supply` entry. `internal-unspecified` and
`hot-swap-bays-unmodelled` mean the supply is redundant or modular but the vendor data is too thin to model
bays (no count, no part number or no rating); they are the follow-up list. A device has either PSU bays or a
`power_supply` note, never both. Virtual machines and passive panels have neither.

**Servers and storage.** CRPS server supplies (Dell, Inspur, QCT, Wiwynn, Supermicro, Gigabyte, Lenovo) and the IBM and
NetApp array supplies live in `modules/server-storage-psu.json`. Vendors that sell several wattages (Dell, Inspur, QCT,
Lenovo) have no `default_module`, so the bays are empty until the user picks a supply (`psu_default` UNVERIFIED states
why). Where the vendor prints no wattage (Wiwynn CRPS, NetApp AFF A90) the module carries `rated_w: null` and the rack
budget lists it under `unknown`. Server fan FRUs are not modelled: none of these vendors publishes fan airflow direction
or fan part numbers on the pages read. Module provenance takes `V` or `UNVERIFIED` only; a rating read only from a reseller is held `UNVERIFIED` (Gigabyte
R264-S30, whose vendor page answers HTTP 403). Device-level bay provenance (`psu_slots`, `psu_default`) may use `secondary only`.

### Modular OLT chassis (boards)

The modular OLTs (Huawei MA5800-X7/X2, ZTE ZXA10 C620, Nokia Lightspan FX-16, VSOL V5600X7, Raisecom ISCOM6860, Calix
E7-2) model their boards as `slots[]` plus `modules/*-boards.json`. `ports[]` of such a device is **the ports of its default
boards** (ASR 9006 convention), written with each slot's `name_prefix` already substituted; `tests/test_olt_boards.py`
checks that the two stay identical. Mapping used, because the category list has no OLT-specific entries:

| board | category | slot_type (device) |
|---|---|---|
| control / switching / network-termination card | `rsp` | `control`, `csmu`, `nt` |
| PON service / line-termination card | `pon-board` | `service`, `lt`, `line-card` |
| uplink, P2P, universal-interface card | `linecard` | `service`, `uplink`, `universal-interface`, `expansion` |
| power board, fan | `psu`, `fan` | `psu`, `fan` |

Per-slot restrictions that the vendor states ("this board only in slots 1-4", "uplink card in slot 10 only", "universal
interface board in slot 0") are keyed with `form_factor` tokens on both slot and board (`V5600X-SVC-A` / `-B`,
`ISCOM6800-UPL`, `MA5800-GPIO`); a board with no `form_factor` fits every slot that takes its category. A refused install is
then `form_factor_mismatch`, a board in the wrong kind of slot is `wrong_category`, and a board of another shelf is
`host_incompatible`. Slot ids are the Codex anchor names (`slot_<id>`, `psu_bay_<n>`, `fan_bay_<n>`); slots are declared in the
vendor's slot-number order, because the physical left-to-right / top-to-bottom arrangement is mostly unpublished.

PON optics (SFP/SFP+ in the PON ports) are not modelled as cages: PON board ports have type `gpon` and no `cage`.
A board whose vendor publishes no code (ZTE C620 subscriber cards and fan board, Huawei MPLH) carries a NetGeo placeholder
id (`ZTE-C620-...`, `HUAWEI-MA5800-...`) with `field_provenance.part_number: UNVERIFIED` and a note containing "placeholder".
A "default assembly" is only ever a representative population (`default_assembly` in the device provenance, UNVERIFIED unless
the vendor sells it as a kit, as Raisecom's basic kit); no OLT vendor here publishes a standard configuration.

### Power sources (UPS, PDU, ATS, rectifier plant, inverter)

Additive, like everything above. A device with a `power_source` block is power equipment: the device API gives it
`category: "power"` and exposes `power_source` and `battery` verbatim. Facts come from the vendor datasheet, with the same
`field_provenance` tiers as the rest of the pack (`field_provenance.power_source` is required on such a device; devices
may use `secondary only`, modules only `V` / `UNVERIFIED`). Nothing is estimated: an unpublished figure is absent or `null`.

`power_source` (device, or on a `power-module`):

| field | meaning |
|---|---|
| `kind` | device: `ups` `pdu` `ats` `rectifier-plant` `inverter`; power-module: `ups` `rectifier` `inverter` |
| `topology_iec62040_3` | `VFD` / `VI` / `VFI` (UPS) |
| `rated_va`, `rated_w`, `pf_out`, `phases_in`, `phases_out` | output rating, power factor, 1 or 3 phases |
| `efficiency_points[]` | `{load_pct, eta, mode?, basis?}`; a vendor "up to X %" peak has `load_pct: null` and `basis: "peak"` (used flat, heat reported incomplete) |
| `heat_mode` | which `mode` of `efficiency_points` the heat model uses (default: points without `mode`) |
| `idle_loss_w`, `heat_btu_h` | no-load loss and the datasheet heat figure (reference only; the load basis is usually not printed) |
| `inlets[]`, `outlets[]` | `{type, count, rating_a, bank?, switchable?, metered?, ...}`; `bank` must exist in `banks[]` |
| `banks[]` | `{id, breaker_a}` branch breakers |

`battery` (UPS device, or a `battery-module` = cartridge/EBM): `chemistry` (`vrla-agm` `vrla-gel` `lfp` `nmc` `nizn` `other`),
`nominal_v`, `ah`, `strings` (parallel strings), `cartridge_pn`, `hot_swap`, `design_life_y`, `recharge_h_to_90`, `charge_w`,
`low_batt_warn_min`, `runtime_table` (`{"<ebm count>": [[load_pct, minutes], ...]}` exactly as the vendor prints it, load as
% of `power_source.rated_w`) and `ebm` (`{pn[], max, auto_detect_max}`). `nominal_v` may be `null` only with
`field_provenance.battery: UNVERIFIED`.

External battery modules are real slots: a UPS lists `max` slots of `slot_type: "ebm"` (`accepts: ["battery-module"]`;
the validator checks `battery.ebm.max` equals the slot count). The exact EBM part number is the module's `compatible_hosts`
(wrong part: `host_incompatible`), the maximum is the slot count (`no_free_slot`), and a module whose `battery.nominal_v` differs
from the UPS string voltage is refused with `battery_voltage_mismatch`. Network-management cards are `nmc` modules in
`slot_type: "card-slot"` slots; rectifier and power modules are `power-module` in `rectifier-slot` / `power-slot` slots.

Runtime and heat (`app/services/power_source.py`, surfaced by `GET /api/racks/{id}/power`): runtime interpolates the vendor
table (log-log) and never extrapolates; with no table it returns `unverified`. Heat is `(1 - eta(load)) * P_out + idle_loss`.
PDUs and ATS contribute no heat (their loss is not published and negligible next to the load).

## 3. Install rules (error codes)

Checked in this order for a slot install; the first failure is returned as the
standard error envelope `{"success": false, "error": {"code", "message"}}`.

| code | status | rule |
|---|---|---|
| `unknown_slot` / `unknown_module` / `unknown_port` | 404 | id does not resolve |
| `host_incompatible` | 422 | host fails `compatible_hosts` / matches `incompatible_hosts` |
| `wrong_category` | 422 | module category not in slot `accepts` |
| `form_factor_mismatch` | 422 | both set and different |
| `width_mismatch` | 422 | module wider than slot |
| `lanes_exceeded` | 422 | module `lanes` > slot `lanes` |
| `consumes_unavailable` | 422 | fewer adjacent same-type slots than `consumes` |
| `slot_occupied` | 409 | target (or an adjacent consumed) slot already filled |
| `psu_bays_full` / `no_free_slot` | 409 | auto-placement (no `slot_id`) found none free |
| `interface_name_conflict` | 409 | a generated port name already exists on the node |
| `battery_voltage_mismatch` | 422 | battery-module `nominal_v` differs from the UPS string voltage |
| `not_a_cage` / `cage_mismatch` / `speed_exceeds_cage` | 422 | transceiver vs cage |
| `port_occupied` | 409 | the cage already has a transceiver |
| `ports_in_use` | 409 | removal would delete an interface that is cabled |
| `not_installed` | 404 | removal target is empty |

Out of scope (later phases, schema leaves room): breakout of a cage into
sub-ports, modules that carry slots (MPA bays, PON-board SFP cages as slots),
stacking/StackPower accessories, mixed-PSU rules (Lenovo "same watt/part"; the pack data does not stop mixing AC/DC or airflow directions in one chassis), and
`enabled_when` conditions (CPU 2 for risers).
