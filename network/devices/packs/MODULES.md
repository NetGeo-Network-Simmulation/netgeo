# Slots, modules and FRUs (device packs)

Real devices are not fixed port lists: a Catalyst 8200 takes NIMs, a C9300 takes
a network module and two PSUs, an OLT takes PON boards, a server takes PCIe/OCP
NICs, and every SFP cage takes a transceiver. This document is the pack-format
contract for that. Everything here is **additive**: a device without `slots[]`
and a pack without `modules/` stay valid and behave exactly as before.

Validator: `backend/app/services/device_pack_archive.py` (`check_device`,
`check_module`, `validate_module_documents`), also run by
`scripts/validate_packs.py` and the removable-pack installer.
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
transceiver dac aoc psu fan blank`.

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

`psu`: `power.rated_w` (required), optional `power.efficiency`, `input`
(`ac`/`dc`), `poe_budget_w`. `fan`: optional `airflow`
(`front-to-back` / `back-to-front` / `side`). Both install into slots like any
module; a device with N PSU slots takes at most N PSUs (`psu_bays_full`).
Redundancy is computed by the rack budget, not stored.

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
| `not_a_cage` / `cage_mismatch` / `speed_exceeds_cage` | 422 | transceiver vs cage |
| `port_occupied` | 409 | the cage already has a transceiver |
| `ports_in_use` | 409 | removal would delete an interface that is cabled |
| `not_installed` | 404 | removal target is empty |

Out of scope (later phases, schema leaves room): breakout of a cage into
sub-ports, modules that carry slots (MPA bays, PON-board SFP cages as slots),
stacking/StackPower accessories, mixed-PSU rules (Lenovo "same watt/part"), and
`enabled_when` conditions (CPU 2 for risers).
