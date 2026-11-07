# FortiGate 120G (firewalls:fortinet-fortigate-120g-utm)
`fidelity: verified` (order and offsets measured on the official front photo, 7 Nov 2026)

GLB `frontend/public/3d/brands/fortinet/fg-120g.glb`, builder `_build_rollout` (`tools/blender/fidelity_devices.py`), spec `fidelity_spec.fortinet_fg120g`.
Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. All X/Z offsets are mm from the front plane centre (+X right), authored by eye (existing spec grid), `position_source` = derived-from-official-image, scale_factor=0.0864 mm/px (432 mm / 5002 px, datasheet page 1 photo).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 432 x 254 x 44 mm | V | https://www.fortinet.com/content/dam/fortinet/assets/data-sheets/pdf/fortigate-120g-series.pdf | n/a (V) |
| Form | 1RU | V | same | n/a (V) |

## Ports
Pack order = hook ordinal order (hooks generated from the same coordinates as the geometry, `_hook_ports`).
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-16 | port1 .. port16 | RJ45 16x | generic 8P8C | x=-45.9+15.2*c+17.0*(c//4), z=+/-7.4 (odd 1 top, even below; two blocks of four columns) | count V, order and position V-by-image (measured) | derived-from-official-image (scale_factor=0.0864 mm/px (432 mm / 5002 px, datasheet page 1 photo)) |
| 17-24 | port-sfp1 .. port-sfp8 | SFP 8x | SFP cage opening derived | x=135.0+15.0*c, z=+/-7.4 (faceplate 17..24, 17 top, 18 below) | count V, order and position V-by-image (measured) | derived-from-official-image (scale_factor=0.0864 mm/px (432 mm / 5002 px, datasheet page 1 photo)) |
| 25-28 | x1 .. x4 | SFP+ 4x (FortiLink) | SFP+ cage opening derived | x=96.7+19.4*c, z=+/-7.4 (X1 top, X2 below; X3 top, X4 below) | count V, order and position V-by-image (measured) | derived-from-official-image (scale_factor=0.0864 mm/px (432 mm / 5002 px, datasheet page 1 photo)) |
Source for counts: https://www.fortinet.com/content/dam/fortinet/assets/data-sheets/pdf/fortigate-120g-series.pdf (16 GE RJ45, 8 GE SFP, 4 10GE SFP+). Pack port names (`port-sfp{n}`, `x{n}`) are pack naming; the datasheet text does not give faceplate numbering or layout. Two GE management/HA ports are not pack ports.
Not pack ports (no hook): console, MGMT/HA and USB jacks drawn on the faceplate.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU | 2 fixed internal AC, non-hot-swappable (Fortinet statement in pack power_supply) | V (pack) | derived-from-official-image (scale_factor=0.0864 mm/px (432 mm / 5002 px, datasheet page 1 photo)) |
| PSU anchors | none: not field-replaceable bays, so no `psu_bay` (reason) | n/a | derived-from-official-image (scale_factor=0.0864 mm/px (432 mm / 5002 px, datasheet page 1 photo)) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP / SFP+ module body | SFF-8432 Rev 5.2a: 13.55 x 8.55 mm | V (vault research r-rack1a). Cage opening 13.8 x 8.8 mm = body + 0.25 mm clearance: `derived` |
| RJ45 jack, SFP28 | none claimed (generic 8P8C 11.9 x 9.1 opening; SFP envelope) | UNVERIFIED |

## Hooks
`port_001..028`; `led_pNNN_link/act` for ports 1-16, `led_pNNN_link` for 17-28. No `psu_bay`/`fan_bay` (fixed PSUs, fans unpublished), no `led_sys_*`/`btn_`/`scr_main` (not published in the datasheet).

## Open items
- LED names STATUS/ALARM/HA/POWER are printed (colours UNVERIFIED, not hooked). HA at (-68.8, +7.4) above MGMT (-68.8, -7.4); USB (-108, -4); CONSOLE (-91.4, -6).
- Status LED set and console/USB positions unverified.

## Measurement (official images, 7 Nov 2026)
Downloaded to the vault (not in the repo): `research/3d-sources/fg120g/` (`ds.pdf`, `p1-000.png` front photo + `p1-001.png` mask, `p3-*` datasheet figures).
- Front: image 1 of `https://www.fortinet.com/content/dam/fortinet/assets/data-sheets/pdf/fortigate-120g-series.pdf` (5233x2546); mask bbox 230..5232 = 5002 px = 432 mm => **scale_factor 0.0864 mm/px**.
- Old offsets disagreed by up to 100 mm (ports started at x=-150; the real RJ45 block starts at -45.9 with the USB/CONSOLE/HA-MGMT/LED cluster at the left): spec and GLB rebuilt.
- Port order confirmed from the numbers printed on the faceplate: 1..16 odd top / even bottom, 17..24 and X1..X4 the same, HA over MGMT. Pack `port1..16`, `port-sfp1..8` (= 17..24), `x1..x4` map in that order (the pack ifname differs from the printed number for the SFP block, order is the same).
- Tolerance about +/-0.5 mm horizontally, +/-1 mm vertically.
