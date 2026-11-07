# Eaton 9PX 9PX3000IRT2U (power:eaton-9px3000irt2u)

GLB `frontend/public/3d/brands/eaton/9px3000irt2u.glb`, builder `_build_eaton_rack_ups(..., '9px')`, spec `fidelity_spec.eaton_9px3000irt2u`.

Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference (no vendor mm table). Connector openings use the shared
primitives in `tools/blender/fidelity.py` (RJ45 11.9 x 9.1 mm opening incl. latch notch, SFP/SFP+ cage opening 13.8 x 8.8 mm, derived); see Standards status below.
All X/Z offsets are mm from the front/rear plane centre (+X right), authored from the vendor product image; vendor figures are images, not CAD.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---| --- |
| W x D x H | 440 x 605 x 86.5 mm, 2U, 28 kg | V | https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html | n/a (dimension, V where Status says V) |

## Ports
The pack lists no network ports (the optional NMC lives in the card module), so there are no `port_` nodes. Power connectors (V counts, IEC 60320):
| Hook | Connector | Standard | Position (x, z) as seen from the rear | Status | position_source |
|---|---|---|---|---| --- |
| outlet_01 .. outlet_08 | C13 8x | generic outlet pocket (no standard claim, UNVERIFIED) | x=-128,-154,-180,-206 at z=+20 and -20 | count V, position UNVERIFIED | derived-from-official-image: https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html (official gallery); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: eaton.com connection timed out for the SKU page and datasheet URL; offset authored by eye, UNVERIFIED) |
| outlet_09, outlet_10 | C19 2x | generic outlet pocket (no standard claim, UNVERIFIED) | (-88, 20), (-88, -20) | count V, position UNVERIFIED | derived-from-official-image: https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html (official gallery); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: eaton.com connection timed out for the SKU page and datasheet URL; offset authored by eye, UNVERIFIED) |
| inlet_1 | C20 1x | generic inlet (no standard claim, UNVERIFIED) | (202, 0) | count V, position UNVERIFIED | derived-from-official-image: https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html (official gallery); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: eaton.com connection timed out for the SKU page and datasheet URL; offset authored by eye, UNVERIFIED) |

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---| --- |
| EBM bays | 4 x 9PXEBM72RT2U, hot-swappable; anchors `slot_ebm1..4` | V | derived-from-official-image: https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html (official gallery); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: eaton.com connection timed out for the SKU page and datasheet URL; offset authored by eye, UNVERIFIED) |
| Internal batteries | six 12 V / 9 Ah, hot-swappable (no anchor: internal) | V | derived-from-official-image: https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html (official gallery); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: eaton.com connection timed out for the SKU page and datasheet URL; offset authored by eye, UNVERIFIED) |
| Card bay | `slot_card1` (Mini-Slot) in pack as `card1`, no default module | slot UNVERIFIED (page text does not state it) | derived-from-official-image: https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html (official gallery); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: eaton.com connection timed out for the SKU page and datasheet URL; offset authored by eye, UNVERIFIED) |
| Fan | one baked rear fan; count not published | UNVERIFIED, no anchor | derived-from-official-image: https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html (official gallery); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: eaton.com connection timed out for the SKU page and datasheet URL; offset authored by eye, UNVERIFIED) |
| PSU | none (UPS has no replaceable PSU in the pack) | n/a | derived-from-official-image: https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html (official gallery); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: eaton.com connection timed out for the SKU page and datasheet URL; offset authored by eye, UNVERIFIED) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP / SFP+ module body | SFF-8432 Rev 5.2a: 13.55 mm wide, 8.55 mm high, 47.50 mm positive stop to rear | V (vault research r-rack1a, https://members.snia.org/document/dl/25892). Modelled cage opening 13.8 x 8.8 mm = V body + 0.25 mm clearance: `derived` (the clearance is not in that document); builder constant `SFP_OPEN` in `tools/blender/fidelity.py` |
| RJ45 jack | none claimed; generic 8P8C opening 11.9 x 9.1 mm | UNVERIFIED (IEC 60603-7 text not read) |
| SFP28 | none claimed beyond the SFP envelope above | UNVERIFIED |
| IEC C13 / C19 / C20 | none claimed; generic outlet pockets | UNVERIFIED (IEC 60320 text not read) |
| QSFP-DD, XFP | not present on these devices | n/a |

## Hooks
`outlet_01..10`, `inlet_1`, `scr_main` (kind `lcm`, 55 x 31 mm window, drawn bezel), `slot_ebm1..4`, `slot_card1`. No `btn_` (reason: unpublished): the five hard keys are visible in the vendor gallery but their functions are not
documented in the sources read, and the panel API only knows power/reset/uid/mode; emitting them would create dead or wrongly mapped controls. No `led_`.

## Open items
- Key functions (and therefore `btn_*`), status LED inventory, LCD content layout: UNVERIFIED.
- All mm offsets UNVERIFIED; fan count UNVERIFIED.

## Measurement attempt (7 Nov 2026)
`https://www.eaton.com/us/en-us/skuPage.9PX3000IRT2U.html` and an Eaton datasheet URL timed out (curl exit 28, HTTP 000) from this machine, so no official image was downloaded: scale_factor stays UNMEASURED. Per the rule "verified requires a measured scale_factor" the pack is demoted to `fidelity: preview` until the image is measured (V chassis size 440 x 605 x 86.5 mm and V connector counts are unaffected).

## Measurement attempt (8 Nov 2026, built-in browser)
Official image `https://www.eaton.com/mdmfiles/PDM22630134/Eaton-9PX-UPS_FM/500x500_72dpi` opened (500x500 px). It is a tower-orientation perspective photo of a 9PX with an EBM beside it, not an orthographic 2U rack face or rear: no usable scale_factor. It shows the LCD with five keys below it (function of each key not published). scale_factor remains UNMEASURED; the device stays `fidelity: preview` (reason: perspective-only image, rear outlets not shown).
