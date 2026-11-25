# MikroTik LtAP LTE7 kit (cell-site:mikrotik-ltap-lte7-fwa)

GLB `frontend/public/3d/brands/mikrotik/ltap-lte7-kit.glb`, builder `_rollout('ltap')`, spec
`fidelity_spec.ltap`.

Status key: V = vendor-primary source; UNVERIFIED = authored or inferred. Front X/Z offsets are millimetres from
the body centre (+X right, +Z up).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 170 x 162 x 40 mm | V | https://cdn.mikrotik.com/web-assets/product_files/LtAPLTE7kit_260139.pdf | official front view fixes width/height; depth is the remaining orthographic body dimension |
| Form / cooling | outdoor IP54, passive, no rack ears | V | https://mikrotik.com/product/ltap_lte7_kit | n/a |
| Software / role | RouterOS v7; outdoor CPE/router with LTE and Wi-Fi radios | V | same source | n/a |

## Ports
| Ordinal | Pack ifname | Connector | Position | Status | position_source |
|---|---|---|---|---|---|
| 1 | lte1 | integrated LTE Cat-7 radio; no external data connector | virtual top anchor | count/type/speed V; no physical position claim | https://cdn.mikrotik.com/web-assets/product_files/LtAPLTE7kit_260139.pdf |
| 2 | wlan1 | integrated 2.4 GHz Wi-Fi 4 radio; no external data connector | virtual top anchor | count/type/speed V; no physical position claim | same source |
| 3 | ether1 | RJ45 GbE, passive PoE-in | (-15.8, -7.3) mm | count/type V; position V-by-image | official kit sheet at 300 dpi; scale_factor=0.10925 mm/px |

The pack's radio interfaces are integrated radios, so their `port_*` nodes carry `virtual: true` and do not claim
an RF connector location. The external GPS antenna socket and console are not pack interfaces and are not hook
ports. Their exact positions remain UNVERIFIED.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | one external 24 V 1.2 A adapter; DC jack, passive PoE-in and automotive input | V | https://cdn.mikrotik.com/web-assets/product_files/LtAPLTE7kit_260139.pdf |
| PSU/fans | external supply; passively cooled; no removable PSU or fan | V | same source and https://mikrotik.com/product/ltap_lte7_kit |
| Expansion | two MiniPCIe slots, three MiniSIM slots, one USB-A | V | https://mikrotik.com/product/ltap_lte7_kit |

The two MiniPCIe slots and three SIM slots are preserved in the pack's `capacity` block. Their internal positions
are not published and no slot anchor is emitted.

## Hooks
`port_001=lte1` and `port_002=wlan1` are virtual radio anchors; `port_003=ether1` is the measured physical RJ45
and has link/activity LED hooks. There are no modelled PSU/fan/module bays. The generated mark is outside the
Apache-2.0 grant and is pruned from the tracked GLB.

## Open items
- The integrated radios have no externally visible data connector, so their anchors intentionally carry no
  position claim.
- SIM numbering and the exact GPS/console offsets are visible in official photography but are not pack interfaces.

## Measurement (official images, 25 Nov 2026)
Datasheet page 1 was rendered at 300 dpi (2481 x 3508) and inspected at native resolution. The 170 mm body
spans x=462..2018 px, 1556 px: `scale_factor=0.10925 mm/px`. The ETH1 opening centre is x=1095.5 px against body
centre x=1240 px, giving x=-15.8 mm. Its row centre is y=1714 px against the 40 mm body centre near y=1647 px,
giving z=-7.3 mm.
