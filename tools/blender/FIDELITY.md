# Visual fidelity standard

`fidelity.py` is the shared Blender geometry library, `fidelity_spec.py` holds
vendor skins and physical faceplate coordinates, and `fidelity_textures.py`
draws the texture atlases (generated locally, not committed) without copying vendor photos or artwork.

## The standard every device meets

Enforced for every packed device by `backend/tests/test_3d_standard.py`. What still fails is listed there with its reason (`ALLOW`);
the list may only shrink, an entry that passes fails the test.

1. **Ports.** One `port_NNN` hook per pack interface, in pack order. A shelf whose boards the app seats has none; the boards bring them.
2. **Facts on every hook.** `type`, `pack_type`, `plane`, `ordinal`, `ifname`.
3. **Real connectors.** The hook sits on an opening at least 3 mm deep (`recess_mm`, written by the builder; 0 when a larger opening
   swallowed the connector).
4. **Lights.** Two LED quads per RJ45, one per cage, and the system lights the maker's documents name.
5. **The rear.** A rack unit shows at least four parts there, counted in `rear_parts`: inlets or terminals, bays, fans, ports, ground, one
   per perforated field, one for the cover screws. Perforation is cut (`fx.vent_field`), never painted. Only what the pack or a cited
   document states is drawn. A device that has everything at the front says so in `front_access`, with the source.
6. **Modules.** One anchor per pack slot, with the slot's own id.
7. **Legible faces.** Front and rear at 4 px/mm or more (`atlas_px_mm`); a flat rack face takes 2048 px. Two faces taller than 8192 px
   together stand side by side.
8. **Envelope.** Within 3 mm of every dimension the pack states; rack ears make 482.6 mm.
9. **Weight.** At most 1.5 MB a model and 35 MB in all, textures as lossless WebP.
10. **Inlets.** A supply that is built in shows as many power inlets as the pack counts, of the kind its `inlet_type` names; each has an `inlet_N` hook, where the app plugs in cord N. A supply in a bay brings its own.

How the builder does it: every connector primitive records what it cut (`Model.sockets`). `Model.wire_ports` gives each pack interface the
next connector of its kind in drawing order (management ports take what the data ports leave) and prints `NOPORT` when none is left. A SKU
whose hooks were measured one by one (`spec.Hooks`) keeps its own list. Boards in a shelf are `fx.Card` plates 3 mm inside it
(`bay_faces`, `card_faces`), and a port that lies on a board is cut into that board. Ceiling access points share `_ap_underside`:
mounting plate, pocket, and the sockets the data sheet lists (`underside`).

A cage must have room for its module: an SFP body is 13.55 mm wide (SFF-8432), so a pitch under 13.8 mm is wrong.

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
The atlas is 1024 px wide, 2048 px for a flat rack unit, and never under 4 px/mm; dense 1U faces with small
silkscreen may opt into 4096 px. A SKU whose skin has `logo: None` carries no mark. The panel regions carry a 24 px gutter so mip levels do not
blend rear/top art into the front. Repeated primitive faces are merged by
material, so each chassis exports as one primitive per skin layer.

Rear FRUs are separate GLBs under `public/3d/modules/`. A host exposes empty
nodes named `psu_bay_<n>` / `fan_bay_<n>` at the exterior bay face; every FRU's
origin is its exterior face and its body extends inward. Adding a part to the
frontend registry is enough to make it loadable by the rack view.

Textures are not tracked in git (`tools/blender/textures/` is git-ignored).
Generate them locally before every Blender build. The generated logos are
`trademark_pending` re-drawings outside the Apache-2.0 grant; there is no private
distribution of them, and logo nodes are pruned from public GLB bundles.

**Tracked GLBs are logo-free.** After every `run_blender.py build`, `scripts/glb_logo_prune.py` (`split_tree`)
rewrites each GLB under `frontend/public/3d/` that carries logo geometry to its pruned form (same anchors and
bbox, meshopt-safe, deterministic) and keeps the logo original at the same relative path under
`frontend/public/3d-local/` (git-ignored, never in `dist/`). To see the logos locally, set `VITE_LOCAL_3D=1`
(for example in `frontend/.env.local`); the loader then tries `/3d-local/...` first and falls back to the
tracked model. A build that bypasses `run_blender.py` can be split by hand with
`python3 scripts/glb_logo_prune.py`. `backend/tests/test_tracked_glb_logo_free.py` fails if any tracked GLB
still has logo bytes.

Generate textures, then build:

```powershell
python tools/blender/fidelity_textures.py
python tools/blender/run_blender.py build            # every fidelity GLB, or: build c9300 mx204 ...
```

## Interaction hooks (naming convention)

