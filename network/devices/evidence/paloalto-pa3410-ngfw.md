# Palo Alto PA-3410 (firewalls:paloalto-pa3410-ngfw)
`fidelity: preview` (chassis dims, port count and type V; port order/position and HSCI/HA1-B geometry UNVERIFIED)

GLB `frontend/public/3d/brands/paloalto/pa-3410.glb`, builder `_build_rollout` (`tools/blender/fidelity_devices.py`), spec `fidelity_spec.paloalto_pa3410`.
Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. All X/Z offsets are mm from the front plane centre (+X right), authored by eye (existing spec grid), `position_source` = derived-from-official-image, scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 434.9 x 361.4 x 43.2 mm | V | https://docs.paloaltonetworks.com/hardware/pa-3400-hardware-reference/pa-3400-series-specifications/physical-specs-pa-3400-series | n/a (V) |
| Form | 1RU | V | same | n/a (V) |

## Ports
Pack order = hook ordinal order (hooks generated from the same coordinates as the geometry, `_hook_ports`).
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-12 | ethernet1/1 .. ethernet1/12 | RJ45 12x | generic 8P8C | x=-112+14*(i//2), z=+/-8.2 | count/type V (docs front panel), position UNVERIFIED | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
| 13-22 | ethernet1/sfpplus1 .. ethernet1/sfpplus10 | SFP/SFP+ 10x | SFP+ cage opening derived | x=-18+15.2*(i//2), z=+/-8.2 | count/type V, position UNVERIFIED | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
| 23-26 | ethernet1/sfp28-1 .. ethernet1/sfp28-4 | SFP28 4x | generic SFP envelope | x=66+15.2*(i//2), z=+/-8.2 | count/type V, position UNVERIFIED | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
Source for counts and numbering: https://docs.paloaltonetworks.com/hardware/pa-3400-hardware-reference/pa-3400-series-overview/front-panel-3400-series (text lists ports 1-12, 13-22, 23-26; row/column layout is image-only). Port 1 is the ZTP port. Not drawn: HSCI SFP+ (V, front), HA1-B (V); the GLB shows only MGT/HA1.
Not pack ports (no hook): console, MGMT/HA and USB jacks drawn on the faceplate.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU slots | 2, rear, default module PAN-PA3400-PSU-AC-450W; anchors `psu_bay_1/2` at x=-150, 150 | count V (pack slots), x UNVERIFIED | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
| PSU hot-swap / fans | not asserted in this slice (no hook) | UNVERIFIED | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP / SFP+ module body | SFF-8432 Rev 5.2a: 13.55 x 8.55 mm | V (vault research r-rack1a). Cage opening 13.8 x 8.8 mm = body + 0.25 mm clearance: `derived` |
| RJ45 jack, SFP28 | none claimed (generic 8P8C 11.9 x 9.1 opening; SFP envelope) | UNVERIFIED |

## Hooks
`port_001..026`; `led_pNNN_link/act` for ports 1-12, `led_pNNN_link` for 13-26; `psu_bay_1/2`. No `led_sys_*` (the eight status LEDs exist but their names/colours are not in the text source; GLB labels PWR/STS/HA/TMP/ALM/FAN/PS1/PS2 are UNVERIFIED), no `btn_`, no `fan_bay` (fan count unpublished in the source read), no `scr_main`.

## Open items
- Physical row/column order of ports 1-26 only in images: ordinal-to-position mapping UNVERIFIED.
- HSCI and HA1-B ports missing from geometry.
- Offsets, LED names/colours unverified.
