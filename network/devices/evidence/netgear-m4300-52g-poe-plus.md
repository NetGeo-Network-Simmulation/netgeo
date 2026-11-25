# Netgear M4300-52G-PoE+ (switches:netgear-m4300-52g-poe-plus)

GLB `frontend/public/3d/brands/netgear/m4300-52g-poe-plus.glb`, builder `_rollout('netgear-m4300')`, spec `fidelity_spec.netgear_m4300`.

Status key: V = vendor-primary source read; UNVERIFIED = not established by the cited source. X/Z offsets are millimetres from the front or rear panel centre.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 440 x 388 x 44 mm | V | https://www.downloads.netgear.com/files/GDC/datasheet/en/M4300.pdf | n/a (dimension) |
| Form | full-width 1RU | V | same datasheet | n/a (dimension) |
| GLB envelope | 388.0 mm depth, 44.0 mm height | V (matches pack) | local GLB accessor bounds | n/a |

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-48 | eth1 .. eth48 | 1000BASE-T/PoE+ RJ45 48x | four measured 12-port banks; z=+7.0/-7.0 | count V; order/position V-by-image | https://www.downloads.netgear.com/files/GDC/M4300/M4300_HIG_EN.pdf pages 26-28; scale_factor=0.1546 mm/px (440 mm / 2846 px) |
| 49-50 | eth10g1 .. eth10g2 | 10GBASE-T RJ45 2x | x=166.4; z=+7.0/-7.0 | count V; position V-by-image | same front panel; scale_factor=0.1546 mm/px |
| 51-52 | sfp+1 .. sfp+2 | 10GBASE-X SFP+ 2x | x=184.3; z=+7.0/-7.0 | count V; position V-by-image | same front panel; scale_factor=0.1546 mm/px |
| 53 | mgmt-eth0 | 1GE OOB RJ45 | (204.4, 0.0) | count V; position V-by-image | same front panel, labelled OOB; scale_factor=0.1546 mm/px |

The 48 access ports are represented as four banks with measured centres:
`(-181.1,-167.2,-153.1,-139.0,-124.9,-112.1)`,
`(-95.8,-81.8,-64.5,-50.4,-36.5,-23.5)`,
`(-3.7,10.2,24.3,38.3,52.4,65.2)` and
`(84.9,98.8,112.9,126.9,140.8,153.8)` mm.

Connector-standard drawings remain UNVERIFIED; counts, media classes and positions are V-by-image.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU1 | installed APS550W/APS1000W-class bay at rear x=77 | count/default V; position V-by-image | HIG page 29 and PSU installation guide; scale_factor=0.1546 mm/px |
| PSU2 | optional second bay at rear x=167 | V; pack declares two hot-pluggable slots | HIG page 29; scale_factor=0.1546 mm/px |
| Fans | four fixed rear fans; no pack fan slots | count V; position V-by-image | HIG page 29 |

## Hooks
`port_001..053` follow the pack order. Every access, uplink and OOB RJ45 port carries link/activity quads; both SFP+ ports carry link quads. `psu_bay_1/2` match the two pack slots. No fan-bay hooks are emitted because the pack declares no fan slots.

## Open items
- PoE LED meaning differs by SKU and remains visual-only; the dynamic palette is UNVERIFIED.
- The optional PSU default remains UNVERIFIED beyond the HIG installation statement.
- Vendor artwork and logos are not copied into the repository.

## Measurement (official images, 25 Nov 2026)
HIG pages 26 and 29 were rendered at 500 dpi. The front shell spans 2846 px for 440 mm (`scale_factor=0.1546 mm/px`). Socket centres were sampled from the repeated front-panel openings and checked against printed labels 1-52 and OOB. Tolerance is about +/-0.5 mm in X and +/-1.0 mm in Z.
