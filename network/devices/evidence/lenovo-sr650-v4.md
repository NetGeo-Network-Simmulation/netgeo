# Lenovo ThinkSystem SR650 V4 (servers:lenovo-sr650-v4)
`fidelity: verified` (chassis size V, rear layout and front bay row measured on the official Lenovo Press figures, 7 Nov 2026)

GLB `frontend/public/3d/brands/lenovo/sr650-v4.glb`, builder `_build_server` (`tools/blender/fidelity_devices.py`), spec `fidelity_spec.lenovo_sr650_v4`.
Status key: V = vendor-primary source read; UNVERIFIED = authored from product imagery or inference. X/Z offsets are mm from the plane centre (+X right as seen looking at that plane), `position_source` = derived-from-official-image.

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 445 x 796 x 87 mm (482 mm wide with latches; depth with latches, bezel removed). GLB depth rebuilt 764 -> 796 | V | https://pubs.lenovo.com/sr650-v4/server_specifications_mechanical (also https://lenovopress.lenovo.com/lp2127-thinksystem-sr650-v4-server: 445 x 796 x 87) | n/a (V) |
| Form | 2U | V | same | n/a (V) |

## Ports
Pack order = hook ordinal order. The pack has ONE chassis port; the data NICs are module-hosted (OCP / PCIe cards).
| Ordinal | Pack ifname | Connector | Standard | Position (x, z) mm | Status | position_source |
|---|---|---|---|---|---|---|
| 1 | mgmt-eth0 | RJ45 (dedicated XCC remote management, 1GbE) | generic 8P8C, no standard claim | rear (19.7, -33.2) | count V (lp2127: dedicated RJ-45 XCC port at the rear), position V-by-image | derived-from-official-image: https://lenovopress.lenovo.com/assets/images/LP2127/SR650%20V4%20rear%20view.png (scale_factor=0.4049 mm/px (445 mm / 1099 px chassis body, rear figure)) |
Not pack ports (no hook): 2 x USB 3 (rear, x=1.9, z=-28.3/-36.0), VGA (rear, x=-29.7, z=-33.2); front USB, mini-DP and operator panel sit in the rack ears and are not modelled.
Front drive bays (not pack ports): 24 x 2.5-inch in one row numbered 0-23 (figure label), pitch 17.41 mm, x0=-198.7, z=-2.8; front scale_factor=0.4335 mm/px (482 mm with latches V / 1112 px), about +/-2% (height cross-check 85 mm vs V 87 mm).

## PSU, fans and slots
| Item | Value | Status | position_source |
|---|---|---|---|
| PSU bays | 2, rear, hot-swap, `psu_bay_1/2` at (-178.7, -21.5) and (179.0, -21.5); module face 77.7 x 42.1 mm (measured, not the Lenovo CRPS drawing) | count/hot-swap V (lp2127), position and size V-by-image | derived-from-official-image: rear view figure (scale_factor=0.4049 mm/px) |
| PCIe slots | 10 = riser 1 slots 1-2 (r1s1-2, low-profile, x=-173.5), riser 2 slots 3-5 (r2s1-3, x=-74.7), riser 3 slots 6-8 (r3s1-3, x=67.1), riser 4 slots 9-10 (r4s1-2, x=181.6); rows z=30.0 / 10.1 / -9.7; 60.3 mm wide (low-profile) or 100.4 mm (full-height) x 13.5 mm | grouping V (lp2127), slot numbers V (printed in figure), position V-by-image | same |
| OCP 3.0 | 2, `slot_ocp1/2` at (-92.9, -32.0) and (91.8, -32.0), 69.6 x 16.2 mm | count V, position V-by-image | same |
| Fans | internal, not in the pack, no anchor | n/a | n/a |

## Standards status (CEO C-3D13b)
| Connector | Standard claim | Status |
|---|---|---|
| RJ45, USB, VGA, IEC C13 inlet | none claimed (generic openings) | UNVERIFIED |
| OCP 3.0 / PCIe bracket | none claimed beyond measured slot envelope | UNVERIFIED (OCP NIC 3.0 / PCI-SIG text not read) |

## Hooks
`port_001` (mgmt-eth0) with `led_p001_link/act`; `psu_bay_1/2`; `slot_r1s1..r4s2`, `slot_ocp1/2` (slot ids = pack). No `btn_`/`led_sys_*` (operator panel is in the ear), no `fan_bay`.

## Open items
- Row z offsets +/-1 mm (figure has no perspective but is a render, not CAD); front scale about +/-2%.
- Ear-mounted USB / mini-DP / operator panel not modelled; XCC system LEDs not hooked.
- Default PSU population is UNVERIFIED in the pack (bays start empty).

## Measurement (official images, 7 Nov 2026)
Downloaded to the vault (not in the repo): `research/3d-sources/lenovo-sr650-v4/` (`front.png`, `rear.png`; `dl-*.png` are byte-identical re-downloads).
- Rear: `https://lenovopress.lenovo.com/assets/images/LP2127/SR650%20V4%20rear%20view.png` (1199x452); chassis body x 30.7..1130 px = 1099 px = 445 mm V => **scale_factor 0.4049 mm/px**. PSU centres are symmetric within 0.3 mm (-178.7 / +179.0) which cross-checks the scale. Height 212 px => 85.8 mm (V 87).
- Front: `https://lenovopress.lenovo.com/assets/images/LP2127/SR650%20V4%20front%20view.png` (1224x552); ear to ear 1112 px = 482 mm V => **scale_factor 0.4335 mm/px**.
- Old front (3 rows of 8 bays, 764 mm deep) disagreed with the figure (one row of 24, 796 mm): spec and GLB rebuilt.
- Tolerance about +/-0.5 mm horizontally, +/-1 mm vertically (rear); front about +/-2%.
