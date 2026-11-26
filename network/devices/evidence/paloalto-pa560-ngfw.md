# Palo Alto Networks PA-560 (firewalls:paloalto-pa560-ngfw)

GLB `frontend/public/3d/brands/paloalto/pa-560.glb`, builder `_rollout('paloalto-pa560')`, spec `fidelity_spec.paloalto_pa560`.

Status key: V = vendor-primary source read; UNVERIFIED = not established by the cited source. X/Z offsets are millimetres from the front or rear panel centre.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 330.2 x 307.3 x 44.2 mm | V | https://docs.paloaltonetworks.com/hardware/pa-500-hardware-reference/pa-500-series-firewall-specifications/pa-500-series-firewall-physical-specifications | n/a (dimension) |
| Axis mapping | 330.2 mm width, 307.3 mm depth, 44.2 mm height | V | same hardware reference | n/a (dimension) |
| Form | 1RU, tray-mounted | V | same | n/a |
| GLB envelope | 307.3 mm depth, 44.2 mm height | V (matches pack) | local GLB accessor bounds | n/a |

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-16 | ethernet1/1 .. ethernet1/16 | GbE RJ45 16x | four 4-port banks at x=-124.8,-110.5,-89.6,-75.4,-54.2,-40.0,-19.1,-4.8; z=+5.6/-5.6 | count/order V; position V-by-image | https://origin-docs.paloaltonetworks.com/content/dam/techdocs/en_US/dita/_graphics/uv/hardware/pa-500/pa-560-front-view-pcb2-pg16.png ; scale_factor=0.1817 mm/px (330.2 mm / 1817 px) |
| 17-20 | ethernet1/sfp1 .. ethernet1/sfp4 | 1GE SFP 4x | x=16.4,31.1; z=+7.6/-7.6 | count/order V; position V-by-image | same front image; scale_factor=0.1817 mm/px |
| 21-24 | ethernet1/sfpplus1 .. ethernet1/sfpplus4 | 1/10GE SFP+ 4x | x=49.0,63.6; z=+7.6/-7.6 | count/order V; position V-by-image | same front image; scale_factor=0.1817 mm/px |

Management, console and USB sockets are visible but are not pack network interfaces. Their physical appearances are modelled; their connector-standard drawings remain UNVERIFIED.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | one required 12 V DC adapter input; optional second input for redundancy; no hot-swap pack slots | V | https://docs.paloaltonetworks.com/hardware/pa-500-hardware-reference/pa-500-series-firewall-specifications/pa-500-series-firewall-electrical-specifications |
| Rear DC inputs | x=98.2 and x=111.0 | position V-by-image | https://origin-docs.paloaltonetworks.com/content/dam/techdocs/en_US/dita/_graphics/uv/hardware/pa-500/pa-560-back-view-pcb2-pg23.png ; scale_factor=0.1777 mm/px (330.2 mm / 1858 px) |
| Fans | two fixed internal fans at rear x=-20.8 and x=34.3 | count V; position V-by-image | same rear image; scale_factor=0.1777 mm/px |

## Hooks
`port_001..024` follow the pack's RJ45, SFP and SFP+ order. All RJ45 ports have link/activity quads and optical ports have link quads. No `psu_bay` or `fan_bay` is emitted because the pack declares no removable power/fan slots. No `btn_` action is emitted because the pack defines none.

## Open items
- The external-adapter part number and rating remain UNVERIFIED.
- Management/console/USB connector positions are visual only and are not topology hooks.
- Vendor artwork and logos are not copied into the repository.

## Measurement (official images, 25 Nov 2026)
The official PNG images were saved under `.v14-data/datasheets/paloalto-pa560/`. The front shell spans 1817 px for the V 330.2 mm width (`scale_factor=0.1817 mm/px`); rear scaling uses the full 1858 px image for the same width. Port rectangles and fan circles were measured from their centres. Tolerance is about +/-0.5 mm.
