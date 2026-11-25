# MikroTik hEX RB750Gr3 (routers:mikrotik-hex-rb750gr3)

GLB `frontend/public/3d/brands/mikrotik/hex-rb750gr3.glb`, builder `_rollout('hex')`, spec `fidelity_spec.hex_rb750`.

Status key: V = read from a vendor-primary source; UNVERIFIED = authored or inferred. X/Z offsets are millimetres
from the chassis centre (+X right, +Z up).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 113 x 89 x 28 mm | V | https://cdn.mikrotik.com/web-assets/product_files/hEX_250130.pdf (product table) | n/a (dimension) |
| Form | desktop or wall mount, passive cooling | V | same | n/a (dimension) |

The shell is recessed 0.12 mm at the connector plane so the separate hookable LED quads finish flush with the
published 89 mm overall depth; the assembled GLB bounding box is exactly 113 x 28 x 89 mm.

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1 | ether1 | one of five RJ45 GE ports, PoE-in | (-13.1, -0.5) | count/type V; left-to-right order V-by-image | derived-from-official-image: https://cdn.mikrotik.com/web-assets/rb_images/1405_hi_res.png; scale_factor=0.0431 mm/px |
| 2 | ether2 | RJ45 GE | (0.9, -0.5) | count/type V; order V-by-image | same image; scale_factor=0.0431 mm/px |
| 3 | ether3 | RJ45 GE | (14.9, -0.5) | count/type V; order V-by-image | same image; scale_factor=0.0431 mm/px |
| 4 | ether4 | RJ45 GE | (29.0, -0.5) | count/type V; order V-by-image | same image; scale_factor=0.0431 mm/px |
| 5 | ether5 | RJ45 GE | (43.0, -0.5) | count/type V; order V-by-image | same image; scale_factor=0.0431 mm/px |

The single RJ45 row is right of the DC jack, reset, status LED and USB. USB-A Type-A 2.0 and microSD are present but
are not pack interfaces and have no `port_*` hook. Their exact panel offsets are inferred from the same photograph
(UNVERIFIED to the stated tolerance).

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | one external DC jack, 24 V adapter | V inventory; panel position V-by-image | same official front image |
| PSU/fan slots | none: external adapter and passive case | V | n/a |

## Hooks
`port_001..005` follow pack order `ether1..ether5`; each has `led_pNNN_link` and `led_pNNN_act`.
There are no pack PSU/fan slots, buttons, screen or hot-swap modules. `led_sys_pwr` is a generated chassis-LED hook
matching the labelled PWR indicator. Connector colours and LED states remain UNVERIFIED.

## Open items
- The front panel is slightly perspective-distorted; the centre and pitch are measured from the port openings after
  using the published 113 mm chassis width. Vertical uncertainty is about +/-0.5 mm.
- The generated MikroTik mark is outside the Apache-2.0 grant and is pruned from tracked GLBs.

## Measurement (official images, 25 Nov 2026)
The official product gallery photo `1405_hi_res.png` is 3840 x 2444 and shows all five Ethernet jacks in one row.
The 2622 px front-panel span between the visible side edges maps to 113 mm, giving `scale_factor=0.0431 mm/px`.
Dark-opening centres occur at x=1113, 1439, 1765, 2091 and 2416 px in the measured crop. The old centred five-jack
row with 13.5 mm pitch was replaced by the measured left-to-right spacing (14.0 mm, edge columns 56.1 mm apart).
The Y-to-depth axis and mounting-hole dimensions are not exposed by the photograph and remain UNVERIFIED.
