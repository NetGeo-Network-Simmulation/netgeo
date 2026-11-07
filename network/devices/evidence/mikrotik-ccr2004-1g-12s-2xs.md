# MikroTik CCR2004-1G-12S+2XS (routers:mikrotik-ccr2004-1g-12s-2xs)

GLB `frontend/public/3d/brands/mikrotik/ccr2004-1g-12s-2xs.glb`, builder `_rollout('ccr2004')`, spec `fidelity_spec.ccr2004`.

Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference (no vendor mm table). Connector openings use the shared
primitives in `tools/blender/fidelity.py` (RJ45 11.9 x 9.1 mm opening incl. latch notch, SFP/SFP+ cage 13.4 x 8.5 mm); the standards named are the connector
families, and their exact mm tables were not re-read from the (paywalled) standard texts for this record, so cage/jack dimensions are UNVERIFIED against the standard.
All X/Z offsets are mm from the front/rear plane centre (+X right), authored from the vendor product image; vendor figures are images, not CAD.

## Chassis
| Item | Value | Status | Source |
|---|---|---|---|
| W x D x H | 443 x 224 x 44 mm | V (numbers) | https://cdn.mikrotik.com/web-assets/product_files/CCR2004-1G-12S2XS_250452.pdf |
| Axis mapping | 443 width, 224 depth, 44 = 1U | UNVERIFIED (axes unlabelled) | same |

## Ports
| Ordinal | Pack ifname | Connector | Standard | Position | Status |
|---|---|---|---|---|---|
| 1 | ether1 | RJ45 | RJ45 jack, IEC 60603-7 8P8C; 1000BASE-T IEEE 802.3ab | (-28, 8.2) | count V, position UNVERIFIED |
| 2-13 | sfp-sfpplus1 .. sfp-sfpplus12 | SFP+ 12x | SFP+ cage, SFF-8431 (electrical) / SFF-8432 (mechanical) | x=-190+16*(i//2), z=+/-8.2 | count V, position UNVERIFIED |
| 14-15 | sfp28-1, sfp28-2 | SFP28 2x | SFF-8402 (SFP28) on the SFP cage envelope | (-77, 8.2), (-77, -8.2) | count V (SFP28, not QSFP28), position UNVERIFIED |
Not a pack port: second RJ45 = serial console at (-28, -8.2); USB at (28, -8.2) (no hook). Source https://mikrotik.com/product/ccr2004_1g_12s_2xs.

## PSU, fans and slots
| Item | Value | Status |
|---|---|---|
| PSU | 2 AC inputs, dual redundant; `psu_bay_1/2` anchors only (x=-150, -90, authored) | count V, x UNVERIFIED |
| PSU hot-swap / module size | not published (internal vs removable not stated) | UNVERIFIED |
| Fans | count and placement not published | UNVERIFIED, no fan anchor emitted |

## Hooks
`port_001..015`; `led_pNNN_link/act` for ether1, `led_pNNN_link` for SFP+/SFP28; `led_sys_pwr`, `led_sys_user` (authored; pack lists no LEDs, UNVERIFIED); `psu_bay_1/2`. No `btn_` (no button in pack or source), no `scr_main`.

## Open items
- Rear connector type, PSU size/hot-swap and fan count are not published: left UNVERIFIED.
- LED inventory and all offsets UNVERIFIED.
