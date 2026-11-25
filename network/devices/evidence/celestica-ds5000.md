# Celestica DS5000 (switches:celestica-ds5000)

GLB `frontend/public/3d/brands/celestica/ds5000.glb`, builder `_rollout('celestica-ds5000')`, spec `fidelity_spec.celestica_ds5000`.

Status key: V = vendor-primary source read; UNVERIFIED = not established by the cited source. X/Z offsets are millimetres from the front or rear panel centre.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| H x W x D | 87 x 438.5 x 750 mm | V | https://www.celestica.com/uploadedFiles/Site/our-expertise/hardware-platform-solutions/networking/networking-list/cls_datasheet_DS5000.pdf | n/a (dimension) |
| Form | 2RU rack-mount | V | same datasheet | n/a (dimension) |
| GLB envelope | 750.0 mm depth, 87.0 mm height | V (matches pack) | local GLB accessor bounds | n/a |

## Ports
The guide labels the OSFP groups 1-4, 33-36 and 61-64 and identifies all 64 numbered positions. Ports are column-major: four vertically stacked ports per column.

| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-64 | Ethernet1 .. Ethernet64 | 800GE OSFP 64x | 16 measured columns x=-140.7..125.4; four rows z=+20.0,+7.0,-7.0,-20.0 | count/order V; position V-by-image | https://www.celestica.com/uploadedFiles/Site/our-expertise/hardware-platform-solutions/celestica-documentation-portal/DS5000_installation_guide_v1.pdf page 6, Figure 1; scale_factor=0.1135 mm/px (438.5 mm / 3862 px) |
| 65-66 | sfp28-1, sfp28-2 | 25GE SFP28 2x | x=144.9; z=+8.0/-8.0 | count/order V; position V-by-image | same front view; scale_factor=0.1135 mm/px |
| 67 | mgmt | 1GE RJ45 management | (171.0, 0.0) | count V; position V-by-image | same front view |

The 16 OSFP column centres are `-140.7,-122.9,-105.2,-87.5,-69.7,-52.0,-34.3,-16.5,1.2,19.0,36.7,54.4,72.2,89.9,107.6,125.4` mm. Each column carries ports N through N+3 vertically.

Connector-standard drawings remain UNVERIFIED; count, order and positions are taken from the labelled vendor view.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU slots | four hot-swap 2000 W bays: PSU3/4 stacked at rear x=-99.2, PSU1/2 stacked at x=152.9, z=+21/-21 | count/rating/hot-swap V; position V-by-image | guide page 6, Figure 2; scale_factor=0.1135 mm/px |
| Fan slots | three hot-swap fan modules at rear x=-47.3,20.9,89.1 | count/hot-swap V; position V-by-image | same rear view |

## Hooks
`port_001..067` follow pack order: 64 OSFP, two SFP28 and one management RJ45. The column-major OSFP order now matches the printed 1-4 vertical groups through 61-64. `psu_bay_1..4` and `fan_bay_1..3` match the seven pack slots.

## Open items
- Management/console/USB labels are visible, but their exact CLI names remain UNVERIFIED.
- Rear module X positions are read from a perspective photograph and have about +/-2 mm tolerance; front sockets use the flat labelled panel.
- Vendor artwork and logos are not copied into the repository.

## Measurement (official images, 25 Nov 2026)
Installation-guide page 6 was rendered at 500 dpi. Figure 1 provides the flat labelled front and Figure 2 the rear FRU sequence. The front shell spans 3862 px for the V 438.5 mm width (`scale_factor=0.1135 mm/px`). The red vendor labels 1-4, 33-36 and 61-64 anchor the column-major grid and its pitch.
