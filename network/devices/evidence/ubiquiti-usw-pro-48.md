# Ubiquiti USW Pro 48 (switches:ubiquiti-usw-pro-48)
`fidelity: verified` (order and offsets measured on the official front image, 7 Nov 2026)

GLB `frontend/public/3d/brands/ubiquiti/usw-pro-48.glb`, builder `_build_rollout` (`tools/blender/fidelity_devices.py`), spec `fidelity_spec.ubiquiti_usw_pro_48`.
Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. All X/Z offsets are mm from the front plane centre (+X right), authored by eye (existing spec grid), `position_source` = derived-from-official-image, scale_factor=0.1896 mm/px (442.4 mm / 2334 px, techspecs front image).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 442 x 285 x 44 mm (techspecs, whole mm; datasheet prints 442.4 x 285.4 x 43.7 mm, the pack and GLB use the whole-mm figure, 0.4 mm rounding) | V | https://techspecs.ui.com/unifi/switching/usw-pro-48 | n/a (V) |
| Form | 1U | V | same | n/a (V) |

## Ports
Pack order = hook ordinal order (hooks generated from the same coordinates as the geometry, `_hook_ports`).
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-48 | eth1 .. eth48 | RJ45 48x | generic 8P8C | x=-175.7+14.0*c+3.2*(c//6), z=+/-7.0 (odd top, even below, 6 columns per group) | count/type V (https://dl.ui.com/ds/usw-pro-ds.pdf), order V-by-image (numbers printed on the faceplate) | derived-from-official-image (scale_factor=0.1896 mm/px (442.4 mm / 2334 px, techspecs front image)) |
| 49-52 | sfp+1 .. sfp+4 | SFP+ 4x | SFP+ cage opening derived | x=176.3+16.0*c, z=+/-7.0 (49/51 top, 50/52 below) | count V, order and position V-by-image (measured) | derived-from-official-image (scale_factor=0.1896 mm/px (442.4 mm / 2334 px, techspecs front image)) |
Source for counts: https://dl.ui.com/ds/usw-pro-ds.pdf. Faceplate numbering order is not in the text sources.
Not pack ports (no hook): console, MGMT/HA and USB jacks drawn on the faceplate.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU | 1 fixed internal 60 W AC/DC + USP-RPS DC input (V, pack) | V | derived-from-official-image (scale_factor=0.1896 mm/px (442.4 mm / 2334 px, techspecs front image)) |
| PSU anchors | none: fixed, not a bay (reason) | n/a | derived-from-official-image (scale_factor=0.1896 mm/px (442.4 mm / 2334 px, techspecs front image)) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP / SFP+ module body | SFF-8432 Rev 5.2a: 13.55 x 8.55 mm | V (vault research r-rack1a). Cage opening 13.8 x 8.8 mm = body + 0.25 mm clearance: `derived` |
| RJ45 jack, SFP28 | none claimed (generic 8P8C 11.9 x 9.1 opening; SFP envelope) | UNVERIFIED |

## Hooks
`port_001..052`; `led_pNNN_link/act` for 1-48, `led_pNNN_link` for 49-52. No `psu_bay`/`fan_bay` (fixed PSU, fanless per spec comment UNVERIFIED), no `led_sys_*`/`btn_`; LCM drawn as baked geometry, no `scr_main` hook (its function is not published in the sources read).

## Open items
- LCM at x=-204 (baked, no hook); fixed PSU. Offsets measured (see Measurement).
- LCM behaviour not documented here.

## Measurement (official images, 7 Nov 2026)
Downloaded to the vault (not in the repo): `research/3d-sources/usw-pro-48/` (`ds.pdf`, `e5caa219.png` front, `a46c7f45.png`, `9ff10997.png`, `t.html`).
- Front: `https://cdn.ecomm.ui.com/products/17a1db0a-a705-4ea0-b538-2972ca71615a/e5caa219-3faa-48a5-a4e1-d7eea81d738b.png` (3000x3000 RGBA, alpha bbox 333..2666 = 2334 px) = 442.4 mm V (datasheet) => **scale_factor 0.1896 mm/px**.
- Old offsets (pitch 12.7, groups of 12 columns) disagreed by more than 2 mm (real pitch 14.0, groups of six columns with a 3.2 mm extra gap): spec and GLB rebuilt.
- Port order confirmed from the numbers printed on the faceplate: 1..48 odd on top, even below, SFP+ 49/51 top and 50/52 below. Pack `eth1..48`, `sfp+1..4` keep that order.
- Tolerance about +/-0.5 mm horizontally, +/-1 mm vertically.
