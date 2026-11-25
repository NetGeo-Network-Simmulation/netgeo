# FortiGate 200G (firewalls:fortinet-fortigate-200g-ngfw)

GLB `frontend/public/3d/brands/fortinet/fg-200g.glb`, builder `_rollout('fortinet-fg200g')`, spec
`fidelity_spec.fortinet_fg200g`.

Status key: V = read from a vendor-primary source; UNVERIFIED = authored or inferred. X/Z offsets are millimetres
from the front-panel centre (+X right, +Z up).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 432 x 380 x 44.45 mm | V | https://www.fortinet.com/content/dam/fortinet/assets/data-sheets/fortigate-200g-series.pdf | n/a (dimension) |
| Form | fixed 1U appliance with two redundant power inputs | V | same datasheet | n/a (dimension) |

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-8 | port1 .. port8 | 8 x RJ45 GE in two rows | columns x=-76.1,-62.4,-48.7,-34.9; top/bottom z=+3.7/-8.1 | count/type/order V; positions V-by-image | derived-from-official-image: https://docs.fortinet.com/document/fortigate/hardware/fortigate-200g-series-qsg; scale_factor=0.1202 mm/px |
| 9-16 | port-mg1 .. port-mg8 | 8 x RJ45 5/2.5/GE in two rows | columns x=-9.8,+4.3,+18.3,+32.3; top/bottom z=+3.7/-8.1 | count/type/order V; positions V-by-image | same quick-start diagram; scale_factor=0.1202 mm/px |
| 17-24 | x-sfpplus-1 .. x-sfpplus-8 | 8 x SFP+ in four two-row columns | columns x=+73.1,+87.8,+101.9,+116.4; top/bottom z=+3.7/-8.1 | count/type/order V; positions V-by-image | same quick-start diagram; scale_factor=0.1202 mm/px |
| 25-28 | port-sfp1 .. port-sfp4 | 4 x GE SFP in two two-row columns | columns x=+138.7,+153.3; top/bottom z=+3.7/-8.1 | count/type/order V; positions V-by-image | same quick-start diagram; scale_factor=0.1202 mm/px |
| 29 | ha | RJ45 HA | (-128.5, +3.7) | count/type V; position V-by-image | same quick-start diagram; scale_factor=0.1202 mm/px |
| 30 | mgmt | RJ45 management | (-128.5, -8.1) | count/type V; position V-by-image | same quick-start diagram; scale_factor=0.1202 mm/px |

Console RJ45, USB, the signed-firmware button and chassis LEDs are drawn but are not pack interfaces. Their exact
vertical centres remain UNVERIFIED after the panel's stylised quick-start drawing.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power | two fixed redundant AC supplies/inlets | V inventory | Fortinet datasheet |
| PSU/fan slots | none declared in the pack or quick-start panel | UNVERIFIED as a user-serviceable module count | quick-start rear diagram |

## Hooks
`port_001..030` exactly follow the pack interface order. RJ45 ports have link/activity hooks; optical ports have
one link hook. No `psu_bay_*` or `fan_bay_*` is emitted because the pack declares no module slots.
The signed-firmware BIOS security switch is drawn but has no runtime `btn_*` contract because it is not a supported
power/reset/mode/UID action and the pack does not expose it as an interface.

## Open items
- The quick-start panel is a labelled technical illustration rather than a photograph; the port-count/group layout is
  V, while panel colours and sub-millimetre bezel geometry remain UNVERIFIED.
- The precise fan count and module serviceability are not stated by the selected primary source.

## Measurement (official images, 25 Nov 2026)
The FortiGate 200G Series quick-start guide, printed page 9 (`Front FG-200G Series`), was read from the downloaded
Fortinet PDF. Its 3594 px front-panel outline corresponds to the published 432 mm width, giving
`scale_factor=0.1202 mm/px`. Measured vertical row centres are z=+3.7 and -8.1 mm after using the 368 px panel height
for 44.45 mm. The old one-row 16-port layout was replaced by the four measured two-row banks and the correctly aligned
HA/MGMT pair.
