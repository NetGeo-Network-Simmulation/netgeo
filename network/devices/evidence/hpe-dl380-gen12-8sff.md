# HPE ProLiant DL380 Gen12 8SFF (servers:hpe-dl380-gen12-8sff)
`fidelity: preview` (no official HPE image or QuickSpecs figure could be fetched; hpe.com times out / resets, 7 Nov 2026)

GLB `frontend/public/3d/brands/hpe/dl380-gen12-8sff.glb`, builder `_build_server`, spec `fidelity_spec.hpe_dl380_gen12`.
Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. All X/Z offsets are mm from the plane centre, authored by eye, `position_source` = authored, scale_factor=UNMEASURED (no official image obtained; chassis V width mm / image px not computable).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 448 x 727 x 87.5 mm | V (pack, read 17 Oct 2026) | https://www.hpe.com/psnow/doc/a00073551enw.pdf | n/a (V) |
| Form | 2U | V | same | n/a (V) |

## Ports
Pack order = hook ordinal order. The CTO base has no data NIC; data ports come from OCP / PCIe adapters.
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1 | ilo | RJ45 (dedicated iLO) | generic 8P8C, no standard claim | rear (196, 14) | count V (pack: dedicated iLO RJ45), position UNVERIFIED | authored (scale_factor=UNMEASURED) |
Not pack ports (no hook): rear USB x2, VGA, optional serial; front USB / iLO service port.

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU | hot-plug options listed, bay count and population NOT read: no `psu_bay` anchors, none drawn | UNVERIFIED | authored (scale_factor=UNMEASURED) |
| OCP 3.0 | 2, `slot_ocp1/2` at (-150, -22) and (-62, -22), 76 x 18 mm | count V (pack), position UNVERIFIED | authored (scale_factor=UNMEASURED) |
| Fans / PCIe risers | internal / option dependent, not modelled | n/a | n/a |
| Front bays | 8 SFF in 2 x 4, layout order UNVERIFIED | count V | authored (scale_factor=UNMEASURED) |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| RJ45, USB, VGA | none claimed (generic openings) | UNVERIFIED |
| OCP 3.0 | none claimed | UNVERIFIED |

## Hooks
`port_001` (ilo) with `led_p001_link/act`; `slot_ocp1/2`. No `psu_bay` (count unread), no `fan_bay`. `btn_` power from the generic server builder (UNVERIFIED position, preview).

## Open items
- Promote to verified only after the QuickSpecs rear/front figure is read: PSU bay count, iLO / OCP positions, front bay order, then measure the scale factor.

## Measurement attempt (7 Nov 2026)
`https://www.hpe.com/psnow/doc/a00073551enw.pdf` (also with `?jumpid=in_pdp-psnow-qs`): curl HTTP/2 stream reset, WebFetch timeout (60 s) twice. No other route used. Folder `research/3d-sources/hpe-dl380-gen12-8sff/` is empty.

## Measurement attempt (8 Nov 2026, built-in browser)
hpe.com product page `https://www.hpe.com/us/en/products/compute/proliant/dl380-gen12.html` opens in the browser pane (curl does not). Its only image, `https://www.hpe.com/content/dam/hpe/shared-publishing/images-norend/marquee-png/ProLiant-DL380-Gen12-L-600x580.png` (600x528 px), is a three-quarter perspective render with the bezel covering the drive bays; no orthographic face to scale. scale_factor stays UNMEASURED; device stays `fidelity: preview` (reason: perspective-only image).
