# CyberPower PDU81105 (power:cyberpower-pdu81105)

GLB `frontend/public/3d/brands/cyberpower/pdu81105.glb`; `fidelity: preview` (kept: see Open items). Status key: V = vendor-primary source read; UNVERIFIED = authored/inferred. All offsets mm, position_source = authored (no scale_factor measured).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x H x D | 56 x 1665 x 48 mm, 0U, 8.0 kg | V | https://www.cyberpower.com/tw/EN/product/sku/pdu81105 | n/a |

## Ports
| Hook | Connector | Status | position_source |
|---|---|---|---|
| outlet_01..21 | IEC C13 x21 | count V; position UNVERIFIED (uniform 33 mm pitch is a cue) | authored |
| outlet_22..24 | IEC C19 x3 | count V; position UNVERIFIED | authored |
Input: 1 x NEMA L6-30P fixed cord (V), not modelled, so no inlet_ node. No network port in the pack.

## PSU, fans and slots
No PSU/fan/slot. Two 20 A bank breakers drawn; outlet-to-bank mapping not published.

## Hooks
`outlet_01..24` (pack order C13 then C19).

## Measurement attempt (7 Nov 2026)
curl of the product page worked (200); productImg_big.png is a placeholder of another product (not used).
scale_factor=UNMEASURED (no official image with a usable port/outlet face was obtained or measured). Downloads: `memory-vault/research/3d-sources/`, never committed.

## Open items
- The vendor page serves only a generic placeholder image (a tower UPS, not this PDU) and no datasheet with a drawing: no official outlet layout -> preview.

## Measurement attempt (8 Nov 2026, built-in browser)
cyberpower.com /us/en and /global/en `product/sku/pdu81105` redirect to the site home page (no product page, no image) in the browser pane. scale_factor stays UNMEASURED; device stays `fidelity: preview` (reason: no official image).
