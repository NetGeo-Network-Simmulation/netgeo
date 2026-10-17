# UX-2 backend gap

No server-side auto-rack preview/commit endpoint exists at this branch tip.

UX-2 therefore builds the preview client-side from the topology, rack list, device catalog RU/power fields, and `GET /racks/{id}/power`, then confirms with the existing per-node PATCH endpoint. The preview is deterministic and balances projected maximum watts/BTU, but it cannot enforce a facility/rack power or heat ceiling because the current rack model exposes no such capacity fields.

Recommended backend follow-up: one dry-run endpoint returning placements, rejected devices, capacity violations, and a revision token; one atomic confirm endpoint accepting that token so concurrent rack edits cannot partially invalidate the preview.
