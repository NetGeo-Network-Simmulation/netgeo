# Juniper EX4400-48P (switches:juniper-ex4400-48p)

GLB `frontend/public/3d/brands/juniper/ex4400-48p.glb`, builder `_rollout('juniper-ex4400')`, spec `fidelity_spec.juniper_ex4400`.

Status key: V = vendor-primary source read; UNVERIFIED = not established by the cited source. X/Z offsets are millimetres from the front or rear panel centre.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 441.7 x 399 x 43.7 mm without modules | V | https://www.juniper.net/documentation/us/en/hardware/ex4400/ex4400.pdf | n/a (dimension) |
| Installed depth | 430 mm with one PSU and one fan module | V | same hardware guide, Table 21 | n/a (dimension) |
| Form | 1RU fixed switch | V | same | n/a |
| GLB envelope | 399.0 mm bare-chassis depth, 43.7 mm height | V (matches pack) | local GLB accessor bounds | n/a |

## Ports
Juniper documents RJ45 ports as 0 through 47, with even numbers on the upper row and odd numbers on the lower row.

| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-48 | ge-0/0/0 .. ge-0/0/47 | 10/100/1000BASE-T PoE-bt RJ45 48x | four measured six-column banks; z=+10.4/-10.4 | count/order V; position V-by-image | https://www.juniper.net/documentation/us/en/hardware/ex4400/ex4400.pdf page 43, Figure 25; scale_factor=0.5677 mm/px (441.7 mm / 778 px) |
| 49-50 | et-0/0/0, et-0/0/1 | 100GE QSFP28 2x | x=-137.8; z=+7.5/-7.5 | count/order V; position V-by-image | same hardware guide page 44, Figure 28; scale_factor=0.5054 mm/px (441.7 mm / 874 px) |
| 51 | me0 | 1GE RJ45 management | (-182.5, 0.0) | count/order V; position V-by-image | same rear figure; scale_factor=0.5054 mm/px |

The upper-row centrelines by bank are
`(-207.2,-193.0,-178.8,-164.6,-151.0,-136.8)`,
`(-117.5,-103.3,-90.7,-76.5,-62.3,-48.7)`,
`(-28.0,-14.4,-0.3,13.9,28.1,42.3)` and
`(61.4,75.6,89.3,103.5,117.7,131.9)` mm.

The split pack representation is `ge-0/0/0` plus `ge-0/0/1` through `ge-0/0/47`; together they preserve the vendor's complete 0-47 range.

Connector-standard drawings remain UNVERIFIED except for the shared SFP and RJ45 primitives.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU slots | two 1600 W AC slots, rear x=96.6 and 166.0 | count/type V; position V-by-image | hardware guide page 44, Figure 28; scale_factor=0.5054 mm/px |
| Fan slots | two fan-module slots, rear x=-99.0 and 9.2 | count V; position V-by-image | same rear figure |
| Extension module | one front slot at x=176, 76 x 34 mm visual envelope | count V; slot size UNVERIFIED | hardware guide page 43, Figure 27 |

## Hooks
`port_001..051` follow pack order from `ge-0/0/0` through `ge-0/0/47`, then `et-0/0/0`, `et-0/0/1` and `me0`. Every RJ45 has link/activity quads and QSFP28 ports have link quads. `psu_bay_1/2`, `fan_bay_1/2` and `slot_em` match the pack.

## Open items
- Module part number, fan/PSU LED colours and exact installed-depth choice remain UNVERIFIED.
- The pack previously numbered RJ45 as 1-48; it now follows Juniper's published 0-47 numbering.
- Vendor artwork and logos are not copied into the repository.

## Measurement (official images, 25 Nov 2026)
Hardware-guide pages 43-44 were rendered at 500 dpi. The front photo has a 778 px chassis width for 441.7 mm (`scale_factor=0.5677 mm/px`); the rear line drawing has 874 px for the same width (`scale_factor=0.5054 mm/px`). Printed labels 0-47 determined the even/odd row order. Tolerance is about +/-0.7 mm in X and +/-1.2 mm in Z.
