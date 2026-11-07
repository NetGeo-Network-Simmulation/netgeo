# RUCKUS R770 (wireless-ap:ruckus-r770)

GLB `frontend/public/3d/brands/ruckus/r770.glb`; `fidelity: preview` (kept: see Open items). Status key: V = vendor-primary source read; UNVERIFIED = authored/inferred. All offsets mm, position_source = authored (no scale_factor measured).

## Chassis
| Item | Value | Status | Source | position_source |
|---|---|---|---|---|
| W x D x H | 233 x 233 x 59 mm, 1.36 kg | V | https://es.ruckusnetworks.com/globalassets/digizuite/986963-ds-ruckus-r770-pa-118269-en.pdf (dimension drawing p.2) | n/a |

## Ports
| Ifname | Connector | Status | position_source |
|---|---|---|---|
| eth0 (port_001) | one 100M/1/2.5/5/10G PoE RJ-45 | count/type V (datasheet) | (38,-4) authored |
| eth1 (port_002) | one 10M/100M/1G RJ-45 | count/type V | (62,-4) authored |
Datasheet photo shows 2 RJ-45 + DC jack + USB 2.0 A on the rim; the pack lists no USB/DC interfaces.

## PSU, fans and slots
No PSU/fan/slot (802.3bt PoE or optional 48 V adapter).

## Hooks
`port_001..002` with `led_p001/2_link/act`, `led_sys_status`, `btn_reset` (action reset).

## Measurement attempt (7 Nov 2026)
Datasheet PDF (ruckus domain, 1.3 MB) read: text + page 2 photos; no scale measured.
scale_factor=UNMEASURED (no official image with a usable port/outlet face was obtained or measured). Downloads: `memory-vault/research/3d-sources/`, never committed.

## Open items
- Which RJ-45 is the 10G PoE port is not stated in the datasheet text; eth0/eth1 order UNVERIFIED, hence preview.
- LED/reset positions authored.

## Measurement attempt (8 Nov 2026)
Datasheet `https://es.ruckusnetworks.com/globalassets/digizuite/986963-ds-ruckus-r770-pa-118269-en.pdf` text confirms (V): "One 100M/1/2.5/5/10G Ethernet (PoE) port and one 10M/100M/1G Ethernet port", so eth0 = the 10G PoE jack. The page-2 underside photo is perspective and shows, left to right, USB-A, RJ45, RJ45, DC jack with no legible labels, so which RJ45 is the 10G port is still not identifiable; no scale_factor possible (UNMEASURED). commscope.com R770 product page returned 404. Stays `fidelity: preview` (reason: jack order).
