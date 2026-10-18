# UX-2 backend gaps

## Resolved by UX-BE (UI P1)

- **Re-port**: `PATCH /api/links/{id}` now accepts `a_iface` / `b_iface` and moves the ends atomically, keeping the Link id and its Cable. `lib/cableSync.ts` calls it for both re-port and undo (undo = PATCH back to the old ifaces); refusals (`port_not_found`, `same_port`, `media_port_mismatch`, `cage_mismatch`, `port_occupied`) are shown with human copy plus the backend reason. The old delete/recreate flow is gone.
- **Auto-rack**: `POST /api/projects/{id}/auto-rack/preview` and `/confirm` replace the client-side planner and the per-node PATCH loop (see item 2 of UI P1).
