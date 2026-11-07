# FortiGate 120G (firewalls:fortinet-fortigate-120g-utm)
`fidelity: preview` (chassis dims, port count and type V; port order/position UNVERIFIED)

GLB `frontend/public/3d/brands/fortinet/fg-120g.glb`, builder `_build_rollout` (`tools/blender/fidelity_devices.py`), spec `fidelity_spec.fortinet_fg120g`.
Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. All X/Z offsets are mm from the front plane centre (+X right), authored by eye (existing spec grid), `position_source` = derived-from-official-image, scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 432 x 254 x 44 mm | V | https://www.fortinet.com/content/dam/fortinet/assets/data-sheets/pdf/fortigate-120g-series.pdf | n/a (V) |
| Form | 1RU | V | same | n/a (V) |

## Ports
Pack order = hook ordinal order (hooks generated from the same coordinates as the geometry, `_hook_ports`).
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-16 | port1 .. port16 | RJ45 16x | generic 8P8C | x=-150+13.7*(i//2), z=+/-8.2 | count V, position UNVERIFIED | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
| 17-24 | port-sfp1 .. port-sfp8 | SFP 8x | SFP cage opening derived | x=-26+15.2*(i//2), z=+/-8.2 | count V, position UNVERIFIED | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
| 25-28 | x1 .. x4 | SFP+ 4x (FortiLink) | SFP+ cage opening derived | x=41+15.2*(i//2), z=+/-8.2 | count V, position UNVERIFIED | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
Source for counts: https://www.fortinet.com/content/dam/fortinet/assets/data-sheets/pdf/fortigate-120g-series.pdf (16 GE RJ45, 8 GE SFP, 4 10GE SFP+). Pack port names (`port-sfp{n}`, `x{n}`) are pack naming; the datasheet text does not give faceplate numbering or layout. Two GE management/HA ports are not pack ports.
Not pack ports (no hook): console, MGMT/HA and USB jacks drawn on the faceplate.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU | 2 fixed internal AC, non-hot-swappable (Fortinet statement in pack power_supply) | V (pack) | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |
| PSU anchors | none: not field-replaceable bays, so no `psu_bay` (reason) | n/a | derived-from-official-image (scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px; image px not measured, no download authority)) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP / SFP+ module body | SFF-8432 Rev 5.2a: 13.55 x 8.55 mm | V (vault research r-rack1a). Cage opening 13.8 x 8.8 mm = body + 0.25 mm clearance: `derived` |
| RJ45 jack, SFP28 | none claimed (generic 8P8C 11.9 x 9.1 opening; SFP envelope) | UNVERIFIED |

## Hooks
`port_001..028`; `led_pNNN_link/act` for ports 1-16, `led_pNNN_link` for 17-28. No `psu_bay`/`fan_bay` (fixed PSUs, fans unpublished), no `led_sys_*`/`btn_`/`scr_main` (not published in the datasheet).

## Open items
- Faceplate numbering/layout (image only) UNVERIFIED.
- Status LED set and console/USB positions unverified.
