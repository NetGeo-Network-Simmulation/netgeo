# Cisco Nexus 93180YC-FX3 (switches:cisco-n9k-c93180yc-fx3-leaf)

GLB `frontend/public/3d/brands/cisco/n93180yc-fx3.glb`, builder `_rollout('cisco-n93180yc-fx3')`, spec `fidelity_spec.cisco_n93180yc_fx3`.
Status key: V = vendor-primary source read; UNVERIFIED = authored visual cue. `fidelity: verified`.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 439 x 496 x 44 mm | V | https://www.cisco.com/c/en/us/td/docs/dcn/hw/nx-os/nexus9000/93180yc-fx3/cisco-nexus-93180yc-fx3-nx-os-mode-switch-hardware-installation-guide.pdf | n/a |
| Form / software side | 1 RU fixed; NX-OS mode (`nxos` dialect) | V | same | n/a |
| Cooling | Four hot-swap fan modules, numbered left-to-right | V | same | rear x/z UNVERIFIED |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-48 | Ethernet1/1 .. Ethernet1/48 | SFP28 48x, two rows | SFP-family envelope from the shared primitive; SFP28 optical standard is not asserted | odd top / even bottom across 24 measured columns x=-196.4 .. +135.8 | count/order/type V; positions measured | derived-from-official-image: hardware guide front drawing, 715 x 164 px; scale_factor=0.6307 mm/px (439 mm / 696 px body) |
| 49-54 | Ethernet1/49 .. Ethernet1/54 | QSFP28 6x, two rows | QSFP product type V; generic cage envelope | odd top / even bottom at x=+155.8, +178.5, +201.2, z=+8.2/-8.2 | count/order/type V; positions measured | same official image and scale_factor |
| 55 | mgmt0 | RJ-45 management | generic 8P8C opening | rear (-45, 0) | count/type V; position UNVERIFIED | rear hardware-guide view only; treated as an authored rear cue |

The official front labels are 1-54: ports 1-48 are the 24 SFP28 columns (odd upper, even lower), and 49-54 are the three QSFP28 columns. Management is placed on the power-supply side.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSUs | 2 hot-swap 1+1 bays; 650 W AC, 930 W DC or 1200 W HVAC/HVDC options; `psu_bay_1/2` | V | rear x/z UNVERIFIED |
| Fans | 4 hot-swap fan modules; `fan_bay_1..4` | V | rear x/z UNVERIFIED |

## Hooks
`port_001..055`, `led_pNNN_link` for all ports, `led_sys_status`, `psu_bay_1/2`, `fan_bay_1..4`. Physical LED behaviour is not claimed beyond the measured connector locations.

## Open items
- The rear panel has no dimensioned drawing; PSU, fan and management anchors remain UNVERIFIED.
- Port type does not imply a statement about the vendor's cage manufacturing tolerances.

## Measurement (official images, 26 Nov 2026)
The 68-page NX-OS Hardware Installation Guide was downloaded to `.v14-data/datasheets/batch4/n93180/hig.pdf` (ignored). Its front drawing shows 24 two-row SFP28 columns and three two-row QSFP28 columns. Cage edges were read at x=31..688 px; the 439 mm body is 696 px wide. Horizontal tolerance about +/-0.7 mm, vertical about +/-1.5 mm.
