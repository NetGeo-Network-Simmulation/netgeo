# Celestica ES1500-48 (switches:celestica-es1500-48)

GLB `frontend/public/3d/brands/celestica/es1500-48.glb`, builder `_rollout('celestica-es1500')`, spec `fidelity_spec.celestica_es1500`.

Status key: V = vendor-primary source read; UNVERIFIED = not established by the cited source. X/Z offsets are millimetres from the front or rear panel centre.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 438.2 x 395.6 x 43.4 mm | V | https://www.celestica.com/uploadedFiles/Site/our-expertise/hardware-platform-solutions/networking/networking-list/cls__datasheet_ES1500.pdf | n/a (dimension) |
| Form | 1RU | V | same datasheet | n/a (dimension) |
| GLB envelope | 395.6 mm depth, 43.4 mm height | V (matches pack) | local GLB accessor bounds | n/a |

The newer installation guide gives 395.8 mm depth, a 0.2 mm difference from the datasheet; the pack keeps the published datasheet value.

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-48 | eth1 .. eth48 | 2500BASE-T RJ45 48x | four measured six-column banks; z=+7.0/-7.0 | count/order V; position V-by-image | https://www.celestica.com/uploadedFiles/Site/our-expertise/hardware-platform-solutions/celestica-documentation-portal/ES1500_Installation_Guide.pdf page 6, Figure 5; scale_factor=0.1266 mm/px (438.2 mm / 3462 px) |
| 49-52 | sfp28-1 .. sfp28-4 | 25GE SFP28 4x | x=146.7,160.4; z=+7.0/-7.0 | count/order V; position V-by-image | same front view; scale_factor=0.1266 mm/px |
| 53 | mgmt | combo 1GE RJ45 / SFP OOB management | RJ45 (176.6, -7.0); alternate SFP (176.6, +7.0) | count V; position V-by-image | same front view |

The upper-row RJ45 bank centres are `(-184.8,-172.1,-159.4,-146.8,-134.1,-121.4)`,
`(-101.3,-88.7,-76.0,-63.2,-50.6,-38.0)`,
`(-17.8,-5.2,7.5,20.2,32.9,45.5)` and `(65.6,78.3,91.0,103.6,116.3,129.0)` mm.

Connector-standard drawings remain UNVERIFIED; port inventory and placement are V-by-image.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU slots | two hot-swap AC bays at rear x=81 and x=162 | count/hot-swap V; position V-by-image | installation guide page 6, Figure 6; scale_factor=0.1266 mm/px |
| Fans | four fixed rear fans at x=-160,-103,-46,11; not field-replaceable | count V; position V-by-image | same rear view |

## Hooks
`port_001..053` follow the 48 copper ports, four SFP28 ports and combo management interface. RJ45 and SFP28 ports carry link/activity or link quads as applicable. The management hook records its alternate SFP position through `combo_sfp`. `psu_bay_1/2` match the two pack PSU slots; no fan-bay hooks are emitted because the fans are fixed.

## Open items
- PSU part numbers, ratings and LED colours remain UNVERIFIED.
- The exact model is R4075-F9015-A1 (ES1500-48, ARM, front-to-back airflow, non-PoE); other airflow/CPU/PoE variants are outside the pack record.
- Vendor artwork and logos are not copied into the repository.

## Measurement (official images, 25 Nov 2026)
Installation-guide page 6 was rendered at 500 dpi. The front shell spans 3462 px for the V 438.2 mm width (`scale_factor=0.1266 mm/px`); Figure 5 gives the 48-port layout and Figure 6 the rear supplies/fans. Tolerance is about +/-0.7 mm in X and +/-1.0 mm in Z.

## 3D hole fix (RC19 follow-up)
Console and USB-C moved to x=192 and the four LEDs to x=202..217 (offsets UNVERIFIED; they overlapped the SFP28 cages at x=164); the brand strip sits higher so it no longer touches the top jack row.
