# Blender asset pipeline (NG-PH3D 3a)

Headless script that generates the connector-boot / cage GLB assets used by
`frontend/src/lib/three/rack3d.ts` (via `frontend/src/lib/three/bootAssets.ts`).

## Rebuild from scratch

Run Blender through `python tools/blender/run_blender.py` (one process at a time, adaptive desktop CPU/RAM reserve,
CPU-only Mesa so the Intel iGPU remains available to the compositor);
see "Running Blender safely" in `FIDELITY.md`.

Requires Blender 5.2.0 LTS (tested at `/usr/bin/blender`):

```sh
blender --background --python tools/blender/build_assets.py
```

Writes `frontend/public/3d/{boot-rj45,boot-lc,cage-sfp,cage-qsfp,cage-rj11,
cabinet-outdoor,tower-monopole,tower-lattice4,tower-lattice3}.glb`. A few
non-fatal `ERROR`/`DeprecationWarning` lines about OCIO colour management,
Draco, and MeshOptimizer are expected — none affect the exported geometry.

## Source of truth

`build_assets.py` is the source of truth, not the `.glb` files. The GLBs
**are committed** so CI and normal builds never need Blender installed — only
someone changing the model geometry needs to re-run the script and commit
the new output.

The pipeline is deterministic: re-running it reproduces byte-identical GLBs
(verified via `sha256sum`) as long as the script and Blender version are
unchanged.

Every dimension modelled is sourced from
`docs/design/24-DEVICE-PHYSICAL-SPEC.md` §2.a/§2.c — see the script's own
module docstring for the exact citations and scope boundary (only
dimension-verified parts are modelled with real numbers).

The outdoor cabinet (Slice 5) uses a real, sourced footprint (Rittal TS 8
Type 3R, 600x800x2000mm) — see `build_cabinet_outdoor()`. The tower
structures (Slice 7, `build_monopole()`/`build_lattice_tower()`) are
NORMALIZED to unit height (1.0) instead: no authoritative height range
exists for any tower type (only vendor-blog numbers, excluded as a fact
source — see the `tower-structure-taxonomy` memory note), so these meshes
are representative silhouettes meant to be rescaled at render time, not a
vendor dimension claim.

## Enclosures (RACK-1)

`rack_models.py` builds vendor enclosures from one parametric builder (RACKS table: only SKUs with read vendor
documents). `python3 tools/blender/run_blender.py --group 4 build rack-apc rack-rittal` writes
`frontend/public/3d/racks/*.glb`; `rack3d.ts` loads them through `rackAssets.ts` and keeps the procedural enclosure for
any rack without a model. Named nodes: `door_front`, `door_rear_l/r` (hinge pivots), `rail_fl/fr/rl/rr`,
`pdu_mount_l/r`, `roof_entry_*`. Budget: <= 4 materials, ~4k triangles.
