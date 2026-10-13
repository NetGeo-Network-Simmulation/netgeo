# Visual fidelity standard

`fidelity.py` is the shared Blender geometry library, `fidelity_spec.py` holds
vendor skins and physical faceplate coordinates, and `fidelity_textures.py`
draws the committed texture atlases without copying vendor photos or artwork.

## Primitive API

- `rj45`: shielded 8P8C opening with latch notch, contacts, and optional LED windows.
- `sfp_cage` / `qsfp_cage`: recessed cage, EMI lip/fingers, card slot, and optional transceiver/pull tab.
- `usb_a`, `usb_c`, `micro_usb`, `rj45_console`, `reset_pinhole`, `led`, `button`, `screw`.
- `psu_module`, `fan_tray`, `blank_plate`, and `rack_ear` for removable rear parts and mounting hardware.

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
blender --background --python tools/blender/build_assets.py -- --only-fidelity
```

## Rollout checklist

1. Verify the vendor envelope, panel side, inventory, PSU/fan layout, and port numbering against primary sources.
2. Add physical coordinates and labels to `fidelity_spec.py`; mark inferred offsets in the device provenance.
3. Build with shared primitives; preserve existing anchor/node names and the exact physical envelope.
4. Add a skin and a separate generated logo only when `trademark_pending` metadata and rights wording are present.
5. Rebuild only the intended GLB, keep it at or below 1.5 MB, and inspect front plus three-quarter renders.
6. Run focused ruff, frontend typecheck, asset/anchor tests, manifest rights tests, and `git diff --check`.
