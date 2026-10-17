# GLB-IND1-FIX QA

All six assets were rebuilt and rendered through `tools/blender/run_blender.py` only. The `before/` directory preserves the source review view for each finding; `after/` contains 1600 px front, three-quarter, and rear-three-quarter renders.

| SKU | Before → after bbox (W × D × H mm) | Port count before → after | Fix verified |
|---|---:|---:|---|
| FortiGate 700G | 482.67 × 342.04 × 44.43 → same | 8 RJ45 + 20 SFP + 4 SFP28 → same | STATUS / HA / ALARM / POWER cluster |
| FortiGate 200G | 482.67 × 379.88 × 44.43 → same | 16 RJ45 + 12 SFP → same | Signed Firmware control label |
| SonicWall NSsp 15700 | 482.42 × 686.04 × 87.89 → same | 16 SFP + 10 QSFP → same | two populated 1200 W PSU faceplates |
| Celestica DS5000 | 482.42 × 750.00 × 86.91 → same | 64 OSFP + 2 SFP28 → same | column-major OSFP labels (1–4 per vertical group) |
| Celestica ES1500-48 | 482.67 × 395.51 × 43.46 → same | 48 RJ45 + 4 SFP28 → same | combo OOB SFP and PWR/FAN/ALM/STAT LEDs |
| Ericsson Router 6678 | 482.42 × 509.77 × 43.95 → same | 30 QSFP28 + 4 QSFP56-DD → same | local-control cluster moved right |

Exact Blender measurements are in `before-asset-stats.json` and `after-asset-stats.json`. The focused IND1 asset test verifies the unchanged GLB envelopes and all PSU/fan anchor names.
