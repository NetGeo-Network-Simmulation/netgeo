# Ubiquiti UniFi U7 Pro (wireless-ap:ubiquiti-u7-pro-wifi7)

GLB `frontend/public/3d/brands/ubiquiti/u7-pro.glb`; `fidelity: preview` (kept: see Open items). Status key: V = vendor-primary source read; UNVERIFIED = authored/inferred. All offsets mm, position_source = authored (no scale_factor measured).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| diameter x H | 206 x 46 mm, 680 g | V | https://techspecs.ui.com/unifi/wifi/u7-pro | n/a |

## Ports
| Ifname | Connector | Status | position_source |
|---|---|---|---|
| radio-2g4, radio-5g, radio-6g (port_001..003) | virtual radio, `top` anchors | count V (3 radios), anchor positions UNVERIFIED | authored, UNVERIFIED |
| eth0 (port_004) | 1 x 1/2.5 GbE RJ-45 (PoE in) | count/type V (techspecs "(1) 1/2.5 GbE RJ45 port") | authored on a rim plate; official bottom view shows it in an UNDERSIDE recess: mismatch |

## PSU, fans and slots
No PSU/fan/slot (PoE+ 44-57 V, 21 W max, V). No anchors.

## Hooks
`port_001..004` (ordinal = pack order), `led_sys_status` (techspecs: system LED white/blue, ring on the face), no `btn_` (reset exists on the underside, no published function mapping beyond reset; not modelled).

## Measurement attempt (7 Nov 2026)
Official techspecs page + 17 product images from cdn.ecomm.ui.com read (ui.com). Images 2b8d218d (bottom) and abca9317 (labelled: reset button, 2.5 GbE PoE-in RJ45) give the port location only qualitatively.
scale_factor=UNMEASURED (no official image with a usable port/outlet face was obtained or measured). Downloads: `memory-vault/research/3d-sources/`, never committed.

## Open items
- Port position mismatch (rim vs underside recess); the round builder has no underside panel. Remaining UNVERIFIED: radio anchors, reset button position.
- Verified requires a rebuilt underside port; stays preview.

## Note (8 Nov 2026)
Underside-port support not added: the round builder only has a rim plate and the `rim` anchor plane is consumed by the frontend; an underside plane would change both, and the recess position is only qualitative in the official images (UNMEASURED). Stays `fidelity: preview` (reason: underside port).
