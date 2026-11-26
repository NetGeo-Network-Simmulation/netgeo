# Cisco ASR 9006 (routers:cisco-asr9006-core)

GLB `frontend/public/3d/brands/cisco/asr9006.glb`, builder `build_asr9006`, spec `fidelity_spec.asr9006`.
Status key: V = vendor-primary source read; UNVERIFIED = authored visual cue. `fidelity: verified`.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 444.5 x 559 x 441 mm | V | https://www.cisco.com/c/en/us/td/docs/iosxr/asr9000/hardware-install/overview-reference/b-asr9k-overview-reference-guide.pdf | n/a |
| Form / software side | 10 RU modular chassis; IOS XR (`iosxr` dialect) | V | same | n/a |
| Cooling | Two field-replaceable fan trays with six fans each | V | same | tray positions measured from Figure 19 |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-24 | TenGigE0/0/0/0 .. TenGigE0/0/0/23 | A9K-24X10GE-1G-SE, 24 SFP/SFP+ cages | SFP-family envelope from the shared primitive; 10GE line-card type V | one row in LC0 slot at z=-80, x=-163.0 .. +163.6 | count/type V; order follows printed port order; positions measured | derived-from-official-images: ASR 9000 Overview Figure 19 (slot 2 = LC0) and Ethernet Line Card Installation Guide Figure 8 (24 cages); scale_factor=1.188 mm/px vertical, 1.114 mm/px horizontal on the rendered official drawings |
| 25-26 | MgmtEth0/RSP0/CPU0/0 .. MgmtEth0/RSP0/CPU0/1 | RSP5 dual-speed management RJ45 2x | generic 8P8C opening; 100/1000 Mbit V | RSP0 row at z=-160, x=-172.0/-152.0 | count/type V; cluster positions measured | derived-from-official-image: RSP5 front-panel figure, ASR 9000 Overview page 38 |
| 27-28 | MgmtEth0/RSP1/CPU0/0 .. MgmtEth0/RSP1/CPU0/1 | RSP5 dual-speed management RJ45 2x | generic 8P8C opening; 100/1000 Mbit V | RSP1 row at z=-120, x=-172.0/-152.0 | count/type V; cluster positions measured | same RSP5 figure |

The pack's interface names remain NetGeo's declared default-assembly convention. The chassis itself has no fixed data ports: these hooks sit on the installed LC0 and RSP5 faces.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Line cards | Four slots 2-5, `slot_lc0..lc3`; LC0 populated with A9K-24X10GE-1G-SE | V | measured from official slot-ID and line-card figures |
| RSPs | Slots 0-1, `slot_rsp0/rsp1`; two A9K-RSP5-SE | V | measured from official slot-ID and RSP5 figures |
| PSUs | Four hot-swap module positions in one front power shelf, `psu_bay_1..4` | count/hot-swap V | front x/z measured from Figure 19 |
| Fans | Two trays, FT0/FT1, six fans each, `fan_bay_1/2` | V | front x/z measured from Figure 19 |

## Hooks
`port_001..028`; link LEDs for the 24 SFP+ ports and link/activity LEDs for the four RSP management ports; `slot_lc0..lc3`, `slot_rsp0/rsp1`, `psu_bay_1..4`, `fan_bay_1/2`.

## Open items
- The pack keeps no default PSU module because Cisco does not state the module count in either V2 bundle.
- Rear cable-manager and cover protrusions are excluded from the 559 mm chassis envelope.
- Optional 21-inch and 23-inch adapters are not modelled.

## Official accessories
The ASR 9006 is a rack chassis, not a desktop unit. Cisco specifies a 19-inch default mounting width with optional 21-inch and 23-inch adapters; no separate desktop rack-kit asset was added.

## Measurement (official images, 26 Nov 2026)
The Overview and Reference Guide and Ethernet Line Card Installation Guide were stored under `.v14-data/datasheets/batch4/asr9006/` (ignored). Figure 19 fixes row order top-to-bottom as LC3, LC2, LC1, LC0, RSP1, RSP0; the line-card and RSP figures supply the connector order. Front row centres are separated by about 40 mm, with horizontal tolerance +/-1.5 mm from the line drawings.
