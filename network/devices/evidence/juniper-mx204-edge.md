# Juniper MX204 (routers:juniper-mx204-edge)

GLB `frontend/public/3d/brands/juniper/mx204.glb`, builder `_rollout('mx204')`, spec `fidelity_spec.mx204`.

Status key: V = read from a vendor-primary source; UNVERIFIED = authored or inferred. X/Z offsets are millimetres
from the panel centre (+X right, +Z up).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| Body W x D x H | 447 x 470 x 43.7 mm | V | https://apps.juniper.net/hct/product/MX204/hwspecs (17.6 in chassis width, 18.5 in depth, 1.72 in height) | n/a (dimension) |
| Mounting width | 482.6 mm / 19 in with rack ears | V | https://www.juniper.net/documentation/us/en/hardware/mx204/mx204.pdf | n/a (dimension) |

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-4 | et-0/0/1 .. et-0/0/4 | 4 x QSFP28 in one row | x=-165.9,-147.2,-128.5,-110.0; z=-12.0 | count/type/order V; positions V-by-image | derived-from-official-image: https://www.juniper.net/documentation/us/en/hardware/mx204/mx204.pdf, Figure 42; scale_factor=0.3283 mm/px |
| 5-12 | xe-0/1/1 .. xe-0/1/8 | 8 x SFP+ in two rows of four | columns x=-88.1,-73.0,-57.6,-42.2; rows z=+2.5/-12.0 | count/type/order V; positions V-by-image | same Figure 42; scale_factor=0.3283 mm/px |

The MGMT, BITS, CON, ToD, USB, clock and status/control cluster are to the right of the SFP+ bank. Connector
inventory is V; the exact centre positions of BITS/ToD/clock connectors and the fine LED labels are UNVERIFIED.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power supplies | 2 hot-swappable 1+1 PSU bays, rear right | count/hot-swap V; positions V-by-image | Juniper hardware guide, Figure 3; scale_factor=0.3283 mm/px |
| Fan modules | 3 hot-swappable FRUs, rear left/centre, numbered 0-2 | count/hot-swap V; positions V-by-image | same rear figure; scale_factor=0.3283 mm/px |

## Hooks
`port_001..004` follow the pack QSFP order; `port_005..012` follow the SFP order. Every port has a link LED.
`psu_bay_1/2` and `fan_bay_1..3` match the pack's slots. The front control-kit parts are drawn but are not pack
interface ordinals.

## Open items
- The hardware-guide line drawing is not a mechanical dimension sheet. Port X positions are derived by scaling the
  482.6 mm ear span; tolerance is about +/-0.5 mm horizontally and +/-0.8 mm vertically.
- The model retains a 447 mm body and extends to the 19-inch ear envelope as shown in the guide. Front connector colour
  and LED state are UNVERIFIED.

## Measurement (official images, 25 Nov 2026)
Figure 42 on printed page 101 of the official MX204 hardware guide was extracted at 1501 x 426 px. Its 1470 px outer
panel span maps to the V 482.6 mm 19-inch mounting width, giving `scale_factor=0.3283 mm/px`. The measured QSFP cage
centres are x=245, 302, 359 and 415.5 px. The measured SFP+ column centres are x=482, 528, 575 and 622 px with two
vertical rows. Figure 3 supplies the rear order: three fans on the left/centre and two PSUs on the right. The old
centred one-row SFP/QSFPs spacing and mirrored rear FRU positions were replaced.
