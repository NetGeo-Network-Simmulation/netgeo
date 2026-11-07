# Ubiquiti USW Pro 48 (switches:ubiquiti-usw-pro-48)
`fidelity: preview` (chassis dims, count and type V; port order/position UNVERIFIED)

GLB `frontend/public/3d/brands/ubiquiti/usw-pro-48.glb`, builder `_build_rollout` (`tools/blender/fidelity_devices.py`), spec `fidelity_spec.ubiquiti_usw_pro_48`.
Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. All X/Z offsets are mm from the front plane centre (+X right), authored by eye (existing spec grid), `position_source` = derived-from-official-image, scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 442 x 285 x 44 mm | V | https://techspecs.ui.com/unifi/switching/usw-pro-48 | n/a (V) |
| Form | 1U | V | same | n/a (V) |

## Ports
Pack order = hook ordinal order (hooks generated from the same coordinates as the geometry, `_hook_ports`).
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-48 | eth1 .. eth48 | RJ45 48x | generic 8P8C | x=-168+12.7*(i//2) (+4 gap every 12 cols), z=+/-8.2 | count/type V (https://dl.ui.com/ds/usw-pro-ds.pdf), order UNVERIFIED | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
| 49-52 | sfp+1 .. sfp+4 | SFP+ 4x | SFP+ cage opening derived | x=148+15.2*(i//2), z=+/-8.2 | count V, position UNVERIFIED | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
Source for counts: https://dl.ui.com/ds/usw-pro-ds.pdf. Faceplate numbering order is not in the text sources.
Not pack ports (no hook): console, MGMT/HA and USB jacks drawn on the faceplate.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU | 1 fixed internal 60 W AC/DC + USP-RPS DC input (V, pack) | V | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
| PSU anchors | none: fixed, not a bay (reason) | n/a | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP / SFP+ module body | SFF-8432 Rev 5.2a: 13.55 x 8.55 mm | V (vault research r-rack1a). Cage opening 13.8 x 8.8 mm = body + 0.25 mm clearance: `derived` |
| RJ45 jack, SFP28 | none claimed (generic 8P8C 11.9 x 9.1 opening; SFP envelope) | UNVERIFIED |

## Hooks
`port_001..052`; `led_pNNN_link/act` for 1-48, `led_pNNN_link` for 49-52. No `psu_bay`/`fan_bay` (fixed PSU, fanless per spec comment UNVERIFIED), no `led_sys_*`/`btn_`; LCM drawn as baked geometry, no `scr_main` hook (its function is not published in the sources read).

## Open items
- Port numbering/layout UNVERIFIED (image only).
- LCM behaviour not documented here.
