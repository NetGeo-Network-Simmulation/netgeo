# APC Smart-UPS SMT3000RMI2UC (power:apc-smt3000rmi2uc)

GLB `frontend/public/3d/brands/apc/smt3000rmi2uc.glb`; `fidelity: preview` (kept: see Open items). Status key: V = vendor-primary source read; UNVERIFIED = authored/inferred. All offsets mm, position_source = authored (no scale_factor measured).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 432 x 683 x 86 mm, 2U, 44.28 kg | V | https://www.se.com/us/en/product/download-pdf/SMT3000RMI2UC?filename=APC_SMT3000RMI2UC.pdf (pack provenance) | n/a |

## Ports
| Hook | Connector | Status | position_source |
|---|---|---|---|
| outlet_01..08 | IEC C13 x8 | count V; no standard claim; x=-176.1,-152.6,-129.2,-105.5, z=+19.7 / -15.5 | measured, official rear photo, scale_factor=0.3000 mm/px (see Measurement 8 Nov) |
| outlet_09 | IEC C19 x1 | count V; x=-55.8, z=+17.3 | measured, same photo |
| inlet_1 | IEC C20 | V; x=-53.4, z=-19.1 (was authored at x=+172, wrong side) | measured, same photo |
No network ports in the pack (SmartConnect/SmartSlot are card slot), so no port_ nodes.

## PSU, fans and slots
Battery: cartridge RBC43, not extendable (no EBM, V). Card slot `slot_card1` (SmartSlot, V in pack). No PSU/fan anchors.

## Hooks
`outlet_01..09`, `inlet_1`, `scr_main` (LCD). No `btn_`: four keys have no published function mapping.

## Measurement attempt (7 Nov 2026)
curl 403 on se.com PDF, apc.com, download.se.com images (7 Nov). WebFetch product page: outlets 8x C13 + 1x C19, LCD, SmartSlot; no layout.
scale_factor=UNMEASURED (no official image with a usable port/outlet face was obtained or measured). Downloads: `memory-vault/research/3d-sources/`, never committed.

## Open items
- Rear layout now measured (browser pane opens download.se.com; curl 403). Front LCD/key positions UNVERIFIED -> preview.
- Battery anchor not modelled (internal).

## Measurement (8 Nov 2026, built-in browser)
Official Schneider/APC rear photo `https://download.se.com/files?p_Doc_Ref=SPD_CENZ-AW7THD_B_H&p_File_Type=rendition_1500_jpg&default_image=DefaultProductImage.png`, natural 1500x1500 px, orthographic rear view. Chassis x 27..1466 px = 432 mm V (scale_factor 0.3000 mm/px), y 606..895 px = 87 mm (V 86). Read by pixel scan, mirrored (seen from behind). C13 jacks 74x100 px, pitch 78.7 px; C19 114x85 px; C20 104x77 px; SmartSlot cover 210x120 px (63x36 mm) at x=+174.2; two RJ45-sized openings at x=+173.9 and +154.2 (function UNVERIFIED, cosmetic). Outlet order inside a row is not labelled in the photo; positions are what is verified, not the numbering.
Front: the only official front images are in-rack renders (SPD_CENZ-AW7THD_A_H / D_H); LCD blue area x 1008..1113 px but the face edges are low contrast (scale 0.53-0.54 mm/px, +/-4 mm), so the front scale_factor stays UNMEASURED and the LCD offset UNVERIFIED -> device stays `fidelity: preview` (reason: front LCD/keys).
