# NetGeo Codex → Claude handoff

- Branch: `feat/fidelity-rollout-r1-126`
- Checkpoint: `5494a52` (`fix: finalize R1 fidelity geometry and anchors`)
- Status: R1 visual-fidelity scope complete; no remaining Codex items in this slice.
- Cisco: ASR9006, C8235-E-G2, C9166, C9300-48P/NM-8X, C9500-32C.
- Juniper: MX204, QFX5120-48Y.
- MikroTik: cAP ax, CCR2004, CCR2116, CRS326, hEX, LtAP LTE7, RB5009.
- Deliverables: rebuilt GLBs, front and three-quarter QA renders, exact visual chassis/port layouts, separate logo nodes, and R1 port anchors. C9300 and MX204 PSU/fan FRU anchors were validated.
- Asset report: `.qa/fidelity-r1/asset-stats.json`; largest GLB is about 162.3 KB, below the 1.5 MB limit.
- Verification: Ruff passed; frontend typecheck passed; focused Vitest passed (52 tests across 3 files); staged diff check passed before commit.
- Integration: review this checkpoint and integrate only under the repository contract and user authority. Nothing was pushed, merged, tagged, released, deployed, or published.
- Limiter: Codex stopped opening new work at 85% of the five-hour window.
