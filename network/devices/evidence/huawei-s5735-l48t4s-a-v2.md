# Huawei CloudEngine S5735-L48T4S-A-V2 (switches:huawei-s5735-l48t4s-a-v2)

GLB `frontend/public/3d/brands/huawei/s5735-l48t4s-a-v2.glb`, builder `_rollout('huawei-s5735')`, spec `fidelity_spec.huawei_s5735`.
Status key: V = vendor-primary source read; UNVERIFIED = authored visual cue. `fidelity: verified`.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 442 x 220 x 43.6 mm | V | https://e.huawei.com/marketingcloud/pep/asset/20000001/Material/3806582b8d6846818d595b690a272f06/M3T1A590N1221517521435349002/Huawei%20CloudEngine%20S5735-L-V2%20Series%20Switches%20Datasheet.pdf | n/a |
| Form / software side | 1 RU fixed; VRP (`vrp` dialect) | V | same | n/a |
| Cooling | One fan module, left-to-right airflow, no hot-swap bay or modelled fan grille | V count / UNVERIFIED position | support.huawei.com EDOC1100277349 |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-48 | GigabitEthernet1/0/1 .. GigabitEthernet1/0/48 | 48x GE RJ-45, four banks of six columns, two rows | generic 8P8C opening; 1000BASE-T V | odd top / even bottom; column centres -215.4 .. +145.3, z=+8.2/-8.2 | count/type V; order from Huawei numbering rule; positions measured | derived-from-official-image: exact-SKU datasheet front image, 383 x 63 px; scale_factor=1.231 mm/px (442 mm / 359 px) |
| 49-52 | GigabitEthernet1/0/49 .. GigabitEthernet1/0/52 | 4x GE SFP, 2x2 | SFP-family envelope from the shared primitive; 1000BASE-X type V | x=+167.5/+188.4, z=+8.2/-8.2 | count/type V; numbering derived; positions measured | same official image and scale_factor |

The front image shows no PoE, USB, management Ethernet or stack port on this non-PoE SKU. Console, MODE and PNP controls are not pack interfaces.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | Built-in fixed AC module, one input; `power_supply` note only, no modelled bay | V | rear inlet at the right V; exact offset UNVERIFIED |
| Fan | One fixed fan module | V | no fan bay |
| Slots | None; no pluggable power or line-card slot | V | n/a |

## Hooks
`port_001..052`; link/activity LEDs for the 48 RJ45 ports and single link LEDs for the four SFP ports. No PSU, fan or slot anchors are emitted because this SKU has none in the pack.

## Open items
- Rear inlet/ground-screw offsets and the ear stamping are not dimensioned in the vendor page.
- Brand colours and exact LED order remain authored cues.

## Official accessories
This is a 19-inch rack switch rather than a desktop SKU, so no separate vendor rack kit is required in the pack. The chassis ears are modelled as part of the rack envelope; Huawei's spare ear shape was not claimed.

## Measurement (official images, 26 Nov 2026)
The exact-SKU front raster was extracted from the official S5735-L-V2 datasheet and stored at `.v14-data/datasheets/batch4/s5735/hw-001.jpg` (ignored). Four banks of six two-row RJ45 columns and one 2x2 SFP bank are visible. Horizontal tolerance about +/-0.7 mm; vertical about +/-1.5 mm.

## 3D hole fix (RC19 follow-up)
The RJ45 columns are scaled 2 % (column 1 at x=-208, column 24 unchanged at +145.3) so the first jack stays inside the -221 mm panel edge (measured pitch +-1 mm).
