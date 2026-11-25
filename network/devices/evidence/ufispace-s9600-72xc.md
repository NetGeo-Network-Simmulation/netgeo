# UfiSpace S9600-72XC (routers:ufispace-s9600-72xc)

GLB `frontend/public/3d/brands/ufispace/s9600-72xc.glb`, builder `_rollout('ufispace-s9600')`, spec `fidelity_spec.ufispace_s9600`.

Status key: V = vendor-primary source read; UNVERIFIED = not established by the cited source. X/Z offsets are millimetres from the front or rear panel centre.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 436 x 609.6 x 87.7 mm | V | https://www.ufispace.com/files/1g/UfiSpace-S9600-72XC-Hardware-Installation-Guide.pdf | n/a (dimension) |
| Form | 2RU rack-mount router | V | same guide | n/a |
| GLB envelope | 609.6 mm depth, 87.7 mm height | V (matches pack) | local GLB accessor bounds | n/a |

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-64 | 0 .. 63 | 25GE SFP28 64x | four labelled rows at z=+20.4,+7.0,-7.4,-20.8; 16 measured columns x=-166.7..67.3 | count/order V; position V-by-image | guide Figure 8, page 9; scale_factor=0.1269 mm/px (436 mm / 3435 px) |
| 65-72 | 64 .. 71 | 100GE QSFP28 8x | two columns x=88.1,111.1; four rows z=+17.0,+5.7,-5.7,-17.0 | count/order V; position V-by-image | same labelled figure; scale_factor=0.1269 mm/px |

The SFP28 column centres are `-166.7,-151.1,-135.5,-119.9,-104.3,-88.7,-73.1,-57.4,-41.8,-26.2,-10.6,5.0,20.6,36.2,51.8,67.3` mm. Printed labels 0-63 make the four-row order V-by-image.
The expanded QSFP28 pack labels are 64, 65, 66, 67, 68, 69, 70 and 71.

Connector-standard drawings remain UNVERIFIED; counts, media, labels and positions are from the official figure.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU slots | two hot-swap FRUs, stacked at rear x=156 and z=+23/-23 | count V; rear position V-by-image | guide pages 7-9 and Figure 4; scale_factor=0.1400 mm/px (436 mm / 3114 px) |
| Fan slots | four hot-swap FRUs, rear x=-125,-50,25,100 | count V; rear position V-by-image | same rear photo |
| Module envelopes | PSU 50.5 x 321 x 39.9 mm; fan 81 x 113 x 81.5 mm | V | guide component table |

## Hooks
`port_001..072` follow the labelled front order 0-71. SFP28 and QSFP28 ports each have a link LED. `psu_bay_1/2` and `fan_bay_1..4` match the four pack FRU slots. Management, console and USB sockets are visible but are not pack network interfaces.

## Open items
- Rear module centres are read from a perspective photograph, so X tolerance is about +/-5 mm; the front labelled panel is about +/-0.7 mm.
- PSU/fan LED colours and management-port link palette remain UNVERIFIED.
- The pack's compact range notation was expanded into the exact 0-71 labels so hook names and gate checks are unambiguous.
- Vendor artwork and logos are not copied into the repository.

## Measurement (official images, 25 Nov 2026)
Guide Figure 8 was rendered at 500 dpi. Its front shell spans 3435 px for 436 mm (`scale_factor=0.1269 mm/px`), and the four rows and 16+2 columns were measured from the labelled sockets. Figure 4's rear view was used for the FRU layout with an approximate 0.1400 mm/px horizontal scale.
