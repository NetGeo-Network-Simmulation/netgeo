# Huawei SmartAX MA5800-X2 (olt:huawei-ma5800-x2)

GLB `frontend/public/3d/brands/huawei/ma5800-x2.glb`, builder `build_stacked_olt`, spec `fidelity_spec.huawei_ma5800_x2`.
Status key: V = vendor-primary source read; UNVERIFIED = authored visual cue. `fidelity: verified`.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 442 x 268.7 x 88.1 mm excluding ears; IEC width 482.6 mm, ETSI 535 mm | V | https://e.huawei.com/en/products/optical-access/ma5800 | n/a |
| Form / software side | 2 RU modular OLT; VRP (`vrp` dialect) | V | same | n/a |
| Card arrangement | Control slots 3-4 side by side on top; service slots 1-2 stacked below | V | official MA5800-X2 front image | measured |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-16 | gpon0/1/0 .. gpon0/1/15 | H901GPHF 16x GPON SFP cages | SFP-family opening from the shared primitive; GPON type V | one row in svc1, x=-141.0 .. +141.0, z=-7.0 | count V; default assembly V; positions measured | derived-from-official-image: https://e-file.huawei.com/marketingcloud/pep/asset/2000000101/images/products/optical-access/ma5800/overview-2.png (848 x 450 px); scale_factor=1.061 mm/px vertical, 1.130 mm/px horizontal |
| 17-24 | xgs0/2/0 .. xgs0/2/7 | H901TWED 8x XGS-PON SFP cages | SFP-family opening; XGS-PON type V | one row in svc2, x=-144.0 .. +143.7, z=-33.0 | count V; default assembly V; positions measured | same official image |
| 25-28 | 10ge0/3/0 .. 10ge0/3/3 | H901MPSC uplink SFP+ 4x | SFP-family opening; 10GE type V | top-left control card, x=-145.0 .. -73.0, z=24.0 | count/type V; positions measured | same official image |
| 29-32 | 10ge0/4/0 .. 10ge0/4/3 | H901MPSC uplink SFP+ 4x | SFP-family opening; 10GE type V | top-right control card, x=15.0 .. +87.0, z=24.0 | count/type V; positions measured | same official image |

The pack's representative default assembly is retained: two H901MPSC control boards, H901GPHF in svc1, H901TWED in svc2 and H901FMSA fan. No standard factory card population is claimed.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Service slots | `slot_svc1`, `slot_svc2` in two stacked rows | V | measured from official front image |
| Control slots | `slot_ctl1`, `slot_ctl2` side by side in the upper row | V | measured from official front image |
| PSU | One power-board slot 0, DC or AC variant; `psu_bay_1` | V; default module intentionally empty | rear x/z UNVERIFIED |
| Fan | One H901FMSA fan board; `fan_bay_1` | V | rear x/z UNVERIFIED |
| Hot swap | Control, service, power and fan boards support hot swap | V | Huawei MA5800 product page |

## Hooks
`port_001..032`, all with SFP-style link LEDs; `slot_svc1/2`, `slot_ctl1/2`, `psu_bay_1`, `fan_bay_1`.

## Open items
- Rear power/fan seating and LED names are not dimensioned in the front image and remain UNVERIFIED.
- The power-board default remains empty because X2 ships with either H901PISA or H901PISB by order option.

## Official accessories
IEC 482.6 mm and ETSI 535 mm mounting ears are official chassis options. No desktop conversion rack kit applies to this rack chassis; no accessory mesh was added.

## Measurement (official images, 26 Nov 2026)
The official X2 front image was stored at `.v14-data/datasheets/batch4/ma5800/overview-2.png` (ignored). The control row and two stacked service rows were measured against the V 442 x 88.1 mm front envelope. Horizontal tolerance about +/-1.2 mm and vertical about +/-1.0 mm.
- Port numbering is 0-based as on the device CLI (Huawei frame/slot/port, e.g. `interface gpon 0/1` port 0-15); corrected by the leader on 26 Nov.
