# Eaton 9PX 9PX3000IRT2U (power:eaton-9px3000irt2u)

GLB `frontend/public/3d/brands/eaton/9px3000irt2u.glb`, builder `_build_eaton_rack_ups(..., '9px')`, spec `fidelity_spec.eaton_9px3000irt2u`.

Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference (no vendor mm table). Connector openings use the shared
primitives in `tools/blender/fidelity.py` (RJ45 11.9 x 9.1 mm opening incl. latch notch, SFP/SFP+ cage 13.4 x 8.5 mm); the standards named are the connector
families, and their exact mm tables were not re-read from the (paywalled) standard texts for this record, so cage/jack dimensions are UNVERIFIED against the standard.
All X/Z offsets are mm from the front/rear plane centre (+X right), authored from the vendor product image; vendor figures are images, not CAD.

## Chassis
| Item | Value | Status | Source |
|---|---|---|---|
| W x D x H | 440 x 605 x 86.5 mm, 2U, 28 kg | V | https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html |

## Ports
The pack lists no network ports (the optional NMC lives in the card module), so there are no `port_` nodes. Power connectors (V counts, IEC 60320):
| Hook | Connector | Standard | Position (x, z) as seen from the rear | Status |
|---|---|---|---|---|
| outlet_01 .. outlet_08 | C13 8x | IEC 60320-1 C13 | x=-128,-154,-180,-206 at z=+20 and -20 | count V, position UNVERIFIED |
| outlet_09, outlet_10 | C19 2x | IEC 60320-1 C19 | (-88, 20), (-88, -20) | count V, position UNVERIFIED |
| inlet_1 | C20 1x | IEC 60320-1 C20 | (202, 0) | count V, position UNVERIFIED |

## PSU, fans and slots
| Item | Value | Status |
|---|---|---|
| EBM bays | 4 x 9PXEBM72RT2U, hot-swappable; anchors `slot_ebm1..4` | V |
| Internal batteries | six 12 V / 9 Ah, hot-swappable (no anchor: internal) | V |
| Card bay | `slot_card1` (Mini-Slot) in pack as `card1`, no default module | slot UNVERIFIED (page text does not state it) |
| Fan | one baked rear fan; count not published | UNVERIFIED, no anchor |
| PSU | none (UPS has no replaceable PSU in the pack) | n/a |

## Hooks
`outlet_01..10`, `inlet_1`, `scr_main` (kind `lcm`, 55 x 31 mm window, drawn bezel), `slot_ebm1..4`, `slot_card1`. No `btn_`: the five hard keys are visible in the vendor gallery but their functions are not
documented in the sources read, and the panel API only knows power/reset/uid/mode; emitting them would create dead or wrongly mapped controls. No `led_`.

## Open items
- Key functions (and therefore `btn_*`), status LED inventory, LCD content layout: UNVERIFIED.
- All mm offsets UNVERIFIED; fan count UNVERIFIED.
