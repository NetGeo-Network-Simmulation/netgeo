# MikroTik CCR2116-12G-4S+ (routers:mikrotik-ccr2116-12g-4splus)

GLB `frontend/public/3d/brands/mikrotik/ccr2116-12g-4splus.glb`, builder `build_ccr2116` (`tools/blender/fidelity_devices.py`), spec `fidelity_spec.ccr2116`.

Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference (no vendor mm table). Connector openings use the shared
primitives in `tools/blender/fidelity.py` (RJ45 11.9 x 9.1 mm opening incl. latch notch, SFP/SFP+ cage 13.4 x 8.5 mm); the standards named are the connector
families, and their exact mm tables were not re-read from the (paywalled) standard texts for this record, so cage/jack dimensions are UNVERIFIED against the standard.
All X/Z offsets are mm from the front/rear plane centre (+X right), authored from the vendor product image; vendor figures are images, not CAD.

## Chassis
| Item | Value | Status | Source |
|---|---|---|---|
| W x D x H | 443 x 199 x 44 mm (GLB 199 deep, 44 high) | V (numbers) | https://mikrotik.com/product/ccr2116_12g_4splus |
| Axis mapping | 443 width, 199 depth, 44 = 1U | UNVERIFIED (MikroTik does not label axes) | same |
| Form | 1U, rack ears supplied | V | https://manual.mikrotik.com/hardware/ccr2116-12g-4s-plus/ |

## Ports
Pack order = hook ordinal order.
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status |
|---|---|---|---|---|---|
| 1-12 | ether1 .. ether12 | RJ45 12x | RJ45 jack, IEC 60603-7 8P8C; 1000BASE-T IEEE 802.3ab | x=-111+15*(i//2), z=+8.2 (odd) / -8.2 (even) | count V, position UNVERIFIED |
| 13 | ether13 (CPU mgmt) | RJ45 | RJ45 jack, IEC 60603-7 8P8C; 1000BASE-T IEEE 802.3ab | (-6, 8.2) | count V, position UNVERIFIED |
| 14-17 | sfp-sfpplus1 .. sfp-sfpplus4 | SFP+ 4x | SFP+ cage, SFF-8431 (electrical) / SFF-8432 (mechanical) | x=-190,-174.5,-159,-143.5, z=0 | count V, position UNVERIFIED |
| 18 | console0 | RJ45 serial console | RJ45 form, RS-232 serial | (13, 8.2) | count V, position UNVERIFIED |
Not a pack port (no hook): USB 3.0 Type-A at (32, 8.2) (V count 1, USB 3.0 Type-A, position UNVERIFIED); internal M.2 PCIe x4 (V, access panel on top).
Source for counts: https://mikrotik.com/product/ccr2116_12g_4splus (13 GbE, 4 SFP+, 1 console).

## PSU, fans and slots
| Item | Value | Status |
|---|---|---|
| PSU slots | 2, rear, module UP1302C-12 55 x 106 x 34 mm; anchors `psu_bay_1/2` at x=-156, -95 | count/size V, x UNVERIFIED |
| PSU hot-swap | NO: internal service part, top cover removal (mikrotik-psu module record, V) | V |
| Fans | 4, rear, baked geometry, no module anchor (not a pack slot, not hot-swap) | count V, placement UNVERIFIED |

## Hooks
`port_001..018`; `led_pNNN_link/act` for ports 1-13, `led_pNNN_link` for SFP+ (below the cage); `led_sys_pwr1/pwr2/fault/user` (names V, colours and positions UNVERIFIED);
`btn_mode` (action `mode`, MODE label per vendor manual; position UNVERIFIED); `psu_bay_1/2`. No `scr_main` (no display).

## Open items
- Front/rear mm offsets, LED colours and the button position are UNVERIFIED (image-derived).
- Cage/jack mm per SFF/IEC not re-read from the standard texts.
