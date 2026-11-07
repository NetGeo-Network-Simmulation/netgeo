# MikroTik CCR2116-12G-4S+ (routers:mikrotik-ccr2116-12g-4splus)

GLB `frontend/public/3d/brands/mikrotik/ccr2116-12g-4splus.glb`, builder `build_ccr2116` (`tools/blender/fidelity_devices.py`), spec `fidelity_spec.ccr2116`.

Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference (no vendor mm table). Connector openings use the shared
primitives in `tools/blender/fidelity.py` (RJ45 11.9 x 9.1 mm opening incl. latch notch, SFP/SFP+ cage opening 13.8 x 8.8 mm, derived); see Standards status below.
All X/Z offsets are mm from the front/rear plane centre (+X right), authored from the vendor product image; vendor figures are images, not CAD.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---| --- |
| W x D x H | 443 x 199 x 44 mm (GLB 199 deep, 44 high) | V (numbers) | https://mikrotik.com/product/ccr2116_12g_4splus | n/a (dimension, V where Status says V) |
| Axis mapping | 443 width, 199 depth, 44 = 1U | UNVERIFIED (MikroTik does not label axes) | same | n/a (dimension, V where Status says V) |
| Form | 1U, rack ears supplied | V | https://manual.mikrotik.com/hardware/ccr2116-12g-4s-plus/ | n/a (dimension, V where Status says V) |

## Ports
Pack order = hook ordinal order.
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---| --- |
| 1-12 | ether1 .. ether12 | RJ45 12x | RJ45, generic 8P8C opening (no standard claim, UNVERIFIED) | x=-111+15*(i//2), z=+8.2 (odd) / -8.2 (even) | count V, position UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
| 13 | ether13 (CPU mgmt) | RJ45 | RJ45, generic 8P8C opening (no standard claim, UNVERIFIED) | (-6, 8.2) | count V, position UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
| 14-17 | sfp-sfpplus1 .. sfp-sfpplus4 | SFP+ 4x | SFP+ cage (module body V per SFF-8432; opening derived 13.8 x 8.8) | x=-190,-174.5,-159,-143.5, z=0 | count V, position UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
| 18 | console0 | RJ45 serial console | RJ45 form, serial (no standard claim) | (13, 8.2) | count V, position UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
Not a pack port (no hook): USB 3.0 Type-A at (32, 8.2) (V count 1, USB 3.0 Type-A, position UNVERIFIED); internal M.2 PCIe x4 (V, access panel on top).
Source for counts: https://mikrotik.com/product/ccr2116_12g_4splus (13 GbE, 4 SFP+, 1 console).

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---| --- |
| PSU slots | 2, rear, module UP1302C-12 55 x 106 x 34 mm; anchors `psu_bay_1/2` at x=-156, -95 | count/size V, x UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
| PSU hot-swap | NO: internal service part, top cover removal (mikrotik-psu module record, V) | V | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |
| Fans | 4, rear, baked geometry, no module anchor (not a pack slot, not hot-swap) | count V, placement UNVERIFIED | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: image px not measured, no download authority; offset authored by eye, UNVERIFIED) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP / SFP+ module body | SFF-8432 Rev 5.2a: 13.55 mm wide, 8.55 mm high, 47.50 mm positive stop to rear | V (vault research r-rack1a, https://members.snia.org/document/dl/25892). Modelled cage opening 13.8 x 8.8 mm = V body + 0.25 mm clearance: `derived` (the clearance is not in that document); builder constant `SFP_OPEN` in `tools/blender/fidelity.py` |
| RJ45 jack | none claimed; generic 8P8C opening 11.9 x 9.1 mm | UNVERIFIED (IEC 60603-7 text not read) |
| SFP28 | none claimed beyond the SFP envelope above | UNVERIFIED |
| IEC C13 / C19 / C20 | none claimed; generic outlet pockets | UNVERIFIED (IEC 60320 text not read) |
| QSFP-DD, XFP | not present on these devices | n/a |

## Hooks
`port_001..018`; `led_pNNN_link/act` for ports 1-13, `led_pNNN_link` for SFP+ (below the cage); `led_sys_pwr1/pwr2/fault/user` (names V, colours and positions UNVERIFIED);
`btn_mode` (action `mode`, MODE label per vendor manual; position UNVERIFIED); `psu_bay_1/2`. No `scr_main` (no display).

## Open items
- Front/rear mm offsets, LED colours and the button position are UNVERIFIED (image-derived).
- Cage/jack mm per SFF/IEC not re-read from the standard texts.
