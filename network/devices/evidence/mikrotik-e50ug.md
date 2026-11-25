# MikroTik hEX refresh E50UG (routers:mikrotik-e50ug)

GLB `frontend/public/3d/brands/mikrotik/e50ug.glb`, builder `_rollout('mikrotik-e50ug')`, spec
`fidelity_spec.mikrotik_e50ug`.

Status key: V = vendor-primary source; UNVERIFIED = authored or inferred. X/Z offsets are millimetres from the
front-face centre (+X right, +Z up).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 113 x 89 x 28 mm | V | https://cdn.mikrotik.com/web-assets/product_files/E50UG_241013.pdf | official front view fixes width/height axes; depth is the remaining orthographic body dimension |
| Mount | desktop or wall, passive cooling, no rack ears | V | https://manual.mikrotik.com/hardware/hex-refresh/ | n/a |
| Software / role | RouterOS v7; EN7523 switch chip inside a router SKU | V | https://mikrotik.com/product/hex_2024 | n/a |

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1 | ether1 | RJ45 GbE, passive PoE-in | (-13.3, -1.3) | count/type V; position V-by-image | official E50UG datasheet front photograph; scale_factor=0.06377 mm/px |
| 2 | ether2 | RJ45 GbE | (0.7, -1.3) | count/type V; position V-by-image | same image; scale_factor=0.06377 mm/px |
| 3 | ether3 | RJ45 GbE | (14.9, -1.3) | count/type V; position V-by-image | same image; scale_factor=0.06377 mm/px |
| 4 | ether4 | RJ45 GbE | (29.0, -1.3) | count/type V; position V-by-image | same image; scale_factor=0.06377 mm/px |
| 5 | ether5 | RJ45 GbE | (43.0, -1.3) | count/type V; position V-by-image | same image; scale_factor=0.06377 mm/px |

The USB-A port and power/reset/PWR controls are not pack interfaces. Their front-face centres are measured from the
same image; connector colours and LED states remain UNVERIFIED.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | one external 24 V 0.38 A adapter; DC jack or passive PoE-in | V | https://cdn.mikrotik.com/web-assets/product_files/E50UG_241013.pdf |
| PSU/fan slots | none; passive case with no removable power supply or fan | V | same source |
| Expansion | no microSD; one USB-A | V | same source |

## Hooks
`port_001..port_005` follow pack order `ether1..ether5`; each RJ45 has link and activity LED hooks. There are no
pack PSU, fan or module slots, so no bay anchors are emitted. The generated mark is outside the Apache-2.0 grant and
is pruned from the tracked GLB.

## Open items
- The rear mode-button offset is visible only in other official views and is not claimed by this front-panel model.
- The hero photograph has slight perspective; measured X tolerance is about +/-0.5 mm and Z about +/-0.3 mm.

## Measurement (official images, 25 Nov 2026)
The embedded 1957 x 1035 front photograph on datasheet page 2 was inspected at native resolution. Its front-face
span is x=90..1861 px, 1772 px for the published 113 mm width: `scale_factor=0.06377 mm/px`. The five dark RJ45
opening centres are x=767.5, 986.5, 1209, 1429.5 and 1649 px; the face centre is x=975.5 px. The opening row centre
is y=655.5 px against a front-face vertical centre near y=635.5 px, giving z=-1.3 mm.
