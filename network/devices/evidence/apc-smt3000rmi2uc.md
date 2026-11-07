# APC Smart-UPS SMT3000RMI2UC (power:apc-smt3000rmi2uc)

GLB `frontend/public/3d/brands/apc/smt3000rmi2uc.glb`; `fidelity: preview` (kept: see Open items). Status key: V = vendor-primary source read; UNVERIFIED = authored/inferred. All offsets mm, position_source = authored (no scale_factor measured).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 432 x 683 x 86 mm, 2U, 44.28 kg | V | https://www.se.com/us/en/product/download-pdf/SMT3000RMI2UC?filename=APC_SMT3000RMI2UC.pdf (pack provenance) | n/a |

## Ports
| Hook | Connector | Status | position_source |
|---|---|---|---|
| outlet_01..08 | IEC C13 x8 | count V; no standard claim, position UNVERIFIED | authored |
| outlet_09 | IEC C19 x1 | count V, position UNVERIFIED | authored |
| inlet_1 | IEC C20 | V | authored |
No network ports in the pack (SmartConnect/SmartSlot are card slot), so no port_ nodes.

## PSU, fans and slots
Battery: cartridge RBC43, not extendable (no EBM, V). Card slot `slot_card1` (SmartSlot, V in pack). No PSU/fan anchors.

## Hooks
`outlet_01..09`, `inlet_1`, `scr_main` (LCD). No `btn_`: four keys have no published function mapping.

## Measurement attempt (7 Nov 2026)
curl 403 on se.com PDF, apc.com, download.se.com images (7 Nov). WebFetch product page: outlets 8x C13 + 1x C19, LCD, SmartSlot; no layout.
scale_factor=UNMEASURED (no official image with a usable port/outlet face was obtained or measured). Downloads: `memory-vault/research/3d-sources/`, never committed.

## Open items
- se.com / download.se.com / apc.com return HTTP 403 to curl and WebFetch cannot save images: no official image obtained, outlet layout UNVERIFIED -> preview.
- Battery anchor not modelled (internal).
