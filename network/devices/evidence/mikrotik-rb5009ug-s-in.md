# MikroTik RB5009UG+S+IN (routers:mikrotik-rb5009ug-s-in)

GLB `frontend/public/3d/brands/mikrotik/rb5009ug-s-in.glb`, builder `_rollout('rb5009')`, spec `fidelity_spec.rb5009`.

Status key: V = read from a vendor-primary source; UNVERIFIED = authored or inferred. X/Z offsets are millimetres
from the chassis centre (+X right, +Z up).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 220 x 125 x 22 mm | V | https://cdn.mikrotik.com/web-assets/product_files/RB5009UGSIN_250413.pdf (product table) | n/a (dimension) |
| Mount | body shown alone; optional K-79 carrier supports four units in 1U | V for body and K-79 option | https://mikrotik.com/product/rb5009_mount | n/a (dimension) |

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1 | sfp-sfpplus1 | SFP+ 10G cage | (-72.1, 0.0) | count/type V; position V-by-image | derived-from-official-image: https://cdn.mikrotik.com/web-assets/rb_images/2065_hi_res.png; scale_factor=0.2052 mm/px |
| 2 | ether1 | RJ45 2.5G, first bank | (-39.6, 0.0) | count/type V; position V-by-image | same image; scale_factor=0.2052 mm/px |
| 3 | ether2 | RJ45 GE, first bank | (-27.3, 0.0) | count/type V; position V-by-image | same image; scale_factor=0.2052 mm/px |
| 4 | ether3 | RJ45 GE, first bank | (-14.4, 0.0) | count/type V; position V-by-image | same image; scale_factor=0.2052 mm/px |
| 5 | ether4 | RJ45 GE, first bank | (-1.8, 0.0) | count/type V; position V-by-image | same image; scale_factor=0.2052 mm/px |
| 6 | ether5 | RJ45 GE, second bank | (30.6, 0.0) | count/type V; position V-by-image | same image; scale_factor=0.2052 mm/px |
| 7 | ether6 | RJ45 GE, second bank | (43.2, 0.0) | count/type V; position V-by-image | same image; scale_factor=0.2052 mm/px |
| 8 | ether7 | RJ45 GE, second bank | (56.1, 0.0) | count/type V; position V-by-image | same image; scale_factor=0.2052 mm/px |
| 9 | ether8 | RJ45 GE, second bank | (68.6, 0.0) | count/type V; position V-by-image | same image; scale_factor=0.2052 mm/px |

The single full-size USB 3.0 Type-A port sits at image-derived x=-59.0 mm. RESET, the terminal block and LEDs are
present but are not pack Ethernet interfaces. Their Z and the exact front-plane contour are UNVERIFIED.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | external 24 V adapter, passive PoE on Ethernet 1, or DC terminal | V inventory | https://mikrotik.com/product/rb5009ug_s_in |
| PSU/fan slots | none; the enclosure is the passive heat sink | V inventory | same product page |

## Hooks
`port_001` is `sfp-sfpplus1`; `port_002..009` follow pack order `ether1..ether8`. Every port has a link LED and the
RJ45s also have activity hooks. There are no pack PSU/fan slots. LED colours and RESET button action remain UNVERIFIED.

## Open items
- The supplied gallery view is a three-quarter perspective image. X centres use the published body width and the
  front panel's projected side edges; tolerance is about +/-1 mm.
- The optional K-79 carrier dimensions are V, but its exact spacing in the GLB is UNVERIFIED and it is not part of
  this router hook contract.

## Measurement (official images, 25 Nov 2026)
`2065_hi_res.png` (3500 x 2200) was inspected at native resolution. The front enclosure span used for scale is
1072 px, mapped to the published 220 mm body width: `scale_factor=0.2052 mm/px`. Measured connector centres are
SFP+ x=232 px, USB x=296 px and RJ45 columns x=391, 451, 514, 575, 737, 800, 862 and 925 px. The old GLB had a
continuous eight-port grid at 19.3 mm pitch; it now has the two four-port banks and wider inter-bank gap visible in
the official image. Perspective and the exact vertical row centre leave about +/-1 mm positional uncertainty.
