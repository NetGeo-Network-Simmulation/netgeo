# Fortinet FortiGate 700G (firewalls:fortinet-fortigate-700g-ngfw)

GLB `frontend/public/3d/brands/fortinet/fg-700g.glb`, builder `_rollout('fortinet-fg700g')`, spec `fidelity_spec.fortinet_fg700g`.

Status key: V = vendor-primary source read; UNVERIFIED = not established by the cited source. X/Z offsets are millimetres from the visible front panel centre.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| H x W x D | 44.45 x 432 x 342 mm | V | https://www.fortinet.com/content/dam/fortinet/assets/data-sheets/pdf/fortigate-700g-series.pdf | n/a (dimension) |
| Axis mapping | 432 mm width, 342 mm depth, 44.45 mm height | V | same datasheet, dimensions and power table | n/a (dimension) |
| Form | 1RU, EIA or non-EIA rack mounting | V | same | n/a |
| GLB envelope | 342.0 mm depth, 44.45 mm height | V (matches pack) | local GLB accessor bounds | n/a |

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-2 | wan1 .. wan2 | 5/2.5/GE RJ45 | x=-114.2; z=+7.3/-7.3 | count/order V; position V-by-image | https://www.fortinet.com/content/dam/fortinet/assets/data-sheets/pdf/fortigate-700g-series.pdf page 7; scale_factor=0.3630 mm/px |
| 3-8 | lan1 .. lan6 | 5/2.5/GE RJ45 | x=-99.3,-84.3,-68.9; z=+7.3/-7.3 | count/order V; position V-by-image | same front panel; scale_factor=0.3630 mm/px |
| 9-24 | lan-sfp1 .. lan-sfp16 | 1GE SFP 16x | x=-47.1,-31.7,-16.4,-1.0,20.4,34.3,48.9,63.5; z=+7.3/-7.3 | count/order V; position V-by-image | same front panel; scale_factor=0.3630 mm/px |
| 25-28 | x-sfpplus-1 .. x-sfpplus-4 | 10GE SFP+ 4x | x=84.8,99.0; z=+7.3/-7.3 | count/order V; position V-by-image | same front panel; scale_factor=0.3630 mm/px |
| 29-32 | x-sfp28-1 .. x-sfp28-4 | 25GE/10GE SFP28 4x | x=128.2,143.5; z=+7.3/-7.3 | count/order V; position V-by-image | same front panel; scale_factor=0.3630 mm/px |
| 33 | ha | 2.5GE/GE RJ45 | (-135.2, +7.3) | count V; position V-by-image | same front panel, printed HA legend; scale_factor=0.3630 mm/px |
| 34 | mgmt | GE RJ45 management | (-135.2, -7.3) | count V; position V-by-image | same front panel, printed MGMT legend; scale_factor=0.3630 mm/px |

Connector-standard drawing details remain UNVERIFIED; only counts, order and placements are claimed above.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | two fixed internal supplies, PWR1 near x=-165 and PWR2 near x=192 on the rear | count V; positions V-by-image | datasheet page 7 rear panel |
| Fans | five fixed rear fan positions | count V; pack defines no fan slots | datasheet page 7 rear panel |
| Slots | none in the pack | V | pack has no removable PSU/fan slot inventory |

## Hooks
`port_001..034` follow the pack's WAN, LAN, SFP, SFP+, SFP28, HA and MGMT order. Every RJ45 has link/activity quads; every optical port has a link quad. The five fixed fan positions and two fixed supplies are visual parts, not `fan_bay`/`psu_bay` hooks because the pack declares no slots.

## Open items
- PSU part number/rating, fan replacement status, exact LED palette and CLI spelling remain UNVERIFIED.
- Vendor artwork and logos are not copied into the repository.

## Measurement (official images, 25 Nov 2026)
Datasheet page 7 was rendered at 220 dpi. The front shell measures 1190 px for the V 432 mm width, yielding `scale_factor=0.3630 mm/px`; row centres are +/-7.3 mm. Label-anchored column centres were checked against the two visible connector rows. Rear inlet locations were measured from the separate rear view. Tolerance is about +/-0.5 mm in X and +/-1.0 mm in Z.
