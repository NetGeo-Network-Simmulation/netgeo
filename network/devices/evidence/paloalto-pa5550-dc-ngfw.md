# Palo Alto PA-5550 (firewalls:paloalto-pa5550-dc-ngfw)

GLB `frontend/public/3d/brands/paloalto/pa-5550.glb`, builder `_rollout('paloalto-pa5550')`, spec
`fidelity_spec.paloalto_pa5550`.

Status key: V = read from a vendor-primary source; UNVERIFIED = authored or inferred. X/Z offsets are millimetres
from the panel centre (+X right, +Z up).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 439.4 x 756.9 x 132.1 mm | V | https://docs.paloaltonetworks.com/content/dam/techdocs/en_US/pdf/hardware/pa-5500-series/pa-5500-hardware-reference.pdf (physical specifications) | n/a (dimension) |
| Form | 3RU fixed firewall | V | same hardware reference | n/a (dimension) |

## Ports
| Ordinal | Pack ifname | Connector | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|
| 1-16 | ethernet1/1 .. ethernet1/16 | 16 x SFP28 in two rows | eight columns x=-199.6..-59.9; rows z=-34.9/-50.8 | count/type/order V; positions V-by-image | derived-from-official-image: same PDF, front-panel figure; scale_factor=0.2432 mm/px |
| 17-32 | ethernet1/qsfp1 .. ethernet1/qsfp16 | 16 x QSFP28 in two rows | eight columns x=-32.9..+140.5; rows z=-34.9/-50.8 | count/type/order V; positions V-by-image | same front-panel figure; scale_factor=0.2432 mm/px |
| 33-36 | ethernet1/qsfpdd1 .. ethernet1/qsfpdd4 | 4 x QSFP-DD in two two-row columns | x=+154.5,+168.8; rows z=-34.9/-50.8 | count/type/order V; positions V-by-image | same front-panel figure; scale_factor=0.2432 mm/px |

The management, HA, console, USB and HSCI connectors occupy the right-side control cluster. Their connector types/counts
are V; their exact ten LED names and fine X/Z offsets are UNVERIFIED.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Power supplies | 4 hot-swappable, numbered 1-4 left to right, rear bottom row | count/hot-swap V; positions V-by-image | same PDF, rear-panel figure; scale_factor=0.2432 mm/px |
| Fans | 5 hot-swappable dual-rotor assemblies, numbered 1-5 left to right, rear top row | count/hot-swap V; positions V-by-image | same rear-panel figure; scale_factor=0.2432 mm/px |

## Hooks
`port_001..036` follow the pack order and carry per-port link LEDs. `psu_bay_1..4` and `fan_bay_1..5` match the pack's
four PSU and five fan slots. No front runtime button is declared by the pack; the physical panel controls are drawn
without fabricated `btn_*` actions.

## Open items
- The official figure establishes layout and numbering. The removed fan-free centre areas and exact fascia colours
  remain UNVERIFIED.
- Port-row vertical placement is measured from the full front figure; uncertainty is about +/-0.6 mm.

## Measurement (official images, 25 Nov 2026)
The PA-5500 hardware-reference front figure is 1864 x 893 px. Its panel outline spans 1807 px for 439.4 mm, giving
`scale_factor=0.2432 mm/px`; the 543 px panel height maps to 132.1 mm. The 18 measured cage-column centres are
109.5, 168.5, 226.0, 284.5, 388.0, 465.0, 607.0, 684.0, 795.0, 908.0, 1050.0, 1127.5, 1272.0, 1349.0,
1449.5, 1508.5, 1566.0 and 1624.5 px. Rear fan and PSU centres were measured from the official rear figure. The old
specification placed the data ports near the upper half and grouped PSUs in a 2x2 block; both were replaced.

## 3D hole fix (RC19 follow-up)
The CON/MGT/HA1/USB/micro cluster and the status LEDs moved to x >= 188 (rows z=-34.9/-50.8 and LEDs above); their offsets are UNVERIFIED and previously overlapped the QSFP-DD cages.
