# UX-2 landed-state audit

Checked at `7dceb31` before UX-2 code changes. The September QA requests were partly implemented already:

- Rack click picker: `Rack3DElevationPanel` opens `RackDevicePicker` from a free RU and creates then places the selected catalog SKU.
- Rack placement: existing unplaced nodes can be selected from the tray and placed by clicking a valid RU; placed devices can be dragged between RUs/racks.
- Port click-to-connect: Cable Mode raycasts real/instanced port anchors, then creates a logical Link and its physical Cable.
- Topology cable planning: link mode has cable choice, compatible/free-port selection, creates Link + Cable, and rejects incompatible endpoints.
- Natural rear cables: `rack3d.ts` routes same-rack, cross-rack and external runs through panel standoffs, combs, exits and overhead tray paths with bend-radius handling.
- Topology -> physical sync: creating a topology link also creates a cable plan and updates the shared topology query cache.
- Physical -> topology sync: creating a 3D patch upserts its Link into the shared topology store immediately, then invalidates topology/plant queries.
- Topology re-port: React Flow edge endpoint reconnect opens a port picker, but currently deletes/recreates the Link/Cable and has no undo.
- Missing: cable-end drag/re-port in the rack view, shared re-port undo, and explicit estimate labels for derived cable lengths.
- Missing: topology-first auto-rack preview/confirm. The rack view only exposes a manual “Unplaced” tray.
- Missing backend surface: there is no auto-rack dry-run/commit endpoint; only node PATCH, rack power reports and topology/plant APIs exist.

UX-2 therefore extends the existing paths instead of replacing them.
