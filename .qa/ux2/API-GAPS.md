# UX-2 backend gap

No server-side auto-rack preview/commit endpoint exists at this branch tip.

UX-2 therefore builds the preview client-side from the topology, rack list, device catalog RU/power fields, and `GET /racks/{id}/power`, then confirms with the existing per-node PATCH endpoint. The preview is deterministic and balances projected maximum watts/BTU, but it cannot enforce a facility/rack power or heat ceiling because the current rack model exposes no such capacity fields.

Recommended backend follow-up: one dry-run endpoint returning placements, rejected devices, capacity violations, and a revision token; one atomic confirm endpoint accepting that token so concurrent rack edits cannot partially invalidate the preview.

There is also no endpoint that changes `a_iface` / `b_iface` on an existing Link: `PATCH /links/{id}` only accepts bandwidth, delay, loss, MTU and status. UX-2 therefore re-ports with the existing delete/create Link flow, recreates the Cable with its media/optic/profile metadata, and exposes undo. This is best-effort rather than atomic; the backend follow-up should add an atomic re-port operation that preserves the Link/Cable identity.
