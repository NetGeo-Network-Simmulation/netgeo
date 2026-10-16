# Device Library UI audit

Baseline: `frontend/src/components/map/DeviceLibraryModal.tsx` at `60d44a5`.

1. The 2/3-column card grid has no search or filters, so finding one SKU requires scanning the full catalogue.
2. Every device card is mounted at once; the layout does not scale cleanly beyond 130 SKUs.
3. Cards show only name and broad category, omitting vendor, placement, physical dimensions, power, ports, and lifecycle/evidence cues needed to choose the right SKU.
4. There is no selected-device or Physical-style detail view and no GLB preview, so visually similar models cannot be compared.
5. Module bays and compatible modules are invisible even though the device and module APIs already expose them.
6. The catalogue cards are not keyboard-selectable; custom-device delete is hover-only and therefore undiscoverable to keyboard and touch users.
7. Loading and request-failure states exist, but filtered-empty state, filter reset, result count, and retry-oriented context do not.
8. The narrow `max-w-2xl` modal spends desktop width on wrapping instead of supporting a scan-list/detail-pane workflow.
9. Category accents use hard-coded hex colours rather than NetGeo's semantic `fg`/`recess` theme tokens.

No baseline screenshot was captured: this worktree has no running authenticated backend/browser fixture. The implementation is covered by component tests; Claude's assigned browser QA remains the visual evidence step.
