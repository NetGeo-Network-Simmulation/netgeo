# Visual fidelity standard

`fidelity.py` is the shared Blender geometry library, `fidelity_spec.py` holds
vendor skins and physical faceplate coordinates, and `fidelity_textures.py`
draws the committed texture atlases without copying vendor photos or artwork.

## Primitive API

- `rj45`: shielded 8P8C opening with latch notch, contacts, and optional LED windows.
- `sfp_cage` / `qsfp_cage`: recessed cage, EMI lip/fingers, card slot, and optional transceiver/pull tab.
- `usb_a`, `usb_c`, `micro_usb`, `rj45_console`, `reset_pinhole`, `led`, `button`, `screw`.
- `psu_module`, `fan_tray`, `blank_plate`, and `rack_ear` for removable rear parts and mounting hardware.
- `iec_inlet` (fixed-supply C14 inlet) and `lcm` (small front display bezel).

All dimensions are millimetres. Front is `-Y`, rear is `+Y`, `+X` is right,
and `+Z` is up. Primitives cut real panel openings, use no booleans, and must
not create coplanar surfaces. Keep a bezel narrower than its port pitch.

## Vendor skins and logos

`SKINS` defines shell/face/rear/top colours, PBR roughness and metalness,
silkscreen colours, rack-ear finish, and logo aspect ratio. Face atlases contain
only generated labels and vent patterns. Each logo is a generated transparent
PNG on a separate object and material named `logo`, so the runtime can hide it.
Any manifest entry using one must set `trademark_pending: true`; its pack rights
notice must say permission is pending and that the logo is outside Apache-2.0.
Vendor atlases are capped at 1024 px wide. Repeated primitive faces are merged
by material, so each chassis exports as one primitive per skin layer.

Rear FRUs are separate GLBs under `public/3d/modules/`. A host exposes empty
nodes named `psu_bay_<n>` / `fan_bay_<n>` at the exterior bay face; every FRU's
origin is its exterior face and its body extends inward. Adding a part to the
frontend registry is enough to make it loadable by the rack view.

Regenerate textures before Blender builds:

```powershell
python tools/blender/fidelity_textures.py
python tools/blender/run_blender.py build            # every fidelity GLB, or: build c9300 mx204 ...
```

## Running Blender safely

The machine has little RAM and several agents share it, so never call `blender` directly.
Always go through `tools/blender/run_blender.py`:

```powershell
python tools/blender/run_blender.py build [key ...]
python tools/blender/run_blender.py render <glb> <out-prefix> front 34 [--width 1600] [--samples 16]
python tools/blender/run_blender.py script <script.py> [args ...]
```

- **One Blender at a time, machine-wide.** The runner takes an exclusive lock
  (`netgeo-blender.lock` in the user temp dir). A second run prints who holds it and waits;
  it gives up after `--lock-timeout` (default 1800 s). Do not start Blender by any other route
  while another agent may be using it.
- **One short-lived process per SKU** (`--group N` for N keys per process), `--background --factory-startup`,
  so memory goes back to the OS between SKUs. Build scripts disable undo and `release()` every datablock after each export.
- **Thread cap:** `-t` defaults to `min(4, cores/2)`; override with `--threads`. The child runs at below-normal priority.
- **RAM guard:** `--max-ram-mb` (default 3072) kills the Blender process and exits 3 if its working set
  is exceeded (needs `psutil`; without it the guard is off and the runner warns). Builds peak near 0.2 GB;
  an Eevee QA render sits at about 1.3-1.6 GB however small the image, so never run two at once.
- **QA renders use Eevee** (`BLENDER_EEVEE` on Blender 5.x), 1600 px wide, 16 samples by default.
  Raise `--width`/`--samples` only for a final close-up.

## Rollout checklist

1. Verify the vendor envelope, panel side, inventory, PSU/fan layout, and port numbering against primary sources.
2. Add physical coordinates and labels to `fidelity_spec.py`; mark inferred offsets in the device provenance.
3. Build with shared primitives; preserve existing anchor/node names and the exact physical envelope.
4. Add a skin and a separate generated logo only when `trademark_pending` metadata and rights wording are present.
5. Rebuild only the intended GLB, keep it at or below 1.5 MB, and inspect front plus three-quarter renders.
6. Run focused ruff, frontend typecheck, asset/anchor tests, manifest rights tests, and `git diff --check`.
