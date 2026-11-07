# MikroTik CRS326-24S+2Q+RM (switches:mikrotik-crs326-l3)

GLB `frontend/public/3d/brands/mikrotik/crs326-24s-2q.glb`, builder `_rollout('crs326')`, spec `fidelity_spec.crs326`. Substitute for the OS6560-P48X4 (C-3D13c).

Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. All X/Z offsets are mm from the front/rear plane centre (+X right), derived from the vendor brochure photos (images, not CAD).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 443 x 200 x 44 mm | V (numbers) | https://cdn.mikrotik.com/web-assets/product_files/CRS326-24Splus2QplusRM_250749.pdf | n/a (dimension) |
| Axis mapping | 443 width, 200 depth, 44 = 1U | UNVERIFIED (axes unlabelled) | same | n/a (dimension) |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position | Status | position_source |
|---|---|---|---|---|---|---|
| 1-24 | sfp-sfpplus1 .. sfp-sfpplus24 | SFP+ 24x | SFP+ cage (module body V per SFF-8432; opening derived 13.8 x 8.8) | columns x=-198.5..-29.0 in three groups of four columns; odd port on the bottom row z=-9.0, even on top z=+6.4 (labels printed 1 below / 2 above) | count V, order V (printed numbers), position V-by-image | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CRS326-24Splus2QplusRM_250749.pdf (page 1 front photo, 2879x746 px); scale_factor=0.17575 mm/px (482.6 mm ear width / 2746 px, derived: the flat front photo shows ears, the 443 mm body edge is not visible) |
| 25-26 | qsfpplus1, qsfpplus2 | QSFP+ 2x | QSFP+ cage, generic envelope (no standard claim, UNVERIFIED) | (-4.7, -9.0) = QSFP+1 (below), (-4.7, +6.4) = QSFP+2 (above), labels "1" / "2" printed | count V, order V (printed), position V-by-image | same image, scale_factor=0.17575 mm/px |
Not pack ports (no hook): CONSOLE RJ45 (19.7, 6.0), MGMT/BOOT RJ45 (19.7, -10.2; the pack omits it), USB-A (41.8, -3.9), RESET (33.2, -10.2).

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power inlets | 2 x IEC C14 with retention clip, rear, x=-194.9 and -109.1, z=-4.2; `psu_bay_1/2` anchors sit on the inlets (pack slots psu1/psu2) | count V (dual PSU), position V-by-image; module seating UNVERIFIED (internal open-frame PSU, not hot-swap; default module UP1302C-12 UNVERIFIED) | derived-from-official-image: https://cdn.mikrotik.com/web-assets/product_files/CRS326-24Splus2QplusRM_250749.pdf (page 1 rear photo, 2782x726 px); scale_factor=0.1666 mm/px (443 mm V / 2659 px rear panel) |
| Fans | 3 x ~36 mm openings, rear, x=+4.2, +52.3, +114.9, z=-1.7; drawn, no `fan_bay` (pack lists no fan slots, not hot-swap) | count V-by-image, size/rating UNVERIFIED | same rear image, scale_factor=0.1666 mm/px |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP+ module body | SFF-8432 Rev 5.2a: 13.55 x 8.55 mm | V (https://members.snia.org/document/dl/25892). Cage opening 13.8 x 8.8 mm = body + 0.25 mm clearance: `derived` (builder `SFP_OPEN`). Cage pitch 14.0 mm in the photo clears the body |
| QSFP+ | none claimed; generic cage | UNVERIFIED (SFF-8436 text not read) |
| RJ45 | none claimed; generic 8P8C opening | UNVERIFIED |
| IEC C14 | none claimed; generic inlet pocket | UNVERIFIED |

## Hooks
`port_001..026`; `led_pNNN_link` for every port (SFP-style single LED); `led_sys_user/fault/pwr2/pwr1` (names printed on the faceplate; colours read from the photo, UNVERIFIED); `psu_bay_1/2`. No `btn_` (RESET is a pinhole, not an input in the pack), no `fan_bay` (reason: no fan slots in the pack, fans fixed).

## Open items
- Front scale uses the 19-inch ear width (derived), not the 443 mm V body; cross-checked by the cage pitch (14.0 mm >= 13.55 mm SFF-8432 body).
- Rear z of inlets and fans, and front z of rows, UNVERIFIED to +/-1.5 mm (photo perspective).
- PSU module seating and default module UNVERIFIED.

## Measurement (official images, 8 Nov 2026)
Downloaded to the vault (not in the repo): `research/3d-sources/mikrotik-crs326/` (`ds.pdf`, `d-000.png` front + `d-001.png` mask, `d-002.png` rear + `d-003.png` mask, `p.html`). Port centres from dark-run scans of the cage rows; ear width from the mask (72..2818 px at y=520); rear panel 76..2735 px. The previous generic layout (one row of 24, pitch 15.6) was wrong (real: two rows of 12, odd below/even above, three groups) and was replaced. Tolerance about +/-0.5 mm horizontally, +/-1.5 mm vertically.
