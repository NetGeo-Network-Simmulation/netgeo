# Fortinet FortiGate 900G (firewalls:fortinet-fortigate-900g-ngfw)

GLB `frontend/public/3d/brands/fortinet/fg-900g.glb`, builder `_rollout('fortinet-fg900g')`, spec `fidelity_spec.fortinet_fg900g`.

Status key: V = vendor-primary source read; UNVERIFIED = not established by the cited source. X/Z offsets are millimetres from the visible front or rear panel centre, +X right and +Z up.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| H x W x D | 44.45 x 432 x 380 mm | V | https://www.fortinet.com/content/dam/fortinet/assets/data-sheets/fortigate-900g-series.pdf | n/a (dimension) |
| Axis mapping | 432 mm width, 380 mm depth, 44.45 mm height | V | same datasheet, dimensions and power table | n/a (dimension) |
| Form | 1RU, EIA or non-EIA rack mounting | V | same | n/a |
| GLB envelope | 380.0 mm depth, 44.45 mm height | V (matches pack) | local GLB accessor bounds | n/a |

## Ports
Pack order equals hook ordinal. Vendor datasheet page 7 labels the front and carries all port legends.

| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-16 | port1 .. port16 | GE RJ45 16x | two measured 4-column banks; x=-115.5,-100.2,-84.9,-69.6,-49.7,-34.5,-18.9,-3.5; z=+7.3/-7.3 | count/order V; position V-by-image | https://www.fortinet.com/content/dam/fortinet/assets/data-sheets/fortigate-900g-series.pdf page 7; scale_factor=0.3630 mm/px (432 mm / 1190 px) |
| 17-24 | port-sfp1 .. port-sfp8 | GE SFP 8x | x=33.4,48.0,62.8,77.4; z=+7.3/-7.3 | count/order V; position V-by-image | same front panel; scale_factor=0.3630 mm/px |
| 25-28 | x-sfpplus-1 .. x-sfpplus-4 | 10GE SFP+ 4x | x=100.2,114.8; z=+7.3/-7.3 | count/order V; position V-by-image | same front panel; scale_factor=0.3630 mm/px |
| 29-32 | x-sfp28-1 .. x-sfp28-4 | 25GE/10GE SFP28 4x | x=131.0,146.1; z=+7.3/-7.3 | count/order V; position V-by-image | same front panel; scale_factor=0.3630 mm/px |
| 33 | ha | 2.5GE/GE RJ45 | (-135.2, +7.3) | count V; position V-by-image | same front panel, printed HA legend; scale_factor=0.3630 mm/px |
| 34 | mgmt | GE RJ45 management | (-135.2, -7.3) | count V; position V-by-image | same front panel, printed MGMT legend; scale_factor=0.3630 mm/px |

The connector-standard drawings remain UNVERIFIED except for the physical model primitives; this evidence does not claim a newly read IEC/RJ45/SFF text.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU bays | 2 hot-swap bays, PWR1 at x=176 and PWR2 at x=111, rear, z=0 | count/rate/hot-swap V; positions V-by-image | datasheet page 7 rear panel; scale_factor=0.3630 mm/px |
| Fans | five fixed rear fan positions; not modelled as removable slots | count V; pack defines no fan slots | datasheet page 7 rear panel |

## Hooks
`port_001..034` follow the six pack groups; RJ45 ports have link/activity quads and SFP-family ports have link quads. System LEDs are `led_sys_power/status/alarm/ha`; `psu_bay_1/2` use the measured rear centres. No `btn_` hook is emitted because the pack defines no button.

## Open items
- Internal PSU wattage, individual fan replacement status, CLI interface-name spelling and LED colours remain UNVERIFIED.
- The vendor artwork is used only as a measurement reference and is not copied into the repository.

## Measurement (official images, 25 Nov 2026)
The datasheet was downloaded to `.v14-data/datasheets/fortigate-900g/datasheet.pdf` and page 7 rendered at 220 dpi. The front shell spans 1190 px for the V 432 mm width. Socket centres were read from the labelled banks at the two portal rows; tolerance is about +/-0.5 mm in X and +/-1.0 mm in Z. Rear PSU centres were read from the separate labelled rear panel on the same page.
