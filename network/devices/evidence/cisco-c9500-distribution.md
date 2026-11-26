# Cisco Catalyst 9500-32C (switches:cisco-c9500-distribution)

GLB `frontend/public/3d/brands/cisco/c9500-32c.glb`, builder `_rollout('c9500')`, spec `fidelity_spec.c9500`.
Status key: V = vendor-primary source read; UNVERIFIED = authored visual cue. `fidelity: verified`.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 444.5 x 538.5 x 43.9 mm | V | https://www.cisco.com/c/en/us/products/collateral/switches/catalyst-9500-series-switches/nb-06-cat9500-ser-data-sheet-cte-en.html | n/a |
| Form / software side | 1 RU fixed; IOS XE (`ios` dialect) | V | same | n/a |
| Cooling | One C9K-T2-FANTRAY, five field-replaceable fans, front-to-back | V | same | size and exact rear seating UNVERIFIED |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-32 | HundredGigE1/0/1 .. HundredGigE1/0/32 | 32 logical 40/100GE ports at 16 QSFP28 2x1 carrier columns | QSFP28 product type V; cage drawing standardized as a shared generic QSFP envelope, not a dimensional vendor CAD claim | odd top / even bottom; column centres -168.8 .. 203.9, z=+8.2/-8.2 | count and printed order V; positions measured | derived-from-official-image: https://www.cisco.com/c/en/us/products/collateral/switches/catalyst-9500-series-switches/nb-06-cat9500-ser-data-sheet-cte-en.docx/_jcr_content/renditions/nb-06-cat9500-ser-data-sheet-cte-en_2.png (Figure 3, 1800 x 176 px); scale_factor=0.2527 mm/px (444.5 mm / 1759 px body) |

The front image prints 1-32. The model emits one `port_NNN` hook per pack interface in that order. Management/console/USB connectors are not pack data ports and have no hooks.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU bays | 2 rear bays, 1+1, AC or DC; `psu_bay_1/2` | count, rating and hot-swap V | rear x/z UNVERIFIED |
| Fan | `C9K-T2-FANTRAY`, five fans; `fan_bay_1` models the tray seat | inventory V | rear x/z UNVERIFIED |

## Hooks
`port_001..032`, `led_pNNN_link` with the shared SFP-style LED scheme, `psu_bay_1/2`, `fan_bay_1`. No button or chassis-status LED geometry is asserted.

## Open items
- Rear PSU/fan positions and connector offsets remain UNVERIFIED; they are not claimed as measured.
- The shared QSFP cage primitive is a standards envelope, not Cisco manufacturing CAD.

## Measurement (official images, 26 Nov 2026)
Official Figure 3 downloaded to `.v14-data/datasheets/batch4/c9500/front.png` (ignored). Scale reference is the V 444.5 mm body width. Sixteen 75 px carrier openings were detected at x=210..1759 px; their upper/lower cage pairs and the printed odd/even sequence give the 32 hook centres. Horizontal pitch is about 24.8 mm; tolerance about +/-0.7 mm x and +/-1.5 mm z.
