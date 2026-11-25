# Ubiquiti UniFi Dream Machine Pro (routers:ubiquiti-udm-pro)

GLB `frontend/public/3d/brands/ubiquiti/udm-pro.glb`, builder `_rollout('ubiquiti-udm-pro')`, spec
`fidelity_spec.ubiquiti_udm_pro`.

Status key: V = read from a vendor-primary source; UNVERIFIED = authored or inferred. X/Z offsets are millimetres
from the front-panel centre (+X right, +Z up).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 442.4 x 285.6 x 43.7 mm | V | https://dl.ui.com/qsg/UDM-Pro/UDM-Pro_EN.html (Specifications) | n/a (dimension) |
| Weight | 3.90 kg | V | same Quick Start Guide | n/a (dimension) |

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-8 | LAN1 .. LAN8 | 8 x RJ45 LAN, two rows | columns x=-95.6,-79.7,-64.1,-48.2; rows z=+6.8/-6.8 | count/type/order V; positions V-by-image | derived-from-official-image: https://dl.ui.com/qsg/UDM-Pro/image/UDM-Pro_Front_Callouts.png; scale_factor=0.6633 mm/px |
| 9 | WAN | RJ45 Internet | (174.1, -5.7) | count/type V; position V-by-image | same official front panel; scale_factor=0.6633 mm/px |
| 10 | SFP+LAN | SFP+ LAN (lower cage, printed 11) | (192.4, -7.9) | count/type V; position/numbering V-by-image | same official front panel; scale_factor=0.6633 mm/px |
| 11 | SFP+WAN | SFP+ Internet (upper cage, printed 10) | (192.4, +7.6) | count/type V; position/numbering V-by-image | same official front panel; scale_factor=0.6633 mm/px |

The 1.3-inch LCM, HDD carrier and USB/RPS-related LEDs are visible hardware but not pack interfaces. The HDD bay
size and exact USB/status-LED offsets are UNVERIFIED from the front callout image.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | one universal AC input plus one RPS DC input | V inventory | Ubiquiti Quick Start Guide |
| PSU/fan slots | none declared in the pack; internal/fixed cooling | V inventory | same guide |

## Hooks
`port_001..008` are the LAN group in pack order; `port_009` is WAN; `port_010` is the lower printed-11 SFP+ LAN; and
`port_011` is the upper printed-10 SFP+ WAN. Every port has a link hook and RJ45s have activity hooks. `scr_main` marks
the official LCM. No module bays are emitted because the pack declares none.

## Open items
- The Quick Start panel is a labelled render. Exact chassis paint and the inactive RPS connector are UNVERIFIED.
- The front SFP physical numbering is 10/11, while the pack orders LAN before WAN; hooks correctly follow pack order.

## Measurement (official images, 25 Nov 2026)
The vendor front callout PNG is 700 x 206 px. The 667 px panel width maps to the published 442.4 mm, giving
`scale_factor=0.6633 mm/px`; the 69 px panel height maps to 43.7 mm. Measured LAN columns are 492, 516, 539.5 and
563.5 px, WAN is 611 px, and both SFP+ cages share x=638.5 px. Their measured row centres give the listed Z values.
The previous single-row LAN bank at z=0 and reversed SFP ordering were replaced.
