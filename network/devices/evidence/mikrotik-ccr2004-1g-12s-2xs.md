# MikroTik CCR2004-1G-12S+2XS (routers:mikrotik-ccr2004-1g-12s-2xs)

GLB `frontend/public/3d/brands/mikrotik/ccr2004-1g-12s-2xs.glb`, builder `_rollout('ccr2004')`, spec `fidelity_spec.ccr2004`.

Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference (no vendor mm table). Connector openings use the shared
primitives in `tools/blender/fidelity.py` (RJ45 11.9 x 9.1 mm opening incl. latch notch, SFP/SFP+ cage opening 13.8 x 8.8 mm, derived); see Standards status below.
All X/Z offsets are mm from the front/rear plane centre (+X right), authored from the vendor product image; vendor figures are images, not CAD.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---| --- |
| W x D x H | 443 x 224 x 44 mm | V (numbers) | https://cdn.mikrotik.com/web-assets/product_files/CCR2004-1G-12S2XS_250452.pdf | n/a (dimension, V where Status says V) |
| Axis mapping | 443 width, 224 depth, 44 = 1U | UNVERIFIED (axes unlabelled) | same | n/a (dimension, V where Status says V) |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position | Status | position_source |
|---|---|---|---|---|---| --- |
| 1 | ether1 | RJ45 | RJ45, generic 8P8C opening (no standard claim, UNVERIFIED) | (-28, 8.2) | count V, position UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2004-1G-12S2XS_250452.pdf (official brochure image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
| 2-13 | sfp-sfpplus1 .. sfp-sfpplus12 | SFP+ 12x | SFP+ cage (module body V per SFF-8432; opening derived 13.8 x 8.8) | x=-190+16*(i//2), z=+/-8.2 | count V, position UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2004-1G-12S2XS_250452.pdf (official brochure image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
| 14-15 | sfp28-1, sfp28-2 | SFP28 2x | SFP28 cage, generic SFP envelope (no standard claim, UNVERIFIED) | (-77, 8.2), (-77, -8.2) | count V (SFP28, not QSFP28), position UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2004-1G-12S2XS_250452.pdf (official brochure image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
Not a pack port: second RJ45 = serial console at (-28, -8.2); USB at (28, -8.2) (no hook). Source https://mikrotik.com/product/ccr2004_1g_12s_2xs.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---| --- |
| PSU | 2 AC inputs, dual redundant; no anchor, no hook: module size, hot-swap and position are unpublished | count V, x UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2004-1G-12S2XS_250452.pdf (official brochure image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
| PSU hot-swap / module size | not published (internal vs removable not stated) | UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2004-1G-12S2XS_250452.pdf (official brochure image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
| Fans | count and placement not published | UNVERIFIED, no anchor, no hook | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2004-1G-12S2XS_250452.pdf (official brochure image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP / SFP+ module body | SFF-8432 Rev 5.2a: 13.55 mm wide, 8.55 mm high, 47.50 mm positive stop to rear | V (vault research r-rack1a, https://members.snia.org/document/dl/25892). Modelled cage opening 13.8 x 8.8 mm = V body + 0.25 mm clearance: `derived` (the clearance is not in that document); builder constant `SFP_OPEN` in `tools/blender/fidelity.py` |
| RJ45 jack | none claimed; generic 8P8C opening 11.9 x 9.1 mm | UNVERIFIED (IEC 60603-7 text not read) |
| SFP28 | none claimed beyond the SFP envelope above | UNVERIFIED |
| IEC C13 / C19 / C20 | none claimed; generic outlet pockets | UNVERIFIED (IEC 60320 text not read) |
| QSFP-DD, XFP | not present on these devices | n/a |

## Hooks
`port_001..015`; `led_pNNN_link/act` for ether1, `led_pNNN_link` for SFP+/SFP28; no `led_sys_*` (reason: neither pack nor sources list an LED inventory; the two LEDs are baked, unlabelled geometry); no `psu_bay`/`fan_bay` (reason: PSU module size, hot-swap and fan count unpublished). No `btn_` (no button in pack or source), no `scr_main`.

## Open items
- Rear connector type, PSU size/hot-swap and fan count are not published: left UNVERIFIED.
- LED inventory and all offsets UNVERIFIED.