Rebuilt GLBs carry named nodes so a later instancing / LED-shader slice can drive them without re-exporting. All are
empties (glTF nodes, units m, Blender -Y front) with `extras`; positions are the real connector / LED / button centres
on the front or rear plane. Source of truth: `fidelity_spec.Hooks` (data in the SKU) -> `fidelity_devices._emit_hooks`, or the pack itself
through `fidelity.Model.wire_ports` for a SKU without such a list.

| Node | extras | Meaning |
|---|---|---|
| `port_NNN` | `type` (physical connector: rj45, sfp, sfp28, qsfp, usb-a, usb-c, mini-dp, sc-apc, rj11, ocp3-slot, radio), `pack_type` (the pack `ports[].type`), `ordinal` (= NNN, pack interface order), `ifname`, `plane`, optional `role`/`slot`/`populated`/`virtual` | one pack interface; combo ports have one node (`combo_sfp` = second connector position); an OCP NIC interface sits at its slot centre (`populated: false`) |
| `led_pNNN_link`, `led_pNNN_act` | `led_index`, `port`, `scheme` (`rj45-2led` link left / act right in the jack's LED windows; `sfp-1led` one LED above the cage) | per-port LED |
| `led_sys_<name>` | `led_index`, `palette` | chassis LED (power, uid, sys, alm ...) |
| `btn_<action>` | `action`, `travel_mm`, `latch` | physical button (power, reset, mode, uid; up, down, ok, esc beside a display; `unknown` when no source says what it does) |
| `scr_main` | `kind`, `px` | real display only; `lcm()` and `button()` register these hooks by themselves |
| `psu_bay_N`, `fan_bay_N`, `slot_<id>` | none | module anchors (unchanged) |

LED geometry is one merged mesh named `leds` (material `detail`, swatch `led-off`): 4 vertices per LED, vertex attribute
`_LEDIDX` (float, = the node's `led_index`, exported with `export_attributes`), so a shader can address LED *i* from a data
texture. The LED quad stands 0.12 mm proud of its plane (this adds <= 0.2 mm to the depth bbox).

Inventory (count/type/slot) of a hooked port comes from the pack's V fields; its millimetre offset is authored unless the
pack says otherwise (vendor rear-view figures are images and cannot be measured from text).

## Running Blender safely

The machine has little RAM and several agents share it, so never call `blender` directly.
Always go through `tools/blender/run_blender.py` (run it with `python3`: that interpreter has `psutil`, which the RAM
guard and the group fallback need):

```bash
python3 tools/blender/run_blender.py build [key ...]                        # up to 4 keys per Blender process
python3 tools/blender/run_blender.py render <glb> <out-prefix> front 34 [--width 1600] [--samples 16]
python3 tools/blender/run_blender.py render-many <outdir> <a.glb> <b.glb> ... front 34 [--width 1000] [--samples 16]
python3 tools/blender/run_blender.py script <script.py> [args ...]
```

Background Blender is CPU-only by policy: the launcher forces Mesa llvmpipe and bounds its worker threads, so it does
not share the Intel i915 render queue with GNOME or Codex. Builds and inspection scripts may run on the active desktop;
they automatically shrink to one SKU, reserve 2 logical cores and 4096 MiB of current `MemAvailable` for the desktop,
and run at nice 15 with idle I/O priority. Full-quality renders keep their requested resolution and samples but are
deferred while a graphical desktop session is active. The `--allow-active-desktop-render` escape hatch requires explicit
user authorization, retains the same CPU/RAM reserve and still uses software OpenGL. When authorized on an active
desktop, the runner enforces its quiet profile regardless of a larger `--threads` value: one llvmpipe worker at a 25%
duty cycle. On Linux a render may start only below 45 °C package temperature; it suspends at
50 °C, and resumes only below 45 °C. If the package sensor is absent or already warm, the render is deferred before
Blender starts. Resolution and samples stay unchanged; only wall time increases, keeping sustained CPU heat below the
project's desktop-first acoustic limit.

- **One Blender process at a time, machine-wide.** The runner takes an exclusive lock
  (`netgeo-blender.lock` in the user temp dir). A second run prints who holds it and waits;
  it gives up after `--lock-timeout` (default 1800 s). Do not start Blender by any other route
  while another agent may be using it, and never next to vitest or a full pytest run.
- **Up to 4 keys per process** (`--group N`, default 4, clamped to 1-4) with `--background --factory-startup`.
  Between keys the scripts reset the whole scene (`fidelity.release()`: every datablock incl. collections, node
  groups, images and worlds, `orphans_purge(do_local_ids, do_linked_ids, do_recursive)`, `gc.collect()`; renders call
  `read_factory_settings(use_empty=True)` plus the same purge), so memory returns to baseline and the GLBs are
  byte-identical to one-key builds. Each build prints `[mem] <key>: rss N MB after reset`.
- **Failures are isolated.** A key that throws is reported (`FAILED <key>`), the other keys still run, the Blender
  process and the runner exit non-zero at the end (unknown keys count as failures).
- **Group fallback:** before a batch the runner checks `MemAvailable`; if it is below `group x per-key peak + 1 GB`
  (320 MB per key for builds, 800 MB for renders) the group shrinks and the runner logs it. An active graphical desktop
  also forces one SKU per process.
- **Thread cap:** `-t` defaults to `min(4, cores/2)`; override with `--threads`. With a graphical desktop active,
  `--desktop-reserve-cores` (default 2 logical cores) always stays outside Blender. The child runs at below-normal priority.
- **RAM guard:** `--max-ram-mb` (default 3072) kills the whole Blender process and exits 3 if its working set
  is exceeded (needs `psutil`; without it the guard and the fallback are off and the runner warns). An Eevee QA render
  process peaked at 744 MB for 4 GLBs (front + 3/4, width 1000, 16 samples, 20 s per group of 4); larger images/samples
  need more (up to 1.6 GB seen), but the peak does not grow with the group. While a graphical desktop is active,
  `--desktop-reserve-mb` (default 4096 MB of current `MemAvailable`) is protected before the requested Blender cap is
  accepted; this uses otherwise-idle RAM without relying on a brittle fixed 1 GB ceiling.
- The runner puts Blender's own `lib/` on `LD_LIBRARY_PATH` for the child: the glTF exporter dlopen()s
  `libmeshoptimizer.so` by bare name and fails when Blender is started through a symlink (`~/.local/bin/blender`).
- **QA renders use Eevee** (`BLENDER_EEVEE` on Blender 5.x), 1600 px wide, 48 samples by default (the runner's
  `render-many` takes the same `--width`/`--samples`; use modest values for batches).

Measured 2026-10-25 on Blender 5.2.0, the same 4 chassis keys (ale-os6560, bdcom-gp3600, cdata-fd1700s,
extreme-slx9740), idle machine:

| mode | processes | wall | peak RSS per process | RSS after each reset |
|---|---|---|---|---|
| `--group 1` | 4 | 4.6 s | 303-309 MB | n/a (process exits) |
| `--group 4` (default) | 1 | 1.5 s | 312 MB | 309-311 MB (flat: no growth key to key) |

sha256 of the 4 GLBs is identical between the two modes and equal to the earlier one-key builds.

## Rollout checklist

1. Verify the vendor envelope, panel side, inventory, PSU/fan layout, and port numbering against primary sources.
2. Add physical coordinates and labels to `fidelity_spec.py`; mark inferred offsets in the device provenance.
3. Build with shared primitives; preserve existing anchor/node names and the exact physical envelope.
4. Add a skin and a separate generated logo only when `trademark_pending` metadata and rights wording are present.
5. Rebuild only the intended GLB, look at it, and run `test_3d_standard.py`; `py -3.12 -m tests.test_3d_standard` in `backend` prints every rule that fails.
6. Run focused ruff, frontend typecheck, asset/anchor tests, manifest rights tests, and `git diff --check`.

## Where pack and maker disagree (28 Dec 2026)

- iskratel-lumia-t14: the pack lists two SFP uplinks that the leaflet does not; not drawn.
- juniper-qfx5120-48y: the pack numbers its first 48 ports 1..48 and the next eight 48..55; Juniper counts 0..55, so does the model.
- adtran-sdx-6320: 1.5RU, 225 x 387 x 66 mm in Adtran's table (the model); the pack says 2U.
- barracuda-cloudgen-f400c: the four SFP belong to the sub-model F20 (Barracuda Campus, F400 Revision C); the pack lists them for the standard one.
- smartoptics-dcp-m-mux: the pack entry describes DCP-M8/40, its picture source DCP-1610; zte-zxr10-5960-56qu-hc: which uplinks are right is not known.

## Front covers

Meshes named `cover_*` belong to a front cover, `cover_hinge` is its lower edge. The app hangs them on that hinge: let down
while the rack doors stand open, shut with them, and a click moves one cover. `build_vertiv_netsure7100` is the example; the
places of its terminals are also in `frontend/src/lib/three/dcPlant.ts`.

## Breaker handles

A breaker that carries a circuit is drawn without its handle, only with the slot it moves in (`fx.breaker(..., live=True)`). The app
puts `mcb-lever.glb` there and throws it; `lever` in `dcPlant.ts` says where, how big and which way.

## Cables

No model contains a cable that is plugged in. Cables are laid by the app under one standard, written down at the top of
`frontend/src/lib/three/cableStandard.ts` and enforced by `cableStandard.scene.test.ts` for every device in the packs.
