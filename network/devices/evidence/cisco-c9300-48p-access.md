# Cisco Catalyst 9300-48P + C9300-NM-8X (switches:cisco-c9300-48p-access)

GLB `frontend/public/3d/brands/cisco/c9300-48p-nm8x.glb`, builder `build_c9300`, spec `fidelity_spec.c9300`. Modules (PSU, FAN-T2, NM) are separate GLBs under `public/3d/modules/`.

Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference (no vendor mm table). Connector openings use the shared
primitives in `tools/blender/fidelity.py` (RJ45 11.9 x 9.1 mm opening incl. latch notch, SFP/SFP+ cage 13.4 x 8.5 mm); the standards named are the connector
families, and their exact mm tables were not re-read from the (paywalled) standard texts for this record, so cage/jack dimensions are UNVERIFIED against the standard.
All X/Z offsets are mm from the front/rear plane centre (+X right), authored from the vendor product image; vendor figures are images, not CAD.

## Chassis
| Item | Value | Status | Source |
|---|---|---|---|
| Height | 44 mm (1.73 in) | V | Cisco Catalyst 9300 datasheet |
| Width | 445 mm body (17.5 in) | V | same |
| Depth | 449 mm with default 715 W PSU installed (17.7 in) | V | same |
| Bare chassis GLB depth | 409 mm; 449 - 409 = 40 mm PSU handle overhang (anchor `psu_bay` is placed 40 mm behind the rear plane) | bare depth UNVERIFIED (derived) | pack `dimensions` |
| PSU module PWR-C1-715WAC-P | 82.55 x 40.1 x 309.9 mm | V | Cisco HIG technical-specs |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position | Status |
|---|---|---|---|---|---|
| 1-48 | GigabitEthernet1/0/1 .. GigabitEthernet1/0/48 (PoE+) | RJ45 48x | RJ45 jack, IEC 60603-7 8P8C; 1000BASE-T IEEE 802.3ab; PoE+ IEEE 802.3at | x=-172+12.9*c, z=+8.2 (ports 1-24) / -8.2 (25-48) | count V, numbering layout and offsets UNVERIFIED |
| 49-56 | TenGigabitEthernet1/1/1 .. TenGigabitEthernet1/1/8 (C9300-NM-8X) | SFP+ 8x in the NM | SFP+ cage, SFF-8431 (electrical) / SFF-8432 (mechanical) | x=158+15.2*c, z=+8 / -8 (NM face centre x=181, 69 x 36 mm) | count V (HIG), offsets UNVERIFIED |
Not pack ports (no hook): micro-USB console (-207,-8), USB-A (-194,-8), rear RJ45 mgmt (-37, 8.5), rear console RJ45, StackWise-480/StackPower sockets (rear).
NM ports have `port_049..056` empties (slot `slot_nm`, populated) but no LED quads: those live in the module GLB (not in scope S1).

## PSU, fans and slots
| Item | Value | Status |
|---|---|---|
| PSU bays | 2, rear, x=174.5 and 91, hole 82.55 x 40.1; `psu_bay_1/2`; default bay 1 PWR-C1-715WAC-P, bay 2 blank; hot-swap | V (count, size, hot-swap) / x UNVERIFIED |
| Fan modules | 3 x FAN-T2, rear, x=-183,-133,-83, hole 43.9 x 41.1; `fan_bay_1..3`; hot-swap | V count and hot-swap / x UNVERIFIED |
| NM slot | `slot_nm` at (181, 0) | V (one uplink slot) |
Source: https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/hardware/install/b_c9300_hig/Product-overview.html

## Hooks
`port_001..056`; `led_pNNN_link/act` ports 1-48; `led_sys_syst/actv/stck/poe/bcn` (names from the faceplate, colours UNVERIFIED); `btn_mode`; `psu_bay_1/2`, `fan_bay_1..3`, `slot_nm`.

## Open items
- Odd/even versus sequential faceplate numbering and all mm offsets are UNVERIFIED (Cisco figure is an image).
- NM port LEDs belong to the module GLB.
