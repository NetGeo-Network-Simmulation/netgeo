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
| 1-12 | ether1 .. ether12 | RJ45 12x | RJ45, generic 8P8C opening (no standard claim, UNVERIFIED) | x=-168.6+16.8*c+4.0*(c//4), z=-7.5 (one row of 12, three groups of four) | count V, order and position V-by-image (offset measured, scale_factor recorded) | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=0.2338 mm/px (443 mm / 1895 px front; 0.1396 mm/px rear, 443 mm / 3174 px) |
| 13 | ether13 (CPU mgmt) | RJ45 | RJ45, generic 8P8C opening (no standard claim, UNVERIFIED) | (45.4, -9.1) (ETH/BOOT, below CONSOLE) | count V, order and position V-by-image (offset measured, scale_factor recorded) | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=0.2338 mm/px (443 mm / 1895 px front; 0.1396 mm/px rear, 443 mm / 3174 px) |
| 14-17 | sfp-sfpplus1 .. sfp-sfpplus4 | SFP+ 4x | SFP+ cage (module body V per SFF-8432; opening derived 13.8 x 8.8) | x=-205.3 (SFP+1 z=-10.3, SFP+2 z=+5.4), x=-189.1 (SFP+3 z=-10.3, SFP+4 z=+5.4): 1/3 below, 2/4 above (faceplate labels) | count V, order and position V-by-image (offset measured, scale_factor recorded) | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=0.2338 mm/px (443 mm / 1895 px front; 0.1396 mm/px rear, 443 mm / 3174 px) |
| 18 | console0 | RJ45 serial console | RJ45 form, serial (no standard claim) | (45.4, +5.4) (CONSOLE, above ETH/BOOT) | count V, order and position V-by-image (offset measured, scale_factor recorded) | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=0.2338 mm/px (443 mm / 1895 px front; 0.1396 mm/px rear, 443 mm / 3174 px) |
Not a pack port (no hook): USB 3.0 Type-A at (60.1, -7.5) (V count 1, USB 3.0 Type-A, position UNVERIFIED); internal M.2 PCIe x4 (V, access panel on top).
Source for counts: https://mikrotik.com/product/ccr2116_12g_4splus (13 GbE, 4 SFP+, 1 console).

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---| --- |
| PSU slots | 2, rear, module UP1302C-12 55 x 106 x 34 mm; anchors `psu_bay_1/2` at x=-192.7, -114.4 (rear photo) | count/size V, x measured on the official rear photo | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=0.2338 mm/px (443 mm / 1895 px front; 0.1396 mm/px rear, 443 mm / 3174 px) |
| PSU hot-swap | NO: internal service part, top cover removal (mikrotik-psu module record, V) | V | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=0.2338 mm/px (443 mm / 1895 px front; 0.1396 mm/px rear, 443 mm / 3174 px) |
| Fans | 4, rear, baked geometry, no module anchor (not a pack slot, not hot-swap) | count V, x measured (0, 39.2, 79.2, 119.3) on the rear photo, baked geometry | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf (official front image); scale_factor=0.2338 mm/px (443 mm / 1895 px front; 0.1396 mm/px rear, 443 mm / 3174 px) |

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
- LED colours are image-derived; RESET pinhole drawn at (79.0, -9.0) with no hook. All offsets are measured from the official images (see Measurement).
- Cage/jack mm per SFF/IEC not re-read from the standard texts.

## Measurement (official images, 7 Nov 2026)
Downloaded to the vault (not in the repo): `research/3d-sources/mikrotik-ccr2116/` (`ds.pdf`, `ds-003.png` front photo + `ds-004.png` mask, `hi_res.png` rear photo, `p.html`).
- Front: datasheet image (object 18, 2078x455) `https://cdn.mikrotik.com/web-assets/product_files/CCR2116-12G-4S_260316.pdf`; chassis 1895 px wide (mask bbox 86..1980) = 443 mm => **scale_factor 0.2338 mm/px**.
- Rear: `https://cdn.mikrotik.com/web-assets/rb_images/2116_hi_res.png`; 3174 px (alpha bbox 164..3337) = 443 mm => **scale_factor 0.1396 mm/px**.
- Old front offsets disagreed by far more than 2 mm (two-row RJ45 at 15 mm pitch vs the real single row at 16.8 mm; SFP+ block; fans 60 vs 39.8 mm pitch): spec and GLB rebuilt.
- Port order confirmed from the printed faceplate: ether1..12 left to right (single row), SFP+ 1 and 3 on the lower row, 2 and 4 on the upper, ETH/BOOT under CONSOLE.
- Measurement tolerance about +/-0.5 mm (eye placement on a 1895 px image; z axis taken from the front-face height, front-face top/bottom edge ambiguity in the photo perspective about +/-1 mm).
