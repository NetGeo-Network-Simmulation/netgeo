# Huawei MA5800-X7 (olt:huawei-ma5800-x7-chassis)

GLB `frontend/public/3d/brands/huawei/ma5800-x7.glb`, builder `build_stacked_olt`, spec `fidelity_spec.huawei_ma5800_x7`.
Status key: V = vendor-primary source read; UNVERIFIED = authored visual cue. `fidelity: verified`.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 442 x 268.7 x 263.9 mm excluding ears; IEC width 482.6 mm, ETSI 535 mm | V | https://e.huawei.com/en/products/optical-access/ma5800 | n/a |
| Form / software side | 6 RU modular OLT; VRP (`vrp` dialect) | V | same | n/a |
| Card arrangement | Universal slot 0 on top; service slots 1-7 in seven rows; control slots 8-9 at the bottom | V | official MA5800-X7 front image | measured |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-16 | gpon0/1/0 .. gpon0/1/15 | H901GPHF 16x GPON SFP cages | SFP-family opening; GPON type V | one row in svc1, x=-141.0 .. +141.0, z=70.0 | count/type V; default assembly V; positions measured | derived-from-official-image: https://e-file.huawei.com/marketingcloud/pep/asset/2000000101/images/products/optical-access/ma5800/overview-3.png (848 x 450 px); scale_factor=1.30 mm/px from the 442 mm body |
| 17-24 | xgs0/2/0 .. xgs0/2/7 | H901TWED 8x XGS-PON SFP cages | SFP-family opening; XGS-PON type V | one row in svc2, x=-126.0 .. +126.0, z=46.0 | count/type V; default assembly V; positions measured | same official image |
| 25-28 | 10ge0/8/0 .. 10ge0/8/3 | H901MPLB uplink SFP+ 4x | SFP-family opening; 10GE type V | ctl1 row, x=-119.0 .. -59.0, z=-98.0 | count/type V; positions measured | same official image |
| 29-32 | 10ge0/9/0 .. 10ge0/9/3 | H901MPLB uplink SFP+ 4x | SFP-family opening; 10GE type V | ctl2 row, x=-119.0 .. -59.0, z=-120.0 | count/type V; positions measured | same official image |

The pack keeps its representative default assembly: two H901MPLB control boards, H901GPHF in svc1, H901TWED in svc2, H901PILA in both power slots and H901FMMA fan. It does not claim a standard factory population.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Universal slot | `slot_gpio` in top row (slot 0) | V | measured from official front image |
| Service slots | `slot_svc1..svc7`, one per stacked row (slots 1-7) | V | measured from official front image |
| Control slots | `slot_ctl1/2`, bottom two rows (slots 8-9) | V | measured from official front image |
| PSUs | Two H901PILA DC power-board positions, `psu_bay_1/2` | V count/type | rear x/z UNVERIFIED |
| Fan | One H901FMMA board, `fan_bay_1` | V | rear x/z UNVERIFIED |
| Hot swap | Control, service, power and fan boards support hot swap | V | Huawei MA5800 product page |

## Hooks
`port_001..032`; SFP-style link LEDs for every port; `slot_gpio`, `slot_svc1..svc7`, `slot_ctl1/2`, `psu_bay_1/2`, `fan_bay_1`.

## Open items
- Rear PSU/fan positions and chassis LEDs are not dimensioned in the available vendor front image.
- The default assembly is representative; Huawei publishes configurable card and power-board choices.

## Official accessories
IEC 482.6 mm and ETSI 535 mm mounting ears are official chassis options. No desktop conversion rack kit applies to this rack chassis; no accessory mesh was added.

## Measurement (official images, 26 Nov 2026)
The official X7 front image was stored at `.v14-data/datasheets/batch4/ma5800/overview-3.png` (ignored). The single top universal row, seven stacked service rows and two bottom control rows were measured against the V 442 x 263.9 mm front envelope. Horizontal tolerance about +/-1.5 mm and row-position tolerance about +/-1.2 mm.
- Port numbering is 0-based as on the device CLI (Huawei frame/slot/port, e.g. `interface gpon 0/1` port 0-15); corrected by the leader on 26 Nov.
