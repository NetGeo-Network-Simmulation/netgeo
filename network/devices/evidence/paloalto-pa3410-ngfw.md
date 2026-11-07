# Palo Alto PA-3410 (firewalls:paloalto-pa3410-ngfw)
`fidelity: verified` (front order and offsets measured on the official front-panel figure, 7 Nov 2026; rear PSU x UNVERIFIED)

GLB `frontend/public/3d/brands/paloalto/pa-3410.glb`, builder `_build_rollout` (`tools/blender/fidelity_devices.py`), spec `fidelity_spec.paloalto_pa3410`.
Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. All X/Z offsets are mm from the front plane centre (+X right), authored by eye (existing spec grid), `position_source` = derived-from-official-image, scale_factor=0.2334 mm/px (434.9 mm / 1863 px, official front-panel figure).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 434.9 x 361.4 x 43.2 mm | V | https://docs.paloaltonetworks.com/hardware/pa-3400-hardware-reference/pa-3400-series-specifications/physical-specs-pa-3400-series | n/a (V) |
| Form | 1RU | V | same | n/a (V) |

## Ports
Pack order = hook ordinal order (hooks generated from the same coordinates as the geometry, `_hook_ports`).
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-12 | ethernet1/1 .. ethernet1/12 | RJ45 12x | generic 8P8C | x=-175.4+14.0*c+11.0*(c//4), z=+/-6.6 (odd top, even below; 4 + 2 columns) | count/type V (docs front panel), order and position V-by-image (measured) | derived-from-official-image (scale_factor=0.2334 mm/px (434.9 mm / 1863 px, official front-panel figure)) |
| 13-22 | ethernet1/sfpplus1 .. ethernet1/sfpplus10 | SFP/SFP+ 10x | SFP+ cage opening derived | x=-71.1+14.3*c, z=+/-6.6 (13/14 .. 21/22) | count/type V, order and position V-by-image (measured) | derived-from-official-image (scale_factor=0.2334 mm/px (434.9 mm / 1863 px, official front-panel figure)) |
| 23-26 | ethernet1/sfp28-1 .. ethernet1/sfp28-4 | SFP28 4x | generic SFP envelope | x=7.8+14.7*c, z=+/-6.6 (23/24, 25/26) | count/type V, order and position V-by-image (measured) | derived-from-official-image (scale_factor=0.2334 mm/px (434.9 mm / 1863 px, official front-panel figure)) |
Source for counts and numbering: https://docs.paloaltonetworks.com/hardware/pa-3400-hardware-reference/pa-3400-series-overview/front-panel-3400-series (text lists ports 1-12, 13-22, 23-26; row/column layout is image-only). Port 1 is the ZTP port. Drawn, no hook (not pack interfaces): HSCI SFP+ cage at (73.4, 0), HA1-A (96.8, +6.6) above HA1-B (96.8, -6.6), MGT (119.9, +6.6) above RJ-45 console (119.9, -6.6), USB (139.5, 0), micro-USB console (151.4, 0), status LEDs from x=163.
Not pack ports (no hook): console, MGMT/HA and USB jacks drawn on the faceplate.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU slots | 2, rear, default module PAN-PA3400-PSU-AC-450W; anchors `psu_bay_1/2` at x=-150, 150 | count V (pack slots), x UNVERIFIED | derived-from-official-image (scale_factor=0.2334 mm/px (434.9 mm / 1863 px, official front-panel figure)) |
| PSU hot-swap / fans | not asserted in this slice (no hook) | UNVERIFIED | derived-from-official-image (scale_factor=0.2334 mm/px (434.9 mm / 1863 px, official front-panel figure)) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP / SFP+ module body | SFF-8432 Rev 5.2a: 13.55 x 8.55 mm | V (vault research r-rack1a). Cage opening 13.8 x 8.8 mm = body + 0.25 mm clearance: `derived` |
| RJ45 jack, SFP28 | none claimed (generic 8P8C 11.9 x 9.1 opening; SFP envelope) | UNVERIFIED |

## Hooks
`port_001..026`; `led_pNNN_link/act` for ports 1-12, `led_pNNN_link` for 13-26; `psu_bay_1/2`. No `led_sys_*` (the eight status LEDs exist but their names/colours are not in the text source; GLB labels PWR/STS/HA/TMP/ALM/FAN/PS1/PS2 are UNVERIFIED), no `btn_`, no `fan_bay` (fan count unpublished in the source read), no `scr_main`.

## Open items
- Eight status LED names/colours still not in text (left unnamed, not hooked); PSU anchors at x=-150, 150 are not measured (no rear image downloaded) and stay UNVERIFIED.
- Offsets, LED names/colours unverified.

## Measurement (official images, 7 Nov 2026)
Downloaded to the vault (not in the repo): `research/3d-sources/pa3410/` (`front.png`, `front.html`).
- Front: `https://docs.paloaltonetworks.com/content/dam/techdocs/en_US/dita/_graphics/uv/hardware/pa-3400/PA-3410-3420-front.png` (1863x379 RGBA, figure shared by PA-3410/3420); 1863 px = 434.9 mm V => **scale_factor 0.2334 mm/px**.
- Old offsets disagreed by far more than 2 mm (first RJ-45 at -112 vs -175.4; row pitch 16.4 vs 13.2 mm): spec and GLB rebuilt, HSCI and HA1-A/HA1-B added to the geometry.
- Port order confirmed from the numbers printed under the columns (1/2, 3/4 ... 25/26, odd on top) and the docs text (ports 1-12, 13-22, 23-26; port 1 = ZTP).
- Tolerance about +/-0.5 mm horizontally, +/-1 mm vertically. Rear (PSU x) NOT measured.
