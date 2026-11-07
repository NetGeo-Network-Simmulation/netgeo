# Huawei SmartAX MA5800-X2 (olt:huawei-ma5800-x2)
`fidelity: preview` (e.huawei.com answers HTTP 403 to WebFetch; no official front image obtained, 7 Nov 2026)

GLB `frontend/public/3d/brands/huawei/ma5800-x2.glb`, builder `_build_rollout` (`tools/blender/fidelity_devices.py`), spec `fidelity_spec.huawei_ma5800_x2` (`_olt_shelf`).
Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. All offsets authored, `position_source` = authored, scale_factor=UNMEASURED (no official image).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 442 x 268.7 x 88.1 mm (IEC ears 482.6, ETSI 535 optional) | V (pack) | https://e.huawei.com/en/products/optical-access/ma5800 | n/a (V) |
| Form | 2U | V | same | n/a (V) |

## Ports
All pack ports are module-hosted: the chassis GLB carries no `port_` hook (the shelf has no fixed data port); hooks belong to the board GLBs placed on `slot_*`.
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1-16 | gpon0/1/1 .. gpon0/1/16 | GPON PON ports on board in svc1 (default H901GPHF) | none claimed | on the board GLB | count V (pack), board layout UNVERIFIED | authored (scale_factor=UNMEASURED) |
| 17-24 | xgs0/2/1 .. xgs0/2/8 | XGS-PON ports on board in svc2 (default H901TWED) | none claimed | on the board GLB | count V (pack), board layout UNVERIFIED | authored (scale_factor=UNMEASURED) |
| 25-28 | 10ge0/3/1 .. 10ge0/3/4 | SFP+ on control slot ctl1 (H901MPSC) | SFP+ cage opening derived (SFF-8432 body V) | on the board GLB | count V (pack), position UNVERIFIED | authored (scale_factor=UNMEASURED) |
| 29-32 | 10ge0/4/1 .. 10ge0/4/4 | SFP+ on control slot ctl2 (H901MPSC) | same | on the board GLB | same | authored (scale_factor=UNMEASURED) |

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| Service slots | `slot_svc1/2` (82 mm wide each) | slot identities V (pack: service slots 1-2) | authored (scale_factor=UNMEASURED) |
| Control slots | `slot_ctl1/2` (control slots 3-4) | V (pack) | authored (scale_factor=UNMEASURED) |
| PSU | 1 power board (slot 0), `psu_bay_1` at x=0; DC -48/-60 V or AC | count V, position UNVERIFIED | authored (scale_factor=UNMEASURED) |
| Fan | 1 fan monitoring board (H901FMSA), `fan_bay_1` at x=86 | count V, position UNVERIFIED | authored (scale_factor=UNMEASURED) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| SFP+ | module body SFF-8432 V; opening derived 13.8 x 8.8 | V (body) / derived (opening) |
| PON ports, RJ45, IEC | none claimed | UNVERIFIED |

## Hooks
`slot_svc1/2`, `slot_ctl1/2`, `psu_bay_1`, `fan_bay_1` (all already in the GLB, ids = pack). No chassis `port_`, `btn_`, `led_sys_*`.

## Open items
- Needs an official front image (card order, port layout per board). Pack `card_layout` and `leds` are UNVERIFIED.

## Measurement attempt (7 Nov 2026)
`https://e.huawei.com/en/products/optical-access/ma5800` returned HTTP 403 (WebFetch). Product description PDF hosted at aleashop.es is a third-party copy, not used as official source. Folder `research/3d-sources/huawei-ma5800-x2/` is empty.

## Note (8 Nov 2026)
Not re-attempted in the browser: ports are board-hosted and the pack lists no fixed faceplate, so a chassis image would not settle port order. Stays `fidelity: preview` (reason: board-hosted ports).
