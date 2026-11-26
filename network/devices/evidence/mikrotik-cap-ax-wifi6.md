# MikroTik cAP ax (wireless-ap:mikrotik-cap-ax-wifi6)

GLB `frontend/public/3d/brands/mikrotik/cap-ax.glb`, builder `_rollout('cap-ax')`, spec
`fidelity_spec.cap_ax`.

Status key: V = vendor-primary source; UNVERIFIED = authored or inferred. Underside X/Y positions are millimetres
from the circular body centre.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 228 x 228 x 48 mm | V | https://cdn.mikrotik.com/web-assets/product_files/cAPax_240151.pdf | circular footprint: the published 228 mm diameter sets both width and depth; 48 mm is body thickness |
| Form / cooling | ceiling AP, internal antennas, passive, no rack ears | V | https://mikrotik.com/product/cap_ax | n/a |
| Software / role | RouterOS v7; CAPsMAN-capable AP with IPQ-6010 SoC | V | same source | n/a |

## Ports
| Ordinal | Pack ifname | Connector | Position | Status | position_source |
|---|---|---|---|---|---|
| 1 | radio-2g4 | integrated 2.4 GHz radio; no external data connector | virtual top anchor | count/type V; no physical position claim | https://cdn.mikrotik.com/web-assets/product_files/cAPax_240151.pdf |
| 2 | radio-5g | integrated 5 GHz radio; no external data connector | virtual top anchor | count/type V; no physical position claim | same source |
| 3 | eth0 | RJ45 GbE, PoE-in (printed ETH1) | (-8.8, -42.2) mm | count/type V; position V-by-image | official underside image `2249_hi_res.png`; scale_factor=0.05124 mm/px |
| 4 | eth1 | RJ45 GbE, passive PoE-out (printed ETH2) | (9.4, -42.2) mm | count/type V; position V-by-image | same image; scale_factor=0.05124 mm/px |

The pack's two radio entries are integrated radios, so their anchors carry `virtual: true`. Published radio count,
bands and standards are V; the pack's 574/1200 Mbps per-radio figures remain UNVERIFIED because this datasheet does
not print those rates.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | PoE-in 802.3af/at or DC jack; 48 V 0.95 A external adapter plus Gigabit PoE injector | V | https://cdn.mikrotik.com/web-assets/product_files/cAPax_240151.pdf |
| PSU/fans | external supply; passive; no removable PSU or fan | V | same source |
| Slots/modules | none published; integrated radios and antennas | V | same source |

## Hooks
`port_001=radio-2g4` and `port_002=radio-5g` are virtual radio anchors. `port_003=eth0` and
`port_004=eth1` sit on the measured underside pocket wall and each has link/activity LED hooks. There are no
modelled PSU/fan/module bays. The generated mark is outside the Apache-2.0 grant and is pruned from the tracked GLB.

## Open items
- The underside image is close-up and perspective-distorted. The rim is fitted as a 4449.22 px major-axis projection
  and the row uses the measured 0.4603 minor/major foreshortening ratio; positional tolerance is about +/-1.5 mm.
- LED colours and the exact shell seam are UNVERIFIED.

## Measurement (official images, 25 Nov 2026)
The 2500 x 2500 official underside image was inspected at native resolution. Fitting the visible outer rim gives
centre x=1258.77 px and a 4449.22 px major axis for the published 228 mm diameter:
`scale_factor=0.05124 mm/px`. RJ45 shield-component centres are x=1086.5 and 1441.5 px. The measured major/minor
axes are 4449.22/2048.72 px; the connector row at y=2020 px maps to 42.2 mm from the rim centre after correcting
that 0.4603 foreshortening ratio.
