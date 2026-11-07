# Cisco Catalyst 9300-48P + C9300-NM-8X (switches:cisco-c9300-48p-access)

GLB `frontend/public/3d/brands/cisco/c9300-48p-nm8x.glb`, builder `build_c9300`, spec `fidelity_spec.c9300`. Modules (PSU, FAN-T2, NM) are separate GLBs under `public/3d/modules/`.

Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference (no vendor mm table). Connector openings use the shared
primitives in `tools/blender/fidelity.py` (RJ45 11.9 x 9.1 mm opening incl. latch notch, SFP/SFP+ cage opening 13.8 x 8.8 mm, derived); see Standards status below.
All X/Z offsets are mm from the front/rear plane centre (+X right), authored from the vendor product image; vendor figures are images, not CAD.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---| --- |
| Height | 44 mm (1.73 in) | V | Cisco Catalyst 9300 datasheet | n/a (dimension, V where Status says V) |
| Width | 445 mm body (17.5 in) | V | same | n/a (dimension, V where Status says V) |
| Depth | 449 mm with default 715 W PSU installed (17.7 in) | V | same | n/a (dimension, V where Status says V) |
| Bare chassis GLB depth | 409 mm; 449 - 409 = 40 mm PSU handle overhang (anchor `psu_bay` is placed 40 mm behind the rear plane) | bare depth UNVERIFIED (derived) | pack `dimensions` | n/a (dimension, V where Status says V) |
| PSU module PWR-C1-715WAC-P | 82.55 x 40.1 x 309.9 mm | V | Cisco HIG technical-specs | n/a (dimension, V where Status says V) |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position | Status | position_source |
|---|---|---|---|---|---| --- |
| 1-48 | GigabitEthernet1/0/1 .. GigabitEthernet1/0/48 (PoE+) | RJ45 48x | RJ45, generic 8P8C opening (no standard claim, UNVERIFIED); PoE+ per datasheet | ordinal n in column (n-1)//2, odd = top row z=+7.4, even = bottom row z=-7.8; 24 column centres x=-208.0 .. +131.8 in four groups of six (pixel centres in `fidelity_spec.c9300`) | count V, numbering V (odd top / even bottom, HIG Figure 2 label strip, series-level), x/z measured | derived-from-official-image: https://www.cisco.com/c/dam/en/us/td/i/300001-400000/350001-360000/355001-356000/355373.jpg (HIG Figure 2, 650x502 px); scale_factor=0.7821 mm/px (445 mm / 569 px chassis); measured 7 Nov 2026 in the built-in browser |
| 49-56 | TenGigabitEthernet1/1/1 .. TenGigabitEthernet1/1/8 (C9300-NM-8X) | SFP+ 8x in the NM | SFP+ cage (module body V per SFF-8432; opening derived 13.8 x 8.8) | x=158+15.2*c, z=+8 / -8 (NM face centre x=181, 69 x 36 mm) | count V (HIG), offsets UNVERIFIED | derived-from-official-image: https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/hardware/install/b_c9300_hig/Product-overview.html (Figure 1, front panel); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: cisco.com returns HTTP 403 Access Denied (Akamai bot block) for the HIG, datasheet and product pages, not bypassed; offset authored by eye, UNVERIFIED) |
Not pack ports (no hook): micro-USB console (-207,-8), USB-A (-194,-8), rear RJ45 mgmt (-37, 8.5), rear console RJ45, StackWise-480/StackPower sockets (rear).
NM ports have `port_049..056` empties (slot `slot_nm`, populated) but no LED quads: those live in the module GLB (not in scope S1).

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---| --- |
| PSU bays | 2, rear, x=174.5 and 91, hole 82.55 x 40.1; `psu_bay_1/2`; default bay 1 PWR-C1-715WAC-P, bay 2 blank; hot-swap | V (count, size, hot-swap) / x UNVERIFIED | derived-from-official-image: https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/hardware/install/b_c9300_hig/Product-overview.html (Figure 1, front panel); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: cisco.com returns HTTP 403 Access Denied (Akamai bot block) for the HIG, datasheet and product pages, not bypassed; offset authored by eye, UNVERIFIED) |
| Fan modules | 3 x FAN-T2, rear, x=-183,-133,-83, hole 43.9 x 41.1; `fan_bay_1..3`; hot-swap | V count and hot-swap / x UNVERIFIED | derived-from-official-image: https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/hardware/install/b_c9300_hig/Product-overview.html (Figure 1, front panel); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: cisco.com returns HTTP 403 Access Denied (Akamai bot block) for the HIG, datasheet and product pages, not bypassed; offset authored by eye, UNVERIFIED) |
| NM slot | `slot_nm` at (181, 0) | V (one uplink slot) | derived-from-official-image: https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/hardware/install/b_c9300_hig/Product-overview.html (Figure 1, front panel); scale_factor=UNMEASURED (chassis V width mm / official-image chassis width px: official image not obtainable 7 Nov 2026: cisco.com returns HTTP 403 Access Denied (Akamai bot block) for the HIG, datasheet and product pages, not bypassed; offset authored by eye, UNVERIFIED) |
Source: https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/hardware/install/b_c9300_hig/Product-overview.html

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP / SFP+ module body | SFF-8432 Rev 5.2a: 13.55 mm wide, 8.55 mm high, 47.50 mm positive stop to rear | V (vault research r-rack1a, https://members.snia.org/document/dl/25892). Modelled cage opening 13.8 x 8.8 mm = V body + 0.25 mm clearance: `derived` (the clearance is not in that document); builder constant `SFP_OPEN` in `tools/blender/fidelity.py` |
| RJ45 jack | none claimed; generic 8P8C opening 11.9 x 9.1 mm | UNVERIFIED (IEC 60603-7 text not read) |
| SFP28 | none claimed beyond the SFP envelope above | UNVERIFIED |
| IEC C13 / C19 / C20 | none claimed; generic outlet pockets | UNVERIFIED (IEC 60320 text not read) |
| QSFP-DD, XFP | not present on these devices | n/a |

## Hooks
`port_001..056`; `led_pNNN_link/act` ports 1-48; `led_sys_syst/actv/stck/poe/bcn` (names from the faceplate, colours UNVERIFIED); `btn_mode`; `psu_bay_1/2`, `fan_bay_1..3`, `slot_nm`.

## Fidelity decision
Chassis ports 1-48: numbering confirmed (odd top / even bottom, HIG Figure 2 label strip) and positions measured; GLB rebuilt (8 Nov: ports now in ordinal order across columns, LED/mode/console/USB strip moved above the first six columns as drawn in the figure). The module ports 49-56 (C9300-NM-8X) are NOT confirmed: Figure 2 is a stylised drawing (NM 98 px = 76.6 mm wide vs 69 mm modelled, cages unresolved) and no source states the Te1/1/1..8 row order, so the pack stays `fidelity: preview` (reason: NM port order UNVERIFIED, scale_factor for NM UNMEASURED).

## Open items
- Odd/even versus sequential faceplate numbering and all mm offsets are UNVERIFIED (Cisco figure is an image).
- NM port LEDs belong to the module GLB.

## Measurement attempt (7 Nov 2026)
cisco.com HIG (`b_c9300_hig/Product-overview.html`), the C9300 datasheet PDF and the HIG chapter page all returned HTTP 403 (Access Denied) to curl; the block was not circumvented. Nothing was downloaded, so scale_factor stays UNMEASURED and the numbering (sequential vs odd/even) stays UNCONFIRMED: the device remains `fidelity: preview`. The C9300-NM-8X/4G/2Y module GLBs were rebuilt for the 13.8 x 8.8 mm SFP opening (`SFP_OPEN`). Next step: a Cisco-sourced front image (Surya download, or a cisco.com mirror he approves).

## Measurement (7 Nov 2026, built-in browser, page https://www.cisco.com/c/dam/en/us/td/i/300001-400000/350001-360000/355001-356000/355373.jpg)
Natural size 650x502 px, read from the same-origin image by pixel scan. Chassis x 33..602 px (445 mm V) => 0.7821 mm/px; chassis y 337..393 px = 43.8 mm (V 44). Jack rows y 350-361 (top) and 369-381 (bottom); 24 column centres at 51.5 ... 486 px with 10 px extra gap between six-column groups. NM face x 502..600 px (centre +183.0 mm vs modelled 181: within 2 mm, kept). Figure is of the 48UXM variant; same faceplate family, so positions for the 48P are derived. LED strip, console and USB centres were read from the enlarged inset (about 0.44 mm per inset px), UNVERIFIED to the mm.

## NM documentation check (8 Nov 2026)
Cisco HIG "Installing a Network Module" (https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/hardware/install/b_c9300_hig/Installing-a-network-module.html, read in the built-in browser) gives only the interface names TenGigabitEthernet1/1/1 through 1/1/8 (Table 5) and a perspective figure of the NM-8X (385457.jpg, 1717x879 px): two rows of four SFP+ cages, only link arrows and "C9300-NM-8G" printed, no port numbers. No Cisco page read states which cage is 1/1/1, so the NM port order stays UNVERIFIED and the pack stays `fidelity: preview`. Layout (2 x 4) matches the model.

8 Nov 2026: the chassis GLB no longer emits port_049..056 hooks (NM ports belong to the C9300-NM-8X module GLB; chassis hooks = pack ports 1-48). Chassis stays `fidelity: preview`.
