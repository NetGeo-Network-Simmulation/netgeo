# Cisco C8235-E-G2 Secure Router (routers:cisco-c8235-e-g2-access)

GLB `frontend/public/3d/brands/cisco/c8235-e-g2.glb`, builder `_rollout('c8235')`, spec `fidelity_spec.c8235`.
Status key: V = vendor-primary source read; UNVERIFIED = authored visual cue. `fidelity: verified`.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 438.2 x 300 x 43.9 mm | V | https://www.cisco.com/c/dam/en/us/products/collateral/routers/secure-routers/8200-series-secure-routers-ds.pdf | n/a |
| Form / software side | 1 RU modular; IOS XE (`ios` dialect) | V | same | n/a |
| Cooling | Two default fan assemblies, optional third NEBS fan; front-to-back | V | same | grille offsets UNVERIFIED |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-2 | TwoPointFiveGigE0/0/1 .. TwoPointFiveGigE0/0/2 | 2.5GE RJ-45 2x | generic 8P8C opening; 2.5GBASE-T speed V | x=-147.3, -126.6; z=0 | count/order/type V; positions measured | derived-from-official-image: datasheet Figure 1, 1043 x 347 px; scale_factor=0.4588 mm/px (438.2 mm / 955 px) |
| 3-4 | GigabitEthernet0/0/1-sfp .. GigabitEthernet0/0/2-sfp | 1/10GE SFP+ 2x | SFP-family envelope from the shared primitive; 10GE product type V | x=-98.4, -68.1; z=0 | count/order/type V; positions measured | same official image and scale_factor |

The pack order follows Cisco's labelled front callout: the 2.5GE pair precedes the SFP+ pair. Management, console, USB, NIM and PIM are separate hardware and do not receive pack port hooks.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | 140 W fixed internal AC; optional external 150 W AC-DC/DC-DC secondary | V | external input at rear x/z UNVERIFIED |
| Fans | 2 internal default, optional third; no hot-swap bays | V | UNVERIFIED |
| Slots | One NIM and one PIM front slot; `slot_nim0`, `slot_pim0` | V | slot face width/height measured from Figure 1 within about +/-2 mm |

## Hooks
`port_001..004`, `led_pNNN_*`, `led_sys_status`, `slot_nim0`, `slot_pim0`. NIM/PIM payload ports are supplied by module records rather than fabricating unknown child port positions.

## Open items
- The exact fan and rear power-connector offsets are not dimensioned and remain UNVERIFIED.
- Blank faceplate lettering is generated, not copied from Cisco artwork.

## Official accessories
Cisco's ordering guide specifies the default 19-inch rack-mount kit `C8200-RM-19-1R`; wall mount `C8200-WM-1R` is optional. No accessory mesh is included in this device model.

## Measurement (official images, 26 Nov 2026)
The current 8200 Series datasheet was downloaded to `.v14-data/datasheets/batch4/c8235/datasheet.pdf` (ignored) and its ordering guide to `.v14-data/datasheets/batch4/c8235/order-guide.pdf`. Figure 1 gives the labelled front face; x centres were read from the connector frames and scaled on the V body width. Tolerance about +/-0.7 mm x and +/-1.5 mm z.
