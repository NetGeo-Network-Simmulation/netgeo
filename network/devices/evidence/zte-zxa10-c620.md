# ZTE ZXA10 C620 (olt:zte-zxa10-c620)
`fidelity: preview` (official photo read, but the pack declares 2 PSU slots while the photo shows 1 power board; scale and board layout not measured)

GLB `frontend/public/3d/brands/zte/zxa10-c620.glb`, builder `_build_rollout`, spec `fidelity_spec.zte_c620` (`_olt_shelf`).
Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. All offsets authored, `position_source` = authored, scale_factor=UNMEASURED (the 690x495 official photo is not an orthographic front view of known chassis width).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| H x W x D | 88.1 x 482.6 x 283.5 mm (pack GLB uses W=442 body; 482.6 is not documented as body-only) | V (numbers), body width UNVERIFIED | https://www.zte.com.cn/global/product_index/optical_access_en/pon-olt/zxa10/zxa10-c620.html | n/a (V) |
| Form | 2U | V | https://www.zte.com.cn/global/home_and_enterprise/campus_network/zxa10_c620.html | n/a (V) |

## Ports
All pack ports are module-hosted: no chassis `port_` hook; hooks belong to the board GLBs on `slot_*`.
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-16 | gpon-svc1/1 .. gpon-svc1/16 | PON (GPON) on board in svc1 (ZTE-C620-GPON16) | none claimed | on the board GLB | count V (16 per card, vendor page); the official photo shows 16 ports per service board | authored (scale_factor=UNMEASURED) |
| 17-32 | gpon-svc2/1 .. gpon-svc2/16 | PON (GPON) on board in svc2 | none claimed | on the board GLB | same | authored (scale_factor=UNMEASURED) |
| 33-36 | uplink-ctl1/1 .. uplink-ctl1/4 | SFP+ on control card ctl1 (SPUF) | SFP+ opening derived | on the board GLB | count V (4 x 10GE/GE per card); photo shows 4 SFP+ per control card | authored (scale_factor=UNMEASURED) |
| 37-40 | uplink-ctl2/1 .. uplink-ctl2/4 | SFP+ on control card ctl2 | same | on the board GLB | same | authored (scale_factor=UNMEASURED) |

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Service slots | `slot_svc1/2` stacked, top | V (photo: two service boards on top, numbered 1 and 2) | authored (scale_factor=UNMEASURED) |
| Control slots | `slot_ctl1/2` side by side, bottom right (numbered 3/4) | V (photo) | authored (scale_factor=UNMEASURED) |
| PSU | pack: 2 slots (`psu_bay_1/2` at x=-82, 0). Official photo (https://www.zte.com.cn/content/dam/zte-site/res-www-zte-com-cn/mediares/zte/global/productimages/fm_pictures/pon_olt/zxa10-c620/ZXA10%20C620-KKK.JPG) shows ONE power board (AC inlet + DC terminal) at bottom left | MISMATCH (pack 2 vs photo 1); the 2 x PSRF count comes from a retailer listing (pack provenance UNVERIFIED) | authored (scale_factor=UNMEASURED) |
| Fan | `fan_bay_1` (x=86), fan unit in the left ear/side not resolved in the photo | UNVERIFIED | authored (scale_factor=UNMEASURED) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP+ | module body SFF-8432 V; opening derived 13.8 x 8.8 | V (body) / derived (opening) |
| PON ports, RJ45, IEC | none claimed | UNVERIFIED |

## Hooks
`slot_svc1/2`, `slot_ctl1/2`, `psu_bay_1/2`, `fan_bay_1` (ids = pack). No chassis `port_`, `btn_`, `led_sys_*`.

## Open items
- Surya/leader decision: pack `psu2` and the spec second PSU bay contradict the official photo. Not changed here (pack data change needs its own provenance).
- Measure board positions on a head-on front image of known width; the official 690x495 photo has the ears but its pixel width is not mapped to a V mm figure.

## Measurement attempt (7 Nov 2026)
Official product photo downloaded (`research/3d-sources/zte-c620/dl1.jpg`, 690x495, zte.com.cn). `c620-1.png`/`c620-2.png` (1052x709) were fetched by an earlier run (source URL not recorded, so not cited as evidence). The second photo URL (`.../jcr:content/parsys/textimage/image.img.jpg/1694685549320.jpg`) timed out. No scale measured.

## Measurement attempt (8 Nov 2026, built-in browser)
The ZTE product page opens but renders only the site chrome (no spec text, no PSU statement) in the browser pane; PSU count (pack 2 vs photo 1 board) is still undocumented. Stays `fidelity: preview` (reason: PSU count).
